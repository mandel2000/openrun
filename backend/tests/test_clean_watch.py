"""Past sessions that were not done leave Garmin Connect; the rest is untouched."""
import datetime as dt

import pytest
from sqlmodel import Session

from app import services as S
from app.db import PlannedWorkout, engine
from app.integrations import garmin as G

TODAY = dt.date.today()


def name(day: dt.date, title: str = "Easy run") -> str:
    return f"OR {day.isoformat()[5:]} {title}"


class Connect:
    def __init__(self, items):
        self.items, self.deleted, self.fail = items, [], None

    def get_workouts(self, start, limit):
        return self.items[start:start + limit]

    def delete_workout(self, i):
        if i == self.fail:
            raise RuntimeError("429 Too Many Requests")
        self.deleted.append(i)


def item(i, day, title=None, made=None):
    return {"workoutId": i, "workoutName": title or name(day), "createdDate": f"{(made or day - dt.timedelta(days=5)).isoformat()}T05:30:00.0"}


@pytest.fixture
def setup(monkeypatch):
    past, soon = TODAY - dt.timedelta(days=4), TODAY + dt.timedelta(days=2)
    c = Connect([item(901, past), item(902, past), item(903, soon), item(904, past), item(905, past, "My own workout"), item(906, TODAY)])
    svc = G.GarminService.__new__(G.GarminService)
    monkeypatch.setattr(svc, "client", lambda: c, raising=False)
    monkeypatch.setattr(S, "garmin", svc)
    with Session(engine) as s:
        rows = [PlannedWorkout(date=d.isoformat(), week=1, status=st, garmin_workout_id=str(i), data={"title": "x", "sport": "running"})
                for i, d, st in ((901, past, "skipped"), (902, past, "done"), (903, soon, "planned"), (906, TODAY, "planned"), (907, past, "planned"))]
        s.add_all(rows)
        s.commit()
        yield s, c, {r.garmin_workout_id: r for r in rows}
        for r in rows:
            s.delete(r)
        s.commit()


def test_only_past_undone_openrun_workouts_go(setup):
    s, c, rows = setup
    assert S.clean_watch(s) == {"removed": 2}
    assert c.deleted == ["901", "904"]  # skipped, and left by an earlier plan
    assert rows["901"].garmin_workout_id is None and rows["907"].garmin_workout_id is None  # 907: already gone in Connect
    assert [rows[i].garmin_workout_id for i in ("902", "903", "906")] == ["902", "903", "906"]


def test_an_error_keeps_what_is_left_for_next_time(setup):
    s, c, rows = setup
    c.fail = "904"
    with pytest.raises(RuntimeError):
        S.clean_watch(s)
    assert rows["901"].garmin_workout_id is None
    c.fail = None
    c.items = [x for x in c.items if x["workoutId"] != 901]
    assert S.clean_watch(s) == {"removed": 1} and c.deleted == ["901", "904"]


def test_year_change(setup):
    svc = S.garmin
    c = svc.client()
    c.items = [item(1, None, "OR 01-02 Easy run", dt.date(2026, 12, 28)), item(2, None, "OR 12-30 Easy run", dt.date(2026, 12, 28))]
    assert svc.old_workouts(dt.date(2027, 1, 1)) == ["2"]
    assert svc.old_workouts(dt.date(2027, 1, 3)) == ["1", "2"]
