"""Attacks the app has to withstand: other people's data, guessed passwords, other sites, hostile files."""
import datetime as dt
import io
import os
import re
import zipfile

os.environ["OPENRUN_SCHEDULER"] = "0"

import pytest  # noqa: E402
from fastapi.routing import APIRoute  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app import auth, db, limits, main, safe_files  # noqa: E402
from app import services as S  # noqa: E402
from app.tenancy import TENANT_MODELS, as_user  # noqa: E402

from .test_automation import _fresh_users  # noqa: E402

PW = "correct horse battery"


@pytest.fixture
def server(monkeypatch):
    """A public server with two runners, ana and leo, and a function to sign in."""
    a = _fresh_users(monkeypatch, PW)
    monkeypatch.setattr(a, "TRUST_LOCAL", False)
    monkeypatch.setattr(limits, "_requests", limits.Window())
    with Session(db.engine) as s:
        for n in ("ana", "leo"):
            s.add(db.User(username=n, name=n, password_hash=a.hash_password(f"{PW} {n}")))
        s.commit()

    def sign_in(name, pw=None):
        c = TestClient(main.app)
        r = c.post("/api/auth", json={"username": name, "password": pw or (PW if name == "admin" else f"{PW} {name}")})
        assert r.status_code == 200, r.text
        return c

    return sign_in


def uid(name):
    return auth.find_user(name).id


def snapshot(user):
    with as_user(user), Session(db.engine) as s:
        return {m.__tablename__: sorted(str(r.model_dump()) for r in s.exec(select(m)).all()) for m in TENANT_MODELS if m is not db.Meta}


def test_no_route_reaches_another_users_data(server):
    """Every route with an id in its address, with every method, asked by leo for ana's ids."""
    ana, leo = uid("ana"), uid("leo")
    today = dt.date.today().isoformat()
    with as_user(ana), Session(db.engine) as s:
        run = S.upsert_activity(s, {"external_id": "file:ana1", "date": today, "sport": "running", "name": "SECRET-ANA", "distance_m": 9000, "duration_s": 2700})
        aid = run.id
        s.add(db.ActivityStream(activity_id=aid, data={"t": [1], "name": "SECRET-ANA"}))
        pw = db.PlannedWorkout(date=today, data={"title": "SECRET-ANA", "sport": "running", "type": "easy", "steps": [], "date": today})
        s.add(pw)
        s.commit()
        wid = pw.id
        rid = S.add_race(s, "SECRET-ANA", today, 10000, "A")["id"]
    assert "SECRET-ANA" in server("ana").get(f"/api/activities/{aid}/detail").text  # the marker does show for its owner
    before, leos = snapshot(ana), server("leo")
    bodies = [{}, {"date": today}, {"rpe": 5}, {"key": "x"}, {"sport": "bike"}, {"name": "stolen"}, {"start_time": "10:00"},
              {"workout_id": wid, "accept": True}, {"ids": [wid]}, {"args": {"id": wid, "workout_id": wid, "activity_id": aid, "race_id": rid, "date": today}}]
    tried = 0
    for r in main.app.routes:
        if not isinstance(r, APIRoute) or not r.path.startswith("/api/") or r.path.startswith(("/api/auth", "/api/account/delete")):
            continue
        ids = {"aid": aid, "wid": wid, "rid": rid, "uid": ana}
        if "{" not in r.path and r.path not in ("/api/replan", "/api/garmin/push"):
            continue
        for m in r.methods - {"HEAD"}:
            names = [t["name"] for t in main.coach.TOOLS] if "{name}" in r.path else [None]
            for name in names:
                path = re.sub(r"\{(\w+)(:path)?\}", lambda x, n=name, ids=ids: n or str(ids.get(x[1], "x")), r.path)
                for body in bodies if m != "GET" else [None]:
                    res = leos.request(m, path, **({"json": body} if body is not None else {}))
                    tried += 1
                    assert "SECRET-ANA" not in res.text, (m, path)
                    assert res.status_code != 500, (m, path, body)
    assert tried > 100 and snapshot(ana) == before
    assert leo and auth.get_user(ana)


