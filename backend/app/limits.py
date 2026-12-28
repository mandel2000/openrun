"""Limits that keep one client from using up the server or guessing its way in.

Everything is counted in memory, which is enough for one process. Limits per request apply only on public
servers (OPENRUN_TRUST_LOCAL=0): at home there is nobody to share the machine with. The limits on wrong
passwords (app/auth.py) always apply.
"""

from __future__ import annotations

import ipaddress
import os
import re
import time
from collections import deque

from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class Window:
    """At most n events per key in the last `seconds`. Memory is bounded: idle keys are dropped."""

    def __init__(self, max_keys: int = 20_000) -> None:
        self.hits: dict[str, deque[float]] = {}
        self.max_keys = max_keys

    def count(self, key: str, seconds: float) -> int:
        q = self.hits.get(key)
        now = time.time()
        while q and now - q[0] >= seconds:
            q.popleft()
        return len(q) if q else 0

    def add(self, key: str) -> None:
        if key not in self.hits and len(self.hits) >= self.max_keys:
            for k in sorted(self.hits, key=lambda k: self.hits[k][-1] if self.hits[k] else 0)[: self.max_keys // 4]:
                del self.hits[k]
        self.hits.setdefault(key, deque()).append(time.time())

    def allow(self, key: str, n: int, seconds: float) -> bool:
        if self.count(key, seconds) >= n:
            return False
        self.add(key)
        return True

    def clear(self, key: str) -> None:
        self.hits.pop(key, None)


def network(ip: str) -> str:
    """One home has a whole /64 of IPv6 addresses: count them as one client."""
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    if a.version == 6 and a.ipv4_mapped:
        return str(a.ipv4_mapped)
    return str(ipaddress.ip_network(f"{a}/64", strict=False).network_address) if a.version == 6 else str(a)


# (method, path, requests, seconds). The first that matches counts on top of the general limit.
COSTLY = [(m, re.compile(p), n, s) for m, p, n, s in (
    ("POST", r"/api/import/history$", 10, 3600),
    ("POST", r"/api/wellness/import$", 30, 3600),
    ("POST", r"/api/races/\d+/course", 40, 3600),
    ("GET", r"/api/account/export$", 10, 3600),
    ("POST", r"/api/account/(delete|token)$", 10, 3600),
    ("POST", r"/api/auth/(register|reset|demo)$", 30, 3600),
    ("POST", r"/api/plan$", 60, 3600),
    ("POST", r"/api/(daily/run|garmin/(sync|login|mfa|link)|intervals)", 30, 3600),
)]
PER_USER, PER_ADDRESS = 600, 150  # any request, per minute; an address without a session gets less
_requests = Window()


def exceeded(method: str, path: str, who: str, signed_in: bool) -> bool:
    if not _requests.allow(who, PER_USER if signed_in else PER_ADDRESS, 60):
        return True
    for m, rx, n, seconds in COSTLY:
        if m == method and rx.match(path):
            return not _requests.allow(f"{who} {rx.pattern}", n, seconds)
    return False


MB = 1024 * 1024
MAX_UPLOAD_MB = int(os.getenv("OPENRUN_MAX_UPLOAD_MB", "1024"))


def max_body(path: str) -> int:
    if path == "/api/import/history":
        return MAX_UPLOAD_MB * MB
    return 20 * MB if path == "/api/connector/events" else 10 * MB


class BodyLimit:
    """Refuse bodies that are too large before they fill the memory or the disk, declared or not."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        limit, got = max_body(scope["path"]), 0
        declared = dict(scope["headers"]).get(b"content-length", b"0")
        if not declared.isdigit() or int(declared) > limit:
            await send({"type": "http.response.start", "status": 413, "headers": [(b"content-type", b"application/json"), (b"connection", b"close")]})
            return await send({"type": "http.response.body", "body": b'{"detail":"Too large"}'})

        async def counted() -> Message:
            nonlocal got
            m = await receive()
            got += len(m.get("body") or b"")
            if got > limit:
                raise HTTPException(413, "Too large")
            return m

        await self.app(scope, counted, send)
