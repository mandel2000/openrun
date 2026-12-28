"""Evidence-based plan generator.

Principles (see docs/science.md for full references):
- Periodization base -> build -> peak (specific) -> taper (Issurin 2010; Bompa).
- Intensity distribution ~80% low / ~20% moderate-high, max 2 quality sessions/week
  (Seiler & Kjerland 2006; Seiler 2010; Stöggl & Sperlich 2014; Casado et al. 2022).
  Pyramidal emphasis (threshold) in base/build, more polarised (VO2max, race pace) near the
  race (Filipas et al. 2022).
- Volume progression <= ~10%/week with a recovery week every 3rd/4th week; keep the
  acute:chronic ratio <= ~1.3 (Gabbett 2016; Nielsen 2014 for novice injury risk).
- No single session longer than ~10% over the longest run of the previous weeks: single-session
  spikes predict overuse injury better than weekly change (Frandsen et al. 2025, BJSM).
- Taper: reduce volume 40-60% over ~2 weeks (3 for marathon), keep intensity and
  frequency (Bosquet et al. 2007 meta-analysis; Mujika & Padilla 2003).
- Long run sized from the week, not from the athlete's longest run: ~25-30% of weekly volume
  (Daniels: 30% under ~65 km/week, 25% above, never over 150 min), a larger share with fewer
  running days, and a ceiling by goal and level (a 10K needs 13-16 km, not 20: Higdon's
  intermediate 10K peaks at 8 miles; 8-14 miles / 1.5-2 h in most 10K plans). Long runs with
  faster running are a bit shorter, and the distance alternates once it reaches the ceiling.
  Half marathon on a low volume: the share grows up to ~46-52% so the long run builds toward 16 km
  for beginners and 19 km for the rest (Higdon's novice half peaks at 10 miles; his 4-day Novice 2
  and both intermediate plans at 12, on 23-34 miles a week; longer longest runs go with faster times
  and not with more injuries, Fokkema et al. 2020).
- Easy days are not all equal: a shorter day after hard work, a medium-long run midweek
  (Pfitzinger), and the hard day moves between the valid weekdays from week to week. Less
  monotony at the same load (Foster 1998), always keeping hard days apart (Bowerman's hard/easy).
- One hard session + long run for most runners on <= 4 days (about 1 hard session in 5, Seiler
  2010; Higdon's intermediate plans); the other runs can carry strides or hill sprints.
- Variety: each stimulus (hills, fartlek, threshold, VO2max, speed, race pace) has several formats
  that rotate without repeating within ~2 weeks. Any uphill format works (Barnes et al. 2013) and
  short or long intervals both raise VO2max (Billat 2001; Rønnestad 2015;
  Norwegian 4x4: Helgerud et al. 2007); low day-to-day
  variation ("monotony") is linked to illness and staleness (Foster 1998).
- Strength is optional, 1-3x/week on the days the athlete picks. Run first when both fall on the
  same day; heavy legs blunt a hard run for 24-72 h (Doma et al. 2017/2019), so the day before
  a key session gets a lighter session (Blagrove 2018; Llanos-Lagos 2024).
- Effort mode (easy, medium, demanding): changes how much work there is (progression, peak volume,
  hard sessions, repetitions, recovery weeks), never the paces nor the safety limits. Two hard
  sessions a week are enough even for trained runners, so no mode goes above that.
- Training paces from current fitness (VDOT), progressed conservatively toward the goal.
"""

from __future__ import annotations

import datetime as dt
import itertools
import math
import random
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from functools import lru_cache
from typing import Literal

from ..i18n import _
from . import workouts as W
from .vdot import RACE_DISTANCES_M, TrainingPaces, fmt_time, predict_race_time, race_predictions, training_paces, vdot_from_race

Goal = Literal["5k", "10k", "half", "marathon", "base"]
Level = Literal["beginner", "intermediate", "advanced"]
Effort = Literal["easy", "medium", "demanding"]


@dataclass(frozen=True)
class EffortMode:
    start: float  # first week vs the athlete's current volume
    growth: float  # weekly volume increase in loading weeks
    peak: float  # vs the typical peak volume of the goal and level
    deload_every: int  # a recovery week at least this often
    deload: float  # volume of a recovery week vs the last loading one
    dose: float  # amount of hard work in each session
    long: float  # ceiling of the long run
    deload_cost: float = 1.0  # how much each recovery week weighs: higher places only the needed ones


EFFORTS: dict[str, EffortMode] = {
    "easy": EffortMode(0.9, 1.05, 0.85, 3, 0.75, 0.8, 0.9),
    "medium": EffortMode(1.0, 1.08, 1.0, 4, 0.75, 1.0, 1.0),
    "demanding": EffortMode(1.0, 1.10, 1.15, 4, 0.8, 1.15, 1.1, 4.0),
}

PEAK_VOLUME_KM = {  # typical peak weekly volume by goal/level (Daniels, Pfitzinger, Hudson)
    "5k": {"beginner": 30, "intermediate": 45, "advanced": 65},
    "10k": {"beginner": 35, "intermediate": 50, "advanced": 75},
    "half": {"beginner": 40, "intermediate": 60, "advanced": 85},
    "marathon": {"beginner": 50, "intermediate": 70, "advanced": 100},
    "base": {"beginner": 30, "intermediate": 45, "advanced": 65},
}
LONG_RUN_CAP = {  # longest long run by goal and level, km (Higdon, Pfitzinger, Daniels)
    "5k": {"beginner": 10, "intermediate": 13, "advanced": 16},
    "10k": {"beginner": 12, "intermediate": 16, "advanced": 19},
    "half": {"beginner": 18, "intermediate": 21, "advanced": 24},
    "marathon": {"beginner": 30, "intermediate": 32, "advanced": 35},
    "base": {"beginner": 12, "intermediate": 16, "advanced": 19},
}
LONG_RUN_MIN = {"5k": 90, "10k": 110, "half": 135, "marathon": 180, "base": 105}  # minutes (Daniels: <= 150, marathon aside)
TAPER = {"5k": [0.65], "10k": [0.65], "half": [0.75, 0.55], "marathon": [0.75, 0.6, 0.45], "base": []}
WEEKS_RANGE = {"5k": (6, 16), "10k": (8, 18), "half": (8, 20), "marathon": (12, 24), "base": (4, 16)}
VDOT_GAIN_PER_WEEK = {"beginner": 0.3, "intermediate": 0.2, "advanced": 0.1}  # conservative expected gains

# Default running days when the athlete doesn't pick them, as offsets from a Sunday long run (6).
DEFAULT_RUN_OFFSETS = {1: [6], 2: [2, 6], 3: [1, 3, 6], 4: [1, 3, 5, 6], 5: [1, 2, 3, 5, 6], 6: [0, 1, 2, 3, 5, 6],
                       7: [0, 1, 2, 3, 4, 5, 6]}
# Sustainable share of the typical peak volume by running days/week: with few days each run would
# otherwise get too long (session spikes) or too intense.
FREQ_VOLUME = {1: 0.35, 2: 0.55, 3: 0.7, 4: 0.85, 5: 0.95, 6: 1.0, 7: 1.0}
MIN_START_KM = {1: 5, 2: 8, 3: 12, 4: 16, 5: 20, 6: 25, 7: 30}
LONG_SHARE_TOP = {2: 0.62, 3: 0.48, 4: 0.40, 5: 0.34, 6: 0.30, 7: 0.28}  # when the other runs are already full
LONG_SHARE = {1: 1.0, 2: 0.55, 3: 0.40, 4: 0.34, 5: 0.30, 6: 0.27, 7: 0.25}
# From 10K up: with the shares above the long run would stay short on a modest weekly volume. It takes
# a growing share of the week (never over the max) until it reaches the distance to build toward.
LONG_TARGET_KM = {"10k": {"beginner": 9, "intermediate": 13, "advanced": 16},
                  "half": {"beginner": 16, "intermediate": 19, "advanced": 20},
                  "marathon": {"beginner": 28, "intermediate": 30, "advanced": 32}}
LONG_SHARE_MAX = {"10k": {2: 0.60, 3: 0.46, 4: 0.40, 5: 0.35, 6: 0.31, 7: 0.28},
                  "half": {2: 0.60, 3: 0.50, 4: 0.48, 5: 0.42, 6: 0.37, 7: 0.34},  # Higdon's 4-day half plan reaches 52%
                  "marathon": {3: 0.56, 4: 0.53, 5: 0.46, 6: 0.40, 7: 0.36}}  # and his novice marathon, 50%