def test_admin_routes_refuse_runners(server):
    c = server("leo")
    for m, p in (("GET", "/api/users"), ("POST", "/api/users/invites"), ("POST", f"/api/users/{uid('ana')}/reset-link"),
                 ("DELETE", f"/api/users/{uid('ana')}"), ("PUT", f"/api/users/{uid('ana')}/limits")):
        assert c.request(m, p, json={} if m != "GET" else None).status_code == 403


def test_every_api_route_needs_a_session(server):
    c = TestClient(main.app)
    public = {"/api/health", "/api/auth", "/api/connector/events"}
    for r in main.app.routes:
        if isinstance(r, APIRoute) and r.path.startswith("/api/") and r.path not in public and not r.path.startswith("/api/auth/"):
            limits._requests.hits.clear()
            for m in r.methods - {"HEAD"}:
                assert c.request(m, re.sub(r"\{[^}]+\}", "1", r.path)).status_code == 401, (m, r.path)


def test_guessing_a_password_from_many_addresses(server, monkeypatch):
    monkeypatch.setattr(auth, "TRUST_PROXY", True)
    monkeypatch.setattr(auth, "FAILS_PER_ACCOUNT", 12)
    c = TestClient(main.app)

    def attempt(ip, pw="not the password", user="ana"):
        return c.post("/api/auth", json={"username": user, "password": pw}, headers={"X-Forwarded-For": ip}).status_code

    codes = [attempt(f"9.9.{i}.1") for i in range(15)]
    assert codes[:12] == [401] * 12 and codes[12:] == [429] * 3
    assert attempt("9.9.200.1", f"{PW} leo", "leo") == 200  # the other accounts are not affected
    # one home with IPv6 has billions of addresses: they count as one
    codes = [attempt(f"2001:db8:1:2::{i:x}", user="nobody") for i in range(12)]
    assert codes.count(429) == 2
    # inventing the header doesn't help: only what our own proxy added counts
    auth._fails.hits.clear()
    codes = [attempt(f"1.2.3.{i}, 7.7.7.7", user=f"x{i}") for i in range(12)]
    assert codes.count(429) == 2


def test_a_flood_of_sign_ins_is_refused_not_queued(server):
    taken = [auth._hash_queue.acquire(blocking=False) for _ in range(10)]
    try:
        assert all(taken)
        assert TestClient(main.app).post("/api/auth", json={"username": "ana", "password": f"{PW} ana"}).status_code == 429
    finally:
        for _ in taken:
            auth._hash_queue.release()
    server("ana")


def test_old_hashes_are_renewed_without_signing_anyone_out(server):
    import base64
    import hashlib
    old = "scrypt$" + base64.b64encode(b"s" * 16).decode() + "$" + base64.b64encode(
        hashlib.scrypt(b"an older password", salt=b"s" * 16, n=2**14, r=8, p=1, dklen=32)).decode()
    with Session(db.engine) as s:
        u = s.get(db.User, uid("ana"))
        u.password_hash, u.session_salt = old, None
        s.add(u)
        s.commit()
        s.refresh(u)
        phone = TestClient(main.app, cookies={auth.COOKIE: auth.make_session(u)})
    assert phone.get("/api/athlete").status_code == 200
    server("ana", "an older password")
    assert auth.get_user(uid("ana")).password_hash.startswith("scrypt15$")
    assert phone.get("/api/athlete").status_code == 200
    server("ana", "an older password")


def test_sign_out_everywhere_and_password_change(server):
    phone, laptop = server("ana"), server("ana")
    assert laptop.post("/api/account/sign-out-everywhere", json={}).status_code == 200
    assert laptop.get("/api/athlete").status_code == 200 and phone.get("/api/athlete").status_code == 401
    phone = server("ana")
    assert laptop.put("/api/account", json={"current_password": f"{PW} ana", "new_password": "a brand new phrase"}).status_code == 200
    assert phone.get("/api/athlete").status_code == 401 and laptop.get("/api/athlete").status_code == 200


