"""Garmin through a connector service (docs/connectors.md), played here by a fake one."""
import datetime as dt
import json

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app import services as S
from app.db import Activity, ActivityStream, PlannedWorkout, Wellness, engine
from app.integrations import connector as C
from app.integrations import garmin as G
from app.main import app
from app.training import analysis as AN

KEY = "k" * 32
TODAY = dt.date.today()
STEPS = [{"kind": "warmup", "duration_type": "time", "duration_value": 600, "zone": "easy", "pace_slow": 380, "pace_fast": 340},
         {"kind": "repeat", "repeat": 3, "steps": [
             {"kind": "run", "duration_type": "distance", "duration_value": 1000, "zone": "interval", "pace_slow": 250, "pace_fast": 240},
             {"kind": "recovery", "duration_type": "time", "duration_value": 90, "zone": "easy"}]},
         {"kind": "cooldown", "duration_type": "open", "zone": "easy"}]


class Fake:
    """The connector's side."""

    def __init__(self):
        self.calls, self.workouts, self.connected, self.fail, self.allowed = [], {}, False, None, {"activities": True, "health": True, "workouts": True}

    def __call__(self, method, url, json=None, headers=None, timeout=None):  # noqa: A002
        path = url.removeprefix("http://connector")
        assert headers == {"Authorization": f"Bearer {KEY}"}
        self.calls.append((method, path))
        if self.fail:
            if isinstance(self.fail, Exception):
                raise self.fail
            return httpx.Response(self.fail)
        if path == "/v1/links":
            self.user = json["user"]
            return httpx.Response(200, json={"url": "https://garmin.example/authorize"})
        if path == "/v1/links/confirm":
            if json["ticket"] != "good-ticket" or json["user"] != self.user:
                return httpx.Response(410)
            self.connected = True
            return httpx.Response(200, json={})
        assert path.startswith(f"/v1/users/{self.user}")
        ref = path.rsplit("/", 1)[1]
        if method == "PUT":
            self.workouts[ref] = json
        elif path.endswith("/workouts"):
            return httpx.Response(200, json=[{"ref": k, "date": v["date"], "error": None} for k, v in self.workouts.items()])
        elif method == "DELETE" and "/workouts/" in path:
            self.workouts.pop(ref, None)
        elif method == "DELETE":
            self.connected = False
        return httpx.Response(200, json={"connected": self.connected, "allowed": self.allowed, "workouts": {"sent": 0, "pending": 0, "failed": 0}})


@pytest.fixture
def fake(monkeypatch, tmp_path):
    f = Fake()
    monkeypatch.setenv("OPENRUN_CONNECTOR_URL", "http://connector/")
    monkeypatch.setenv("OPENRUN_CONNECTOR_KEY", KEY)
    monkeypatch.setattr(C.httpx, "request", f)
    monkeypatch.setattr(G, "TOKEN_DIR", tmp_path)
    monkeypatch.setattr(S.garmin, "_services", {})
    C._status.clear()
    f.dir = tmp_path
    yield f
    with Session(engine) as s:
        for m in (Activity, ActivityStream, PlannedWorkout, Wellness):
            for r in s.exec(select(m)).all():
                s.delete(r)
        s.commit()


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setattr("app.auth.is_local", lambda r: "authorization" not in r.headers)
    return TestClient(app)


def connect(api):
    assert api.post("/api/garmin/link", json={"consent": True}).json() == {"url": "https://garmin.example/authorize"}
    r = api.post("/api/garmin/confirm", json={"ticket": "good-ticket"})
    assert r.status_code == 200, r.text
    return r.json()


def send(api, fake, key=KEY, user=None, **event):
    return api.post("/api/connector/events", json={"user": user or fake.user, "event": event}, headers={"Authorization": f"Bearer {key}"})


