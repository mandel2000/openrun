"""Garmin through a separate connector service (docs/connectors.md).

Optional: with OPENRUN_CONNECTOR_URL and OPENRUN_CONNECTOR_KEY, users authorize OpenRun on Garmin's own
page instead of typing their password here. The connector holds the credentials and speaks to Garmin; it
sends new data to /api/connector/events and takes workouts in OpenRun's own neutral format.
"""

from __future__ import annotations

import datetime as dt
import hmac
import json
import logging
import os
import secrets
import time
from pathlib import Path
from threading import RLock
from typing import Any
from urllib.parse import quote

import httpx

from ..i18n import _
from ..training.vdot import fmt_pace

log = logging.getLogger(__name__)
MIN_KEY = 32
STATUS_S = 60  # every page load asks for the status
_lock = RLock()
_status: dict[str, tuple[float, dict]] = {}


class ConnectorError(RuntimeError):
    """The message is safe to show."""


def _url() -> str:
    return os.getenv("OPENRUN_CONNECTOR_URL", "").strip().rstrip("/")


def _key() -> str:
    return os.getenv("OPENRUN_CONNECTOR_KEY", "").strip()


def enabled() -> bool:
    return bool(_url())


def check_config() -> None:
    if enabled() and len(_key()) < MIN_KEY:
        raise RuntimeError(f"OPENRUN_CONNECTOR_KEY must be at least {MIN_KEY} characters")


def authorized(header: str) -> bool:
    return enabled() and len(_key()) >= MIN_KEY and hmac.compare_digest(header.encode(), f"Bearer {_key()}".encode())


def _call(method: str, path: str, body: dict | None = None) -> Any:
    try:
        r = httpx.request(method, _url() + path, json=body, headers={"Authorization": f"Bearer {_key()}"}, timeout=30)
    except httpx.HTTPError as e:
        raise ConnectorError(_("The Garmin connection is temporarily unavailable. Try again in a few minutes.")) from e
    if r.status_code == 409:
        raise ConnectorError(_("That Garmin account is already connected to another OpenRun account."))
    if r.status_code == 410:
        raise ConnectorError(_("The authorization has expired. Start again from Connect with Garmin."))
    if r.status_code == 404:
        raise ConnectorError(_("Garmin is not connected"))
    if r.status_code >= 400:
        log.warning("connector answered %s to %s", r.status_code, method)
        raise ConnectorError(_("The Garmin connection is temporarily unavailable. Try again in a few minutes."))
    return r.json() if r.content else None


# ---------------------------------------------------------------- workouts


def _step(st: dict, no_alert: set[str]) -> dict:
    if st["kind"] == "repeat":
        return {"kind": "repeat", "times": int(st["repeat"]), "steps": [_step(x, no_alert) for x in st["steps"]]}
    out: dict[str, Any] = {"kind": st["kind"]}
    unit = {"time": "seconds", "distance": "metres"}.get(st.get("duration_type", "open"))
    if unit and st.get("duration_value"):
        out[unit] = round(st["duration_value"])
    note, easy = st.get("note") or "", st.get("zone") in no_alert
    if st.get("pace_slow") and st.get("pace_fast"):
        if easy:  # a guide in the note, not a target that makes the watch beep
            guide = _("Guide pace {fast}-{slow}/km", fast=fmt_pace(st["pace_fast"]), slow=fmt_pace(st["pace_slow"]))
            note = " · ".join(x for x in (note, guide) if x)
        else:
            out["pace"] = {"slow": st["pace_slow"], "fast": st["pace_fast"]}
    elif st.get("hr_low") and st.get("hr_high") and not easy:
        out["hr"] = {"low": st["hr_low"], "high": st["hr_high"]}
    if note:
        out["note"] = note[:500]
    return out


def neutral_workout(w: dict) -> dict:
    from .garmin import NO_ALERT_ZONES

    name = f"OR {w['date'][5:]} {w['title']}" if w.get("date") else w["title"]
    return {"name": name[:60], "description": (w.get("description") or "")[:1000], "steps": [_step(x, NO_ALERT_ZONES) for x in w["steps"]]}


# ---------------------------------------------------------------- one user's connection