def test_a_reset_link_also_cancels_the_personal_token(server):
    token = server("ana").post("/api/account/token").json()["token"]
    bearer = {"Authorization": f"Bearer {token}"}
    assert TestClient(main.app).get("/api/athlete", headers=bearer).status_code == 200
    code = server("admin").post(f"/api/users/{uid('ana')}/reset-link").json()["code"]
    assert TestClient(main.app).post("/api/auth/reset", json={"code": code, "password": "a brand new phrase"}).status_code == 200
    assert TestClient(main.app).get("/api/athlete", headers=bearer).status_code == 401


def test_weak_passwords():
    for pw in ("short", "password123", "aaaaaaaaaaaa", "Runner-ana2026", "x" * 300):
        assert auth.password_problem(pw, "runner-ana"), pw
    assert auth.password_problem("three quiet rivers", "runner-ana") is None


def test_changes_asked_for_by_another_site_are_refused(server):
    c = server("ana")
    for h in ({"Sec-Fetch-Site": "cross-site"}, {"Sec-Fetch-Site": "same-site"}, {"Origin": "https://evil.example"}, {"Origin": "null"}):
        assert c.put("/api/athlete", json={"name": "hacked"}, headers=h).status_code == 403
    for h in ({}, {"Sec-Fetch-Site": "same-origin"}, {"Origin": "http://testserver"}):
        assert c.put("/api/athlete", json={"name": "Ana"}, headers=h).status_code == 200


def test_a_web_page_cannot_pose_as_this_machine(monkeypatch):
    """DNS rebinding: evil.example resolves to 127.0.0.1 and the browser connects from here."""
    monkeypatch.setattr(auth, "TRUST_LOCAL", True)
    c = TestClient(main.app, client=("127.0.0.1", 5000), base_url="http://evil.example")
    assert c.get("/api/athlete").status_code == 401
    assert TestClient(main.app, client=("127.0.0.1", 5000), base_url="http://127.0.0.1:8000").get("/api/athlete").status_code == 200


def test_too_many_requests(server, monkeypatch):
    monkeypatch.setattr(limits, "PER_USER", 5)
    c = server("ana")
    codes = [c.get("/api/settings").status_code for _ in range(7)]
    assert codes == [200] * 5 + [429] * 2
    assert server("leo").get("/api/settings").status_code == 200  # each runner has their own
    assert [c.get("/api/health").status_code for _ in range(9)] == [200] * 9


def test_costly_requests_have_their_own_limit(server):
    c = server("ana")
    codes = [c.get("/api/account/export").status_code for _ in range(12)]
    assert codes == [200] * 10 + [429] * 2 and c.get("/api/settings").status_code == 200