LONG_ENOUGH_KM = {"10k": 7, "half": 14, "marathon": 25}  # a shorter longest run gets a warning (Fokkema 2020 for the marathon)
SPIKE_WINDOW = 4  # weeks: Frandsen compares with the longest run of the previous 30 days
SESSION_SPIKE = 1.10  # max ratio vs the longest run so far (Frandsen 2025)


@dataclass
class PlanRequest:
    goal: Goal
    start_date: dt.date
    days_per_week: int = 4
    long_run_day: int = 6  # 0=Mon .. 6=Sun
    current_weekly_km: float = 20
    longest_recent_run_km: float = 10
    level: Level = "intermediate"
    recent_race_distance: str | None = None  # key of RACE_DISTANCES_M
    recent_race_time_s: float | None = None
    vdot: float | None = None
    race_date: dt.date | None = None
    weeks: int | None = None
    goal_time_s: float | None = None
    age: int | None = None
    include_strength: bool = False
    name: str | None = None
    run_days: list[int] | None = None  # weekdays 0=Mon..6=Sun; overrides days_per_week
    strength_days: list[int] | None = None  # weekdays for strength (when include_strength)
    max_weekly_km: float | None = None  # athlete's own weekly ceiling
    hills: bool = True  # has hills nearby (else hill sessions are swapped for fartlek/speed)
    seed: int | None = None  # varies session choice between athletes, stable for the same request
    rotate_days: bool = True  # move the hard day between valid weekdays from week to week
    effort: Effort = "medium"  # how much the plan asks for: volume, hard sessions, repetitions
    cross_days: list[int] | None = None  # weekdays for easy cross-training, besides the running days
    cross_sport: str = "bike"
    recovery_from: str | None = None  # goal just raced (5k..marathon): easy weeks first, then the plan


@dataclass
class PlanWeek:
    index: int
    phase: str
    target_km: float
    vdot: float
    workouts: list[W.Workout] = field(default_factory=list)
    is_recovery: bool = False

    def to_dict(self) -> dict:
        run_km = sum(w.distance_km for w in self.workouts)
        runs = [w for w in self.workouts if w.sport == "running" and w.type != "race"]
        tot = sum(w.duration_min for w in runs)
        low = sum(w.low_intensity_min for w in runs)
        return {
            "index": self.index, "phase": self.phase, "target_km": round(self.target_km, 1),
            "planned_km": round(run_km, 1), "vdot": round(self.vdot, 1), "is_recovery": self.is_recovery,
            "low_intensity_pct": round(100 * low / tot) if tot else 100,
            "workouts": [w.to_dict() for w in self.workouts],
        }


def _phase_split(n_weeks: int, goal: Goal) -> list[str]:
    taper_n = len(TAPER[goal])
    if goal == "base":
        return ["base"] * n_weeks
    work = n_weeks - taper_n
    base_n = max(2, round(work * 0.4))
    peak_n = max(2, round(work * 0.25))
    build_n = max(1, work - base_n - peak_n)
    return ["base"] * base_n + ["build"] * build_n + ["peak"] * peak_n + ["taper"] * taper_n


def _recovery_weeks(phases: tuple[str, ...], every: int, each: float = 1.0) -> set[int]:
    """Indexes of the recovery weeks: at most `every - 1` loading weeks in a row (`every` right
    before the taper), closing a phase when possible and leaving the specific weeks before the taper (a rest in itself) for work."""
    n = sum(1 for p in phases if p != "taper")
    taper = n < len(phases)

    @lru_cache(None)
    def best(start: int) -> tuple[float, tuple[int, ...]]:
        """Cheapest way to place recovery weeks from `start`, the first week of a loading block."""
        left = n - start
        # one more loading week is fine at the end: the taper comes next
        options = [(2.0 if left == every else 0.0, ())] if left <= every - 1 or (taper and left == every) else []
        for load in range(1, min(every - 1, left - 1) + 1):
            i = start + load
            cost = (every - 1 - load) ** 2 + (3.0 if load == 1 else 0.0) + each
            if start == 0 and load == 1:
                cost += 20  # nothing to recover from yet
            if phases[i] == "peak":
                cost += 3
            elif i + 1 < n and phases[i + 1] != phases[i]:
                cost -= 1.5
            if taper and i == n - 1:
                cost += 5  # a recovery week right before the taper wastes a week
            if i + 1 <= n:
                rest = best(i + 1) if i + 1 < n else (0.0, ())
                options.append((cost + rest[0], (i, *rest[1])))
        return min(options)

    return set(best(0)[1]) if n else set()


def _volumes(req: PlanRequest, phases: list[str], peak: float, n_days: int) -> tuple[list[float], list[bool]]:
    mode = EFFORTS[req.effort]
    vol = max(req.current_weekly_km * mode.start, MIN_START_KM[n_days])
    if req.max_weekly_km:
        vol = min(vol, req.max_weekly_km)
    # beginners rest more often, except in short plans, where a third recovery week would leave no time to build
    every = 3 if (req.age or 0) >= 50 or (req.level == "beginner" and len(phases) > 9) else mode.deload_every
    rest = _recovery_weeks(tuple(phases), every, mode.deload_cost)
    vols, recov = [], []
    taper_ix = 0
    last_load = vol
    for i, ph in enumerate(phases):
        if ph == "taper":
            vols.append(round(last_load * TAPER[req.goal][taper_ix], 1))
            recov.append(False)
            taper_ix += 1
            continue
        if i in rest:
            vols.append(round(last_load * mode.deload, 1))
            recov.append(True)
            continue
        if i > 0:
            vol = max(last_load, min(peak, last_load * mode.growth))
        last_load = vol
        vols.append(round(vol, 1))
        recov.append(False)
    return vols, recov


def _circ(a: int, b: int) -> int:
    d = abs(a - b) % 7
    return min(d, 7 - d)


def day_layouts(run_days: list[int], long_day: int, n_q: int, limit: int = 2) -> list[dict[int, str]]:
    """Ways to give each running day a role: L (long), Q1/Q2 (quality), E (easy), R (recovery).

    Hard days are spread as far apart as possible (hard/easy principle) and never the day before
    the long run if it can be avoided; Q1 is the first quality day after the long run. The first
    layout is the best one; the rest are other layouts that still keep an easy day between hard
    days, so the plan can alternate them without breaking the rule."""
    days = sorted(set(run_days))
    others = [d for d in days if d != long_day]
    n_q = min(n_q, len(others))
    scored = []
    for combo in itertools.combinations(others, n_q):
        pts = [long_day, *combo]
        spread = min((_circ(a, b) for a, b in itertools.combinations(pts, 2)), default=7)
        before_long = sum(1 for q in combo if (long_day - q) % 7 == 1)
        scored.append(((spread, -before_long, -sum((q - long_day) % 7 for q in combo)), combo))
    scored.sort(key=lambda x: x[0], reverse=True)
    picked = [c for i, (key, c) in enumerate(scored) if i == 0 or (key[0] >= 2 and key[1] == 0)][:limit] if n_q else [()]
    after_long = (long_day + 1) % 7
    out = []
    for combo in picked:
        roles = {long_day: "L"}
        for i, q in enumerate(sorted(combo, key=lambda q: (q - long_day) % 7)):
            roles[q] = f"Q{i + 1}"
        for d in others:
            if d not in roles:
                roles[d] = "R" if len(days) >= 6 and d == after_long else "E"
        out.append(roles)
    return out


def day_roles(run_days: list[int], long_day: int, n_q: int) -> dict[int, str]:
    return day_layouts(run_days, long_day, n_q)[0]


# ---------------------------------------------------------------- session selection


