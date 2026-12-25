"""Writes a planned run as a .fit workout, the format every watch platform reads.

Only what a workout needs of the FIT protocol: file_id, workout and workout_step messages.
"""

from __future__ import annotations

import datetime as dt
import struct

from ..i18n import _
from ..training.vdot import fmt_pace
from .garmin import NO_ALERT_ZONES

ENUM, U16, U32, U32Z, TEXT = 0x00, 0x84, 0x86, 0x8C, 0x07
_PACK = {ENUM: "<B", U16: "<H", U32: "<I", U32Z: "<I"}
_NONE = {ENUM: 0xFF, U16: 0xFFFF, U32: 0xFFFFFFFF, U32Z: 0}
NAME_LEN, NOTE_LEN = 48, 96
INTENSITY = {"run": 5, "warmup": 2, "cooldown": 3, "recovery": 4, "rest": 1}
TIME, DISTANCE, OPEN, REPEAT = 0, 1, 5, 6
SPEED, HEART_RATE, NO_TARGET = 0, 1, 2


def _crc(data: bytes) -> int:
    crc = 0
    for b in data:
        crc ^= b
        for _i in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def _text(s: str, size: int) -> bytes:
    raw = s.encode()[:size - 1].decode(errors="ignore").encode()  # never cut a character in half
    return raw.ljust(size, b"\0")


def _define(local: int, message: int, fields: list[tuple[int, int, int]]) -> bytes:
    return struct.pack("<BBBHB", 0x40 | local, 0, 0, message, len(fields)) + b"".join(struct.pack("BBB", *f) for f in fields)


def _data(local: int, fields: list[tuple[int, int, int]], values: list) -> bytes:
    out = bytes([local])
    for (_num, size, kind), v in zip(fields, values, strict=True):
        out += _text(v or "", size) if kind == TEXT else struct.pack(_PACK[kind], _NONE[kind] if v is None else v)
    return out


def _steps(steps: list[dict], out: list[list]) -> list[list]:
    """[index, duration type, value, target type, value, low, high, intensity, note], repeats after their steps."""
    for s in steps:
        if s["kind"] == "repeat":
            first = len(out)
            _steps(s["steps"], out)
            out.append([len(out), REPEAT, first, None, int(s["repeat"]), None, None, None, ""])
            continue
        kind = {"time": TIME, "distance": DISTANCE}.get(s.get("duration_type", "open"), OPEN)
        value = round((s.get("duration_value") or 0) * (1000 if kind == TIME else 100)) if kind != OPEN else None
        note, target, low, high = s.get("note") or "", NO_TARGET, None, None
        easy = s.get("zone") in NO_ALERT_ZONES  # guide in the note, no alarm: as on Garmin
        if s.get("pace_slow") and s.get("pace_fast"):
            if easy:
                guide = _("Guide pace {fast}-{slow}/km", fast=fmt_pace(s["pace_fast"]), slow=fmt_pace(s["pace_slow"]))
                note = " · ".join(x for x in (note, guide) if x)
            else:
                target, low, high = SPEED, round(1e6 / s["pace_slow"]), round(1e6 / s["pace_fast"])
        elif s.get("hr_low") and s.get("hr_high") and not easy:
            target, low, high = HEART_RATE, int(s["hr_low"]) + 100, int(s["hr_high"]) + 100  # +100 = bpm, not %
        out.append([len(out), kind, value, target, None if target == NO_TARGET else 0, low, high, INTENSITY[s["kind"]], note])
    return out


def encode(workout: dict) -> bytes:
    file_id = [(0, 1, ENUM), (1, 2, U16), (2, 2, U16), (3, 4, U32Z), (4, 4, U32)]
    head = [(4, 1, ENUM), (6, 2, U16), (8, NAME_LEN, TEXT)]
    step = [(254, 2, U16), (1, 1, ENUM), (2, 4, U32), (3, 1, ENUM), (4, 4, U32), (5, 4, U32), (6, 4, U32), (7, 1, ENUM), (8, NOTE_LEN, TEXT)]
    now = int((dt.datetime.now(dt.UTC) - dt.datetime(1989, 12, 31, tzinfo=dt.UTC)).total_seconds())
    steps = _steps(workout["steps"], [])
    body = _define(0, 0, file_id) + _data(0, file_id, [5, 255, 0, 1, now])  # 5 = workout, 255 = no manufacturer
    body += _define(1, 26, head) + _data(1, head, [1, len(steps), workout["title"]])  # 1 = running
    body += _define(2, 27, step) + b"".join(_data(2, step, x) for x in steps)
    header = struct.pack("<BBHI4s", 14, 0x10, 2132, len(body), b".FIT")
    out = header + struct.pack("<H", _crc(header)) + body
    return out + struct.pack("<H", _crc(out))