def test_limits_forget_and_do_not_grow_for_ever(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(limits.time, "time", lambda: now[0])
    w = limits.Window(max_keys=100)
    assert [w.allow("a", 2, 60) for _ in range(3)] == [True, True, False]
    now[0] += 61
    assert w.allow("a", 2, 60)
    for i in range(1000):
        w.add(f"k{i}")
    assert len(w.hits) <= 100


def test_bodies_that_are_too_large(server, monkeypatch):
    c = server("ana")
    assert c.put("/api/athlete", content=b"x" * (11 * limits.MB)).status_code == 413

    def undeclared():
        for _ in range(12):
            yield b"x" * limits.MB

    assert c.put("/api/athlete", content=undeclared(), headers={"Content-Type": "application/json"}).status_code == 413
    monkeypatch.setattr(limits, "MAX_UPLOAD_MB", 1)
    assert c.post("/api/import/history", files={"files": ("a.gpx", b"x" * (2 * limits.MB))}).status_code == 413


def _zip(name, data):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(name, data)
    return b.getvalue()


def test_small_files_that_unpack_into_huge_ones(server):
    import gzip

    from app.integrations.history_import import iter_archive, parse_file
    c = server("ana")
    bomb = b"date,hrv\n" + b"0" * (70 * limits.MB)
    assert c.post("/api/wellness/import", files={"file": ("a.zip", _zip("SLEEP.csv", bomb))}).status_code == 400
    assert c.post("/api/wellness/import", files={"file": ("a.zip", b"PK not a zip")}).status_code == 400
    rid = c.post("/api/races", json={"name": "R", "date": "2027-05-01", "distance_m": 10000}).json()["id"]
    assert c.post(f"/api/races/{rid}/course", files={"file": ("a.zip", _zip("a.gpx", bomb))}).status_code == 400
    with pytest.raises(safe_files.UnsafeFile):
        parse_file("a.gpx.gz", gzip.compress(bomb))
    assert list(iter_archive(_zip("inner.zip", _zip("run.gpx", b"<gpx/>"))))[0][1]() == b"<gpx/>"  # zips inside zips still work


def test_xml_that_expands_or_reads_files(server):
    c = server("ana")
    rid = c.post("/api/races", json={"name": "R", "date": "2027-05-01", "distance_m": 10000}).json()["id"]
    levels = "".join(f'<!ENTITY l{i} "{f"&l{i - 1};" * 10}">' for i in range(1, 10))
    laughs = f'<?xml version="1.0"?><!DOCTYPE g [<!ENTITY l0 "lol">{levels}]><gpx>&l9;</gpx>'
    reads = '<?xml version="1.0"?><!DOCTYPE g [<!ENTITY x SYSTEM "file:///etc/passwd">]><gpx><trk><name>&x;</name></trk></gpx>'
    for xml in (laughs, reads):
        r = c.post(f"/api/races/{rid}/course", files={"file": ("a.gpx", xml.encode())})
        assert r.status_code == 400 and "root:" not in r.text


def test_the_server_is_not_a_way_into_its_own_network(monkeypatch):
    answers = {"internal.example": "10.0.1.5", "meta.example": "169.254.169.254", "mapped.example": "::ffff:127.0.0.1", "ok.example": "93.184.216.34"}
    asked = []

    def dns(host, *a, **k):
        asked.append(host)
        return [(2, 1, 6, "", (answers[host], 443))]

    monkeypatch.setattr(safe_files.socket, "getaddrinfo", dns)
    for url in ("https://internal.example/a.gpx", "https://meta.example/", "https://mapped.example/", "http://ok.example/", "https://ok.example:8443/",
                "https://user:pw@ok.example/", "file:///etc/passwd"):
        with pytest.raises(safe_files.UnsafeFile):
            safe_files.download(url, 1000)
    # the connection goes to the address that was checked, so a second DNS answer can't change it
    seen = {}

    def send(self, request, **kw):
        seen.update(host=request.url.host, header=request.headers["host"], sni=request.extensions["sni_hostname"])
        return safe_files.httpx.Response(200, content=b"x" * 50, request=request)

    monkeypatch.setattr(safe_files.httpx.Client, "send", send)
    asked.clear()
    assert safe_files.download("https://ok.example/a.gpx", 1000) == b"x" * 50
    assert seen == {"host": "93.184.216.34", "header": "ok.example", "sni": "ok.example"} and asked == ["ok.example"]
    with pytest.raises(safe_files.UnsafeFile):
        safe_files.download("https://ok.example/a.gpx", 10)


def test_headers_that_limit_what_a_page_can_do(server):
    c = server("ana")
    for r in (c.get("/api/athlete"), c.get("/privacy"), TestClient(main.app).get("/api/athlete")):
        csp = r.headers["Content-Security-Policy"]
        assert "script-src 'self';" in csp and "frame-ancestors 'none'" in csp and r.headers["X-Content-Type-Options"] == "nosniff"
    assert c.get("/api/athlete").headers["Cache-Control"] == "no-store"


def test_health_page_does_not_explain_failures(monkeypatch):
    monkeypatch.setitem(main.scheduler.STATE, "backup_error", "/data/secret/path is full")
    r = TestClient(main.app).get("/api/health?deep=1")
    assert r.status_code == 503 and r.json()["problems"] == ["backup"] and "/data" not in r.text
