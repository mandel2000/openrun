"""Access control.

Deployments:
- Mac (default): requests from this machine are trusted (OPENRUN_TRUST_LOCAL=1); other devices on the
  wifi need the PIN/password.
- Public server (VPS behind a reverse proxy): OPENRUN_TRUST_LOCAL=0 and OPENRUN_TRUST_PROXY=1. Every
  request needs a session (password login) or the API token (MCP / scripts). Behind a proxy all
  traffic arrives from the proxy's address, so "local" must never be trusted there.

Sessions are HMAC-signed, expire after 90 days and are bound to the current password: changing it
logs every device out. Login attempts are rate limited per real client IP and per account.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import threading
import time
from pathlib import Path

from fastapi import Request

from .i18n import _
from .limits import Window, network

log = logging.getLogger("openrun.security")

COOKIE = "openrun_session"
SESSION_DAYS = 90
MIN_PUBLIC_PASSWORD = 12


def too_many_attempts() -> str:
    return _("Too many attempts. Wait 10 minutes.")


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


PASSWORD = _env("OPENRUN_PASSWORD") or _env("OPENRUN_PIN")
TRUST_LOCAL = _env("OPENRUN_TRUST_LOCAL", "1") == "1"
TRUST_PROXY = _env("OPENRUN_TRUST_PROXY", "0") == "1"
API_TOKEN = _env("OPENRUN_API_TOKEN")


def _server_secret() -> bytes:
    if _env("OPENRUN_SECRET"):
        return _env("OPENRUN_SECRET").encode()
    path = Path(_env("OPENRUN_DATA", str(Path.home() / ".openrun"))) / "secret.key"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_text(secrets.token_hex(32))
            path.chmod(0o600)
        return path.read_text().strip().encode()
    except OSError:
        return secrets.token_hex(32).encode()  # sessions won't survive a restart, still safe


_SECRET = _server_secret()
_fails = Window()
FAILS_PER_ADDRESS, FAILS_PER_ACCOUNT, FAILS_WINDOW_S = 10, 50, 600
MIN_USER_PASSWORD = 10
OPEN_SIGNUP = _env("OPENRUN_OPEN_SIGNUP", "0") == "1"
ADMIN_USERNAME = _env("OPENRUN_ADMIN_USER", "admin").lower()


def check_config() -> None:
    """Refuse to run publicly with a weak or missing bootstrap password."""
    if not TRUST_LOCAL and len(PASSWORD) < MIN_PUBLIC_PASSWORD:
        raise RuntimeError(f"OPENRUN_PASSWORD must be at least {MIN_PUBLIC_PASSWORD} characters on a public server")
    if API_TOKEN and len(API_TOKEN) < 32:
        raise RuntimeError("OPENRUN_API_TOKEN must be at least 32 characters")
    from .integrations import connector

    connector.check_config()


# ---------------------------------------------------------------- passwords


# OWASP's scrypt settings for 32 MB per hash; "scrypt" are the hashes made before version 0.4
SCHEMES = {"scrypt": {"n": 2**14, "r": 8, "p": 1}, "scrypt15": {"n": 2**15, "r": 8, "p": 3}}
SCHEME = "scrypt15"
MAX_PASSWORD = 200
# A hash takes ~0.2 s of CPU and 32 MB: two at a time and a short queue, so a flood of sign-ins
# leaves the people already signed in with a server that works.
_hashing = threading.BoundedSemaphore(2)
_hash_queue = threading.BoundedSemaphore(10)


class Busy(RuntimeError):
    pass


def _scrypt(pw: str, salt: bytes, scheme: str) -> bytes:
    if not _hash_queue.acquire(blocking=False):
        raise Busy
    try:
        with _hashing:
            return hashlib.scrypt(pw.encode(), salt=salt, dklen=32, maxmem=64 * 1024 * 1024, **SCHEMES[scheme])
    finally:
        _hash_queue.release()


def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    h = _scrypt(pw, salt, SCHEME)
    return f"{SCHEME}${base64.b64encode(salt).decode()}${base64.b64encode(h).decode()}"


def verify_password(pw: str, stored: str) -> bool:
    try:
        scheme, salt, h = stored.split("$")
        return hmac.compare_digest(_scrypt(pw[:MAX_PASSWORD + 1], base64.b64decode(salt), scheme), base64.b64decode(h))
    except (ValueError, TypeError, KeyError):
        return False


# checked when the username doesn't exist, so the answer takes the same time and doesn't tell
_NOBODY = f"{SCHEME}${base64.b64encode(bytes(16)).decode()}${base64.b64encode(bytes(32)).decode()}"
# the usual first guesses that are long enough to pass
COMMON = {"1234567890", "12345678910", "123456789012", "0123456789", "0987654321", "1111111111", "0000000000", "1q2w3e4r5t",
          "q1w2e3r4t5", "1qaz2wsx3edc", "qwertyuiop", "qwerty1234", "qwerty12345", "qwerty123456", "qwertyuiop123", "asdfghjkl1",
          "password12", "password123", "password1234", "passw0rd123", "contrasena", "contraseña", "contrasena1", "contraseña1",
          "contrasena123", "contraseña123", "iloveyou12", "iloveyou123", "tequiero123", "barcelona1", "realmadrid", "realmadrid1",
          "administrator", "admin12345", "admin123456", "welcome123", "abcdefghij", "abc1234567", "abcd123456", "openrun123", "running123"}


def password_problem(pw: str, username: str = "") -> str | None:
    if len(pw) < MIN_USER_PASSWORD:
        return _("The password must be at least {n} characters", n=MIN_USER_PASSWORD)
    if len(pw) > MAX_PASSWORD:
        return _("The password can have at most {n} characters", n=MAX_PASSWORD)
    low = pw.strip().lower()
    if low in COMMON or len(set(low)) < 4 or (len(username) > 3 and low.strip("0123456789!.-_ ") == username.lower()):
        return _("That password is too easy to guess. Use a longer one, for example several words.")
    return None


# ---------------------------------------------------------------- users


def _db():
    from sqlmodel import Session

    from .db import engine
    return Session(engine)


def get_user(uid: int):
    from .db import User
    with _db() as s:
        return s.get(User, uid)


def ensure_admin() -> None:
    """First start: create the admin account (user 1, owner of pre-multi-user data) from the
    bootstrap password (OPENRUN_PASSWORD / OPENRUN_PIN). Later password changes happen in the app."""
    from sqlmodel import select

    from .db import User
    with _db() as s:
        if s.exec(select(User)).first():
            return
        s.add(User(id=1, username=ADMIN_USERNAME, name="Admin", is_admin=True,
                   password_hash=hash_password(PASSWORD) if PASSWORD else "",
                   created_at=time.strftime("%Y-%m-%dT%H:%M:%S")))
        s.commit()
        if s.get_bind().dialect.name == "postgresql":  # an explicit id doesn't move the sequence: the next user would reuse 1
            from sqlalchemy import text
            s.connection().execute(text("SELECT setval(pg_get_serial_sequence('\"user\"', 'id'), GREATEST((SELECT MAX(id) FROM \"user\"), 1))"))
            s.commit()


def find_user(username: str):
    from sqlmodel import select

    from .db import User
    with _db() as s:
        return s.exec(select(User).where(User.username == username.strip().lower())).first()


# ---------------------------------------------------------------- requests


def client_ip(request: Request) -> str:
    if TRUST_PROXY:
        fwd = request.headers.get("x-forwarded-for", "")
        if fwd:
            # the last one is what our own proxy saw; anything before it was written by the client
            return fwd.split(",")[-1].strip()
    return request.client.host if request.client else "?"


def is_https(request: Request) -> bool:
    if TRUST_PROXY and request.headers.get("x-forwarded-proto", "").lower() == "https":
        return True
    return request.url.scheme == "https"


LOCAL_NAMES = {"127.0.0.1", "::1", "localhost"}


def foreign(request: Request) -> bool:
    """A change asked for by a page of another site (the browser would attach this user's cookie)."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return False
    site = request.headers.get("sec-fetch-site")
    if site:
        return site in ("cross-site", "same-site")
    origin = request.headers.get("origin")
    return bool(origin) and origin.split("://")[-1] != request.headers.get("host")


def is_local(request: Request) -> bool:
    if not TRUST_LOCAL or (TRUST_PROXY and request.headers.get("x-forwarded-for")):
        return False
    host = request.client.host if request.client else ""
    # A web page can point its own domain at 127.0.0.1 and reach us from this machine's browser:
    # the name in the address bar tells it apart.
    if (request.url.hostname or "") not in LOCAL_NAMES:
        return False
    return host in ("127.0.0.1", "::1", "localhost") or host.startswith("::ffff:127.")


def _key(user) -> bytes:
    # Accounts without a salt (before 0.4) are bound to the password hash. Changing the password or
    # "sign out everywhere" sets a new salt, which logs out every device.
    return hashlib.sha256(_SECRET + f"|{user.id}|".encode() + (user.session_salt or user.password_hash).encode()).digest()


def set_password(user, pw: str) -> None:
    user.password_hash = hash_password(pw)
    user.session_salt = secrets.token_hex(16)


def sign_out_everywhere(uid: int):
    from .db import User
    with _db() as s:
        u = s.get(User, uid)
        u.session_salt = secrets.token_hex(16)
        s.add(u)
        s.commit()
        s.refresh(u)
        s.expunge(u)
    return u


def make_session(user) -> str:
    payload = base64.urlsafe_b64encode(json.dumps({"uid": user.id, "iat": int(time.time())}).encode()).decode().rstrip("=")
    sig = hmac.new(_key(user), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def session_user(token: str) -> int | None:
    if "." not in token:
        return None
    payload, sig = token.rsplit(".", 1)
    try:
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        uid, iat = int(data["uid"]), data["iat"]
    except (ValueError, KeyError, TypeError):
        return None
    user = get_user(uid)
    if not user or not user.password_hash:
        return None
    if not hmac.compare_digest(sig, hmac.new(_key(user), payload.encode(), hashlib.sha256).hexdigest()):
        return None
    return uid if 0 <= time.time() - iat <= SESSION_DAYS * 86400 else None


TOKEN_PREFIX = "or_"


def token_hash(token: str) -> str:
    # tokens are 32 random bytes: a fast hash is enough (nothing to brute-force)
    return hashlib.sha256(token.encode()).hexdigest()


def _session():
    from sqlmodel import Session

    from .db import engine
    return Session(engine)


def new_personal_token(uid: int) -> str:
    """Create (or replace) the user's personal API token; returned once, only its hash is stored."""
    from .db import User
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    with _session() as s:
        u = s.get(User, uid)
        u.api_token_hash = token_hash(token)
        s.add(u)
        s.commit()
    return token


def revoke_personal_token(uid: int) -> None:
    from .db import User
    with _session() as s:
        u = s.get(User, uid)
        u.api_token_hash = None
        s.add(u)
        s.commit()


def token_user(token: str) -> int | None:
    if API_TOKEN and hmac.compare_digest(token, API_TOKEN):
        return 1  # server-wide token from the environment acts as the admin
    if not token.startswith(TOKEN_PREFIX):
        return None
    from sqlmodel import select

    from .db import User
    with _session() as s:
        u = s.exec(select(User).where(User.api_token_hash == token_hash(token))).first()
    return u.id if u else None


def request_user(request: Request) -> int | None:
    """User id of the request: session cookie, API token (personal or the admin's) or this machine (admin)."""
    uid = session_user(request.cookies.get(COOKIE, ""))
    if uid:
        return uid
    bearer = request.headers.get("authorization", "")
    if bearer.lower().startswith("bearer ") and (uid := token_user(bearer[7:].strip())):
        return uid
    if is_local(request):
        return 1
    return None


def authed(request: Request) -> bool:
    return request_user(request) is not None


def _locked(*limits: tuple[str, int]) -> bool:
    return any(_fails.count(k, FAILS_WINDOW_S) >= n for k, n in limits)


def login(request: Request, username: str, password: str):
    """Returns (user, error). Wrong passwords are counted per address, and per account so that guessing
    from thousands of addresses doesn't work either. An empty username means the admin (old PIN screen)."""
    username = (username or ADMIN_USERNAME).strip().lower()[:60]
    ip = client_ip(request)
    by_ip, by_account = f"ip {network(ip)}", f"account {username}"
    if _locked((by_ip, FAILS_PER_ADDRESS), (by_account, FAILS_PER_ACCOUNT)):
        return None, too_many_attempts()
    user = find_user(username)
    stored = user.password_hash if user else ""
    try:
        ok = verify_password(password.strip(), stored or _NOBODY) and bool(stored)
    except Busy:
        return None, too_many_attempts()
    if not ok:
        _fails.add(by_ip)
        _fails.add(by_account)
        log.warning("sign-in failed: user %s from %s", user.id if user else "unknown", ip)
        return None, _("Wrong username or password")
    _fails.clear(by_ip)
    log.info("sign-in: user %s from %s", user.id, ip)
    return _stronger(user, password.strip()), None


def _stronger(user, pw: str):
    """Renew a hash made with older settings, keeping the devices that are signed in."""
    if user.password_hash.startswith(SCHEME + "$"):
        return user
    from .db import User
    try:
        new = hash_password(pw)
    except Busy:
        return user  # next time
    with _db() as s:
        u = s.get(User, user.id)
        u.session_salt = u.session_salt or u.password_hash
        u.password_hash = new
        s.add(u)
        s.commit()
        s.refresh(u)
        s.expunge(u)
    return u


def check_invite(request: Request, code: str, kind: str = "invite"):
    """Same limit as sign-ins: invite and reset codes must not be guessable.
    kind="invite" accepts only invitations, kind="reset" only password-reset links."""
    from .db import Invite
    by_ip = f"ip {network(client_ip(request))}"
    if _locked((by_ip, FAILS_PER_ADDRESS)):
        return None, too_many_attempts()
    with _db() as s:
        inv = s.get(Invite, code.strip())
        bad = (not inv or inv.used_by or inv.expires_at < time.strftime("%Y-%m-%dT%H:%M:%S")
               or (inv.reset_user is not None) != (kind == "reset"))
        if bad:
            _fails.add(by_ip)
            return None, (_("Invalid or expired link") if kind == "reset" else _("Invalid or expired invitation"))
        return inv, None


def tell_owner(uid: int, what: str) -> None:
    """Tell the owner of the account, on their devices, about a change that lets someone in."""
    from . import push
    log.warning("account of user %s: %s", uid, what)

    def run():
        try:
            push.send(uid, _("Security notice"), what, "/#ajustes", "security")
        except Exception:  # noqa: BLE001 - a notice that can't be sent doesn't undo the change
            log.warning("security notice not sent", exc_info=True)

    from contextvars import copy_context
    threading.Thread(target=copy_context().run, args=(run,), daemon=True).start()


_seen: dict[int, float] = {}


def touch(uid: int) -> None:
    """Record the user's last activity (for the admin panel); writes at most every 5 minutes per user."""
    now = time.time()
    if now - _seen.get(uid, 0) < 300:
        return
    _seen[uid] = now
    from .db import User
    try:
        with _db() as s:
            u = s.get(User, uid)
            if u:
                u.last_seen_at = time.strftime("%Y-%m-%dT%H:%M:%S")
                s.add(u)
                s.commit()
    except Exception:  # noqa: BLE001 - never break a request for this
        pass