class ConnectorService:
    """Same interface as garmin.GarminService for what the connector can do. `live`: data arrives by itself, nothing to fetch."""

    live = True

    def __init__(self, uid: int, folder: Path) -> None:
        self.uid, self.folder = uid, folder
        self.file = folder / "connector.json"

    def load(self) -> dict:
        try:
            return json.loads(self.file.read_text())
        except (OSError, ValueError):
            return {}

    def _save(self, d: dict) -> None:
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self.file.with_suffix(".tmp")
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump(d, f)
        tmp.replace(self.file)

    @property
    def linked(self) -> bool:
        return bool(self.load().get("connected"))

    def _path(self, rest: str = "") -> str:
        key = self.load().get("user")
        if not key:
            raise ConnectorError(_("Garmin is not connected"))
        return f"/v1/users/{quote(key, safe='')}{rest}"

    # --- connection
    def link(self) -> str:
        """Address of Garmin's authorization page for this user."""
        with _lock:
            d = self.load()
            if not d.get("user"):  # random part: database ids can be used again after an account is deleted
                d["user"] = f"{self.uid}-{secrets.token_hex(12)}"
                self._save(d)
        return _call("POST", "/v1/links", {"user": d["user"]})["url"]

    def confirm(self, ticket: str) -> dict:
        """The browser came back from Garmin. The connector checks the ticket belongs to this same user."""
        key = self.load().get("user")
        if not key:
            raise ConnectorError(_("The authorization has expired. Start again from Connect with Garmin."))
        _call("POST", "/v1/links/confirm", {"user": key, "ticket": ticket})
        with _lock:
            self._save({"user": key, "connected": True, "at": dt.datetime.now().isoformat(timespec="seconds")})
            _status.pop(key, None)
        return self.status()

    def status(self, retry: bool = False) -> dict:
        d = self.load()
        base = {"official": True, "connected": False}
        if not d.get("connected"):
            if d.get("lost"):
                return {**base, "state": "reconnect_required", "error": _("Garmin no longer authorizes OpenRun. Connect again to keep your data and workouts up to date.")}
            return {**base, "state": "disconnected"}
        at, res = _status.get(d["user"], (0.0, {}))
        if retry or time.monotonic() - at > STATUS_S or not at:
            try:
                res = _call("GET", self._path())
            except ConnectorError as e:
                res = {"error": str(e)}
            _status[d["user"]] = (time.monotonic(), res)
        if res.get("error"):
            return {**base, "state": "unavailable", "error": res["error"]}
        if not res.get("connected"):
            self.lost("expired")
            return self.status()
        off = [k for k, v in (res.get("allowed") or {}).items() if not v]
        return {**base, "connected": True, "state": "connected", "not_allowed": off, "workouts": res.get("workouts")}

    def lost(self, reason: str) -> None:
        with _lock:
            d = self.load()
            if d.get("user"):
                self._save({"user": d["user"], "connected": False, "lost": reason})
                _status.pop(d["user"], None)

    def logout(self) -> None:
        d = self.load()
        if d.get("user"):
            _call("DELETE", self._path())
        self.forget_local()

    def forget_local(self) -> None:
        with _lock:
            _status.pop(self.load().get("user"), None)
            self.file.unlink(missing_ok=True)

    def forget(self) -> None:
        """The account is being deleted. If the connector is down now, it finds out with the next data it sends."""
        try:
            self.logout()
        except ConnectorError:
            log.warning("the connector could not be told that an account was deleted")
            self.forget_local()

    # --- workouts
    def push_workout(self, workout: dict, schedule: bool = True) -> dict:
        ref = str(workout["id"])
        _call("PUT", self._path(f"/workouts/{ref}"), {"date": workout["date"], "workout": neutral_workout(workout)})
        return {"workout_id": ref}

    def delete_workout(self, workout_id: int | str) -> None:
        _call("DELETE", self._path(f"/workouts/{quote(str(workout_id), safe='')}"))

    def old_workouts(self, before: dt.date) -> list[str]:
        return [w["ref"] for w in _call("GET", self._path("/workouts")) if w["date"] < before.isoformat()]

    # --- data: it only arrives by itself
    def fetch_laps(self, external_id: str) -> list[dict]:
        raise ConnectorError(_("Garmin did not send the laps of this activity."))


def user_of(key: str, folder_of) -> int | None:
    """OpenRun user of a connector key, if that link is still the current one."""
    uid = key.split("-", 1)[0]
    if not uid.isdigit():
        return None
    known = ConnectorService(int(uid), folder_of(int(uid))).load().get("user") or ""
    return int(uid) if hmac.compare_digest(known.encode(), key.encode()) else None


# ---------------------------------------------------------------- incoming activities

SAME_WELLNESS = ("hrv_rmssd", "rest_hr", "sleep_score", "sleep_hours", "stress")


def activity_row(ev: dict) -> dict:
    """Neutral event -> the fields the app keeps for an activity."""
    from .history_import import best_efforts

    start = str(ev["start"]).replace("T", " ")[:19]
    dt.date.fromisoformat(start[:10])
    row = {"external_id": f"garmin:{ev['id']}", "date": start[:10], "start_time": start, "sport": ev.get("sport") or "other", "source": "garmin",
           "distance_m": ev.get("distance_m") or 0, "duration_s": ev.get("duration_s") or 0}
    row |= {k: ev[k] for k in ("name", "avg_hr", "max_hr", "elevation_gain", "avg_cadence", "start_lat", "start_lon", "device") if ev.get(k) is not None}
    st = ev.get("streams") or {}
    if row["sport"] == "running" and st.get("t") and st.get("d"):
        pts = [(t, d) for t, d in zip(st["t"], st["d"]) if t is not None and d is not None]
        row["best_efforts"] = best_efforts([p[0] for p in pts], [p[1] for p in pts])
    return row


def laps_from(streams: dict, starts: list[float]) -> list[dict]:
    """Laps (same shape as Garmin's raw ones) from their start times and the full series."""
    t, d, hr = streams.get("t") or [], streams.get("d") or [], streams.get("hr") or []
    if len(t) < 2 or len(d) != len(t) or not starts:
        return []
    out = []
    for a, b in zip(starts, [*starts[1:], t[-1]]):
        idx = [i for i, x in enumerate(t) if x is not None and a <= x <= b and d[i] is not None]
        if len(idx) < 2:
            continue
        dur, dist = t[idx[-1]] - t[idx[0]], d[idx[-1]] - d[idx[0]]
        if dur < 3 and dist < 10:  # the tail left when stopping the watch
            continue
        moving = sum(t[j] - t[i] for i, j in zip(idx, idx[1:]) if t[j] > t[i] and (d[j] - d[i]) / (t[j] - t[i]) > 0.5)
        beats = [hr[i] for i in idx if i < len(hr) and hr[i]]
        out.append({"lapIndex": len(out) + 1, "distance": round(dist, 1), "duration": round(dur, 1), "movingDuration": round(moving, 1),
                    "averageHR": round(sum(beats) / len(beats)) if beats else None, "maxHR": max(beats) if beats else None})
    return out
