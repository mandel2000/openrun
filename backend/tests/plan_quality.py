"""Scores training plans against published evidence, like a coach reviewing them.

`review(plan, req)` gives each criterion a mark from 0 to 1 and notes what is wrong. Criteria are of
two kinds: SAFETY (a plan must pass them) and EFFECT (what makes it work). They look at what the
runner would do, not at how the generator decided it, so the generator can change freely.

Where the numbers come from (see docs/science.md):
- spike: a run > 10% over the longest of the last 30 days, HR 1.64 (Frandsen 2025).
- growth: +5 to +9% a week in 92 published plans (Knopp 2024).
- taper: 41-60% less volume over 8-21 days, same frequency and intensity (Wang 2023), every week
  below the previous one (Smyth & Lawlor 2021).
- long run and volume: half > 32 km/week and long runs near the race distance go with faster times;
  marathon longest run >= 25 km, better 30+ (Fokkema 2020; Knopp 2024).
- intensity: ~80% easy, pyramidal for recreational runners (Rosenblat 2024, Seiler 2010).

Run it by hand for a report over a grid of runners: `python -m tests.plan_quality [--worst 10]`
"""

from __future__ import annotations

import datetime as dt
import itertools
import statistics as st
import sys
from collections import Counter, defaultdict

from app.training.plan import EFFORTS, FREQ_VOLUME, PEAK_VOLUME_KM, PlanRequest, generate_plan

SAFETY = ("spike", "growth", "hard_days", "easy_share", "recovery", "long_share", "long_time", "session_size", "race_week")
EFFECT = ("long_peak", "long_repeat", "volume", "specific", "dose", "key_progress", "stimulus", "taper", "variety", "easy_runs", "smooth")
RACE_KM = {"5k": 5, "10k": 10, "half": 21.1, "marathon": 42.2}
LONG_GOAL = {  # long run a good plan reaches when time and starting point allow it, km
    "5k": {"beginner": 8, "intermediate": 11, "advanced": 14}, "10k": {"beginner": 10, "intermediate": 14, "advanced": 16},
    "half": {"beginner": 16, "intermediate": 19, "advanced": 20}, "marathon": {"beginner": 28, "intermediate": 30, "advanced": 32}}
LONG_MAX_MIN = {"5k": 100, "10k": 115, "half": 145, "marathon": 190}
SPECIFIC_KM = {"5k": (0.8, 6), "10k": (1.0, 14), "half": (0.8, 26), "marathon": (0.6, 50)}  # total at goal pace, in race distances (at least) and km (plenty)


def clamp(x: float) -> float:
    return max(0.0, min(1.0, x))


def leaves(steps: list[dict], mult: int = 1):
    for s in steps:
        if s.get("kind") == "repeat":
            yield from leaves(s["steps"], mult * s["repeat"])
        else:
            yield s, mult


def zone_work(w: dict) -> dict[str, tuple[float, float]]:
    """zone -> (km, minutes) of the running steps."""
    out: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0])
    for s, m in leaves(w.get("steps") or []):
        if s["kind"] in ("rest", "recovery") or not s.get("pace_slow"):
            continue
        pace = (s["pace_slow"] + s["pace_fast"]) / 2
        km = s["duration_value"] / 1000 if s["duration_type"] == "distance" else s["duration_value"] / pace
        out[s["zone"]][0] += km * m
        out[s["zone"]][1] += km * pace / 60 * m
    return {k: (v[0], v[1]) for k, v in out.items()}


def is_hard(w: dict) -> bool:
    return w["intensity"] in ("moderate", "high") and w["type"] != "race"


