"""Workouts as .fit files and their sync with intervals.icu (against a fake server)."""
import base64
import datetime as dt
import io

import fitdecode
import httpx
import pytest
from sqlmodel import Session

from app.db import PlannedWorkout, User, engine
from app.integrations import fit_workout, intervals
from app.tenancy import as_user

RUN = {"title": "Umbral 3×1 km ñ", "sport": "running", "steps": [
    {"kind": "warmup", "duration_type": "time", "duration_value": 600, "zone": "easy", "pace_slow": 370, "pace_fast": 330, "note": "Suave"},
    {"kind": "repeat", "repeat": 3, "steps": [
        {"kind": "run", "duration_type": "distance", "duration_value": 1000, "zone": "threshold", "pace_slow": 285, "pace_fast": 275},
        {"kind": "recovery", "duration_type": "time", "duration_value": 90}]},
    {"kind": "run", "duration_type": "time", "duration_value": 60, "hr_low": 150, "hr_high": 160},
    {"kind": "cooldown", "duration_type": "open"}]}


def read(data: bytes) -> list[tuple[str, dict]]:
    with fitdecode.FitReader(io.BytesIO(data), check_crc=fitdecode.CrcCheck.RAISE) as fit:
        return [(f.name, {x.name: x.value for x in f.fields}) for f in fit if isinstance(f, fitdecode.FitDataMessage)]


def test_fit_file_is_read_back():
    m = read(fit_workout.encode(RUN))
    assert m[0][1]["type"] == "workout"
    assert m[1][1]["sport"] == "running" and m[1][1]["num_valid_steps"] == 6 and m[1][1]["wkt_name"] == RUN["title"]
    warm, rep, rest, loop, hr, cool = (x[1] for x in m[2:])
    assert warm["duration_time"] == 600 and warm["target_type"] == "open" and "5:30-6:10/km" in warm["notes"]  # no alarm on easy running
    assert rep["duration_distance"] == 1000 and rep["target_type"] == "speed"
    assert abs(rep["custom_target_speed_low"] - 1000 / 285) < 0.001 and abs(rep["custom_target_speed_high"] - 1000 / 275) < 0.001
    assert rest["duration_time"] == 90 and rest["intensity"] == "recovery"
    assert loop["duration_type"] == "repeat_until_steps_cmplt" and loop["duration_step"] == 1 and loop["repeat_steps"] == 3
    assert hr["target_type"] == "heart_rate" and hr["custom_target_heart_rate_low"] in (150, 250)
    assert cool["duration_type"] == "open" and cool["intensity"] == "cooldown"


class Fake:
    """The few calls of intervals.icu we use, with its documented shapes."""

    def __init__(self):
        self.events, self.next, self.code, self.calls = {}, 100, 200, []

    def __call__(self, method, url, auth, json=None, params=None, **kw):
        assert auth == ("API_KEY", "secret-key") or self.code == 401
        path = url.split("/athlete/0")[1]
        self.calls.append((method, path))
        body = {"name": "Alex"}
        if self.code == 200 and path == "/events/bulk":
            body = []
            for e in json:
                self.next += 1
                self.events[self.next] = e
                body.append({"id": self.next, "external_id": e["external_id"]})
        elif self.code == 200 and path == "/events/bulk-delete":
            body = {"eventsDeleted": sum(1 for e in json if self.events.pop(e["id"], None))}
        return httpx.Response(self.code, json=body)


@pytest.fixture
def icu(monkeypatch, tmp_path):
    fake = Fake()
    monkeypatch.setattr(intervals.httpx, "request", fake)
    monkeypatch.setattr(intervals, "DIR", tmp_path / "intervals")
    with Session(engine) as s:
        u = User(username=f"icu-{tmp_path.name}")
        s.add(u)
        s.commit()
        uid = u.id
    with as_user(uid), Session(engine) as s:
        def add(days, status="planned", **data):
            p = PlannedWorkout(date=(dt.date.today() + dt.timedelta(days=days)).isoformat(), week=1, status=status, data={**RUN, **data})
            s.add(p)
            s.commit()
            return p
        yield fake, s, add


def names(fake):
    return sorted(e["name"] for e in fake.events.values())


def test_calendar_follows_the_plan(icu):
    fake, s, add = icu
    a, b = add(1, title="A"), add(2, title="B")
    add(3, title="Strength", sport="strength")
    add(20, title="Far")
    add(-3, title="Old")
    assert intervals.connect("secret-key")["name"] == "Alex"
    assert (intervals.DIR.stat().st_mode & 0o777, next(intervals.DIR.glob("*.json")).stat().st_mode & 0o777) == (0o700, 0o600)
    assert intervals.sync(s) == {"sent": 2, "removed": 0} and names(fake) == ["A", "B"]
    e = next(iter(fake.events.values()))
    assert e["type"] == "Run" and e["category"] == "WORKOUT" and read(base64.b64decode(e["file_contents_base64"]))[1][1]["wkt_name"] == "A"
    n = len(fake.calls)
    assert intervals.sync(s) == {"sent": 0, "removed": 0} and len(fake.calls) == n  # nothing changed: no calls
    a.data = {**a.data, "title": "A2"}
    b.status = "skipped"
    s.add_all([a, b])
    s.commit()
    assert intervals.sync(s) == {"sent": 1, "removed": 2} and names(fake) == ["A2"]
    a.status = "done"
    s.add(a)
    s.commit()
    assert intervals.sync(s) == {"sent": 0, "removed": 0} and names(fake) == ["A2"]  # done sessions stay


def test_errors_and_leaving(icu):
    fake, s, add = icu
    add(1, title="A")
    fake.code = 401
    with pytest.raises(intervals.IntervalsError):
        intervals.connect("wrong-key")
    assert not intervals.status()["connected"]
    fake.code = 200
    intervals.connect("secret-key")
    fake.code = 500
    with pytest.raises(intervals.IntervalsError):
        intervals.sync(s)
    assert intervals.status()["error"] and intervals.status()["sent"] == 0
    fake.code = 200
    assert intervals.sync(s)["sent"] == 1 and intervals.status()["error"] is None
    intervals.leave()
    assert not fake.events and not intervals.status()["connected"]
