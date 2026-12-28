from __future__ import annotations

import asyncio
import datetime as dt
import logging
import os
import re
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import BackgroundTasks, Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator
from sqlmodel import Session

from . import auth, demo, i18n, legal, limits, offsite, safe_files, scheduler, tenancy
from . import services as S
from .ai import coach
from .db import get_session, init_db
from .i18n import _
from .integrations import connector, intervals, orycron, zepp
from .integrations.garmin import auth_error_message, garmin, workout_to_garmin
from .training import load
from .training.vdot import RACE_DISTANCES_M, parse_time, race_predictions, training_paces, vdot_from_race
from .version import VERSION


@asynccontextmanager
async def lifespan(_: FastAPI):
    auth.check_config()
    init_db()
    auth.ensure_admin()
    stop = threading.Event()
    if os.getenv("OPENRUN_SCHEDULER", "1") == "1":
        scheduler.start(stop)
    yield
    stop.set()


# the interactive API pages are for development: a public server doesn't publish its list of endpoints
app = FastAPI(title="OpenRun", version=VERSION, lifespan=lifespan,
              **({} if auth.TRUST_LOCAL else {"docs_url": None, "redoc_url": None, "openapi_url": None}))
if auth.TRUST_LOCAL:
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                       allow_methods=["*"], allow_headers=["*"])
app.add_middleware(limits.BodyLimit)
DB = Depends(get_session)
log = logging.getLogger("openrun")


@app.exception_handler(auth.Busy)
async def busy(_request: Request, _e: auth.Busy):
    return _refuse(429, _("Too many requests. Wait a little and try again."), **{"Retry-After": "5"})


# ---------------------------------------------------------------- access control (see app/auth.py)

# Only our own code runs in the page and it can only talk to this server and the map tiles, so a script
# that got in through some text could not run nor send anything out.
_TILES = "https://tile.openstreetmap.org"
CSP = "; ".join(("default-src 'self'", "script-src 'self'", "style-src 'self' 'unsafe-inline'", f"img-src 'self' data: blob: {_TILES}",
                 f"connect-src 'self' {_TILES}", "font-src 'self' data:", "object-src 'none'", "base-uri 'none'", "form-action 'self'",
                 "frame-ancestors 'none'"))
SECURITY_HEADERS = {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "strict-origin-when-cross-origin", "X-Frame-Options": "DENY",
                    "Content-Security-Policy": CSP, "Cross-Origin-Opener-Policy": "same-origin",
                    "Permissions-Policy": "camera=(), microphone=(), payment=(), usb=(), geolocation=(self), bluetooth=(self)"}


def _refuse(status: int, detail: str, **headers: str) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=status, headers={**SECURITY_HEADERS, "Cache-Control": "no-store", **headers})


def _identify(request: Request) -> tuple[int | None, bool]:
    """(user, is the demo account doing something it may not). Reads the database: call it from a worker thread."""
    uid = auth.request_user(request)
    if uid is None:
        return None, False
    if demo.blocked(request.method, request.url.path) and demo.is_demo(uid):
        return uid, True
    auth.touch(uid)
    return uid, False


def _over_limit(request: Request, uid: int | None) -> bool:
    if auth.TRUST_LOCAL:
        return False
    shared = uid is None or demo.is_demo_known(uid)  # visitors of the demo share the account, not the limit
    who = f"ip {limits.network(auth.client_ip(request))}" if shared else f"user {uid}"
    return limits.exceeded(request.method, request.url.path, who, uid is not None)


@app.middleware("http")
async def access_control(request: Request, call_next):
    path = request.url.path
    public = path in ("/api/health", "/api/connector/events") or path.startswith("/api/auth")
    # In a thread: waiting here for the database would stop every other request, including those
    # that have to finish to free a connection.
    uid, demo_blocked = await run_in_threadpool(_identify, request) if path.startswith("/api/") and path != "/api/health" else (None, False)
    ltok = i18n.set_request_lang(i18n.parse_accept_language(request.headers.get("accept-language")))
    refused = None
    if path.startswith("/api/") and auth.foreign(request):
        refused = _refuse(403, _("This request comes from another site"))
    elif path.startswith("/api/") and path not in ("/api/health", "/api/connector/events") and _over_limit(request, uid):
        refused = _refuse(429, _("Too many requests. Wait a little and try again."), **{"Retry-After": "30"})
    elif path.startswith("/api/") and not public and uid is None:
        refused = _refuse(401, _("Please sign in"))
    elif demo_blocked:
        refused = _refuse(403, _("Not available in the demo"))
    if refused:
        i18n.reset_request_lang(ltok)
        return refused
    tok = tenancy.set_user(uid)
    try:
        resp = await call_next(request)
    finally:
        tenancy.reset_user(tok)
        i18n.reset_request_lang(ltok)
    if uid is not None and request.method != "GET" and resp.status_code < 400:
        await run_in_threadpool(intervals.nudge, uid, path)
    if path.startswith("/api/"):  # health data: no copies in shared caches or on disk
        resp.headers.setdefault("Cache-Control", "no-store")
    for k, v in SECURITY_HEADERS.items():
        resp.headers.setdefault(k, v)
    if auth.is_https(request):
        resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    return resp


# Reads are short bursts of CPU work. Python runs one at a time, and forty threads fighting for the turn
# finish half as many per second as a few do, so quick reads queue here. Requests that may wait for an
# outside service don't queue: one of those would hold back everybody else.
MAX_READS = 4
MAX_WAITING = 400  # beyond this an answer would come too late to be useful: say so at once
MAY_WAIT_OUTSIDE = ("/api/health", "/api/weather", "/api/race-calendar", "/api/activities/", "/api/races/", "/api/garmin",
                    "/api/intervals", "/api/weekly-review", "/api/readiness", "/api/account/export", "/api/auth/")


class Reads:
    def __init__(self) -> None:
        self.waiting = 0
        self.turn = asyncio.Semaphore(MAX_READS)


_reads = Reads()


@app.middleware("http")
async def queue_reads(request: Request, call_next):
    path = request.url.path
    if request.method != "GET" or not path.startswith("/api/") or (path.startswith(MAY_WAIT_OUTSIDE) and not _plain_readiness(request)):
        return await call_next(request)
    q = _reads
    if q.waiting >= MAX_WAITING:
        return JSONResponse({"detail": "busy"}, status_code=503, headers={**SECURITY_HEADERS, "Retry-After": "2"})
    q.waiting += 1
    try:
        await q.turn.acquire()
    finally:
        q.waiting -= 1
    try:
        return await call_next(request)
    finally:
        q.turn.release()


def _plain_readiness(request: Request) -> bool:
    return request.url.path == "/api/readiness" and "explain" not in request.query_params  # explain asks the AI