@dataclass
class _Ctx:
    goal: str
    paces: TrainingPaces
    weekly_km: float
    budget_km: float  # longest session allowed this week (session-spike rule)
    hills: bool
    effort: str = "medium"
    hard_max: float = 999  # most minutes of hard running in one session (keeps the week near 80/20)
    days: int = 4  # running days: with fewer, each run is longer
    novice: bool = False
    progress: float = 0.5  # 0 at the start of the plan, 1 before the taper: threshold work grows with it

    # Daniels' limits (T 10%, I 8% of the week) leave sessions too short to work on a modest volume: his
    # own basic sessions are 20' of T and 4-5 x 1000 m. Below ~60 km a week the share is larger, not for beginners.
    @property
    def t_km(self) -> float:
        if self.novice:
            return max(2.6 + 0.8 * self.progress, (0.9 + 0.2 * self.progress) * 0.10 * self.weekly_km)
        few = 1.15 if self.days <= 3 else 1  # the only hard session of the week
        return max(3.0, min(0.125 * self.weekly_km, few * (0.9 + 0.2 * self.progress) * max(0.10 * self.weekly_km, 0.06 * self.weekly_km + 2.4)))

    @property
    def i_km(self) -> float:
        few = 1.15 if self.days <= 3 and not self.novice else 1
        return max(2.4, min(10.0, 0.095 * self.weekly_km, few * max(0.08 * self.weekly_km, 0 if self.novice else 0.05 * self.weekly_km + 1.6)))

    @property
    def light_km(self) -> float:  # a whole run with some faster running
        return self.weekly_km * {1: 0.5, 2: 0.36, 3: 0.24}.get(self.days, 0.18)

    @property
    def r_km(self) -> float:  # repetition <= min(8 km, 5% weekly)
        return max(1.6, min(8.0, 0.05 * self.weekly_km))

    @property
    def t_min(self) -> int:
        return min(30, max(12, round(self.t_km * self.paces.threshold.mid() / 60)))


Builder = Callable[[int, float], W.Workout]  # (times used before, dose scale 0-1) -> workout
RACE_ZONE = {"5k": ("five_k", "5K"), "10k": ("ten_k", "10K"), "half": ("half", None), "marathon": ("marathon", None)}
RACE_SETS = {  # (reps, metres, rest s) at goal pace, peak phase: a ladder, each step longer or less broken than the last
    "5k": [(6, 800, 120), (5, 1000, 150), (4, 1200, 150), (3, 1600, 180)],
    "10k": [(6, 1000, 60), (5, 1600, 90), (4, 2000, 90), (3, 3000, 120)],
    "half": [(4, 2000, 90), (3, 3000, 120), (2, 5000, 150), (4, 3000, 90)],
    "marathon": [(2, 5000, 180), (3, 4000, 120), (2, 6000, 180), (2, 7000, 180)],
}
TAPER_SETS = {  # short sharpening sets at goal pace (Bosquet 2007: keep intensity, cut volume)
    "fast": [(3, 1000, 90), (2, 1600, 120), (5, 600, 60)],
    "slow": [(3, 1000, 90), (2, 2000, 120), (2, 3000, 120)],
}


def _label(goal: str) -> str:
    zone, label = RACE_ZONE[goal]
    return label or (_("half marathon") if goal == "half" else _("marathon"))


def _plan_name(goal: str, n_weeks: int) -> str:
    label = _("Base plan") if goal == "base" else _label(goal)
    return _("{goal} in {n} weeks", goal=label[:1].upper() + label[1:], n=n_weeks)


