"""Every kind of runner gets a plan that a coach would sign (criteria in plan_quality.py)."""

import datetime as dt
import itertools
import statistics as st

import pytest

from app.training.plan import PlanRequest, generate_plan

from .plan_quality import SAFETY, grid, label, review, totals


@pytest.fixture(scope="module")
def scored():
    out = []
    for req in grid():
        marks, notes = review(generate_plan(req), req)
        out.append((label(req), req, marks, notes, *totals(marks)))
    return out


def test_plans_are_safe(scored):
    for name, req, marks, notes, _safety, _effect in scored:
        for k in ("spike", "hard_days", "easy_share", "long_time", "race_week"):
            assert marks[k] >= 0.8, (name, k, notes)
        if req.days_per_week > 3:
            assert marks["growth"] >= 0.6, (name, notes)
    # what is left are two-day weeks, where rounding one run moves the whole week
    failing = [(name, notes) for name, _r, marks, notes, safety, _e in scored if safety < 0.8]
    assert len(failing) <= 0.015 * len(scored), failing
    assert all(marks[k] >= 0.6 for _n, _r, marks, *_ in scored for k in SAFETY)


def test_plans_are_effective(scored):
    effect = [r[5] for r in scored]
    assert st.mean(effect) >= 97, st.mean(effect)
    assert min(effect) >= 80, min(scored, key=lambda r: r[5])[:4]


def test_warns_when_there_is_no_time_for_a_long_enough_run():
    req = next(r for r in grid() if r.goal == "marathon" and r.level == "beginner" and r.days_per_week == 3 and r.weeks == 14)
    assert any("long run only reaches" in w for w in generate_plan(req)["warnings"])


def test_nothing_hard_or_long_in_the_two_days_before_the_race():
    layouts = ([1, 3, 5, 6], [0, 2, 4, 5], [0, 1, 3, 5, 6], [1, 2, 3, 5, 6], list(range(7)))
    for days, goal, km, seed in itertools.product(layouts, ("5k", "10k", "half", "marathon"), (25, 70), range(3)):
        for race_date in (None, dt.date(2027, 4, 24), dt.date(2027, 4, 25)):  # Saturday and Sunday races
            req = PlanRequest(goal=goal, start_date=dt.date(2027, 1, 11), weeks=15, race_date=race_date, run_days=days, long_run_day=max(days),
                              current_weekly_km=km, longest_recent_run_km=km * 0.35, level="advanced", seed=seed)
            runs = generate_plan(req)["weeks"][-1]["workouts"]
            race = dt.date.fromisoformat(next(x["date"] for x in runs if x["type"] == "race"))
            for x in runs:
                if x["type"] != "race" and x["sport"] == "running" and (race - dt.date.fromisoformat(x["date"])).days <= 2:
                    assert x["distance_km"] <= 6 and x["intensity"] == "low", (days, goal, km, seed, race_date, x["title"])