@app.api_route("/api/health", methods=["GET", "HEAD"])
async def health(deep: bool = False):
    """Liveness for Docker/Coolify. deep=1 (uptime monitor) also checks the database and that the
    background scheduler is still ticking; any problem answers 503."""
    # Answered without a worker thread: a busy server is not a dead one, and must not be taken out of service.
    return await run_in_threadpool(_deep_health) if deep else {"ok": True, "version": VERSION}


def _deep_health():
    from sqlalchemy import text

    from .db import engine

    problems = []
    try:
        with engine.connect() as c:
            c.execute(text("SELECT 1"))
    except Exception as e:  # noqa: BLE001
        log.error("health: database: %s", e)
        problems.append("db")  # anyone can read this page: the details go to the log
    st = scheduler.STATE
    if st["running"]:
        ref = st["last_tick"] or st.get("started")
        age = (dt.datetime.now() - dt.datetime.fromisoformat(ref)).total_seconds() if ref else 0
        if age > max(600, 10 * st.get("interval_s", 60)):
            problems.append(f"scheduler stalled ({int(age)} s without running)")
    if st.get("backup_error"):
        problems.append("backup")
    body = {"ok": not problems, "version": VERSION, "problems": problems, "scheduler": {k: st.get(k) for k in ("running", "last_tick", "last_backup")}}
    return body if not problems else JSONResponse(body, status_code=503)


def _me(uid: int | None) -> dict | None:
    u = auth.get_user(uid) if uid else None
    return {"id": u.id, "username": u.username, "name": u.name, "is_admin": u.is_admin, "lang": u.lang, "units": u.units, "is_demo": bool(u.is_demo),
            "chat": coach.chat_enabled()} if u else None


class LoginIn(BaseModel):
    username: str = ""
    password: str = ""
    pin: str = ""  # old clients


def _with_session(user, request: Request, body: dict) -> JSONResponse:
    resp = JSONResponse(body)
    resp.set_cookie(auth.COOKIE, auth.make_session(user), max_age=auth.SESSION_DAYS * 86400, httponly=True,
                    samesite="lax", secure=auth.is_https(request))
    return resp


@app.get("/api/auth")
def auth_status(request: Request):
    uid = auth.request_user(request)
    return {"authed": uid is not None, "local": auth.is_local(request), "user": _me(uid), "open_signup": auth.OPEN_SIGNUP,
            "demo": demo.enabled()}


@app.post("/api/auth/demo")
def auth_demo(request: Request):
    """Sign in to the shared demo account (only when OPENRUN_DEMO=1)."""
    if not demo.enabled():
        raise HTTPException(404)
    user = demo.demo_user()
    return _with_session(user, request, {"authed": True, "user": _me(user.id)})


@app.post("/api/auth")
def auth_login(body: LoginIn, request: Request):
    user, err = auth.login(request, body.username, body.password or body.pin)
    if not user:
        raise HTTPException(429 if err == auth.too_many_attempts() else 401, err)
    return _with_session(user, request, {"authed": True, "user": _me(user.id)})


@app.post("/api/account/sign-out-everywhere")
def account_sign_out_everywhere(request: Request):
    """Close the session on every device except this one."""
    uid = tenancy.current_user_id()
    return _with_session(auth.sign_out_everywhere(uid), request, {"ok": True})


@app.post("/api/auth/logout")
def auth_logout():
    resp = JSONResponse({"authed": False})
    resp.delete_cookie(auth.COOKIE)
    return resp


class RegisterIn(BaseModel):
    code: str = ""
    username: str
    name: str = ""
    password: str
    privacy: bool = False  # accepted the privacy notice


class ResetIn(BaseModel):
    code: str
    password: str


USERNAME_RE = re.compile(r"^[a-z0-9._-]{3,30}$")


@app.get("/api/auth/invite/{code}")
def invite_check(code: str, request: Request):
    inv, err = auth.check_invite(request, code)
    if not inv:
        raise HTTPException(404, err)
    return {"ok": True, "note": inv.note}


@app.post("/api/auth/register")
def auth_register(body: RegisterIn, request: Request):
    from sqlmodel import Session as _S

    from .db import Invite, User, engine

    inv = None
    if not body.privacy:
        raise HTTPException(400, _("Please accept the privacy notice"))
    if not auth.OPEN_SIGNUP or body.code:
        inv, err = auth.check_invite(request, body.code)
        if not inv:
            raise HTTPException(403, err)
    username = body.username.strip().lower()
    if not USERNAME_RE.match(username):
        raise HTTPException(400, _("Username: 3-30 characters (lowercase letters, digits, dot, hyphen)"))
    if problem := auth.password_problem(body.password, username):
        raise HTTPException(400, problem)
    if auth.find_user(username):
        raise HTTPException(409, _("That username already exists"))
    with _S(engine) as s:
        user = User(username=username, name=body.name.strip() or username, password_hash=auth.hash_password(body.password),
                    created_at=dt.datetime.now().isoformat(timespec="seconds"), lang=i18n.request_lang(),
                    privacy_accepted_at=dt.datetime.now().isoformat(timespec="seconds"))
        s.add(user)
        s.commit()
        s.refresh(user)
        i18n.forget_user(user.id)
        if inv:
            inv = s.get(Invite, inv.code)
            inv.used_by = user.id
            s.add(inv)
            s.commit()
        return _with_session(user, request, {"authed": True, "user": _me(user.id)})


@app.get("/api/auth/reset/{code}")
def reset_check(code: str, request: Request):
    inv, err = auth.check_invite(request, code, kind="reset")
    if not inv:
        raise HTTPException(404, err)
    u = auth.get_user(inv.reset_user)
    if not u:
        raise HTTPException(404, _("Invalid or expired link"))
    return {"ok": True, "username": u.username, "name": u.name}


@app.post("/api/auth/reset")
def reset_password(body: ResetIn, request: Request):
    """Set a new password with a one-time link created by an administrator (no email needed)."""
    from sqlmodel import Session as _S

    from .db import Invite, User, engine

    inv, err = auth.check_invite(request, body.code, kind="reset")
    if not inv:
        raise HTTPException(403, err)
    with _S(engine) as s:
        u = s.get(User, inv.reset_user)
        if not u:
            raise HTTPException(404, _("Invalid or expired link"))
        if problem := auth.password_problem(body.password, u.username):
            raise HTTPException(400, problem)
        auth.set_password(u, body.password)
        u.api_token_hash = None  # whoever had the old password may have made one
        s.add(u)
        row = s.get(Invite, inv.code)
        row.used_by = u.id
        s.add(row)
        s.commit()
        s.refresh(u)
        auth.tell_owner(u.id, _("Your password was changed with a reset link."))
        return _with_session(u, request, {"authed": True, "user": _me(u.id)})


# ---------------------------------------------------------------- account & users (admin)


def _require_admin() -> None:
    u = auth.get_user(tenancy.current_user_id())
    if not u or not u.is_admin:
        raise HTTPException(403, _("Administrators only"))