def _families(c: _Ctx) -> dict[str, list[tuple[str, Builder]]]:
    P, wk = c.paces, c.weekly_km

    def n(base: float, s: float, lo: int = 2) -> int:
        return max(lo, round(base * s))

    t_pace, i_pace = P.threshold.mid(), P.interval.mid()
    t_total = min(36, round(c.t_km * t_pace / 60))
    i_total_s = c.i_km * i_pace
    cruise_rep = 1000 if c.t_km < 6 else 1600 if c.t_km < 9 else 2000
    fam: dict[str, list[tuple[str, Builder]]] = {
        "hills": [
            ("hill_sprints", lambda k, s: W.hill_sprints(P, wk * 0.16 * s + 1, n(6 + 2 * min(k, 2), s, 4))),
            ("hills_60", lambda k, s: W.hills(P, n(6 + 2 * min(k, 2), s, 4), 60)),
            ("hills_90", lambda k, s: W.hills(P, n(5 + min(k, 3), s, 3), 90)),
            ("long_hills", lambda k, s: W.long_hills(P, n(4 + min(k, 2), s, 3), 150 if k < 2 else 180)),
        ],
        "fartlek": [
            ("fartlek_classic", lambda k, s: W.fartlek(P, "classic", n(8 + 2 * min(k, 2), s, 5))),
            ("fartlek_pyramid", lambda k, s: W.fartlek(P, "pyramid", 2 if (k and s >= 1 and wk >= 35) else 1)),
            ("fartlek_mona", lambda k, s: W.fartlek(P, "mona")),
        ],
        "aerobic": [
            ("progression", lambda k, s: W.progression_run(P, max(5, c.light_km * s))),
            ("progressive_tempo", lambda k, s: W.progressive_tempo(P, max(12, round((c.t_min - 2) * s)))),
            ("tempo_short", lambda k, s: W.tempo(P, max(10, round((c.t_min - 8) * s)))),
        ],
        "threshold": [
            ("cruise", lambda k, s: W.cruise_intervals(P, min(n(c.t_km * 1000 / cruise_rep, s, 3), int(41 * 60 / (t_pace * cruise_rep / 1000))), cruise_rep)),
            ("tempo", lambda k, s: W.tempo(P, max(12, round(c.t_min * s)))),
            ("split_tempo", lambda k, s: W.split_tempo(P, 2 if t_total < 27 else 3,
                                                       max(6, round(t_total * s / (2 if t_total < 27 else 3))))),
            ("progressive_tempo", lambda k, s: W.progressive_tempo(P, max(16, round((c.t_min + 6) * s)))),
            ("alternations", lambda k, s: W.alternations(P, max(2, min(5, round(c.t_km * s / 1.4))))),
            ("tempo_reps", lambda k, s: W.tempo_plus_reps(P, max(10, round((c.t_min - 5) * s)), 4 if c.r_km < 2.5 else 6)),
        ],
        "vo2": [
            ("vo2_dist", lambda k, s: W.vo2_intervals(P, min(n(c.i_km * 1000 / [800, 1000, 1200][k % 3], s, 3), 8000 // [800, 1000, 1200][k % 3]), [800, 1000, 1200][k % 3])),
            ("vo2_time", lambda k, s: W.vo2_time(P, max(3, min(6, round(i_total_s * s / 180))), 3)),
            ("norwegian_4x4", lambda k, s: W.norwegian_4x4(P, 4 if i_total_s * s >= 14 * 60 else 3)),
            ("float_400", lambda k, s: W.floating_400s(P, max(5, min(12, n(c.i_km * 1000 / 400, s, 5))))),
            ("short_30_30", lambda k, s: W.short_intervals(P, 2 if c.i_km < 4 else 3, max(6, min(10, round(c.i_km * 1000 * s / (30 / i_pace * 1000) / 2))))),
        ],
        "speed": [
            ("reps_200", lambda k, s: W.repetitions(P, max(6, min(12, n(c.r_km * 1000 / 200, s, 6))), 200)),
            ("reps_400", lambda k, s: W.repetitions(P, max(5, min(10, n(c.r_km * 1000 / 400, s, 5))), 400)),
        ],
        "recovery": [
            ("strides", lambda k, s: W.easy_with_strides(P, c.light_km * 0.85)),
            ("fartlek_light", lambda k, s: W.fartlek(P, "classic", 6)),
            ("progression_light", lambda k, s: W.progression_run(P, max(5, c.light_km * 0.85 * s))),
        ],
        "strides": [("strides", lambda k, s: W.easy_with_strides(P, wk * 0.15))],
        # the second, lighter session of the week when there is a single hard day
        "light": [
            ("strides", lambda k, s: W.easy_with_strides(P, wk * 0.18 * s)),
            ("strides_8", lambda k, s: W.easy_with_strides(P, wk * 0.18 * s, 8)),
            ("pickups", lambda k, s: W.easy_with_pickups(P, wk * 0.18 * s)),
            ("fartlek_light", lambda k, s: W.fartlek(P, "classic", 6)),
            ("progression_light", lambda k, s: W.progression_run(P, max(5, wk * 0.16 * s))),
        ],
    }
    if c.i_km >= 3.4:  # a full pyramid fits Daniels' I-volume limit
        fam["vo2"].append(("vo2_pyramid", lambda k, s: W.vo2_pyramid(P, 1200 if c.i_km >= 3.6 and s >= 1 else 800)))
    if c.hills:
        fam["speed"].append(("hill_sprints", fam["hills"][0][1]))
        fam["light"].append(("hill_sprints", fam["hills"][0][1]))
        fam["threshold"].append(("long_hills", fam["hills"][3][1]))
    else:
        fam["hills"] = fam["fartlek"]
    if c.goal in RACE_ZONE:
        zone = RACE_ZONE[c.goal][0]
        def race_set(r: tuple[int, int, int]) -> Builder:
            def build(k: int, s: float) -> W.Workout:
                reps = max(2, round(r[0] * s))
                unit = 500 if r[1] >= 2000 and wk >= 20 else 200
                metres = max(1000 if unit == 500 else 600, round(r[0] * r[1] * s / reps / unit) * unit)  # shorter reps once at 2
                return W.race_pace_intervals(P, zone, reps, min(metres, r[1]), r[2], _label(c.goal))
            return build
        fam["race"] = [(f"race_{i}", race_set(r)) for i, r in enumerate(RACE_SETS[c.goal])]
        def taper_set(r: tuple[int, int, int]) -> Builder:
            # sharpening, not one more workout: about a sixth of a (reduced) taper week at most
            fit = min(1.0, max(wk / 6 * 1000, 1200) / (r[0] * r[1]))
            return lambda k, s: W.race_pace_intervals(P, zone, r[0], max(400, round(r[1] * fit / 200) * 200), r[2], _label(c.goal))
        fam["taper"] = [(f"taper_{i}", taper_set(r)) for i, r in enumerate(TAPER_SETS["fast" if c.goal in ("5k", "10k") else "slow"])]
    else:
        fam["race"] = fam["threshold"]
        fam["taper"] = fam["strides"]
    return fam


_HILLY = {"hill_sprints", "long_hills", "hills_60", "hills_90"}
_SAME = {"progression_light": "progression", "fartlek_light": "fartlek_classic", "strides_8": "strides"}  # look-alikes


class _Picker:
    """Rotates session formats: least-used first, never the same format within 2 weeks if avoidable,
    hills at most every other week. The order of formats is shuffled per athlete (seed)."""

    def __init__(self, seed: int | None) -> None:
        self.rng = random.Random(seed or 0)
        self.order: dict[str, list[str]] = {}
        self.uses: Counter[str] = Counter()
        self.recent: list[tuple[int, str]] = []
        self.hill_week = -9

    def pick(self, family: str, c: _Ctx, week: int, avoid: set[str] | None = None) -> W.Workout:
        fams = _families(c)
        if family == "hills" and c.hills and week - self.hill_week < 2:
            family = "fartlek"
        variants = dict(fams[family])
        if avoid:  # never the look-alike of a session already in this week, if there is anything else
            variants = {k: v for k, v in variants.items() if k not in avoid} or variants
        if week - self.hill_week < 2 and len(variants) > 1:  # hills at most every other week, whatever the family
            variants = {k: v for k, v in variants.items() if k not in _HILLY} or variants
        if family not in self.order:
            o = list(variants)
            if not (family == "race" and c.goal in RACE_SETS):  # goal-pace sets go in order: they progress
                self.rng.shuffle(o)
            self.order[family] = o
        order = [x for x in self.order[family] if x in variants] + [x for x in variants if x not in self.order[family]]
        recent = {x for w, x in self.recent if week - w <= 2} | {_SAME.get(x, x) for x in (avoid or set())}
        last = {x: w for w, x in self.recent}  # when everything is recent, take the one used longest ago
        ranked = sorted(order, key=lambda x: (_SAME.get(x, x) in recent, last.get(_SAME.get(x, x), -99) if _SAME.get(x, x) in recent else 0,
                                              self.uses[x], order.index(x)))
        # the first format that fits the week; with little volume some are too long however short the dose
        built = None
        for name in ranked:
            w = _fit(variants[name], self.uses[name], c.budget_km, EFFORTS[c.effort].dose, c.hard_max)
            if built is None or w.distance_km < built[1].distance_km - 0.2:
                built = (name, w)
            if w.distance_km <= c.budget_km:
                break
        name, w = built
        self.uses[name] += 1
        self.recent.append((week, _SAME.get(name, name)))
        if c.hills and name in _HILLY:
            self.hill_week = week
        w.family, w.variant = family, name
        return w


def _fit(build: Builder, uses: int, budget_km: float, dose: float = 1.0, hard_max: float = 999) -> W.Workout:
    """Build a session within the distance allowed: first a shorter warm-up and cool-down, then fewer reps."""
    w = None
    for s in (1.0, 0.8, 0.65, 0.5, 0.35):
        w = W.trim(build(uses, s * dose), budget_km)
        if w.distance_km <= budget_km and _hard_min(w) <= hard_max:
            break
    return w


QUALITY_PLAN: dict[str, dict[str, list[list[str]]]] = {
    # phase -> goal -> per-week rotation of [Q1, Q2] families (single-quality weeks use the first)
    "base": {
        "5k": [["hills", "aerobic"], ["fartlek", "aerobic"], ["speed", "aerobic"]],
        "10k": [["hills", "aerobic"], ["fartlek", "aerobic"], ["speed", "aerobic"]],
        "*": [["hills", "aerobic"], ["fartlek", "aerobic"]],
    },
    "build": {
        "5k": [["vo2", "threshold"], ["vo2", "speed"], ["threshold", "vo2"]],
        "10k": [["vo2", "threshold"], ["threshold", "speed"], ["vo2", "threshold"]],
        "*": [["threshold", "vo2"], ["threshold", "speed"], ["threshold", "vo2"]],
    },
    "peak": {
        "5k": [["race", "vo2"], ["race", "speed"]],
        "10k": [["race", "threshold"], ["race", "vo2"]],
        "half": [["race", "vo2"], ["race", "threshold"]],
        "marathon": [["race", "threshold"]],
        "*": [["threshold", "vo2"]],
    },
    "taper": {"*": [["taper", "strides"]]},
}
# With a single quality session per week, alternate the main stimuli week to week.
SINGLE_QUALITY = {
    "base": ["hills", "aerobic", "fartlek", "speed"],
    "build": ["threshold", "vo2", "threshold", "speed"],
    "peak": ["race", "threshold", "race", "vo2"],
    "taper": ["taper"],
}
SINGLE_QUALITY_SHORT = SINGLE_QUALITY | {"build": ["vo2", "threshold", "vo2", "speed"]}  # 5K and 10K need VO2max even in short plans


# Easy mode: one hard session a week, with less VO2max and more continuous or playful work.
SINGLE_QUALITY_EASY = {
    "base": ["fartlek", "hills", "aerobic"],
    "build": ["threshold", "fartlek", "vo2", "aerobic"],
    "peak": ["race", "threshold"],
    "taper": ["taper"],
}


def _quality_sessions(picker: _Picker, c: _Ctx, phase: str, wk_in_phase: int, n_q: int, level: Level,
                      recovery: bool, week: int) -> list[W.Workout]:
    if n_q <= 0:
        return []
    if recovery and (c.days <= 2 or c.weekly_km < 18):  # on small weeks any other format is as long as a normal day
        km = max(min(c.light_km * 0.9, c.budget_km), 4.0)
        return [W.easy_with_strides(c.paces, km, 4) for _i in range(n_q)]
    if recovery:
        return [picker.pick("recovery", c, week) for _i in range(n_q)]
    if phase == "base" and level == "beginner" and wk_in_phase < 2:
        return [W.easy_with_strides(c.paces, min(c.weekly_km * 0.18, c.budget_km * 0.9)),
                W.easy_with_strides(c.paces, min(c.weekly_km * 0.15, c.budget_km * 0.8), 4)][:n_q]
    if n_q == 1:
        rot = (SINGLE_QUALITY_EASY if c.effort == "easy" else SINGLE_QUALITY_SHORT if c.goal in ("5k", "10k") else SINGLE_QUALITY)[phase]
        if c.goal == "base" and phase != "base":
            rot = ["threshold", "vo2"]
        return [picker.pick(rot[wk_in_phase % len(rot)], c, week)]
    table = QUALITY_PLAN[phase]
    rot = table.get(c.goal, table["*"])
    fams = rot[wk_in_phase % len(rot)]
    first = picker.pick(fams[0], c, week)
    second = picker.pick(fams[1], c, week, avoid={first.variant})
    return [first, second]


def _long_style(goal: str, phase: str, n_days: int, wk_in_phase: int, is_rec: bool, level: Level,
                single_hard: bool = False) -> tuple[str, float]:
    """(style, fast-finish share). Long runs vary too: easy, + strides, with surges, progressive,
    or with a goal-pace finish (specificity, Pfitzinger/Canova) for half and marathon."""
    if is_rec or phase == "taper":
        return "easy", 0
    if phase == "base":
        return ("strides" if wk_in_phase % 2 else "easy"), 0
    if goal in ("half", "marathon") and phase == "peak" and wk_in_phase % 2 == 1:
        if n_days >= 4:  # with fewer days the quality session already carries race pace (80/20)
            return "fast", (0.25 if level == "beginner" else 0.4) if goal == "marathon" else (0.2 if level == "beginner" else 0.3)
        return "surges", 0
    if n_days == 1:  # the only run of the week carries the stimulus
        return ["surges", "progressive", "easy"][wk_in_phase % 3], 0
    if n_days <= 3:
        return ["easy", "surges"][wk_in_phase % 2], 0
    if goal in ("5k", "10k", "base") and phase in ("build", "peak"):
        # shorter races: the long run stays aerobic, with some faster running every other week
        return ["easy", "surges", "easy", "progressive" if single_hard and level != "beginner" else "strides"][wk_in_phase % 4], 0
    if goal in ("half", "marathon") and phase == "build" and wk_in_phase % 3 == 2 and level != "beginner":
        return "progressive", 0
    return ("surges" if phase == "build" and wk_in_phase % 3 == 1 else "easy"), 0


# ---------------------------------------------------------------- swapping a session

TYPE_FAMILY = {"hills": "hills", "fartlek": "fartlek", "progression": "aerobic", "tempo": "threshold", "threshold": "threshold",
               "intervals": "vo2", "reps": "speed", "race_pace": "race", "strides": "light"}
# Families that train something close enough to stand in for each other.
SIBLINGS = {"hills": ["fartlek", "speed"], "fartlek": ["hills", "aerobic"], "aerobic": ["threshold", "fartlek"],
            "threshold": ["aerobic", "fartlek"], "vo2": ["fartlek", "hills"], "speed": ["hills", "fartlek"],
            "race": ["threshold", "vo2"], "taper": ["threshold"], "recovery": ["light"], "light": ["fartlek"], "strides": ["light"]}


def alternatives(data: dict, *, goal: str, vdot: float, weekly_km: float, hills: bool = True, limit: int = 7,
                 effort: str = "medium") -> list[W.Workout]:
    """Sessions that can replace a planned one: first other formats of the same stimulus, then
    related stimuli, then an easier option. With medium effort they are sized like the original, so
    the week's load holds; easy and demanding offer the same session first with less or more work."""
    if data.get("sport", "running") != "running" or data.get("type") in ("race", "shakeout"):
        return []
    paces = training_paces(vdot)
    km_was = float(data.get("distance_km") or 5)
    # a longer run stays within the +10% of the session-spike rule
    km0 = km_was * {"easy": 0.8, "demanding": 1.1}.get(effort, 1.0)
    out: list[W.Workout] = []

    def add(w: W.Workout, family: str, variant: str) -> None:
        w.family, w.variant = family, variant
        if w.title != data.get("title") and all(w.title != x.title for x in out):
            out.append(w)

    if data.get("type") == "long":
        for style in ("easy", "strides", "surges", "progressive"):
            add(W.long_run(paces, km0 * (0.9 if style in ("surges", "progressive") and data.get("variant") in ("easy", "strides", "", None) else 1), style=style), "long", style)
        return out
    if data.get("type") in ("easy", "recovery"):
        for flavor in ("easy", "feel", "soft"):
            add(W.easy_run(paces, km0, flavor), "easy", flavor)
        add(W.easy_with_strides(paces, km0), "light", "strides")
        add(W.easy_with_pickups(paces, km0), "light", "pickups")
        add(W.recovery_run(paces, max(3, km0 * 0.8)), "easy", "recovery")
        return out

    c = _Ctx(goal, paces, max(weekly_km, km_was * 3), max(km0 * 1.1, 6.0 if effort != "easy" else 4.0), hills, effort)
    fams = _families(c)
    own = data.get("family") or TYPE_FAMILY.get(data.get("type", ""), "fartlek")
    if own not in fams:
        own = "fartlek"

    def build(family: str, name: str, fn: Builder) -> None:
        w = _fit(fn, 1, c.budget_km, EFFORTS[effort].dose)
        W.pad(w, min(3.0, max(0.0, km0 - w.distance_km)))
        add(w, family, name)

    if effort != "medium":
        fn = dict(fams[own]).get(data.get("variant") or "")
        same = _rescaled(fn, float(data.get("duration_min") or 0) - float(data.get("low_intensity_min") or 0), effort) if fn else None
        if same:
            add(same, own, data.get("variant") or "")
    for name, fn in fams[own]:
        if name != data.get("variant") and len(out) < limit - 3:
            build(own, name, fn)
    for sib in SIBLINGS.get(own, []):
        for name, fn in fams.get(sib, [])[:1]:
            if len(out) < limit - 2:
                build(sib, name, fn)
    out = out[:limit - 2]
    add(W.easy_with_strides(paces, km0), "light", "strides")
    add(W.easy_run(paces, km0), "easy", "easy")
    return out


def _hard_min(w: W.Workout) -> float:
    return w.duration_min - w.low_intensity_min


def _rescaled(build: Builder, hard_min: float, effort: str) -> W.Workout | None:
    """The same format with clearly less (or a bit more) hard work than the planned session."""
    for s in (0.85, 0.7, 0.55, 0.4) if effort == "easy" else (1.1, 1.25, 1.4, 1.6):
        w = build(1, s)
        ratio = _hard_min(w) / max(hard_min, 0.5)
        if ratio <= 0.88 if effort == "easy" else 1.05 <= ratio <= 1.4:
            return w
    return None


def _week_dates(start: dt.date, week_index: int) -> list[dt.date]:
    monday = start - dt.timedelta(days=start.weekday()) + dt.timedelta(weeks=week_index)
    return [monday + dt.timedelta(days=i) for i in range(7)]


def resolve_vdot(req: PlanRequest) -> float:
    if req.vdot:
        return req.vdot
    if req.recent_race_distance and req.recent_race_time_s:
        return vdot_from_race(RACE_DISTANCES_M[req.recent_race_distance], req.recent_race_time_s)
    # Fallback estimate from level when no race data (user should do a time trial in week 1-2)
    return {"beginner": 32.0, "intermediate": 42.0, "advanced": 52.0}[req.level]


def _strength(req: PlanRequest, week_runs: dict[int, W.Workout], phase: str, is_rec: bool, dates: list[dt.date]) -> list[W.Workout]:
    focus = "base" if phase == "base" else "build" if phase == "build" else "maintenance"
    key_days = {d for d, w in week_runs.items() if w and (w.intensity in ("moderate", "high") or w.type == "long")}
    if req.strength_days:
        days = sorted(set(d % 7 for d in req.strength_days))[:3]
    else:  # default: on the quality days (hard days hard, easy days easy)
        days = [d for d, w in week_runs.items() if w and w.intensity in ("moderate", "high") and w.type != "long"][:2]
    if phase == "peak" or is_rec:
        days = days[:max(1, len(days) - 1)]
    out = []
    for d in days:
        before_key = (d + 1) % 7 in key_days
        s = W.strength_session("maintenance" if before_key else focus)
        if d in week_runs and week_runs[d]:
            s.description += " " + _("Run first, then strength (Doma & Deakin 2013: less interference with the run).")
        if before_key:
            s.description += " " + _("Tomorrow is a key session: lighter strength today, no jumps or heavy legs (residual fatigue lasts 24-72 h).")
        s.date = dates[d].isoformat()
        s.phase = phase
        out.append(s)
    return out


# Easy weeks after a race: share of the usual weekly km, and days without running at the start. Daniels
# gives ~1 easy day per 3 km raced (half 7, marathon 14) before any hard session; the volumes are ours.
POST_RACE = {"5k": ((0.7,), 1), "10k": ((0.6,), 2), "half": ((0.4, 0.7), 3), "marathon": ((0.25, 0.45, 0.65), 7)}


def recovery_block(req: PlanRequest, run_days: list[int], race: str, bridge: int = 0) -> list[PlanWeek]:
    """Weeks between a race and the next plan: easy running only, then `bridge` base weeks."""
    shares, off = POST_RACE[race]
    vdot = resolve_vdot(req)
    paces = training_paces(vdot)
    out = []
    for wi, share in enumerate([*shares, *(0.75 if i % 4 == 3 else 0.9 for i in range(bridge))]):
        easy_only = wi < len(shares)
        vol = min(req.current_weekly_km * share, req.max_weekly_km or 999)
        week = PlanWeek(wi + 1, "recovery" if easy_only else "base", vol, vdot, is_recovery=easy_only)
        dates = _week_dates(req.start_date, wi)
        days = [d for d in run_days if wi or d >= off]
        for i, d in enumerate(days):
            km = max(3.0, vol / max(len(days), 1) * (1.25 if d == req.long_run_day else 0.95))
            if i == 0 and (wi == len(shares) - 1 and race != "marathon" or not easy_only):
                w = W.easy_with_strides(paces, km, 4)
            else:
                w = W.recovery_run(paces, km) if easy_only and wi == 0 else W.easy_run(paces, km, "feel" if easy_only else "easy")
            w.date, w.phase = dates[d].isoformat(), week.phase
            week.workouts.append(w)
        out.append(week)
    return out


def generate_plan(req: PlanRequest) -> dict:
    if not req.recovery_from:
        return _generate(req)
    if req.recovery_from not in POST_RACE:
        raise ValueError("recovery_from must be 5k, 10k, half or marathon")
    n = len(POST_RACE[req.recovery_from][0])
    first = _week_dates(req.start_date, 0)[0]
    main = replace(req, start_date=first + dt.timedelta(weeks=n), recovery_from=None, weeks=req.weeks,
                   longest_recent_run_km=min(req.longest_recent_run_km, LONG_RUN_CAP[req.goal][req.level]))
    planned = main.start_date  # _generate moves it when the race is far away
    if req.race_date and (req.race_date - planned).days < 7:
        raise ValueError(_("There is no time to recover before that race: pick a later one, or skip the recovery weeks."))
    out = _generate(main)
    gap = (dt.date.fromisoformat(out["start_date"]) - planned).days // 7  # race far away: the plan starts later
    block = recovery_block(replace(req, start_date=first, long_run_day=out["long_run_day"]), out["run_days"], req.recovery_from, gap)
    for i, wk in enumerate(out["weeks"]):
        wk["index"] = len(block) + i + 1
    out["weeks"] = [w.to_dict() for w in block] + out["weeks"]
    out["start_date"], out["recovery_from"] = first.isoformat(), req.recovery_from
    if gap:
        out["warnings"] = out["warnings"][1:]
    return out


def _cross(req: PlanRequest, week_runs: dict[int, W.Workout], phase: str, is_rec: bool, dates: list[dt.date]) -> list[W.Workout]:
    """Easy sessions without impact on the chosen days that have no run."""
    easy = [w.duration_min for w in week_runs.values() if w and w.intensity == "low" and w.type != "long"]
    minutes = min(60.0, max(30.0, sum(easy) / len(easy) if easy else 40.0)) * (0.75 if is_rec else 1)
    out = []
    for d in sorted(set(d % 7 for d in req.cross_days or [])):
        if not week_runs.get(d):
            w = W.cross_easy(req.cross_sport, minutes)
            w.date, w.phase = dates[d].isoformat(), phase
            out.append(w)
    return out


def _generate(req: PlanRequest) -> dict:
    if req.run_days:
        run_days = sorted(set(int(d) % 7 for d in req.run_days))
        req.days_per_week = len(run_days)
    if req.days_per_week not in DEFAULT_RUN_OFFSETS:
        raise ValueError("days_per_week must be 1..7")
    if not req.run_days:
        run_days = sorted((off - 6 + req.long_run_day) % 7 for off in DEFAULT_RUN_OFFSETS[req.days_per_week])
    if req.long_run_day not in run_days:
        req.long_run_day = run_days[-1]
    n_days = req.days_per_week
    lo, hi = WEEKS_RANGE[req.goal]
    if req.race_date:
        first_monday = req.start_date - dt.timedelta(days=req.start_date.weekday())
        n_weeks = (req.race_date - first_monday).days // 7 + 1
    else:
        n_weeks = req.weeks or {"5k": 8, "10k": 10, "half": 12, "marathon": 16, "base": 8}[req.goal]
    warnings: list[str] = []
    if n_weeks < lo:
        warnings.append(_("Short plan ({n} weeks). At least {lo} weeks are recommended for {goal}.", n=n_weeks, lo=lo, goal=req.goal))
    if n_weeks > hi and req.race_date:
        # Too far out: start the specific plan later; until then the athlete does base running.
        race_monday = req.race_date - dt.timedelta(days=req.race_date.weekday())
        req.start_date = race_monday - dt.timedelta(weeks=hi - 1)
        warnings.append(_("Race far away: the plan starts on {date} ({n} weeks). Until then, base running.", date=req.start_date.isoformat(), n=hi))
    n_weeks = max(min(n_weeks, hi), min(lo, n_weeks), 2)

    vdot0 = resolve_vdot(req)
    goal_vdot = None
    if req.goal_time_s and req.goal != "base":
        goal_vdot = vdot_from_race(RACE_DISTANCES_M[req.goal], req.goal_time_s)
        attainable = vdot0 + VDOT_GAIN_PER_WEEK[req.level] * n_weeks
        if goal_vdot > attainable + 0.5:
            pred = predict_race_time(attainable, RACE_DISTANCES_M[req.goal])
            warnings.append(_("Ambitious goal: goal VDOT {goal} vs current {now}. A realistic prediction at the end of the "
                              "plan is ~{pred}. Paces will adjust to your actual results.",
                              goal=f"{goal_vdot:.1f}", now=f"{vdot0:.1f}", pred=fmt_time(pred)))
    if not (req.recent_race_distance or req.vdot):
        warnings.append(_("No recent race: paces are estimated. Do a 5K or 30' test in week 1-2 to calibrate."))
    if req.cross_days:
        if req.cross_sport not in W.CROSS_SPORTS:
            raise ValueError("cross_sport must be bike, elliptical, swim or aqua")
        if len(set(run_days) | set(d % 7 for d in req.cross_days)) == 7:
            warnings.append(_("There is no full rest day left in the week: leave at least one if you feel tired."))
    if n_days <= 2 and req.goal in ("half", "marathon"):
        warnings.append(_("With {n} running day(s) a week the plan stays conservative: for a {goal} at least 3 days are recommended.",
                          n=n_days, goal=_label(req.goal)))

    if req.effort not in EFFORTS:
        raise ValueError("effort must be easy, medium or demanding")
    mode = EFFORTS[req.effort]
    if req.effort == "demanding" and (req.level == "beginner" or req.current_weekly_km < 0.5 * PEAK_VOLUME_KM[req.goal][req.level] * FREQ_VOLUME[n_days]):
        warnings.append(_("Demanding mode on a small base: if you feel tired for several days in a row, generate the plan again with medium effort."))
    cap_km, cap_min = LONG_RUN_CAP[req.goal][req.level] * mode.long, LONG_RUN_MIN[req.goal]
    peak = max(PEAK_VOLUME_KM[req.goal][req.level] * FREQ_VOLUME[n_days] * mode.peak, req.current_weekly_km * mode.start)
    if req.max_weekly_km:
        if req.max_weekly_km < PEAK_VOLUME_KM[req.goal]["beginner"] * FREQ_VOLUME[n_days] * 0.7:
            warnings.append(_("Your weekly limit ({km} km) is low for this goal: the plan respects it, but expect a more modest result.",
                              km=f"{req.max_weekly_km:g}"))
        peak = min(peak, req.max_weekly_km)
    phases = _phase_split(n_weeks, req.goal)
    vols, recov = _volumes(req, phases, peak, n_days)
    if req.max_weekly_km:
        vols = [min(v, req.max_weekly_km) for v in vols]
    L = req.long_run_day
    # Hard sessions besides the long run: about 1 session in 5 is hard (Seiler 2010), so two only
    # with 5+ running days (or 4 for advanced runners). With one, another run gets a light extra.
    n_q_default = 0 if n_days == 1 else 2 if (n_days >= 5 and req.level != "beginner") or (n_days == 4 and req.level == "advanced") else 1
    if req.effort == "easy":
        n_q_default = min(n_q_default, 1)
    elif req.effort == "demanding" and n_days == 4 and req.level != "beginner":
        n_q_default = 2
    if req.effort == "demanding" and n_days == 4 and n_q_default == 2:  # only if every hard day keeps an easy or rest day in between
        hard = [d for d, role in day_layouts(run_days, L, 2)[0].items() if role != "E"]
        if min(_circ(a, b) for a, b in itertools.combinations(hard, 2)) < 2:
            n_q_default = 1
    light_slot = n_q_default == 1 and n_days >= 4
    layouts = day_layouts(run_days, L, n_q_default)
    if not req.rotate_days:
        layouts = layouts[:1]
    long_share = LONG_SHARE[n_days]
    if req.goal == "marathon" and n_days >= 3:  # marathoners need 28-35 km long runs (Pfitzinger/Hudson)
        long_share = max(long_share, 0.36)
    picker = _Picker(req.seed)
    flavors = ["easy", "feel", "easy", "soft"]
    picker.rng.shuffle(flavors)

    weeks: list[PlanWeek] = []
    phase_counter: dict[str, int] = {}
    quality_counter: dict[str, int] = {}
    longs = [max(req.longest_recent_run_km or 0, 3.0)]  # longest run of each previous week
    n_easy_runs = 0
    done_load = 0.0  # km of the last loading week: the lower of its target and what it really holds
    for wi, (phase, vol, is_rec) in enumerate(zip(phases, vols, recov)):
        # follow what the previous weeks really hold: sessions come in whole kilometres and sizes
        if done_load and phase != "taper":
            vol = min(vol, round(done_load * (mode.deload if is_rec else max(mode.growth, 1.08)), 1))
        # Paces progress conservatively toward goal fitness; re-calibrate from real results.
        vdot = vdot0 + VDOT_GAIN_PER_WEEK[req.level] * wi * 0.5
        if goal_vdot:
            vdot = min(vdot, max(goal_vdot, vdot0))
        paces = training_paces(vdot)
        wk_in_phase = phase_counter.get(phase, 0)
        phase_counter[phase] = wk_in_phase + 1
        dates = _week_dates(req.start_date, wi)
        is_race_week = req.goal != "base" and wi == n_weeks - 1
        spike_cap = max(longs[-SPIKE_WINDOW:]) * SESSION_SPIKE
        roles = layouts[wi % len(layouts)]

        # Long run: a share of the week, capped by goal/level, by time and by +10% over the longest
        # run of the last weeks. It follows the weekly volume, so it drops on recovery and taper weeks.
        long_cap_by_time = cap_min * 60 / paces.long.mid()
        share = long_share + (0.06 if req.goal == "marathon" and phase == "peak" and n_days >= 3 and not is_rec else 0)
        style, fast_share = _long_style(req.goal, phase, n_days, wk_in_phase, is_rec, req.level, n_q_default == 1)
        if req.effort == "easy" and n_days > 1 and style in ("surges", "progressive"):
            style = "strides"  # in easy mode the long run is always relaxed
        want = vol * share
        if n_days in LONG_SHARE_MAX.get(req.goal, {}) and phase != "taper":
            novice = req.level == "beginner"
            # beginners get there at the end; the rest a few weeks earlier, to repeat long runs near the top
            progress = min(1.0, (wi + 1) / max(1, (n_weeks - len(TAPER[req.goal])) * (0.85 if novice or is_rec else 0.7)))
            target = LONG_TARGET_KM[req.goal][req.level] * mode.long
            most = LONG_SHARE_MAX[req.goal][n_days] - (0.04 if is_rec else 0)
            want = max(want, min(target, vol * (share + (most - share) * progress)))
            if not is_rec and not novice and req.effort != "easy":  # don't start far below what they already run
                start_share = share + (most - share) * (0.2 if req.goal == "10k" else 0.5)
                want = max(want, min(target, vol * start_share, max(longs[-SPIKE_WINDOW:])))
            if req.goal == "marathon" and style == "fast":  # the long run with goal pace is shorter than the longest one
                want *= 0.88
        if req.goal not in LONG_TARGET_KM and not is_rec and phase != "taper" and n_days >= 3 and req.effort != "easy" and req.level != "beginner":
            want = max(want, min(vol * (long_share + 0.04), max(longs[-SPIKE_WINDOW:])))  # nor in the shorter races
        ceiling = min(cap_km, long_cap_by_time)
        if style == "surges" and want < 0.9 * ceiling:
            pass  # still building up: a minute of faster running now and then doesn't call for a shorter run
        elif style in ("surges", "progressive") or (want >= ceiling and wk_in_phase % 2 and n_days > 1):
            want *= 0.9  # long runs with faster running are shorter; at the ceiling, alternate longer and shorter
            ceiling *= 0.9
        long_km = max(min(want, ceiling, spike_cap), 3)

        n_q = n_q_default
        # minutes the week can really hold: with few days the runs don't add up to the target volume
        week_min = min(vol, long_km * (1 + 0.8 * (n_days - 1))) * paces.easy.mid() / 60
        fast_min = long_km * fast_share * paces.marathon.mid() / 60 if style == "fast" else 0
        hard_max = 0.24 * week_min - fast_min if n_q == 1 or fast_min else 0.14 * week_min
        # a quality session never outgrows the spike limit, the long run nor its share of the week
        ctx = _Ctx(req.goal, paces, vol, max(min(spike_cap, long_km * 1.05, vol * max(0.25, 1 / n_days)), 5.0), req.hills, req.effort, hard_max,
                   n_days, req.level == "beginner", min(1.0, wi / max(1, len(phases) - len(TAPER[req.goal]) - 1)))
        # the rotation of stimuli skips recovery weeks, so a short peak still gets its race-pace session
        q_ix = quality_counter.get(phase, 0)
        if not is_rec:
            quality_counter[phase] = q_ix + 1
        quality = _quality_sessions(picker, ctx, phase, q_ix, n_q, req.level, is_rec, wi)
        q_km = sum(q.distance_km for q in quality)
        n_easy = sum(1 for r in roles.values() if r in ("E", "R")) + max(0, n_q - len(quality))
        if not n_easy and n_days > 1:  # nowhere else to put the volume: the long run takes it (within its caps)
            long_km = max(long_km, min(vol - q_km, cap_km, long_cap_by_time, spike_cap))

        # round down: never round past the spike limit. A short long run still building toward the half
        # keeps its decimals, because losing up to 0.5 km every week would stall it.
        building = req.goal in LONG_TARGET_KM and phase != "taper" and long_km < 16
        long_km = math.floor(long_km * 10 + 1e-6) / 10 if building else math.floor(long_km * 2) / 2

        def make_long(km: float, style: str = style, fast_share: float = fast_share, paces: TrainingPaces = paces, exact: bool = building,
                      spike_cap: float = spike_cap) -> W.Workout:
            if style == "fast":
                w = W.long_run(paces, km, fast_finish_km=round(min(16 if req.goal == "marathon" else 8, km * fast_share)),
                               fast_zone="marathon" if req.goal == "marathon" else "half", exact=exact)
            else:
                w = W.long_run(paces, km, style=style, exact=exact)
            if exact and w.distance_km > spike_cap and km > 3.2:  # surges and strides add a few metres
                return make_long(round(km - 0.1, 1))
            w.family, w.variant = "long", style
            return w

        lw = make_long(long_km)
        if lw.intensity != "low" and len(quality) > 1:
            # Long run already carries race-pace work: keep only 2 hard days/week (80/20)
            quality[1] = W.easy_with_strides(paces, min(vol * 0.15, long_km * 0.8))
            quality[1].family, quality[1].variant = "light", "strides"

        assigned: dict[int, W.Workout | None] = {}
        easy_days: list[int] = []
        hard_days = {L}
        for day, role in roles.items():
            if role == "L":
                assigned[day] = lw
            elif role in ("Q1", "Q2") and int(role[1]) <= len(quality):
                assigned[day] = quality[int(role[1]) - 1]
                hard_days.add(day)
            else:
                easy_days.append(day)
        longs.append(max([lw.distance_km] + [q.distance_km for q in quality]))

        if easy_days:
            # Easy days are not all the same: shorter the day after hard work and the day before the
            # long run, and one of them longer (medium-long run) every other week.
            gap = {d: min(_circ(d, h) for h in hard_days) for d in easy_days}
            free = sorted(easy_days, key=lambda d: (-gap[d], (L - d) % 7 == 1, d))
            light_day = None
            if light_slot and not is_race_week and not is_rec and len(easy_days) >= 2 - (phase == "taper"):
                light_day = next((d for d in free if (L - d) % 7 != 1), free[0])
                q_types = {q.type for q in quality} | ({"fartlek", "tempo"} if req.effort == "easy" else set())
                if gap[light_day] < 2:
                    q_types |= {"fartlek", "tempo"}  # next to a hard day: only strides, pickups or hill sprints
                avoid = ({"fartlek_light"} if q_types & {"fartlek", "hills", "intervals"} else set()) | ({"progression_light"} if q_types & {"progression", "tempo"} else set())
                lt = picker.pick("strides" if phase == "taper" else "light", ctx, wi, avoid=avoid)
                if lt.intensity != "low" and lw.intensity != "low":
                    lt = W.easy_with_strides(paces, min(vol * 0.18, long_km * 0.8))
                lt.family, lt.variant = "light", lt.variant or "strides"
                assigned[light_day] = lt
            plain = [d for d in easy_days if d != light_day]
            remaining = max(0.0, vol - sum(w.distance_km for w in assigned.values() if w))
            weight = {d: 0.8 if roles[d] == "R" or any((d - h) % 7 == 1 for h in hard_days) else
                      0.9 if (L - d) % 7 == 1 else 1.0 for d in plain}
            medium = None
            if len(plain) >= 2 and not is_rec and phase != "taper" and wi % 2 == 0:
                medium = max(plain, key=lambda d: (weight[d], gap[d], -d))
                weight[medium] = 1.35
            tot_w = sum(weight.values())
            # An easy day never rivals the long run (less so the day before it). What doesn't fit goes
            # into longer warm-ups and cool-downs of the week's sessions, as coaches do.
            few = n_days <= 3  # the only easy run of the week can be longer
            by_time = (92 if req.goal == "marathon" else 85) * 60 / paces.easy.mid()  # midweek runs have to fit in a day
            limit = {d: min(by_time, long_km * (0.65 if (L - d) % 7 == 1 and not few else 0.9 if d == medium or few else 0.7 if weight[d] < 0.9 else 0.8))
                     for d in plain}
            spare = sum(max(0.0, remaining * weight[d] / tot_w - limit[d]) for d in plain)
            sessions = [w for d, w in assigned.items() if w and d != L and w.type != "race"]
            if spare >= 1 and sessions and not is_race_week:
                room = min(max(ctx.budget_km, vol * 0.28), max(long_km * 0.85, 6.0), by_time * 1.1)
                for w in sessions:
                    W.pad(w, min(spare / len(sessions), 5.0 if few else 3.0, max(0.0, room - w.distance_km)))
            for d in plain:
                km = max(min(3.0, max(2.0, 0.7 * vol / n_days)), min(remaining * weight[d] / tot_w, limit[d], spike_cap))
                if roles[d] == "R":
                    w = W.recovery_run(paces, km)
                    w.family, w.variant = "easy", "recovery"
                else:
                    flavor = "medium" if d == medium and km >= 8 else flavors[n_easy_runs % len(flavors)]
                    n_easy_runs += 1
                    w = W.easy_run(paces, km, flavor)
                    w.family, w.variant = "easy", flavor
                assigned[d] = w

        if is_race_week:
            race_day = (req.race_date or dates[L]).weekday()
            dist = RACE_DISTANCES_M[req.goal]
            zone = {"5k": "five_k", "10k": "ten_k", "half": "half", "marathon": "marathon"}[req.goal]
            assigned = {d: w for d, w in assigned.items() if d < race_day - 1 and w and w.type not in ("long",)}
            shake = n_days >= 3 and race_day >= 1
            # keep a short sharpening session first, then easy runs
            keep = sorted(assigned, key=lambda d: (assigned[d].intensity == "low", d))[: max(0, n_days - (2 if shake else 1))]
            assigned = {d: assigned[d] for d in keep}
            # two days before the race only a short easy run: the sharpening session goes to an earlier day
            for d in [d for d in keep if race_day - d <= 2]:
                w = assigned[d]
                earlier = [x for x in keep if race_day - x > 2 and assigned[x].intensity == "low"]
                if w.intensity != "low" and earlier:
                    assigned[max(earlier)] = w
                w = assigned[d] = W.easy_run(paces, max(3.0, min(w.distance_km, 5.0, vol * 0.25)))
                w.family, w.variant = "easy", "easy"
            if shake:
                assigned[race_day - 1] = W.shakeout(paces)
            # the race takes most of the week; the training around it still has to be ~40% of a normal
            # week, or it stops being a taper and becomes a rest (Wang 2023: -41 to -60%)
            short = 0.4 * max(vols) - sum(w.distance_km for w in assigned.values())
            far = [d for d in keep if race_day - d > 2]
            for d in [d for d in far if assigned[d].type in ("easy", "strides")] + [d for d in far if assigned[d].type == "race_pace"]:
                if short < 0.5:
                    break
                w, km0 = assigned[d], assigned[d].distance_km
                if w.type == "race_pace":
                    W.pad(w, min(short, 3))
                else:
                    km = min(km0 + short, 0.2 * max(vols), 8)
                    if km < km0 + 0.5:
                        continue
                    new = W.easy_run(paces, km) if w.type == "easy" else W.easy_with_strides(paces, km)
                    new.family, new.variant = w.family, w.variant
                    assigned[d] = new
                short -= assigned[d].distance_km - km0
            assigned[race_day] = W.race(paces, req.goal, dist, zone)
            if not req.race_date:  # no target race: end with a time trial to re-calibrate VDOT
                assigned[race_day].title = "🏁 " + _("{goal} test (time trial)", goal=_label(req.goal))

        if not is_race_week and n_days > 1:
            # what still doesn't fit goes to the long run, within its own limits
            short = vol - sum(w.distance_km for w in assigned.values() if w)
            if not easy_days and short <= -0.5:
                for w in [w for d, w in assigned.items() if w and d != L]:
                    W.trim(w, w.distance_km + short)
            if not easy_days and short >= 1 and phase != "taper":  # two running days: the session takes its part
                for w in [w for d, w in assigned.items() if w and d != L]:
                    W.pad(w, min(short, max(0.0, min(vol * 0.45, long_km * 0.9) - w.distance_km)))
                short = vol - sum(w.distance_km for w in assigned.values() if w)
            top = min(LONG_TARGET_KM[req.goal][req.level] * mode.long if req.goal in LONG_TARGET_KM else cap_km, long_cap_by_time, spike_cap,
                      vol * (long_share if is_rec else max(LONG_SHARE_TOP[n_days], LONG_SHARE_MAX.get(req.goal, {}).get(n_days, 0))), lw.distance_km + 3)
            if short >= 0.8 and phase != "taper" and style != "fast" and top >= lw.distance_km + 0.5:
                assigned[L] = lw = make_long(math.floor(min(lw.distance_km + short, top) * 2) / 2)
                longs[-1] = max(longs[-1], lw.distance_km)
        if phase != "taper" and not is_rec:
            held = sum(w.distance_km for w in assigned.values() if w)
            done_load = min(vol, held) if held < 0.98 * vol else vol

        week = PlanWeek(wi + 1, phase, vol if n_days > 1 else round(long_km, 1), vdot, is_recovery=is_rec)
        for day in sorted(d for d, w in assigned.items() if w):
            w = assigned[day]
            w.date = dates[day].isoformat()
            w.phase = phase
            week.workouts.append(w)

        if req.include_strength and phase != "taper" and not is_race_week:
            week.workouts += _strength(req, assigned, phase, is_rec, dates)
        if req.cross_days and phase != "taper" and not is_race_week:
            week.workouts += _cross(req, assigned, phase, is_rec, dates)
        week.workouts.sort(key=lambda w: (w.date, w.sport != "running"))
        weeks.append(week)

    final_vdot = weeks[-1].vdot
    longest = max((w.distance_km for wk in weeks for w in wk.workouts if w.type == "long"), default=0)
    if longest < LONG_ENOUGH_KM.get(req.goal, 0) and n_days > 1:
        warnings.append(_("From your current base the long run only reaches {km} km, short for a {goal}. More weeks, another race date or a shorter "
                          "race would prepare you better; if you go ahead, plan to finish, not to race.", km=f"{longest:g}", goal=_label(req.goal)))

    return {
        "name": req.name or _plan_name(req.goal, n_weeks),
        "goal": req.goal,
        "level": req.level,
        "effort": req.effort,
        "start_date": _week_dates(req.start_date, 0)[0].isoformat(),
        "race_date": req.race_date.isoformat() if req.race_date else None,
        "goal_time": fmt_time(req.goal_time_s) if req.goal_time_s else None,
        "days_per_week": n_days,
        "run_days": run_days,
        "long_run_day": L,
        "strength_days": sorted(set(d % 7 for d in req.strength_days)) if req.include_strength and req.strength_days else None,
        "cross_days": sorted(set(d % 7 for d in req.cross_days)) if req.cross_days else None,
        "cross_sport": req.cross_sport if req.cross_days else None,
        "max_weekly_km": req.max_weekly_km,
        "hills": req.hills,
        "vdot_start": round(vdot0, 1),
        "vdot_goal": round(goal_vdot, 1) if goal_vdot else None,
        "paces_start": training_paces(vdot0).as_dict(),
        "predictions_start": race_predictions(vdot0),
        "predictions_end": race_predictions(final_vdot),
        "warnings": warnings,
        "weeks": [w.to_dict() for w in weeks],
    }
