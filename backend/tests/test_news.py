from fastapi.testclient import TestClient
from sqlmodel import Session

from app import services as S
from app import tenancy
from app.db import User, engine
from app.main import app


def _user(name: str, created: str, demo: bool = False) -> int:
    with Session(engine) as s:
        u = User(username=name, name=name, password_hash="x", created_at=created, is_demo=demo)
        s.add(u)
        s.commit()
        return u.id


def _news(uid: int):
    with tenancy.as_user(uid), Session(engine) as s:
        return S.news(s)["id"]


def test_existing_users_see_the_notice_once_each():
    a, b = _user("news-a", "2026-11-01T10:00:00"), _user("news-b", "2026-12-28T23:59:59")
    assert _news(a) == _news(b) == S.NEWS["id"]
    with tenancy.as_user(a), Session(engine) as s:
        S.update_settings(s, news_seen=S.NEWS["id"])
    assert _news(a) is None and _news(b) == S.NEWS["id"]


def test_new_and_demo_accounts_do_not_see_it():
    assert _news(_user("news-new", "2026-12-29T00:00:01")) is None
    assert _news(_user("news-demo", "2026-11-01T10:00:00", demo=True)) is None


def test_notice_needs_a_session():
    assert TestClient(app, client=("203.0.113.9", 1)).get("/api/news").status_code == 401