class AccountIn(BaseModel):
    name: str | None = None
    lang: str | None = None
    units: Literal["metric", "imperial"] | None = None
    current_password: str | None = None
    new_password: str | None = None


@app.get("/api/account")
def account_get(s: Session = DB):
    from .db import User
    has_token = bool(s.get(User, tenancy.current_user_id()).api_token_hash)
    return {**_me(tenancy.current_user_id()), "ai": S.ai_usage(s), "has_token": has_token}


@app.post("/api/account/token")
def account_token_new():
    """Personal API token for the MCP server (Claude Desktop, Gemini CLI…). Shown once."""
    uid = tenancy.current_user_id()
    token = auth.new_personal_token(uid)
    auth.tell_owner(uid, _("A new personal token was created: it gives access to your data."))
    return {"token": token}


@app.delete("/api/account/token")
def account_token_revoke():
    auth.revoke_personal_token(tenancy.current_user_id())
    return {"ok": True}


@app.put("/api/account")
def account_put(body: AccountIn, request: Request):
    from sqlmodel import Session as _S

    from .db import User, engine

    uid = tenancy.current_user_id()
    with _S(engine) as s:
        u = s.get(User, uid)
        if u.is_demo and (body.name is not None or body.new_password):
            raise HTTPException(403, _("Not available in the demo"))
        if body.name is not None:
            u.name = body.name.strip()[:60] or u.username
        if body.lang is not None:
            if body.lang not in i18n.LANGS:
                raise HTTPException(400, _("Unsupported language"))
            u.lang = body.lang
            i18n.forget_user(uid)
        if body.units is not None:
            u.units = body.units
            i18n.forget_user(uid)
        if body.new_password:
            if u.password_hash and not auth.verify_password(body.current_password or "", u.password_hash):
                raise HTTPException(400, _("The current password is not correct"))
            if problem := auth.password_problem(body.new_password, u.username):
                raise HTTPException(400, problem)
            auth.set_password(u, body.new_password)
        s.add(u)
        s.commit()
        s.refresh(u)
        if body.new_password:
            auth.tell_owner(uid, _("Your password was changed."))
        # a new password invalidates old sessions: hand this device a fresh one
        return _with_session(u, request, _me(uid)) if body.new_password else _me(uid)


@app.get("/api/account/export")
def account_export(s: Session = DB):
    import json

    from fastapi.responses import Response

    data = S.export_user(s, tenancy.current_user_id())
    name = f"openrun-{data['account']['username']}-{dt.date.today().isoformat()}.json"
    return Response(json.dumps(data, ensure_ascii=False, indent=1, default=str), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


class DeleteAccountIn(BaseModel):
    password: str = ""


@app.post("/api/account/delete")
def account_delete(body: DeleteAccountIn):
    """Delete my account and all my data. Administrators can't (they own the server)."""
    uid = tenancy.current_user_id()
    u = auth.get_user(uid)
    if u.is_admin or u.is_demo:
        raise HTTPException(403, _("This account can't be deleted from here"))
    if not auth.verify_password(body.password, u.password_hash):
        raise HTTPException(400, _("The current password is not correct"))
    S.delete_user(uid)
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(auth.COOKIE)
    return resp


@app.get("/api/users")
def users_list():
    from sqlalchemy import func
    from sqlmodel import Session as _S
    from sqlmodel import select

    from .db import Activity, Invite, Meta, User, engine

    _require_admin()
    with _S(engine) as s:
        users = s.exec(select(User).order_by(User.id)).all()
        counts = dict(s.exec(select(Activity.user_id, func.count()).group_by(Activity.user_id).execution_options(all_users=True)).all())
        now = dt.datetime.now().isoformat(timespec="seconds")
        invites = [i.model_dump() for i in s.exec(select(Invite).order_by(Invite.created_at.desc())).all()
                   if not i.used_by and i.expires_at > now and i.reset_user is None]
        syncs = {m.user_id: m.value.get("synced_at") for m in
                 s.exec(select(Meta).where(Meta.key == "garmin_metrics").execution_options(all_users=True)).all()}
        today = dt.date.today().isoformat()
        used = {m.user_id: m.value.get("count", 0) for m in s.exec(select(Meta).where(Meta.key == "ai_usage").execution_options(all_users=True)).all()
                if m.value.get("date") == today}
        return {"users": [{**_me(u.id), "created_at": u.created_at, "activities": counts.get(u.id, 0),
                           "last_seen_at": u.last_seen_at, "garmin": garmin.in_use(u.id),
                           "garmin_synced_at": syncs.get(u.id),
                           "ai_today": used.get(u.id, 0), "ai_limit": S.ai_limit(u.id), "ai_limit_custom": u.ai_daily_limit is not None}
                          for u in users],
                "invites": invites, "ai_default_limit": S.AI_DEFAULT_LIMIT,
                "backup": {"last": scheduler.STATE.get("last_backup"), "offsite": offsite.enabled(),
                           "last_offsite": scheduler.STATE.get("last_offsite"), "error": scheduler.STATE.get("backup_error")}}


class UserLimitIn(BaseModel):
    ai_daily_limit: int | None = None  # None = default


@app.put("/api/users/{uid}/limits")
def user_limits(uid: int, body: UserLimitIn):
    from sqlmodel import Session as _S

    from .db import User, engine

    _require_admin()
    with _S(engine) as s:
        u = s.get(User, uid)
        if not u:
            raise HTTPException(404, _("User does not exist"))
        u.ai_daily_limit = None if body.ai_daily_limit is None else max(0, min(body.ai_daily_limit, 1000))
        s.add(u)
        s.commit()
    return {"ok": True, "ai_limit": S.ai_limit(uid)}


class InviteIn(BaseModel):
    note: str | None = None
    days: int = 14


@app.post("/api/users/invites")
def invite_create(body: InviteIn):
    import secrets

    from sqlmodel import Session as _S

    from .db import Invite, engine

    _require_admin()
    now = dt.datetime.now()
    inv = Invite(code=secrets.token_urlsafe(12), created_by=tenancy.current_user_id(), note=(body.note or "")[:80] or None,
                 created_at=now.isoformat(timespec="seconds"),
                 expires_at=(now + dt.timedelta(days=max(1, min(body.days, 60)))).isoformat(timespec="seconds"))
    with _S(engine) as s:
        s.add(inv)
        s.commit()
        s.refresh(inv)
        return inv.model_dump()


@app.post("/api/users/{uid}/reset-link")
def user_reset_link(uid: int):
    """One-time link (valid 3 days) to set a new password; the admin sends it to the user."""
    import secrets

    from sqlmodel import Session as _S
    from sqlmodel import select

    from .db import Invite, User, engine

    _require_admin()
    now = dt.datetime.now()
    with _S(engine) as s:
        u = s.get(User, uid)
        if not u or u.is_demo:
            raise HTTPException(404, _("User does not exist"))
        for old in s.exec(select(Invite).where(Invite.reset_user == uid, Invite.used_by.is_(None))).all():
            s.delete(old)
        inv = Invite(code=secrets.token_urlsafe(16), created_by=tenancy.current_user_id(), reset_user=uid,
                     created_at=now.isoformat(timespec="seconds"),
                     expires_at=(now + dt.timedelta(days=3)).isoformat(timespec="seconds"))
        s.add(inv)
        s.commit()
        s.refresh(inv)
        return inv.model_dump()


@app.delete("/api/users/invites/{code}")
def invite_delete(code: str):
    from sqlmodel import Session as _S

    from .db import Invite, engine

    _require_admin()
    with _S(engine) as s:
        inv = s.get(Invite, code)
        if inv:
            s.delete(inv)
            s.commit()
    return {"ok": True}


@app.delete("/api/users/{uid}")
def user_delete(uid: int):
    _require_admin()
    if uid == tenancy.current_user_id():
        raise HTTPException(400, _("You can't delete your own account"))
    S.delete_user(uid)
    return {"ok": True}


@app.get("/api/network")
def network_info(request: Request):
    """LAN URLs to open OpenRun from the phone (only meaningful when bound to 0.0.0.0)."""
    import socket

    ips = set()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 80))  # TEST-NET, nothing is sent
            ips.add(sock.getsockname()[0])
    except OSError:
        pass
    host = os.getenv("OPENRUN_HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8000"))
    public_url = os.getenv("OPENRUN_PUBLIC_URL", "")
    return {"lan_enabled": host not in ("127.0.0.1", "localhost") and not public_url, "pin_enabled": bool(auth.PASSWORD),
            "urls": [public_url] if public_url else [f"http://{ip}:{port}" for ip in sorted(ips)],
            "public": bool(public_url), "local": auth.is_local(request)}


