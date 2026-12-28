import datetime as dt
import os
import tempfile

os.environ.setdefault("OPENRUN_DB", os.path.join(tempfile.mkdtemp(), "auto.db"))
os.environ["OPENRUN_SCHEDULER"] = "0"

import pytest  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app import services as S  # noqa: E402
from app.db import Activity, PlannedWorkout, User, engine, init_db  # noqa: E402
from app.tenancy import as_user  # noqa: E402
from app.training import analysis as AN  # noqa: E402
from app.training import feedback as FB  # noqa: E402
from app.training import workouts as W  # noqa: E402
from app.training.vdot import training_paces  # noqa: E402

init_db()
TODAY = dt.date.today()
P = training_paces(45)


def day(n: int) -> str:
    return (TODAY + dt.timedelta(days=n)).isoformat()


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


def add(s, n: int, w: W.Workout, **kw) -> PlannedWorkout:
    pw = PlannedWorkout(date=day(n), data=w.to_dict(), **kw)
    s.add(pw)
    s.commit()
    return pw


def ran(s, n: int, w: W.Workout, rpe: int | None = None, hr: int | None = 150) -> Activity:
    add(s, n, w)
    act = S.upsert_activity(s, {"external_id": f"x:{n}", "date": day(n), "sport": "running", "distance_m": 8000, "duration_s": 2700, "avg_hr": hr})
    if rpe:
        S.save_effort(s, act.id, rpe)
    return act


def week(s, days: int = 30) -> list[PlannedWorkout]:
    """Runs every other day: easy, intervals, easy, long..."""
    kinds = [lambda: W.easy_run(P, 8), lambda: W.vo2_intervals(P, 5, 1000), lambda: W.easy_run(P, 8), lambda: W.long_run(P, 14)]
    return [add(s, n, kinds[i % 4]()) for i, n in enumerate(range(0, days, 2))]


def test_effort_above_plan_proposes_lighter_days_without_touching_paces(s):
    ran(s, -4, W.easy_run(P, 8), 6)
    assert S.effort_view(s)["proposal"] is None  # one session says nothing
    ran(s, -2, W.easy_run(P, 8), 6)
    plan = week(s, 10)
    v = S.effort_view(s)
    assert v["proposal"]["n"] == 2
    r = S.answer_effort(s, True)
    assert r["proposal"] is None and r["changed"] == 2
    assert plan[1].data["intensity"] == "low" and plan[2].status == "planned"
    assert S.get_athlete(s).vdot == 45.0


def test_effort_as_expected_proposes_nothing(s):
    ran(s, -6, W.vo2_intervals(P, 5, 1000), 8)
    ran(s, -4, W.easy_run(P, 8), 3)
    ran(s, -2, W.long_run(P, 14), 5)
    assert S.effort_view(s)["proposal"] is None


def test_effort_survives_a_new_sync_and_gives_load_without_heart_rate(s):
    act = ran(s, 0, W.easy_run(P, 8), None, hr=None)
    assert act.trimp == 0 and S.effort_view(s)["ask"]["id"] == act.id
    assert S.save_effort(s, act.id, 4)["ask"] is None
    S.upsert_activity(s, {"external_id": "x:0", "date": day(0), "sport": "running", "distance_m": 8000, "duration_s": 2700})
    s.refresh(act)
    assert act.data["feedback"]["rpe"] == 4 and act.trimp == FB.load_from_rpe(4, 45) > 0


def test_all_out_sessions_do_not_raise_the_paces():
    fast = [{"date": day(-9), "verdict": "too_easy", "rpe": 7}, {"date": day(-3), "verdict": "too_easy", "rpe": 10}]
    assert AN.pace_insight(fast, TODAY, None, None, 45) is None
    assert AN.pace_insight([{**x, "rpe": 7} for x in fast], TODAY, None, None, 45)["to"] == 45.5


def test_pain_levels(s):
    plan = week(s)
    before = [(p.data["title"], p.status) for p in plan]
    v = S.report_pain(s, "knee", 2)
    assert v["action"] == "watch" and plan[1].data["intensity"] == "low" and plan[3].status == "planned"
    v = S.report_pain(s, "knee", 4)
    assert v["action"] == "easy" and all(p.data["intensity"] == "low" for p in plan[:4])
    km = plan[0].data["distance_km"]
    S.report_pain(s, "knee", 4)
    assert plan[0].data["distance_km"] == km  # reporting again does not cut twice
    v = S.report_pain(s, "knee", 0)
    assert v["cleared"] and not v["active"]
    S.report_pain(s, "knee", 9)
    assert S.report_pain(s, "knee", 0)["cleared"]  # corrected right away
    assert [(p.data["title"], p.status) for p in plan] == before


