"""Kilometres or miles, a setting of each account.

Everything is stored and served in metric; the web app converts what it shows (frontend/src/units.ts).
This is for the texts that leave the server on their own (notifications, the AI coach) and for what is
split by distance (splits of an activity, race strategy).
"""

from __future__ import annotations

import re

MILE_M = 1609.344
_pace = re.compile(r"(\d{1,2}:\d\d(?:\s?[–-]\s?\d{1,2}:\d\d)?)(\s?)/km\b")
_dist = re.compile(r"(×\s?)?(\d+(?:[.,]\d+)?)(?:(\s?[–-]\s?)(\d+(?:[.,]\d+)?))?(\s?)km\b(?!/h)")


def imperial() -> bool:
    from . import i18n
    from .tenancy import _current

    uid = _current.get()
    return bool(uid) and i18n.user_units(uid) == "imperial"


def split_m() -> float:
    """Length of a split: 1 km or 1 mile."""
    return MILE_M if imperial() else 1000.0


def _clock(m: re.Match) -> str:
    s = round((int(m[1]) * 60 + int(m[2])) * MILE_M / 1000)
    return f"{s // 60}:{s % 60:02d}"


def _num(n: str) -> str:
    v = float(n.replace(",", ".")) * 1000 / MILE_M
    s = f"{v:.0f}" if v >= 20 else f"{v:.1f}".removesuffix(".0")
    return s.replace(".", ",") if "," in n else s


def text(s: str) -> str:
    """"8 km at 5:30/km" → "5 mi at 8:51/mi" for users in miles. Repeats keep their km (6 × 1 km)."""
    if not s or not imperial():
        return s
    s = _pace.sub(lambda m: re.sub(r"(\d{1,2}):(\d\d)", _clock, m[1]) + f"{m[2]}/mi", s)
    return _dist.sub(lambda m: m[0] if m[1] else f"{_num(m[2])}{m[3] + _num(m[4]) if m[4] else ''}{m[5]}mi", s)


def for_ai() -> str:
    """Added to the language the model must write in."""
    return " (the athlete thinks in miles: convert every distance, pace, climb and temperature you mention to mi, min/mi, ft and °F; the data and the tools are metric)" if imperial() else ""
