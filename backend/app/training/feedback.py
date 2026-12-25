"""What the athlete feels: effort of each session and pain.

Effort: session RPE on the CR-10 scale (Foster et al. 2001, J Strength Cond Res 15:109-115), a valid
way to quantify very different sessions. Each kind of session has an expected range; when several in
a row feel harder than expected, fatigue is building up and the app proposes a few lighter days. The
ranges and the number of sessions are the app's own thresholds, not taken from a study. Paces are
never changed because of effort alone.

Pain: 0-10 scale with the pain-monitoring model (Thomeé 1997; Silbernagel et al. 2007, Am J Sports
Med 35:897-906): in Achilles tendinopathy, running with tolerable pain (up to 5/10) that settles by
the next morning did not worsen recovery. That was one tendon and 38 patients, so here 3-5 means
easy running only, and above 5, or limping, no running. The return alternates running and walking,
with a day between runs, moving on only while pain stays low (Warden et al. 2014, JOSPT 44:749-765).
"""

from __future__ import annotations

import datetime as dt

from ..i18n import _
from . import workouts as W
from .vdot import TrainingPaces

# ---------------------------------------------------------------- effort

RPE_TO_TRIMP = 0.4  # RPE x minutes is ~2.5 times Banister's TRIMP for the same run


def expected_rpe(data: dict) -> tuple[int, int] | None:
    if data.get("sport") != "running" or data.get("type") == "race":
        return None
    if data.get("intensity") == "high":
        return 6, 9
    if data.get("intensity") == "moderate":
        return 4, 7
    return (3, 5) if data.get("type") == "long" else (2, 4)


def load_from_rpe(rpe: int, minutes: float) -> float:
    """Session load for activities without heart rate, in the same units as the rest."""
    return round(rpe * minutes * RPE_TO_TRIMP, 1)


def effort_signal(sessions: list[dict], today: dt.date) -> dict | None:
    """sessions: [{id, date, rpe, data}] of rated runs. Says whether effort is running above plan."""
    rated = []
    for x in sorted(sessions, key=lambda x: x["date"]):
        band = expected_rpe(x["data"])
        if band and 0 <= (today - dt.date.fromisoformat(x["date"])).days <= 10:
            rated.append({**x, "over": x["rpe"] - band[1]})
    last2, last4 = rated[-2:], rated[-4:]
    two = len(last2) == 2 and all(x["over"] >= 1 for x in last2) and sum(x["over"] for x in last2) >= 3
    three = sum(x["over"] >= 1 for x in last4) >= 3
    if not (two or three) or rated[-1]["over"] < 1:
        return None
    hard = [x for x in (last4 if three else last2) if x["over"] >= 1]
    return {"id": rated[-1]["id"], "n": len(hard),
            "reason": _("Your last {n} rated sessions felt harder than they should. That is usually built-up fatigue: a few lighter days fix it better than pushing on.", n=len(hard))}


# ---------------------------------------------------------------- pain

AREAS = ("foot", "ankle", "achilles", "calf", "shin", "knee", "hamstring", "quad", "hip", "back", "other")
BONE_RISK = ("foot", "shin", "hip")
LADDER = ((60, 60, 10), (120, 60, 8), (240, 60, 5), (480, 60, 3), (1500, 0, 1))  # run s, walk s, reps


def area_name(area: str) -> str:
    return {"foot": _("foot"), "ankle": _("ankle"), "achilles": _("Achilles tendon"), "calf": _("calf"), "shin": _("shin"),
            "knee": _("knee"), "hamstring": _("hamstring"), "quad": _("thigh"), "hip": _("hip or glute"),
            "back": _("back")}.get(area) or _("another area")


def pain_action(level: int, limp: bool, stopped: bool) -> str:
    """stop | easy | return | watch | clear. Once stopped, running only comes back at 2/10 or less."""
    if level > 5 or limp or (stopped and level > 2):
        return "stop"
    if stopped:
        return "return"
    if level >= 3:
        return "easy"
    return "watch" if level else "clear"


def first_stage(days_off: int) -> int:
    """Where to enter the run-walk ladder (0-4) after `days_off` days without running."""
    for limit, stage in ((3, 4), (7, 3), (14, 2), (28, 1)):
        if days_off <= limit:
            return stage
    return 0


def return_run(paces: TrainingPaces, stage: int) -> W.Workout:
    run_s, walk_s, reps = LADDER[stage]
    run = W._pace_step("run", paces, "easy", seconds=run_s, note=_("Very easy. Stop if pain goes above 3/10."))
    if walk_s:
        walk = W.Step("recovery", "time", walk_s, note=_("Walk"))
        steps = [W.Step("warmup", "time", 300, note=_("Brisk walk")), W.Step("repeat", repeat=reps, steps=[run, walk])]
        title = _("Return {n}/5: {reps}×({run} run / {walk} walk)", n=stage + 1, reps=reps, run=W._fmt_min(run_s), walk=W._fmt_min(walk_s))
    else:
        steps = [W.Step("warmup", "time", 300, note=_("Brisk walk")), run]
        title = _("Return {n}/5: {run} easy without stopping", n=stage + 1, run=W._fmt_min(run_s))
    return W._mk("recovery", title,
                 _("Progressive return after pain: the tissue gets used to impact again little by little. Go on to the next step only if pain "
                   "stays at 3/10 or less while running and is no worse the next morning; otherwise repeat this one."), steps, "low")


def pain_notes(area: str, level: int, action: str, days: int) -> list[str]:
    out = []
    if action == "stop":
        out.append(_("No running for now. Walking, cycling or swimming are fine if they don't hurt."))
    elif action == "easy":
        out.append(_("Easy running only, and stop if pain goes above 5/10 or changes how you run. It should be back to normal the next morning."))
    elif action == "watch":
        out.append(_("Mild pain: easy running for three days, without speed or hills, and see how it responds."))
    if action != "clear" and (level > 5 or area in BONE_RISK):
        out.append(_("If it hurts at one exact spot on the bone, at night or at rest, or it is swollen, see a doctor before running again: it could be a stress injury."))
    if action != "clear" and days >= 14:
        out.append(_("It has been going on for more than two weeks: see a physio."))
    return out
