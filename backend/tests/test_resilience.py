"""The app keeps answering when the database, an outside service or the AI provider is slow or down."""
import asyncio
import datetime as dt
import os
import shutil
import time

os.environ["OPENRUN_SCHEDULER"] = "0"

import httpx  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlmodel import Session  # noqa: E402

from app import auth, db, main, scheduler, upstream  # noqa: E402
from app import services as S  # noqa: E402
from app.ai import coach  # noqa: E402


def test_waiting_for_the_database_does_not_freeze_everyone(monkeypatch):
    """Checking the session used to run on the event loop: with the connections in use, no request could
    finish and give one back, so the whole server stopped for 30 s."""
    monkeypatch.setattr(auth, "request_user", lambda r: time.sleep(0.6))

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://x") as c:
            slow = [asyncio.create_task(c.get("/api/athlete")) for _ in range(5)]
            await asyncio.sleep(0.1)
            t = time.monotonic()
            r = await c.get("/api/health")
            took = time.monotonic() - t
            assert [x.status_code for x in await asyncio.gather(*slow)] == [401] * 5
            return r.status_code, took

    status, took = asyncio.run(run())
    assert status == 200 and took < 0.3


def test_enough_connections_for_every_worker_thread():
    # up to 40 requests at once, each with its session plus a short one for the account
    assert db.engine.pool.size() + db.engine.pool._max_overflow >= 80


def test_head_requests():
    """Link checkers and Garmin's forms ask with HEAD first."""
    c = TestClient(main.app)
    assert c.head("/api/health").status_code == 200
    if main.DIST.exists():
        assert c.head("/").status_code == 200 and c.head("/icon-192.png").status_code == 200


def test_gps_series_are_packed_and_old_rows_still_read():
    data = {"t": list(range(3000)), "hr": [140 + i % 9 for i in range(3000)]}
    with Session(db.engine) as s:
        s.add(db.ActivityStream(activity_id=990001, data=data))
        s.commit()
        s.execute(text("INSERT INTO activitystream (activity_id, user_id, data) VALUES (990002, 1, '{\"t\": [1, 2]}')"))
        s.commit()
        s.expire_all()
        assert s.get(db.ActivityStream, 990001).data == data
        assert s.get(db.ActivityStream, 990002).data == {"t": [1, 2]}
        raw = s.execute(text("SELECT CAST(data AS TEXT) FROM activitystream WHERE activity_id = 990001")).scalar()
        assert len(raw) < 12000


def test_a_service_that_is_down_is_left_alone_for_a_while(monkeypatch):
    calls = []

    def down(*a, **k):
        calls.append(1)
        raise httpx.ConnectTimeout("slow")

    monkeypatch.setattr(upstream.httpx, "get", down)
    u = upstream.Upstream("Test")
    with pytest.raises(httpx.ConnectTimeout):
        u.get("https://example.com")
    with pytest.raises(upstream.UpstreamDown):
        u.get("https://example.com")
    assert len(calls) == 1
    # a page that does not exist is not an outage
    monkeypatch.setattr(upstream.httpx, "get", lambda url, **k: httpx.Response(404, request=httpx.Request("GET", url)))
    u = upstream.Upstream("Test")
    for _ in range(2):
        with pytest.raises(httpx.HTTPStatusError):
            u.get("https://example.com/missing")


def test_ai_comments_do_not_use_up_the_server(monkeypatch):
    monkeypatch.setattr(coach, "_complete", lambda *a: "text")
    assert coach.complete("s", "p") == "text"
    taken = [coach._SLOTS.acquire(blocking=False) for _ in range(8)]
    try:
        assert all(taken) and coach.complete("s", "p") is None  # the caller writes its own text
    finally:
        for _ in taken:
            coach._SLOTS.release()
    assert coach.complete("s", "p") == "text"


@pytest.mark.skipif(bool(db.DB_URL), reason="SQLite backups")
def test_backups_never_fill_the_disk(monkeypatch):
    folder = db.DB_PATH.parent / "backups"
    folder.mkdir(exist_ok=True)
    for f in folder.glob("openrun-*"):
        f.unlink()
    for d in ("2020-01-01", "2020-01-02"):
        (folder / f"openrun-{d}.db").write_bytes(b"old")
    monkeypatch.setattr(shutil, "disk_usage", lambda p: shutil._ntuple_diskusage(10, 9, 1))
    with pytest.raises(RuntimeError, match="disk space"):
        S.backup_db()
    assert [f.name for f in folder.glob("openrun-*")] == ["openrun-2020-01-02.db"]  # the last copy is never deleted
    monkeypatch.undo()
    S.backup_db()
    new = folder / f"openrun-{dt.date.today().isoformat()}.db"
    assert new.exists() and not list(folder.glob("*.part")) and new.stat().st_mode & 0o077 == 0


def test_routine_is_looked_up_once_a_day_and_faster_with_the_connector(monkeypatch):
    looked = []
    monkeypatch.setattr(scheduler, "_done", {})
    monkeypatch.setattr(scheduler, "_HOOKS", [])
    monkeypatch.setattr(scheduler, "_backup_due", lambda: False)
    monkeypatch.setattr(scheduler, "user_ids", lambda: list(range(1, 11)))
    monkeypatch.setattr(scheduler, "due", lambda *a: looked.append(1) or True)
    monkeypatch.setattr(scheduler.demo, "is_demo", lambda uid: False)
    monkeypatch.setattr(scheduler.S, "daily_routine", lambda s: {})
    monkeypatch.setattr(scheduler.G, "cooling_down", lambda: False)
    monkeypatch.setattr(scheduler.connector, "enabled", lambda: True)
    assert len(scheduler.tick()) == 10 and len(looked) == 10
    assert scheduler.tick() == {} and len(looked) == 10


def test_quick_reads_queue_and_a_full_queue_answers_at_once(monkeypatch):
    now, most = [], []

    def view():
        now.append(1)
        most.append(len(now))
        time.sleep(0.05)
        now.pop()
        return 1

    monkeypatch.setattr(main, "_reads", main.Reads())
    monkeypatch.setattr(main, "MAX_WAITING", 10)
    monkeypatch.setattr(auth, "request_user", lambda r: view())
    monkeypatch.setattr(auth, "touch", lambda uid: None)

    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://x") as c:
            return await asyncio.gather(*[c.get("/api/routines") for _ in range(30)])

    rs = asyncio.run(run())
    ok, busy = [r for r in rs if r.status_code == 200], [r for r in rs if r.status_code == 503]
    assert max(most) <= main.MAX_READS and len(ok) >= 10 and len(ok) + len(busy) == 30
    assert busy and all(r.headers["Retry-After"] for r in busy)
    assert main._reads.waiting == 0 and not main._reads.turn.locked()  # every place is given back