# ---------------------------------------------------------------- settings, daily routine, analysis, heat


class SettingsIn(BaseModel):
    auto_sync: bool | None = None
    sync_time: str | None = None
    auto_adapt: bool | None = None
    auto_push: bool | None = None
    auto_pace: bool | None = None
    run_hour: int | None = None
    lat: float | None = None
    lon: float | None = None
    notify_morning: bool | None = None
    notify_analysis: bool | None = None
    notify_weekly: bool | None = None
    tour_seen: bool | None = None
    news_seen: str | None = Field(None, max_length=40)
    ai_consent: bool | None = None


@app.get("/api/settings")
def settings_get(s: Session = DB):
    return S.get_settings(s)


@app.get("/api/news")
def news_get(s: Session = DB):
    return S.news(s)


@app.put("/api/settings")
def settings_put(body: SettingsIn, s: Session = DB):
    d = body.model_dump(exclude_unset=True)
    if "sync_time" in d and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", d["sync_time"] or ""):
        raise HTTPException(400, _("Invalid time (HH:MM)"))
    if "run_hour" in d and not 0 <= (d["run_hour"] or 0) <= 23:
        raise HTTPException(400, _("Invalid time"))
    return S.update_settings(s, **d)


@app.post("/api/daily/run")
def daily_run(s: Session = DB):
    return S.daily_routine(s, force=True)


@app.get("/api/daily/log")
def daily_log(s: Session = DB):
    return S.meta_get(s, "daily_log")


# ---------------------------------------------------------------- push notifications


@app.get("/api/push")
def push_info():
    from . import push
    try:
        key = push.public_key()
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, _("Notifications unavailable: {e}", e=e)) from e
    return {"public_key": key, "devices": push.count(tenancy.current_user_id())}


class PushSubIn(BaseModel):
    endpoint: str
    keys: dict[str, str] = {}


