"""intervals.icu: puts the next days' runs in the user's calendar there, from where they reach the
watches connected to it (Garmin, COROS, Suunto, Wahoo, Amazfit/Zepp, Huawei).

Each user pastes their personal API key (intervals.icu › Settings › Developer Settings). It is kept
in a file only the server can read, like the Garmin session, and never leaves in exports or backups.
Workouts go as .fit files: same steps, targets and "no alarm on easy running" as on Garmin.
Docs: https://intervals.icu/api-docs.html
"""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import json
import logging
import os
import threading
from pathlib import Path

import httpx
from sqlmodel import Session, select

from ..db import PlannedWorkout, engine
from ..i18n import _
from ..tenancy import as_user, current_user_id
from .fit_workout import encode

log = logging.getLogger(__name__)

URL = "https://intervals.icu/api/v1/athlete/0"  # 0 = the owner of the key
DIR = Path(os.getenv("OPENRUN_DATA", str(Path.home() / ".openrun"))) / "intervals"
DAYS = 7
FORMAT = 1  # bump when the conversion changes, so what was sent goes again
_lock = threading.RLock()


class IntervalsError(RuntimeError):
    pass


def _path(uid: int) -> Path:
    return DIR / f"{uid}.json"


def _load() -> dict:
    try:
        return json.loads(_path(current_user_id()).read_text())
    except (OSError, ValueError):
        return {}


def _save(d: dict) -> None:
    DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    p = _path(current_user_id())
    tmp = p.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(d, f)
    tmp.replace(p)


def _call(key: str, method: str, path: str = "", **kw):
    try:
        r = httpx.request(method, URL + path, auth=("API_KEY", key), headers={"User-Agent": "OpenRun"}, timeout=20, **kw)
    except httpx.HTTPError as e:
        raise IntervalsError(_("Could not reach intervals.icu")) from e
    if r.status_code in (401, 403):
        raise IntervalsError(_("intervals.icu rejected the key. Copy it again from its settings."))
    if r.status_code == 429:
        raise IntervalsError(_("intervals.icu asks to wait a while before sending more."))
    if r.status_code >= 400:
        raise IntervalsError(_("intervals.icu answered with an error ({code})", code=r.status_code))
    return r.json() if r.content else None


def status() -> dict:
    d = _load()
    return {"connected": bool(d.get("key")), "name": d.get("name"), "last_sync": d.get("last_sync"), "error": d.get("error"),
            "sent": len(d.get("events") or {})}


def connect(key: str) -> dict:
    me = _call(key.strip(), "GET") or {}
    with _lock:
        _save({"key": key.strip(), "name": me.get("name"), "events": {}})
    return status()


def disconnect(uid: int | None = None) -> None:
    with _lock:
        _path(uid or current_user_id()).unlink(missing_ok=True)


def _hash(pw: PlannedWorkout) -> str:
    keep = [FORMAT, pw.date, pw.data.get("title"), pw.data.get("description"), pw.data.get("steps")]
    return hashlib.sha1(json.dumps(keep, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _event(pw: PlannedWorkout) -> dict:
    w = pw.data
    return {"category": "WORKOUT", "type": "Run", "start_date_local": f"{pw.date}T00:00:00", "name": w["title"][:80],
            "external_id": f"openrun-{pw.id}", "filename": f"openrun-{pw.id}.fit",
            "file_contents_base64": base64.b64encode(encode(w)).decode()}


def _doomed(k: str, e: dict) -> dict:
    return {"id": e["id"]} if e.get("id") else {"external_id": f"openrun-{k}"}


def leave() -> None:
    """Disconnect, taking the sessions still to come off the calendar."""
    with _lock:
        d = _load()
        if d.get("key") and d.get("events"):
            try:
                _call(d["key"], "PUT", "/events/bulk-delete", json=[_doomed(k, e) for k, e in d["events"].items()])
            except IntervalsError:  # a revoked key must not keep you connected
                log.warning("could not clear the intervals.icu calendar")
        disconnect()


def sync(s: Session) -> dict:
    """Make the calendar match the plan for the next days. Only events created here are touched; done sessions stay."""
    with _lock:
        d = _load()
        if not d.get("key"):
            return {"sent": 0, "removed": 0}
        today = dt.date.today()
        events: dict[str, dict] = d.get("events") or {}
        rows = {str(p.id): p for p in s.exec(select(PlannedWorkout).where(
            PlannedWorkout.date >= today.isoformat(), PlannedWorkout.date <= (today + dt.timedelta(days=DAYS)).isoformat(),
            PlannedWorkout.status.in_(["planned", "modified"]))).all() if p.data.get("sport") == "running" and p.data.get("steps")}
        done = {str(i) for i in s.exec(select(PlannedWorkout.id).where(PlannedWorkout.status == "done")).all()}
        try:
            for k in done & events.keys():
                events.pop(k)
            old = [k for k, e in events.items() if k not in rows or e["hash"] != _hash(rows[k])]
            if old:
                _call(d["key"], "PUT", "/events/bulk-delete", json=[_doomed(k, events[k]) for k in old])
                for k in old:
                    events.pop(k)
            new = [p for k, p in sorted(rows.items(), key=lambda x: x[1].date) if k not in events]
            if new:
                res = _call(d["key"], "POST", "/events/bulk", params={"upsert": "false", "upsertOnUid": "false", "updatePlanApplied": "false"},
                            json=[_event(p) for p in new]) or []
                by_ext = {e.get("external_id"): e for e in res}
                for i, p in enumerate(new):
                    e = by_ext.get(f"openrun-{p.id}") or (res[i] if len(res) == len(new) else None)
                    events[str(p.id)] = {"id": (e or {}).get("id"), "hash": _hash(p)}  # recorded even without an id: never sent twice
            d.update(last_sync=dt.datetime.now().isoformat(timespec="seconds"), error=None)
            return {"sent": len(new), "removed": len(old)}
        except IntervalsError as e:
            d["error"] = str(e)
            raise
        finally:
            d["events"] = events
            _save(d)


# ---------------------------------------------------------------- after a change in the plan

TOUCHES = ("/api/plan", "/api/workouts", "/api/pain", "/api/effort", "/api/races", "/api/replan", "/api/readiness", "/api/adapt-today",
           "/api/not-feeling", "/api/athlete", "/api/pace-insights", "/api/import", "/api/activities", "/api/chat", "/api/garmin/sync")
WAIT_S = 20
_timers: dict[int, threading.Timer] = {}


def _run(uid: int) -> None:
    _timers.pop(uid, None)
    try:
        with as_user(uid), Session(engine) as s:
            sync(s)
    except Exception as e:  # noqa: BLE001 - shown in Settings; the morning routine tries again
        log.warning("intervals.icu sync failed for user %s: %s", uid, e)


def nudge(uid: int, path: str) -> None:
    """The user changed something: send it a little later, once, when they stop tapping."""
    if not path.startswith(TOUCHES) or not _path(uid).exists():
        return
    if t := _timers.pop(uid, None):
        t.cancel()
    t = _timers[uid] = threading.Timer(WAIT_S, _run, (uid,))
    t.daemon = True
    t.start()