def test_strong_pain_stops_running_and_returns_step_by_step(s):
    plan = week(s, 40)
    add(s, -2, W.vo2_intervals(P, 5, 1000))
    assert S.replan_check(s)["missed"]
    ran(s, -1, W.easy_run(P, 8))
    race = add(s, 1, W.race(P, "10k", 10000, "ten_k"))
    v = S.report_pain(s, "shin", 7)
    assert v["action"] == "stop" and plan[0].status == plan[1].status == "skipped" and race.status == "planned"
    assert any("bone" in n for n in v["notes"])
    assert S.replan_check(s)["missed"] == []  # no offers to make up hard sessions while injured
    assert S.report_pain(s, "shin", 4)["action"] == "stop"  # still too much to start again

    # nine days without running
    p = S.meta_get(s, "pain")
    S.meta_set(s, "pain", {**p, "stopped": day(-9), "since": day(-9)})
    v = S.report_pain(s, "shin", 1)
    assert v["action"] == "return" and v["next_return"]["date"] == day(0)
    ladder = [p for p in plan if "_return" in p.data]
    assert [p.data["_return"] for p in ladder] == [2, 3, 4]
    assert S.get_athlete(s).vdot < 45
    after = [p for p in plan if p.date > ladder[-1].date]
    assert all(p.data["intensity"] == "low" for p in after[:4]) and after[-1].status == "planned"

    ladder[0].status = "done"
    s.add(ladder[0])
    s.commit()
    assert S.report_pain(s, "shin", 1)["next_return"]["title"] == ladder[1].data["title"]
    v = S.report_pain(s, "shin", 4)  # it hurts again: repeat the last step, two days later
    assert v["action"] == "return" and v["next_return"]["date"] == day(2) and "3/5" in v["next_return"]["title"]


def test_a_new_plan_respects_an_open_injury(s):
    S.report_pain(s, "knee", 8)
    S.create_plan(s, {"goal": "10k", "weeks": 8, "days_per_week": 4, "current_weekly_km": 30, "start_date": day(0)})
    soon = [w for w in S.list_workouts(s, day(0), day(9)) if w["sport"] == "running"]
    assert soon and all(w["status"] == "skipped" if w["date"] < day(3) else w["intensity"] == "low" for w in soon)


def test_finishing_the_return_closes_the_episode(s):
    week(s, 40)
    S.report_pain(s, "calf", 6)
    v = S.report_pain(s, "calf", 1)
    assert v["action"] == "return" and "5/5" in v["next_return"]["title"]
    last = s.get(PlannedWorkout, v["next_return"]["id"])
    last.status = "done"
    s.add(last)
    s.commit()
    assert S.report_pain(s, "calf", 0)["cleared"]
    assert S.meta_get(s, "pain_history")["items"][0]["max"] == 6


def test_return_runs_leave_a_day_between(s):
    for n in range(12):
        add(s, n, W.easy_run(P, 6))
    S.report_pain(s, "foot", 8)
    p = S.meta_get(s, "pain")
    S.meta_set(s, "pain", {**p, "stopped": day(-40)})
    S.report_pain(s, "foot", 0)
    days = [w.date for w in s.exec(select(PlannedWorkout).order_by(PlannedWorkout.date)).all() if "_return" in w.data]
    assert days == [day(n) for n in (0, 2, 4, 6, 8)]


def test_a_plan_far_above_recent_running_warns(s):
    def warned(km):
        plan = S.create_plan(s, {"goal": "half", "weeks": 10, "days_per_week": 4, "current_weekly_km": km, "vdot": 45, "start_date": day(0)})
        return any("last 4 weeks" in x for x in plan["warnings"])
    assert not warned(30)  # no history: nothing to compare with
    for i in range(3):
        s.add(Activity(external_id=f"warn-{i}", date=day(-5 * (i + 1)), sport="running", data={"distance_m": 7000}))
    s.commit()
    assert warned(30) and not warned(8)