@app.post("/api/push/subscribe")
def push_subscribe(body: PushSubIn):
    from . import push
    try:
        push.subscribe(tenancy.current_user_id(), body.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {"ok": True, "devices": push.count(tenancy.current_user_id())}


@app.post("/api/push/unsubscribe")
def push_unsubscribe(body: PushSubIn):
    from . import push
    push.unsubscribe(tenancy.current_user_id(), body.endpoint)
    return {"ok": True, "devices": push.count(tenancy.current_user_id())}


@app.post("/api/push/test")
def push_test(s: Session = DB):
    msg = S.today_message(s) or ("OpenRun", _("Notifications work. I'll let you know about your workout, your analyses and the weekly summary."))
    n = S.notify(s, None, msg[0], msg[1], "/#hoy", "test")
    if not n:
        raise HTTPException(400, _("No device is subscribed or the notification service rejected it"))
    return {"sent": n}


@app.get("/api/weekly-review")
def weekly_review_get(week: str | None = None, s: Session = DB):
    return S.weekly_review(s, week)


@app.post("/api/weekly-review")
def weekly_review_regen(week: str | None = None, s: Session = DB):
    return S.weekly_review(s, week, regenerate=True)


@app.get("/api/weekly-reviews")
def weekly_reviews(s: Session = DB):
    return S.list_reviews(s)


@app.get("/api/routines")
def routines():
    from .training import strength
    return {"warmup": strength.localized(strength.WARMUP), "mobility": strength.localized(strength.MOBILITY)}


@app.get("/api/activities/{aid}/detail")
def activity_detail(aid: int, refresh: bool = False, s: Session = DB):
    try:
        return S.activity_detail(s, aid, refresh)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e
    except Exception as e:  # noqa: BLE001 - Garmin down / not connected: say so
        raise HTTPException(502, _("Could not download the Garmin data: {e}", e=e)) from e


@app.get("/api/activities/{aid}/analysis")
def activity_analysis(aid: int, refresh: bool = False, s: Session = DB):
    from .db import Activity

    act = s.get(Activity, aid)
    if not act:
        raise HTTPException(404)
    old = act.data.get("analysis")
    if old and not refresh and not S.analysis_outdated(act):
        return old
    try:
        res = S.analyze_activity(s, act)
    except Exception as e:  # noqa: BLE001
        if old and not refresh:  # Garmin not reachable: better the stored one than nothing
            return old
        raise HTTPException(502, _("Could not read the Garmin laps: {e}", e=e)) from e
    if res is None:
        raise HTTPException(400, _("Lap analysis is only available for Garmin activities"))
    return res


@app.get("/api/pace-insights")
def pace_insights_get(s: Session = DB):
    return {**S.pace_insights(s, apply=False), "auto": S.get_settings(s)["auto_pace"]}


@app.post("/api/pace-insights/apply")
def pace_insights_apply(s: Session = DB):
    return S.pace_insights(s, apply=True)


@app.get("/api/weather")
def weather(date: str | None = None, s: Session = DB):
    try:
        return S.weather_for(s, date or dt.date.today().isoformat()) or {"available": False}
    except Exception as e:  # noqa: BLE001
        return {"available": False, "error": str(e)}


# ---------------------------------------------------------------- athlete


class AthleteIn(BaseModel):
    weight_kg: float | None = None
    name: str | None = None
    sex: str | None = None
    age: int | None = None
    max_hr: int | None = None
    rest_hr: int | None = None
    lthr: int | None = None
    weekly_km: float | None = None


@app.get("/api/athlete")
def get_athlete(s: Session = DB):
    return S.athlete_profile(s)


@app.put("/api/athlete")
def put_athlete(body: AthleteIn, s: Session = DB):
    return S.update_athlete(s, **body.model_dump())


class RaceIn(BaseModel):
    distance: str
    time: str
    recalibrate: bool = True


@app.post("/api/athlete/race-result")
def race_result(body: RaceIn, s: Session = DB):
    if body.distance not in RACE_DISTANCES_M:
        raise HTTPException(400, _("invalid distance"))
    dist = RACE_DISTANCES_M[body.distance]
    v = vdot_from_race(dist, _val(lambda: parse_time(body.time, dist)))
    if body.recalibrate:
        return S.recalibrate_paces(s, v, f"race {body.distance} {body.time}")
    return S.set_race_result(s, body.distance, body.time)


@app.get("/api/vdot")
def calc_vdot(distance: str, time: str):
    if distance not in RACE_DISTANCES_M:
        raise HTTPException(400, _("invalid distance"))
    dist = RACE_DISTANCES_M[distance]
    v = vdot_from_race(dist, _val(lambda: parse_time(time, dist)))
    return {"vdot": round(v, 1), "paces": training_paces(v).as_dict(), "predictions": race_predictions(v)}


@app.get("/api/fitness-estimate")
def fitness_estimate(s: Session = DB):
    return S.fitness_estimate(s)


# ---------------------------------------------------------------- plan


class PlanIn(BaseModel):
    goal: str
    start_date: str | None = None
    race_date: str | None = None
    weeks: int | None = None
    days_per_week: int = Field(4, ge=1, le=7)
    run_days: list[int] | None = Field(None, min_length=1, max_length=7)
    long_run_day: int = Field(6, ge=0, le=6)
    max_weekly_km: float | None = Field(None, gt=0, le=300)
    hills: bool = True
    strength_days: list[int] | None = Field(None, max_length=3)
    cross_days: list[int] | None = Field(None, max_length=4)
    cross_sport: Literal["bike", "elliptical", "swim", "aqua"] = "bike"
    recovery_from: Literal["5k", "10k", "half", "marathon"] | None = None
    current_weekly_km: float = 20
    longest_recent_run_km: float = 10
    level: str = "intermediate"
    effort: Literal["easy", "medium", "demanding"] = "medium"
    recent_race_distance: str | None = None
    recent_race_time: str | None = None
    goal_time: str | None = None
    include_strength: bool = False
    name: str | None = None

    @field_validator("run_days", "strength_days", "cross_days")
    @classmethod
    def _weekdays(cls, v: list[int] | None) -> list[int] | None:
        if v is not None and any(d < 0 or d > 6 for d in v):
            raise ValueError("weekdays are 0 (Monday) .. 6 (Sunday)")
        return sorted(set(v)) if v is not None else None


@app.get("/api/plan/next")
def next_plan(s: Session = DB):
    return S.next_plan(s)


@app.post("/api/plan")
def create_plan(body: PlanIn, s: Session = DB):
    try:
        return S.create_plan(s, body.model_dump(exclude_none=True))
    except (ValueError, KeyError) as e:
        raise HTTPException(400, str(e)) from e


@app.get("/api/plan")
def get_plan(s: Session = DB):
    return S.plan_overview(s)


@app.get("/api/workouts")
def workouts(start: str, end: str, s: Session = DB):
    return S.list_workouts(s, start, end)


@app.get("/api/workouts/{wid}/garmin-json")
def workout_garmin_json(wid: int, s: Session = DB):
    from .db import PlannedWorkout
    pw = s.get(PlannedWorkout, wid)
    if not pw:
        raise HTTPException(404)
    return workout_to_garmin({**pw.data, "date": pw.date})


class ExtraIn(BaseModel):
    date: str
    km: float | None = None


@app.post("/api/workouts/extra")
def add_extra(body: ExtraIn, s: Session = DB):
    return S.add_extra_run(s, body.date, body.km)


class MoveIn(BaseModel):
    date: str
    swap: bool = False


@app.post("/api/workouts/{wid}/move")
def move(wid: int, body: MoveIn, s: Session = DB):
    try:
        return S.move_workout(s, wid, body.date, body.swap)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.get("/api/workouts/{wid}/alternatives")
def workout_alternatives(wid: int, effort: Literal["easy", "medium", "demanding"] = "medium", s: Session = DB):
    try:
        return S.workout_alternatives(s, wid, effort)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e


class SwapIn(BaseModel):
    key: str
    effort: Literal["easy", "medium", "demanding"] = "medium"


@app.post("/api/workouts/{wid}/swap")
def workout_swap(wid: int, body: SwapIn, s: Session = DB):
    try:
        return S.swap_workout(s, wid, body.key, body.effort)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.post("/api/workouts/{wid}/done")
def mark_done(wid: int, s: Session = DB):
    """Manual completion (strength / mobility sessions have no GPS activity to match)."""
    from .db import PlannedWorkout
    pw = s.get(PlannedWorkout, wid)
    if not pw:
        raise HTTPException(404)
    pw.status = "planned" if pw.status == "done" else "done"
    s.add(pw)
    s.commit()
    return S.workout_dict(pw)


class CrossIn(BaseModel):
    sport: Literal["bike", "elliptical", "swim", "aqua"] | None  # null: back to the run


@app.post("/api/workouts/{wid}/cross")
def cross_workout(wid: int, body: CrossIn, s: Session = DB):
    try:
        return S.cross_workout(s, wid, body.sport)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.post("/api/workouts/{wid}/skip")
def skip(wid: int, s: Session = DB):
    from .db import PlannedWorkout
    pw = s.get(PlannedWorkout, wid)
    if not pw:
        raise HTTPException(404)
    pw.status = "skipped"
    s.add(pw)
    s.commit()
    S._resync_garmin(s, [pw])  # off the watch too
    return S.workout_dict(pw)


@app.delete("/api/workouts/{wid}")
def delete(wid: int, s: Session = DB):
    S.delete_workout(s, wid)
    return {"ok": True}


class FeelIn(BaseModel):
    days: int = 3
    mode: str = "reduce"


@app.post("/api/not-feeling-100")
def not_feeling(body: FeelIn, s: Session = DB):
    return S.not_feeling_well(s, body.days, body.mode)


@app.post("/api/adapt-today")
def adapt_today(s: Session = DB):
    return S.adapt_today(s)


@app.get("/api/onboarding")
def onboarding(s: Session = DB):
    return S.onboarding_state(s)


@app.post("/api/onboarding/done")
def onboarding_done(s: Session = DB):
    return S.onboarding_done(s)


@app.get("/api/replan")
def replan_check(s: Session = DB):
    return S.replan_check(s)


class ReplanIn(BaseModel):
    workout_id: int
    accept: bool


@app.post("/api/replan")
def replan_apply(body: ReplanIn, s: Session = DB):
    try:
        return S.replan_apply(s, body.workout_id, body.accept)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


class BreakIn(BaseModel):
    days: int = Field(ge=1, le=120)
    reason: str = "other"  # illness | injury | travel | other


@app.post("/api/replan/break")
def replan_break(body: BreakIn, s: Session = DB):
    return S.report_break(s, body.days, body.reason)


@app.get("/api/readiness")
def readiness_view(explain: bool = False, s: Session = DB):
    return S.readiness_view(s, explain)


class CheckinIn(BaseModel):
    feel: int | None = Field(None, ge=1, le=5)
    legs: int | None = Field(None, ge=1, le=5)
    sick: bool = False
    note: str | None = None


@app.post("/api/readiness/checkin")
def readiness_checkin(body: CheckinIn, s: Session = DB):
    return S.save_checkin(s, body.feel, body.legs, body.sick, body.note)


class AcceptIn(BaseModel):
    accept: bool


class EffortIn(BaseModel):
    rpe: int | None = Field(None, ge=1, le=10)


@app.get("/api/effort")
def effort_view(s: Session = DB):
    return S.effort_view(s)


@app.post("/api/activities/{aid}/effort")
def save_effort(aid: int, body: EffortIn, s: Session = DB):
    try:
        return S.save_effort(s, aid, body.rpe)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e


@app.post("/api/effort/proposal")
def effort_proposal(body: AcceptIn, s: Session = DB):
    return S.answer_effort(s, body.accept)


class PainIn(BaseModel):
    area: Literal["foot", "ankle", "achilles", "calf", "shin", "knee", "hamstring", "quad", "hip", "back", "other"]
    level: int = Field(ge=0, le=10)
    limp: bool = False
    cross: Literal["bike", "elliptical", "swim", "aqua"] | None = None  # what to do instead while not running


@app.get("/api/pain")
def pain_view(s: Session = DB):
    return S.pain_view(s)


@app.post("/api/pain")
def report_pain(body: PainIn, s: Session = DB):
    return S.report_pain(s, body.area, body.level, body.limp, body.cross)


@app.post("/api/readiness/proposal")
def readiness_proposal(body: AcceptIn, s: Session = DB):
    return S.apply_readiness(s, body.accept)


# ---------------------------------------------------------------- garmin


class GarminLogin(BaseModel):
    email: str
    password: str
    consent: bool = False  # agreed to read data from Garmin and send workouts there


class MfaIn(BaseModel):
    code: str


@app.get("/api/garmin/status")
def garmin_status(retry: bool = False, s: Session = DB):
    # connector: this server connects through Garmin's own page (docs/connectors.md)
    return {**garmin.status(retry), **({"connector": True} if connector.enabled() else {}), "last_sync": S.meta_get(s, "garmin_metrics").get("synced_at")}


class GarminLink(BaseModel):
    consent: bool = False


@app.post("/api/garmin/link")
def garmin_link(body: GarminLink, s: Session = DB):
    if not connector.enabled():
        raise HTTPException(404)
    if not body.consent:
        raise HTTPException(400, _("Please accept the exchange of data with Garmin"))
    S.meta_set(s, "garmin_consent", {"at": dt.datetime.now().isoformat(timespec="seconds")})
    try:
        return {"url": garmin.connector(tenancy.current_user_id()).link()}
    except connector.ConnectorError as e:
        raise HTTPException(502, str(e)) from e


class GarminTicket(BaseModel):
    ticket: str = Field(min_length=10, max_length=200)


@app.post("/api/garmin/confirm")
def garmin_confirm(body: GarminTicket, tasks: BackgroundTasks):
    if not connector.enabled():
        raise HTTPException(404)
    uid = tenancy.current_user_id()
    try:
        res = garmin.connector(uid).confirm(body.ticket)
    except connector.ConnectorError as e:
        raise HTTPException(400, str(e)) from e
    tasks.add_task(_as_user, uid, S.connector_connected)
    return res


def _as_user(uid: int, fn, *args) -> None:
    from .db import engine

    with tenancy.as_user(uid), Session(engine) as s:
        fn(s, *args)


class ConnectorEvent(BaseModel):
    user: str = Field(max_length=64)
    event: dict[str, Any]


@app.post("/api/connector/events")
def connector_events(body: ConnectorEvent, request: Request):
    """Data from the connector service, which signs in with the shared key. See docs/connectors.md for the answers."""
    if not connector.authorized(request.headers.get("authorization", "")):
        raise HTTPException(401)
    uid = connector.user_of(body.user, garmin.folder)
    if uid is None:
        raise HTTPException(410, "unknown user")
    try:
        _as_user(uid, S.connector_event, body.event)
    except (KeyError, TypeError, ValueError) as e:
        raise HTTPException(422, "invalid event") from e
    return {"ok": True}


@app.post("/api/garmin/login")
def garmin_login(body: GarminLogin, s: Session = DB):
    if connector.enabled():
        raise HTTPException(400, _("Use Connect with Garmin: this server doesn't ask for your Garmin password."))
    if not body.consent:
        raise HTTPException(400, _("Please accept the exchange of data with Garmin"))
    S.meta_set(s, "garmin_consent", {"at": dt.datetime.now().isoformat(timespec="seconds")})
    try:
        return garmin.login(body.email, body.password)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, auth_error_message(e)) from e


