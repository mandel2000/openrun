"""Outside services that can be down (weather, race calendar).

Each failed call keeps a worker thread waiting until it times out. After one failure the service is
left alone for a minute, so an outage there makes one screen incomplete instead of the whole app slow.
"""

from __future__ import annotations

import time

import httpx


class UpstreamDown(RuntimeError):
    pass


class Upstream:
    def __init__(self, name: str, rest_s: float = 60):
        self.name, self.rest_s, self._until = name, rest_s, 0.0

    def get(self, url: str, **kw) -> httpx.Response:
        if time.time() < self._until:
            raise UpstreamDown(f"{self.name} is not answering")
        try:
            r = httpx.get(url, **{"timeout": 6, **kw})
            r.raise_for_status()
        except httpx.HTTPError as e:
            # an error about this one request (404, 400) says nothing about the service
            code = e.response.status_code if isinstance(e, httpx.HTTPStatusError) else 0
            if not 400 <= code < 500 or code == 429:
                self._until = time.time() + self.rest_s
            raise
        return r


def prune(cache: dict, keep: int = 500) -> None:
    """Caches of (time, value): drop the oldest entries when there are too many."""
    for k in sorted(cache, key=lambda k: cache[k][0])[:max(0, len(cache) - keep)]:
        cache.pop(k, None)
