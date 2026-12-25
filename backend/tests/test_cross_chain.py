import datetime as dt
import os
import tempfile

os.environ.setdefault("OPENRUN_DB", os.path.join(tempfile.mkdtemp(), "auto.db"))
os.environ["OPENRUN_SCHEDULER"] = "0"

import pytest  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app import services as S  # noqa: E402
from app.db import Plan, PlannedWorkout, User, engine, init_db  # noqa: E402
from app.tenancy import as_user  # noqa: E402
from app.training import workouts as W  # noqa: E402
from app.training.plan import PlanRequest, generate_plan  # noqa: E402
from app.training.vdot import training_paces  # noqa: E402

init_db()
TODAY = dt.date.today()
MONDAY = dt.date(2027, 3, 1)
P = training_paces(45)


@pytest.fixture
def s(request):
    with Session(engine) as db:
        u = User(username=request.node.name[:30])
        db.add(u)
        db.commit()
        uid = u.id
    with as_user(uid), Session(engine) as db:
        S.update_athlete(db, vdot=45.0)
        yield db


def req(**kw) -> PlanRequest:
    return PlanRequest(**{"goal": "10k", "start_date": MONDAY, "weeks": 10, "run_days": [1, 3, 6], "current_weekly_km": 35, "vdot": 45, **kw})


def test_cross_days_never_fall_on_a_run_and_add_no_km():
    base = generate_plan(req())
    p = generate_plan(req(cross_days=[0, 1, 4], cross_sport="swim"))
    assert [w["planned_km"] for w in p["weeks"]] == [w["planned_km"] for w in base["weeks"]]
    days = {dt.date.fromisoformat(w["date"]).weekday() for wk in p["weeks"] for w in wk["workouts"] if w["sport"] == "swim"}
    assert days == {0, 4}
    assert all(30 * 0.7 <= w["duration_min"] <= 60 and w["distance_km"] == 0 for wk in p["weeks"] for w in wk["workouts"] if w["sport"] == "swim")
    assert not any(w["sport"] == "swim" for w in p["weeks"][-1]["workouts"])  # race week


@pytest.mark.parametrize("race,weeks", [("5k", 1), ("10k", 1), ("half", 2), ("marathon", 3)])
def test_recovery_weeks_are_easy_and_lead_into_the_plan(race, weeks):
    p = generate_plan(req(recovery_from=race))
    rec = [w for w in p["weeks"] if w["phase"] == "recovery"]
    assert len(rec) == weeks and len(p["weeks"]) == weeks + 10
    assert [w["index"] for w in p["weeks"]] == list(range(1, weeks + 11))
    assert all(w["intensity"] == "low" for wk in rec for w in wk["workouts"])
    assert all(wk["planned_km"] < 35 for wk in rec)
    if race == "marathon":
        assert rec[0]["workouts"] == []
    for i, wk in enumerate(p["weeks"]):  # every session on its own week: the overview counts weeks from the start date
        lo = MONDAY + dt.timedelta(weeks=i)
        assert all(lo <= dt.date.fromisoformat(w["date"]) < lo + dt.timedelta(days=7) for w in wk["workouts"])


def test_far_race_after_recovery_leaves_no_empty_weeks():
    race = MONDAY + dt.timedelta(weeks=30, days=6)
    p = generate_plan(req(recovery_from="half", weeks=None, race_date=race))
    assert len(p["weeks"]) == 31 and all(w["workouts"] for w in p["weeks"])
    assert p["weeks"][-1]["workouts"][-1]["date"] == race.isoformat()
    with pytest.raises(ValueError):
        generate_plan(req(recovery_from="marathon", weeks=None, race_date=MONDAY + dt.timedelta(days=20)))


def test_cross_keeps_minutes_and_structure():
    run = W.vo2_intervals(P, 5, 1000)
    c = W.to_cross(W.vo2_intervals(P, 5, 1000), "bike")
    assert c.distance_km == 0 and abs(c.duration_min - run.duration_min) <= 4 and c.intensity == "high"
    assert next(x for x in c.steps if x.kind == "repeat").repeat == 5
    assert not any(x.pace_fast for x, _ in W._iter_leaf(c.steps))


def test_swap_a_run_for_the_bike_and_back(s):
    pw = PlannedWorkout(date=TODAY.isoformat(), data=W.easy_run(P, 8).to_dict())
    s.add(pw)
    s.commit()
    title = pw.data["title"]
    assert S.cross_workout(s, pw.id, "bike")["sport"] == "bike"
    S.cross_workout(s, pw.id, "swim")
    assert pw.data["swapped_from"] == title
    S.cross_workout(s, pw.id, None)
    assert pw.data["title"] == title and pw.data["sport"] == "running" and "_cross_orig" not in pw.data
    S.cross_workout(s, pw.id, "bike")
    S.upsert_activity(s, {"external_id": "x:ride", "date": TODAY.isoformat(), "sport": "road_biking", "distance_m": 20000, "duration_s": 2900})
    s.refresh(pw)
    assert pw.status == "done"
    with pytest.raises(ValueError):
        S.cross_workout(s, pw.id, None)


def test_pain_can_replace_runs_with_cross_training(s):
    pw = PlannedWorkout(date=TODAY.isoformat(), data=W.easy_run(P, 8).to_dict())
    s.add(pw)
    s.commit()
    S.report_pain(s, "shin", 8, cross="aqua")
    assert pw.data["sport"] == "aqua" and pw.status == "modified"
    S.report_pain(s, "shin", 8)
    assert pw.status == "skipped"


def test_next_plan_is_offered_once_the_race_is_over(s):
    assert S.next_plan(s) == {"over": False}
    race = TODAY - dt.timedelta(days=1)
    s.add(Plan(name="10K", goal="10k", request={}, summary={"race_date": TODAY.isoformat(), "start_date": TODAY.isoformat()}))
    s.commit()
    assert S.next_plan(s) == {"over": False}  # race day itself
    plan = s.exec(select(Plan)).first()
    plan.summary = {**plan.summary, "race_date": race.isoformat()}
    s.add(plan)
    s.commit()
    for i, km in enumerate((30, 28, 32, 30, 12)):
        S.upsert_activity(s, {"external_id": f"x:w{i}", "date": (race - dt.timedelta(days=35 - 7 * i)).isoformat(), "sport": "running", "distance_m": km * 1000, "duration_s": km * 330})
    S.upsert_activity(s, {"external_id": "x:race", "date": race.isoformat(), "sport": "running", "distance_m": 10080, "duration_s": 2700})
    n = S.next_plan(s)
    assert n["over"] and n["result"]["time"] == "45:00" and n["recovery_from"] == "10k" and n["weekly_km"] == 30
    start = dt.date.fromisoformat(n["start_date"])
    assert start.weekday() == 0 and start > race
    S.create_plan(s, {"goal": "half", "start_date": n["start_date"], "recovery_from": "10k", "run_days": [1, 3, 6], "current_weekly_km": 30})
    assert S.next_plan(s) == {"over": False}
    assert S.plan_overview(s)["weeks"][0]["phase"] == "recovery"