def run(day=TODAY, **extra):
    """10 min warm-up, 3 x 1 km at 4:05 with 90 s standing, 5 min cool-down; a sample every 5 s."""
    t, d, cols = 0.0, 0.0, {"t": [], "d": [], "hr": []}
    laps = []
    for secs, speed in [(600, 2.8), *[(245, 1000 / 245), (90, 0.0)] * 3, (300, 2.8)]:
        laps.append(t)
        for _i in range(secs // 5):
            cols["t"].append(t)
            cols["d"].append(d)
            cols["hr"].append(150)
            t, d = t + 5, d + speed * 5
    cols["t"].append(t)
    cols["d"].append(d)
    cols["hr"].append(150)
    return {"type": "activity", "id": "77", "start": f"{day}T07:30:00", "name": "Series", "sport": "running", "distance_m": d, "duration_s": t, "avg_hr": 150,
            "max_hr": 170, "device": "Forerunner 265", "streams": cols, "laps": laps} | extra


def planned(day=TODAY, **kw):
    with Session(engine) as s:
        pw = PlannedWorkout(date=day.isoformat(), week=1, status="planned", data={"title": "Intervals", "sport": "running", "steps": STEPS}, **kw)
        s.add(pw)
        s.commit()
        return pw.id


# --- connecting

def test_off_by_default(api):
    assert api.get("/api/garmin/status").json().get("connector") is None
    assert api.post("/api/garmin/link", json={"consent": True}).status_code == 404
    assert api.post("/api/connector/events", json={"user": "1-x", "event": {}}, headers={"Authorization": "Bearer "}).status_code == 401


def test_short_key_refuses_to_start(monkeypatch):
    monkeypatch.setenv("OPENRUN_CONNECTOR_URL", "http://connector")
    monkeypatch.setenv("OPENRUN_CONNECTOR_KEY", "short")
    with pytest.raises(RuntimeError):
        C.check_config()
    assert not C.authorized("Bearer short")


def test_connect_and_disconnect(api, fake):
    assert api.get("/api/garmin/status").json()["state"] == "disconnected" and fake.calls == []
    assert api.post("/api/garmin/link", json={}).status_code == 400  # consent first
    assert api.post("/api/garmin/login", json={"email": "a@example.com", "password": "x", "consent": True}).status_code == 400
    st = connect(api)
    assert st["connected"] and st["official"] and (fake.dir / "connector.json").stat().st_mode & 0o777 == 0o600
    assert api.post("/api/garmin/logout").status_code == 200
    assert not fake.connected and api.get("/api/garmin/status").json()["state"] == "disconnected"


def test_wrong_ticket(api, fake):
    api.post("/api/garmin/link", json={"consent": True})
    assert api.post("/api/garmin/confirm", json={"ticket": "other-ticket"}).status_code == 400
    assert not api.get("/api/garmin/status").json()["connected"]


def test_connector_down(api, fake):
    connect(api)
    C._status.clear()
    fake.fail = httpx.ConnectError("no")
    st = api.get("/api/garmin/status").json()
    assert (st["state"], st["connected"]) == ("unavailable", False)
    assert api.post("/api/garmin/logout").status_code == 400  # stays connected: it can be tried again
    fake.fail = None
    assert api.get("/api/garmin/status?retry=true").json()["connected"]


def test_changing_over_from_a_saved_session(api, fake, monkeypatch):
    """Those already connected keep going until they authorize; then nothing is left twice on the watch."""
    (fake.dir / "garmin_tokens.json").write_text("{}")
    old = S.garmin.for_user(1)
    assert isinstance(old, G.GarminService)
    gone = []
    monkeypatch.setattr(old, "delete_workout", gone.append)
    wid = planned(TODAY + dt.timedelta(days=1), garmin_workout_id="555")
    connect(api)
    assert gone == ["555"] and not (fake.dir / "garmin_tokens.json").exists()
    assert list(fake.workouts) == [str(wid)] and S.garmin.for_user(1).live


# --- data in

def test_events_need_the_key_and_a_current_link(api, fake):
    connect(api)
    ok = {"type": "wellness", "date": TODAY.isoformat(), "hrv_rmssd": 60}
    assert send(api, fake, key="x" * 32, **ok).status_code == 401
    assert send(api, fake, user="1-another", **ok).status_code == 410
    assert send(api, fake, user="nobody", **ok).status_code == 410
    assert send(api, fake, type="activity", id="1").status_code == 422
    assert send(api, fake, type="wellness", date="yesterday", hrv_rmssd=60).status_code == 422
    assert send(api, fake, type="something new").status_code == 200
    with Session(engine) as s:
        assert not s.exec(select(Wellness)).all()


def test_run_is_matched_analysed_and_announced_once(api, fake, monkeypatch):
    connect(api)
    told = []
    monkeypatch.setattr(S, "notify", lambda s, kind, title, body, *a: told.append((kind, body)))
    wid = planned()
    assert send(api, fake, **run()).status_code == 200
    assert send(api, fake, **run()).status_code == 200  # sent twice
    assert len(told) == 1 and told[0][0] == "analysis" and told[0][1].startswith("Intervals")
    with Session(engine) as s:
        (act,) = s.exec(select(Activity)).all()
        assert act.external_id == "garmin:77" and act.data["device"] == "Forerunner 265" and act.data["best_efforts"]["1000"] == pytest.approx(245, abs=2)
        assert s.get(PlannedWorkout, wid).activity_id == act.id
        laps = act.data["analysis"]["laps"]
        assert [x["step"] for x in laps] == [0, 1, 2, 1, 2, 1, 2, 4] and [round(x["pace"]) for x in laps if x["step"] == 1] == [245] * 3
        assert act.data["analysis"]["verdict"] == "on_target"
        aid = act.id
    d = api.get(f"/api/activities/{aid}/detail").json()
    assert d["has_streams"] and "laps" not in d["streams"] and len(d["splits"]) == 6
    assert api.get("/api/garmin/status").json()["last_sync"]


def test_same_run_from_the_earlier_connection_is_not_duplicated(api, fake):
    connect(api)
    with Session(engine) as s:
        S.upsert_activity(s, {"external_id": "garmin:77", "date": TODAY.isoformat(), "sport": "running", "distance_m": 5000, "duration_s": 1500, "training_effect": 3.1, "source": "garmin"})
    send(api, fake, **run())
    with Session(engine) as s:
        (act,) = s.exec(select(Activity)).all()
        assert act.data["training_effect"] == 3.1 and act.data["name"] == "Series"


def test_activity_without_detail(api, fake):
    connect(api)
    ev = {k: v for k, v in run(sport="cycling").items() if k not in ("streams", "laps")}
    assert send(api, fake, **ev).status_code == 200
    with Session(engine) as s:
        (act,) = s.exec(select(Activity)).all()
        aid = act.id
    assert api.get(f"/api/activities/{aid}/detail").json()["has_streams"] is False


def test_wellness_arrives_in_pieces(api, fake):
    connect(api)
    for ev in ({"hrv_rmssd": 61}, {"sleep_hours": 7.4, "sleep_score": 80}, {"rest_hr": 48, "stress": 25}, {"vo2max": 52.0}):
        assert send(api, fake, type="wellness", date=TODAY.isoformat(), **ev).status_code == 200
    with Session(engine) as s:
        (w,) = s.exec(select(Wellness)).all()
        assert (w.hrv_rmssd, w.sleep_hours, w.sleep_score, w.rest_hr, w.extra["stress"]) == (61, 7.4, 80, 48, 25)
        assert S.meta_get(s, "garmin_metrics")["vo2max"] == 52.0


def test_revoked_in_garmin(api, fake, monkeypatch):
    connect(api)
    monkeypatch.setattr(S, "notify", lambda *a: None)
    assert send(api, fake, type="disconnected", reason="revoked").status_code == 200
    st = api.get("/api/garmin/status").json()
    assert st["state"] == "reconnect_required" and not st["connected"]


# --- workouts out

def test_workouts_are_replaced_and_cleaned(api, fake):
    connect(api)
    wid, past = planned(TODAY + dt.timedelta(days=1)), planned(TODAY - dt.timedelta(days=3))
    with Session(engine) as s:
        assert [r["ok"] for r in S.push_to_garmin(s, [wid, past])] == [True, True]
        S.push_to_garmin(s, [wid])
        assert ("DELETE", f"/v1/users/{fake.user}/workouts/{wid}") not in fake.calls
        assert S.clean_watch(s) == {"removed": 1} and list(fake.workouts) == [str(wid)]
        assert S.sync_garmin(s)["activities"] == 0 and S.intraday_sync(s) == {"skipped": "garmin"}


def test_neutral_workout():
    w = C.neutral_workout({"title": "Intervals", "date": "2027-01-05", "steps": STEPS})
    assert w["name"] == "OR 01-05 Intervals"
    warm, rep, cool = w["steps"]
    assert "pace" not in warm and "5:40-6:20" in warm["note"] and warm["seconds"] == 600  # guide only: no beeping on easy running
    assert rep["times"] == 3 and rep["steps"][0] == {"kind": "run", "metres": 1000, "pace": {"slow": 250, "fast": 240}}
    assert cool == {"kind": "cooldown"}
    json.dumps(w)


def test_deleting_the_account_releases_garmin_even_with_the_connector_down(api, fake):
    connect(api)
    fake.fail = httpx.ConnectError("no")
    S.garmin.forget(1)
    fake.fail = None
    assert send(api, fake, type="wellness", date=TODAY.isoformat(), hrv_rmssd=60).status_code == 410  # the connector then lets go of it


# --- laps

def lap(m, secs):
    return {"distance": m, "duration": secs}


@pytest.mark.parametrize("laps,want", [
    ([lap(1700, 600), lap(1000, 245), lap(0, 90), lap(1000, 246)], [0, 1, 2, 1]),  # stopped early
    ([lap(1000, 350), lap(700, 250), lap(1000, 245), lap(0, 90), lap(1000, 246), lap(0, 91), lap(1000, 247), lap(0, 90), lap(900, 300)], [0, 0, 1, 2, 1, 2, 1, 2, 4]),
    ([lap(1700, 600), lap(1000, 245), lap(0, 30), lap(1000, 246), lap(0, 91), lap(1000, 247), lap(0, 90), lap(900, 300)], [0, 1, 2, 1, 2, 1, 2, 4]),  # rest cut short
    ([lap(1000, 300)] * 6, [None] * 6),  # another run altogether
    ([], []),
])
def test_align_laps(laps, want):
    assert [x["wktStepIndex"] for x in AN.align_laps(laps, STEPS)] == want