@app.post("/api/garmin/mfa")
def garmin_mfa(body: MfaIn):
    try:
        return garmin.submit_mfa(body.code)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, auth_error_message(e)) from e


@app.post("/api/garmin/logout")
def garmin_logout():
    try:
        garmin.logout()
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, auth_error_message(e)) from e
    return {"ok": True}


class IntervalsKey(BaseModel):
    key: str = Field(min_length=8, max_length=200)


@app.get("/api/intervals")
def intervals_status():
    return intervals.status()


@app.post("/api/intervals")
def intervals_connect(body: IntervalsKey, s: Session = DB):
    try:
        intervals.connect(body.key)
        intervals.sync(s)
    except intervals.IntervalsError as e:
        raise HTTPException(400, str(e)) from e
    return intervals.status()


@app.post("/api/intervals/sync")
def intervals_sync(s: Session = DB):
    try:
        return intervals.sync(s) | intervals.status()
    except intervals.IntervalsError as e:
        raise HTTPException(502, str(e)) from e


@app.delete("/api/intervals")
def intervals_disconnect():
    intervals.leave()
    return intervals.status()


@app.post("/api/garmin/sync")
def garmin_sync(days: int = 14, full: bool = False, s: Session = DB):
    try:
        return S.sync_garmin(s, days, full)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, _("Sync failed: {e}", e=e)) from e


