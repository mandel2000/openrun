"""Public legal pages, and consent before data goes to Garmin or to an outside AI company."""
import os
import tempfile

os.environ.setdefault("OPENRUN_DB", os.path.join(tempfile.mkdtemp(), "legal.db"))
os.environ["OPENRUN_SCHEDULER"] = "0"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app import legal, main  # noqa: E402
from app import services as S  # noqa: E402
from app.ai import coach  # noqa: E402
from app.db import ChatMessage, User, engine  # noqa: E402
from app.tenancy import as_user  # noqa: E402

client = TestClient(main.app, client=("203.0.113.7", 5000))


@pytest.fixture
def uid():
    with Session(engine) as s:
        u = User(username=f"legal-{os.urandom(4).hex()}")
        s.add(u)
        s.commit()
        return u.id


@pytest.fixture
def nvidia(monkeypatch):
    monkeypatch.setenv("OPENRUN_PROVIDER", "nvidia")
    monkeypatch.setenv("NVIDIA_API_KEY", "test")


@pytest.mark.parametrize("path", ["/privacy", "/terms"])
def test_pages_are_public_in_both_languages(path, monkeypatch):
    monkeypatch.setenv("OPENRUN_OPERATOR", "Ana <b>Run</b>")
    monkeypatch.setenv("OPENRUN_CONTACT", "privacy@example.com")
    en, es = client.get(path + "?lang=en"), client.get(path, headers={"Accept-Language": "es-ES"})
    assert en.status_code == es.status_code == 200 and en.headers["content-type"].startswith("text/html")
    assert '<html lang="en">' in en.text and '<html lang="es">' in es.text and en.text != es.text
    for r in (en, es):
        assert "Ana &lt;b&gt;Run" in r.text and "privacy@example.com" in r.text and "Garmin" in r.text


def test_privacy_names_who_really_receives_data(monkeypatch, nvidia):
    assert "NVIDIA" in legal.page("privacy", "en") and legal.GARMIN_PRIVACY in legal.page("privacy", "en")
    monkeypatch.setenv("OPENRUN_PROVIDER", "ollama")  # stays on the server
    assert legal.ai_name() is None and "no outside AI company" in legal.page("privacy", "en")


def test_nothing_goes_to_the_ai_without_consent(monkeypatch, nvidia, uid):
    sent = []
    monkeypatch.setattr(coach, "complete", lambda *a, **k: sent.append(a) or "text")
    with as_user(uid), Session(engine) as s:
        assert S.ai_consent_missing(s) and main.coach_info(s)["consent_needed"]
        assert not S.weekly_review(s, "2027-05-03")["ai"] and S.readiness_view(s, explain=True)["explanation"]
        assert "accept" in main.chat(main.ChatIn(message="hi"), s)["reply"] and sent == []
        S.update_settings(s, ai_consent=True)
        assert S.weekly_review(s, "2027-05-03", regenerate=True)["ai"] and len(sent) == 1
        S.update_settings(s, ai_consent=False)
        assert not S.ai_allowed(s)


def test_garmin_needs_consent(monkeypatch, uid):
    calls = []
    monkeypatch.setattr(main.garmin, "login", lambda e, p: calls.append(e) or {"connected": True}, raising=False)
    with as_user(uid), Session(engine) as s:
        with pytest.raises(main.HTTPException):
            main.garmin_login(main.GarminLogin(email="a@example.com", password="x"), s)
        assert calls == []
        main.garmin_login(main.GarminLogin(email="a@example.com", password="x", consent=True), s)
        assert calls and S.meta_get(s, "garmin_consent")["at"]


def test_chat_can_be_turned_off_without_losing_the_comments(monkeypatch, nvidia, uid):
    monkeypatch.setattr(coach, "complete", lambda *a, **k: "text")
    monkeypatch.setattr(coach, "chat", lambda *a: {"reply": "answer"})

    def ask(s):
        return main.chat(main.ChatIn(message="hi"), s)["reply"]

    with as_user(uid), Session(engine) as s:
        S.update_settings(s, ai_consent=True)
        assert main.coach_info(s)["chat"] and main._me(uid)["chat"] and ask(s) == "answer"
        assert "your messages" in legal.page("privacy", "en")
        s.add(ChatMessage(role="user", content="[]"))
        s.commit()
        monkeypatch.setenv("OPENRUN_CHAT", "0")
        assert not main.coach_info(s)["chat"] and not main._me(uid)["chat"]
        assert "off" in ask(s) and not S.ai_allowed(s, "chat")
        assert S.weekly_review(s, "2027-05-03")["ai"]  # comments go on
        assert s.exec(select(ChatMessage)).all()  # nothing is deleted
        page = legal.page("privacy", "en")
        assert "NVIDIA" in page and "your messages" not in page