def review(plan: dict, req: PlanRequest) -> tuple[dict[str, float], list[str]]:
    marks: dict[str, float] = {}
    notes: list[str] = []

    def mark(name: str, value: float, note: str = "") -> None:
        marks[name] = round(clamp(value), 3)
        if marks[name] < 0.8 and note:
            notes.append(f"{name} {marks[name]:.2f}: {note}")

    goal, level = req.goal, req.level
    days = plan["days_per_week"]
    weeks = [{**w, "runs": [x for x in w["workouts"] if x["sport"] == "running"]} for w in plan["weeks"]]
    train = [w for w in weeks if w["phase"] != "taper"]
    taper = [w for w in weeks if w["phase"] == "taper"]
    km = [sum(x["distance_km"] for x in w["runs"] if x["type"] != "race") for w in weeks]
    longs = [max((x["distance_km"] for x in w["runs"] if x["type"] == "long"), default=0) for w in weeks]
    loading = [i for i, w in enumerate(train) if not w["is_recovery"]]

    # ---- safety
    seen, spikes = [max(req.longest_recent_run_km, 3)], []
    for w in weeks:
        tops = [x["distance_km"] for x in w["runs"] if x["type"] != "race"]
        top = max(tops, default=0)
        if top > max(seen[-4:]) * 1.10 + 0.3:
            spikes.append(f"w{w['index']} {top:.1f} after {max(seen[-4:]):.1f}")
        seen.append(top)
    mark("spike", 1 - 0.5 * len(spikes), "; ".join(spikes))

    jumps = [(train[b]["index"], km[b] / km[a]) for a, b in itertools.pairwise(loading) if km[a]]
    first = km[0] / max(req.current_weekly_km, 1)
    over = [f"w{i} x{r:.2f}" for i, r in jumps if r > 1.13 and km[loading[0]] * (r - 1) > 2] + ([f"starts at x{first:.2f}"] if first > 1.12 and km[0] > 12 else [])
    mark("growth", 1 - 0.34 * len(over), "; ".join(over))

    dates = sorted({x["date"] for w in weeks for x in w["runs"] if is_hard(x)})
    longs_hard = sorted({x["date"] for w in weeks for x in w["runs"] if x["type"] == "long"} | set(dates))
    d = [dt.date.fromisoformat(x) for x in longs_hard]
    b2b = sum((b - a).days == 1 for a, b in itertools.pairwise(d))
    forced = _forced_b2b(req)
    per_week = [sum(is_hard(x) for x in w["runs"]) for w in weeks]
    most = 1 if days <= 2 else 2 if days <= 4 else 3
    mark("hard_days", 1 - (0.25 * max(0, b2b) if not forced else 0) - 0.5 * sum(n > most for n in per_week), f"{b2b} pairs of hard days in a row, up to {max(per_week)} a week")

    low = [w["low_intensity_pct"] for w in train]
    mean_low = st.mean(low)
    mark("easy_share", min((mean_low - 70) / 8, (min(low) - 62) / 8) if days > 2 else (mean_low - 60) / 10, f"mean {mean_low:.0f}%, lowest {min(low)}%")

    run, worst = 0, 0
    for w in train:
        run = 0 if w["is_recovery"] else run + 1
        worst = max(worst, run)
    allowed = 4 if level != "beginner" and (req.age or 0) < 50 else 3
    drop = [km[i] / km[i - 1] for i, w in enumerate(train) if w["is_recovery"] and i]
    mark("recovery", 1 - 0.5 * max(0, worst - allowed) - (0.5 if any(not 0.6 <= x <= 0.92 for x in drop) else 0), f"{worst} loading weeks in a row, recovery at {[round(x, 2) for x in drop]}")

    share_max = {1: 1.01, 2: 0.70, 3: 0.55, 4: 0.51, 5: 0.45, 6: 0.40, 7: 0.37}[days] + (0.05 if goal == "marathon" and days <= 5 else 0)
    share = max(lg / k for lg, k in zip(longs, km) if k)
    mark("long_share", 1 - (share - share_max) * 8, f"long run up to {share:.0%} of the week")
    long_min = max((x["duration_min"] for w in weeks for x in w["runs"] if x["type"] == "long"), default=0)
    mark("long_time", 1 - (long_min - LONG_MAX_MIN[goal]) / 20, f"long run of {long_min:.0f} min")

    big = []
    for i, w in enumerate(train):
        for x in w["runs"]:
            z = zone_work(x)
            t, iv, r = z.get("threshold", (0, 0)), z.get("interval", (0, 0)), z.get("repetition", (0, 0))
            if t[1] > 42 or t[0] > max(5, 0.16 * km[i]) or iv[0] > max(4.2, 0.115 * km[i]) or r[0] > max(2.6, 0.075 * km[i]):
                big.append(f"w{w['index']} {x['title']}")
    mark("session_size", 1 - 0.2 * len(big), "; ".join(big))

    race_day = max(x["date"] for x in weeks[-1]["runs"])
    rd = dt.date.fromisoformat(race_day)
    gap_hard = min(((rd - dt.date.fromisoformat(x)).days for x in dates if x < race_day), default=9)
    gap_long = min(((rd - dt.date.fromisoformat(x["date"])).days for w in weeks for x in w["runs"] if x["type"] == "long"), default=9)
    before = [x for w in weeks for x in w["runs"] if x["type"] != "race" and (rd - dt.date.fromisoformat(x["date"])).days <= 2]
    mark("race_week", 1 - 0.5 * (gap_hard < 3) - 0.5 * (gap_long < 6) - 0.5 * any(x["distance_km"] > 6 or is_hard(x) for x in before),
         f"last hard session {gap_hard} days and last long run {gap_long} days before the race")

    # ---- effect
    # what this runner could reach: +10% a week on the long run, minus the recovery weeks
    mode = EFFORTS[req.effort]
    ups = max(0, len(loading) - 1)
    share_ok = {1: 1.0, 2: 0.55, 3: 0.42, 4: 0.36, 5: 0.31, 6: 0.28, 7: 0.26}[days]  # shorter races don't need a big share
    if goal in ("half", "marathon"):
        share_ok = {1: 1.0, 2: 0.6, 3: 0.50, 4: 0.48, 5: 0.40, 6: 0.35, 7: 0.32}[days]
    if goal == "marathon":
        share_ok += 0.05 if days <= 5 else 0.02
    if goal == "10k":
        share_ok += 0.03
    target = LONG_GOAL[goal][level] * (0.85 if req.effort == "easy" else 1.0)
    pace_long = sum(plan["paces_start"]["long"][k] for k in ("slow", "fast")) / 120
    reach = min(target, req.longest_recent_run_km * mode.start * 1.09 ** (ups + 1), max(km) * share_ok, LONG_MAX_MIN[goal] / pace_long * 0.95)
    mark("long_peak", 1 - (reach - max(longs)) / reach / 0.25, f"longest {max(longs):.1f} km, could reach {reach:.1f}")
    near = sum(x >= 0.85 * reach for x in longs)
    mark("long_repeat", near / min(3, max(1, len(train) // 4)), f"{near} long runs near the top")

    best = req.current_weekly_km * mode.start
    for _ in range(ups):
        best = best * min(mode.growth, 1.09)
    cap = max(PEAK_VOLUME_KM[goal][level] * FREQ_VOLUME[days] * mode.peak, req.current_weekly_km * mode.start)
    can = min(best, cap, req.max_weekly_km or 999)
    mark("volume", 1 - (can * 0.97 - max(km)) / can / 0.2, f"peak {max(km):.0f} km, could reach {can:.0f}")

    zone = {"5k": "five_k", "10k": "ten_k", "half": "half", "marathon": "marathon"}[goal]
    specific = 0.0
    for w in weeks:
        for x in w["runs"]:
            if x["type"] in ("race_pace", "long", "intervals", "threshold"):
                z = zone_work(x)
                specific += z.get(zone, (0, 0))[0]
    need = min(SPECIFIC_KM[goal][0] * RACE_KM[goal], 0.045 * sum(km[len(km) // 2:]) + 1)
    mark("specific", specific / need, f"{specific:.1f} km at goal pace, {need:.1f} expected")

    if days > 2 and req.effort != "easy":  # near 80/20, not 95/5: too little hard running wastes the plan
        mark("dose", 1 - (mean_low - (93 if level == "beginner" else 91 if days == 3 else 89)) / 8, f"{mean_low:.0f}% easy on average")
    else:
        mark("dose", 1)

    def growing(vals: list[float]) -> float:
        if len(vals) < 2:
            return 1.0
        half = len(vals) // 2
        a, b = st.mean(vals[:half]), st.mean(vals[-half:])
        return 1.0 if b >= a * 1.05 else 0.7 if b >= a * 0.97 else clamp(b / a - 0.3)

    # each kind of key session against itself: threshold minutes, and km at goal pace
    def series(types: tuple[str, ...], zones: tuple[str, ...], ix: int) -> list[float]:
        return [round(sum(zone_work(x).get(z, (0, 0))[ix] for z in zones), 1) for w in train if not w["is_recovery"] for x in w["runs"]
                if is_hard(x) and x["type"] in types and x.get("family") in ("threshold", "race")]
    thr_min = series(("threshold", "tempo"), ("threshold", "half", "ten_k"), 1)
    race_km = series(("race_pace",), (zone,), 0)
    reps = [max(s["duration_value"] for s, _m in leaves(x["steps"]) if s["zone"] == zone) for w in train for x in w["runs"] if x["type"] == "race_pace"]
    mark("key_progress", st.mean([growing(thr_min), max(growing(race_km), growing(reps))]), f"threshold minutes {thr_min}, km at goal pace {race_km}")

    fam = Counter(x.get("family", "") for w in train if not w["is_recovery"] for x in w["runs"] if is_hard(x) or x.get("family", "") == "race")
    thr, vo2 = fam["threshold"] + fam["aerobic"] + fam["race"] * (goal in ("half", "marathon")), fam["vo2"] + fam["race"] * (goal in ("5k", "10k"))
    total = sum(v for k, v in fam.items() if k != "long") or 1
    if days == 1:
        mark("stimulus", 1)
    elif goal in ("half", "marathon"):
        mark("stimulus", (thr / total) / 0.45 if thr else 0, f"{dict(fam)}: threshold and race pace should lead")
    else:
        mark("stimulus", min(vo2 / total / 0.25, max(thr, 0.1) / total / 0.18), f"{dict(fam)}: needs both VO2max and threshold")

    peak = max(km)
    tk = [km[w["index"] - 1] for w in taper]
    last = tk[-1] / peak if tk else 1
    down = all(b < a for a, b in itertools.pairwise([km[len(train) - 1] if not train[-1]["is_recovery"] else peak, *tk]))
    n_last = len(weeks[-1]["runs"])
    # the race itself takes part of the last week, so its training can go a bit lower than 40%
    least = 0.25 if goal == "marathon" else 0.30
    vol_ok = 1.0 if least <= last <= 0.62 else clamp(1 - abs(last - (least if last < least else 0.62)) / 0.12)
    keeps = any(is_hard(x) for w in taper for x in w["runs"])
    mark("taper", 0.5 * vol_ok + 0.2 * down + 0.15 * keeps + 0.15 * (n_last >= min(days, 3)), f"last week at {last:.0%} of the peak, {n_last} runs, always down: {down}, keeps intensity: {keeps}")

    titles = [x.get("variant") or x["type"] for w in train if not w["is_recovery"] for x in w["runs"] if x["type"] not in ("easy", "recovery", "long")]
    rep = max(Counter(titles).values(), default=0) / max(len(titles), 1)
    distinct = len(set(titles)) / max(1, min(len(titles), 8))
    mark("variety", 0.5 * clamp(distinct / 0.7) + 0.5 * clamp((0.6 - rep) / 0.25), f"{len(set(titles))} formats in {len(titles)} sessions")

    easy = [(w["index"], x["distance_km"], x["duration_min"]) for w in train for x in w["runs"] if x["type"] in ("easy", "recovery", "strides")]
    tiny = [f"w{i} {k:.1f} km" for i, k, m in easy if m < 22 and req.current_weekly_km >= 5 * days]
    huge = [f"w{i} {k:.1f} km" for i, k, m in easy if m > 95]
    mark("easy_runs", 1 - (len(tiny) + len(huge)) / max(len(easy), 1) * 3, "too short or too long: " + ", ".join((tiny + huge)[:4]))

    dips = [longs[b] - longs[a] for a, b in itertools.pairwise(loading) if days > 1]
    bad = sum(x < -(0.25 if goal == "marathon" else 0.13) * max(longs) for x in dips)
    stall = sum(abs(x) < 0.05 for x in dips) if max(longs) < reach * 0.9 else 0
    mark("smooth", 1 - (bad + stall) / max(len(dips), 1) * 2, f"long runs {[round(x, 1) for x in longs]}")
    return marks, notes


def _forced_b2b(req: PlanRequest) -> bool:
    """The runner chose days that leave no room to separate the hard ones."""
    from app.training.plan import _circ
    rd = req.run_days
    return bool(rd) and len(rd) >= 3 and min(max(_circ(a, b) for b in rd if b != a) for a in [req.long_run_day]) < 2


def totals(marks: dict[str, float]) -> tuple[float, float]:
    return min(marks[k] for k in SAFETY), 100 * st.mean(marks[k] for k in EFFECT)


BASE = {  # level -> (weekly km per running day, longest recent run as a share of the week, VDOT)
    "beginner": (4.5, 0.42, 32), "intermediate": (7.5, 0.38, 42), "advanced": (10.0, 0.34, 52)}


def grid():
    """Runners who could really ask for each plan."""
    start = dt.date(2027, 1, 4)
    for goal, level, days, effort in itertools.product(("5k", "10k", "half", "marathon"), BASE, (2, 3, 4, 5, 6), EFFORTS):
        if (level == "beginner" and (days > 5 or effort == "demanding")) or (goal == "marathon" and days < 3) or (level == "advanced" and days < 3):
            continue
        per, share, vdot = BASE[level]
        for n in {"5k": (8, 12), "10k": (8, 12), "half": (10, 14), "marathon": (14, 18)}[goal]:
            for seed in (1, 2):
                week = per * days * (1.25 if goal == "marathon" else 1.1 if goal == "half" else 1.0)
                yield PlanRequest(goal=goal, start_date=start, weeks=n, days_per_week=days, current_weekly_km=round(week), level=level, effort=effort,
                                  longest_recent_run_km=round(max(5, week * (share if days > 2 else 0.6)), 1), vdot=vdot, seed=seed, hills=bool(seed % 2), age=30)


def label(r: PlanRequest) -> str:
    return f"{r.goal} {r.level} {r.days_per_week}d {r.effort} {r.weeks}w {r.current_weekly_km}km s{r.seed}"


def main() -> None:
    rows = []
    for r in grid():
        name = label(r)
        marks, notes = review(generate_plan(r), r)
        rows.append((name, r, marks, notes, *totals(marks)))
    print(f"{len(rows)} plans | safe: {sum(r[4] >= 0.8 for r in rows)} | effect mean {st.mean(r[5] for r in rows):.1f}, worst {min(r[5] for r in rows):.1f}, "
          f"under 85: {sum(r[5] < 85 for r in rows)}")
    for k in SAFETY + EFFECT:
        v = [r[2][k] for r in rows]
        bad = [r for r in rows if r[2][k] < 0.8]
        by = Counter(f"{r[1].goal}/{r[1].days_per_week}d" for r in bad).most_common(4)
        print(f"  {k:13} mean {st.mean(v):.2f}  below 0.8: {len(bad):3}  {by}")
        for r in bad[:: max(1, len(bad) // 2)][:2]:
            print(f"        {r[0]} -> {next((n for n in r[3] if n.startswith(k)), '')[:210]}")
    if "--worst" in sys.argv:
        for r in sorted(rows, key=lambda r: r[5] - 100 * (r[4] < 0.8))[: int(sys.argv[sys.argv.index("--worst") + 1])]:
            print(f"\n{r[0]}: safety {r[4]:.2f}, effect {r[5]:.0f}\n   " + "\n   ".join(r[3]))


if __name__ == "__main__":
    main()