class PushIn(BaseModel):
    ids: list[int] | None = None
    days: int = 7


@app.post("/api/garmin/push")
def garmin_push(body: PushIn, s: Session = DB):
    return S.push_to_garmin(s, body.ids) if body.ids else S.push_upcoming(s, body.days)


# ---------------------------------------------------------------- wellness / helio strap


@app.post("/api/wellness/import")
def wellness_import(file: UploadFile = File(...), s: Session = DB):
    rows = _val(lambda: zepp.parse_upload(file.filename or "", file.file.read()))
    for r in rows:
        S.upsert_wellness(s, r)
    return {"imported_days": len(rows), "sample": rows[-3:]}


class HrvReading(BaseModel):
    rr_ms: list[float]
    date: str | None = None
    avg_hr: float | None = None


@app.post("/api/wellness/hrv-reading")
def hrv_reading(body: HrvReading, s: Session = DB):
    """Morning HRV check from the Helio Strap's RR intervals (Web Bluetooth)."""
    value = load.rmssd(body.rr_ms)
    if value is None:
        raise HTTPException(400, _("Reading too short or noisy: repeat for 2-3 min lying still."))
    row: dict[str, Any] = {"date": body.date or dt.date.today().isoformat(), "source": "ble", "hrv_rmssd": round(value, 1)}
    if body.avg_hr:
        row["rest_hr"] = round(body.avg_hr)
    S.upsert_wellness(s, row)
    return {"rmssd": round(value, 1), "ln_rmssd": round(__import__("math").log(value), 2), "readiness": S.readiness_today(s)}


@app.get("/api/wellness")
def wellness(days: int = 60, s: Session = DB):
    return {"rows": S.wellness_rows(s, days), "readiness": S.readiness_today(s)}


@app.get("/api/load")
def training_load(days: int = 90, s: Session = DB):
    return S.training_load(s, days)


@app.get("/api/activities")
def activities(days: int = 28, s: Session = DB):
    return S.recent_activities(s, days)


# ---------------------------------------------------------------- AI coach


class ChatIn(BaseModel):
    message: str


@app.post("/api/chat")
def chat(body: ChatIn, s: Session = DB):
    if not S.ai_allowed(s, "chat"):
        return {"reply": S.ai_denied_message(s), "tools": [], "error": True}
    return coach.chat(s, body.message)


@app.post("/api/chat/stream")
def chat_stream(body: ChatIn):
    """Server-sent events: text deltas, tool calls and a final 'done' (the coach answers live)."""
    import json as _json

    from fastapi.responses import StreamingResponse

    from .db import engine

    def events():
        with Session(engine) as s:
            try:
                if not S.ai_allowed(s, "chat"):
                    gen = iter([{"type": "done", "reply": S.ai_denied_message(s), "tools": [], "error": True}])
                elif coach.provider() == "anthropic":
                    gen = iter([{"type": "done", **coach.chat(s, body.message)}])
                else:
                    gen = coach.chat_events(s, body.message)
                for ev in gen:
                    yield f"data: {_json.dumps(ev, ensure_ascii=False, default=str)}\n\n"
            except Exception as e:  # noqa: BLE001 - surface errors in the chat instead of a broken stream
                yield f"data: {_json.dumps({'type': 'done', 'reply': f'Error: {e}', 'tools': [], 'error': True})}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/chat")
def chat_history(s: Session = DB):
    return coach.visible_history(s)


@app.delete("/api/chat")
def chat_reset(s: Session = DB):
    coach.reset(s)
    return {"ok": True}


# ---------------------------------------------------------------- static frontend (production build)

# ---------------------------------------------------------------- records, predictions, races


@app.get("/api/coach/info")
def coach_info(s: Session = DB):
    import sys
    backend = Path(__file__).resolve().parents[1]
    public_url = os.getenv("OPENRUN_PUBLIC_URL", "")
    # Ready-to-paste MCP config for Claude Desktop / Gemini CLI. On a server, the MCP process runs on
    # the user's computer (a Docker image built there or a local clone) and talks to this server
    # with the user's personal API token.
    # There is no public image: without OPENRUN_IMAGE, the user builds it first with `build`.
    image = os.getenv("OPENRUN_IMAGE")
    build = None if image else "docker build -t openrun:local https://github.com/mandel2000/openrun.git"
    mcp = ({"remote": True, "url": public_url, "image": image or "openrun:local", "build": build} if public_url
           else {"remote": False, "command": sys.executable, "args": ["-m", "app.mcp_server"], "cwd": str(backend)})
    return {**coach.provider_info(), "mcp": mcp, "demo": demo.is_demo(tenancy.current_user_id()),
            "chat": coach.chat_enabled(), "consent_needed": S.ai_consent_missing(s), "sends_to": legal.ai_name()}


class ToolIn(BaseModel):
    args: dict[str, Any] = {}


@app.post("/api/tools/{name}")
def run_tool(name: str, body: ToolIn, s: Session = DB):
    """Coach tools over HTTP (used by the local MCP server when OpenRun runs on a server)."""
    if name not in {t["name"] for t in coach.TOOLS}:
        raise HTTPException(404, "unknown tool")
    try:
        return {"ok": True, "result": coach.run_tool(s, name, body.args)}
    except Exception as e:  # noqa: BLE001 - report to the model like the in-app coach does
        return {"ok": False, "error": str(e)}


class RecalIn(BaseModel):
    vdot: float
    source: str


@app.post("/api/athlete/recalibrate")
def recalibrate(body: RecalIn, s: Session = DB):
    if not 20 <= body.vdot <= 85:
        raise HTTPException(400, _("VDOT out of range"))
    return S.recalibrate_paces(s, body.vdot, body.source)


@app.post("/api/import/history")
def import_history(files: list[UploadFile] = File(...)):
    """Strava bulk export (.zip), Garmin export (.zip) or loose .fit/.gpx/.tcx(.gz) files.
    Uploads are spooled to temp files (exports can be GBs) and processed in the background."""
    import shutil
    import tempfile

    if S.import_running():
        raise HTTPException(409, _("An import is already running. Wait until it finishes."))
    saved: list[tuple[str, str]] = []
    for f in files:
        name = f.filename or "upload"
        if not re.search(r"\.(zip|fit|gpx|tcx)(\.gz)?$", name, re.I):
            raise HTTPException(400, _("Unsupported format: {name}", name=name))
        fd, path = tempfile.mkstemp(prefix="openrun-import-", suffix="-" + Path(name).name)
        with open(fd, "wb") as out:
            shutil.copyfileobj(f.file, out, 1024 * 1024)
        saved.append((name, path))
    return {"job": S.start_import_job(saved, [p for _, p in saved])}


@app.get("/api/import/history/{job_id}")
def import_status(job_id: str):
    job = S.IMPORT_JOBS.get(job_id)
    if not job or job.get("user_id") != tenancy.current_user_id():
        raise HTTPException(404, _("import not found"))
    return job


@app.get("/api/records")
def records(s: Session = DB):
    return S.personal_records(s)


@app.get("/api/predictions")
def predictions(s: Session = DB):
    return S.race_time_predictions(s)


class RaceEntryIn(BaseModel):
    name: str | None = None
    date: str | None = None
    distance_m: float | None = None
    priority: str | None = None
    location: str | None = None
    url: str | None = None
    source: str | None = None
    external_id: str | None = None
    goal_time: str | None = None
    result_time: str | None = None
    notes: str | None = None


def _race_fields(body: RaceEntryIn, distance_m: float | None = None) -> dict:
    d = body.model_dump(exclude_none=True)
    dist = d.get("distance_m") or distance_m
    if "goal_time" in d:
        d["goal_time_s"] = _val(lambda: parse_time(d.pop("goal_time"), dist))
    if "result_time" in d:
        d["result_time_s"] = _val(lambda: parse_time(d.pop("result_time"), dist))
    return d


def _race_distance(s: Session, rid: int) -> float | None:
    from .db import Race

    r = s.get(Race, rid)
    return r.distance_m if r else None


@app.get("/api/races")
def races(s: Session = DB):
    return S.list_races(s)


@app.post("/api/races")
def race_add(body: RaceEntryIn, s: Session = DB):
    d = _race_fields(body)
    if not d.get("name") or not d.get("date"):
        raise HTTPException(400, _("name and date are required"))
    try:
        return S.add_race(s, d.pop("name"), d.pop("date"), d.pop("distance_m", None), d.pop("priority", "B"), **d)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.put("/api/races/{rid}")
def race_update(rid: int, body: RaceEntryIn, s: Session = DB):
    fields = _race_fields(body, _race_distance(s, rid))
    try:
        return S.update_race(s, rid, **fields)
    except ValueError as e:
        raise HTTPException(404, str(e)) from e


@app.delete("/api/races/{rid}")
def race_delete(rid: int, s: Session = DB):
    S.delete_race(s, rid)
    return {"ok": True}


class StrategyIn(BaseModel):
    mode: str | None = None
    target: str | None = None  # "1:32:00"
    start_time: str | None = None  # "10:30"


def _val(fn):
    try:
        return fn()
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.get("/api/races/{rid}/strategy")
def race_strategy(rid: int, mode: str | None = None, s: Session = DB):
    return _val(lambda: S.race_strategy(s, rid, mode))


@app.put("/api/races/{rid}/strategy")
def race_strategy_save(rid: int, body: StrategyIn, s: Session = DB):
    if body.start_time and not re.match(r"^\d{1,2}:\d{2}$", body.start_time):
        raise HTTPException(400, _("Start time: HH:MM format"))
    return _val(lambda: S.save_race_strategy(s, rid, body.mode, parse_time(body.target, _race_distance(s, rid)) if body.target else None,
                                             body.start_time.zfill(5) if body.start_time else None))


@app.post("/api/races/{rid}/course")
def race_course_upload(rid: int, file: UploadFile = File(...), s: Session = DB):
    content = file.file.read(MAX_COURSE + 1)
    if len(content) > MAX_COURSE:
        raise HTTPException(413, _("File too large (max. 8 MB)"))
    return _val(lambda: S.set_race_course(s, rid, file.filename or "recorrido.gpx", _unzip_track(content)))


MAX_COURSE = 8_000_000


class CourseUrlIn(BaseModel):
    url: str


def _unzip_track(content: bytes) -> bytes:
    if content[:2] == b"PK":  # organisers often ship the GPX zipped
        with safe_files.open_zip(content) as z:
            info = next((i for i in z.infolist() if i.filename.lower().endswith((".gpx", ".tcx", ".kml"))), None)
            if not info:
                raise HTTPException(400, _("The zip has no GPX, TCX or KML file"))
            return safe_files.read_member(z, info, 4 * MAX_COURSE)
    return content


@app.post("/api/races/{rid}/course/url")
def race_course_url(rid: int, body: CourseUrlIn, s: Session = DB):
    content = _val(lambda: safe_files.download(body.url, MAX_COURSE))
    name = body.url.rsplit("/", 1)[-1].split("?")[0] or "recorrido.gpx"
    return _val(lambda: S.set_race_course(s, rid, name, _unzip_track(content)))


@app.delete("/api/races/{rid}/course")
def race_course_delete(rid: int, s: Session = DB):
    return _val(lambda: S.clear_race_course(s, rid))


@app.post("/api/races/{rid}/strategy/push")
def race_strategy_push(rid: int, s: Session = DB):
    return _val(lambda: S.push_race_strategy(s, rid))


@app.get("/api/race-calendar")
def race_calendar(q: str = "", all: bool = False):
    try:
        items = orycron.upcoming(include_non_running=all)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, _("Could not read the race calendar: {e}", e=e)) from e
    ql = q.lower().strip()
    return [i for i in items if not ql or ql in i["name"].lower()]


@app.get("/api/race-calendar/{eid}")
def race_calendar_event(eid: str):
    try:
        return orycron.event(eid)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, _("Could not read the race: {e}", e=e)) from e


@app.get("/privacy", include_in_schema=False)
@app.get("/terms", include_in_schema=False)
def legal_page(request: Request, lang: str | None = None):
    """Public: people (and services such as Garmin) must be able to read them without an account."""
    return HTMLResponse(legal.page(request.url.path.strip("/"), lang), headers={"Cache-Control": "no-cache", "Vary": "Accept-Language"})


DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if DIST.exists():
    class HashedFiles(StaticFiles):
        """Vite puts a content hash in every file name under /assets: browsers can keep them forever."""

        async def get_response(self, path, scope):
            r = await super().get_response(path, scope)
            if r.status_code in (200, 304):
                r.headers["Cache-Control"] = "public, max-age=31536000, immutable"
            return r

    app.mount("/assets", HashedFiles(directory=DIST / "assets"), name="assets")

    @app.api_route("/{path:path}", methods=["GET", "HEAD"])
    def spa(path: str):
        f = DIST / path
        if path and f.is_file() and f.resolve().is_relative_to(DIST.resolve()):
            if path == "sw.js":  # must always be revalidated so new builds roll out
                return FileResponse(f, headers={"Cache-Control": "no-cache"}, media_type="text/javascript")
            if path.endswith(".webmanifest"):
                return FileResponse(f, media_type="application/manifest+json")
            return FileResponse(f)
        # index.html must not be cached: it points to the hashed bundle of the current build
        return FileResponse(DIST / "index.html", headers={"Cache-Control": "no-cache"})
