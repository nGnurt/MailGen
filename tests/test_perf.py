"""Speed-related behaviour: cacheable static files, one auth lookup, batched statements."""
import re

from fastapi.testclient import TestClient

from mailgen.api import create_app
from mailgen.config import Settings
from mailgen.service import MailService


def make(tmp_path):
    return MailService(Settings(db_path=str(tmp_path / "p.db"), mailpit_url="", domains=("test.local",)))


def test_static_urls_carry_a_content_hash_and_are_cached_long(tmp_path):
    client = TestClient(create_app(make(tmp_path)))
    page = client.get("/login")
    assert page.headers["cache-control"] == "no-cache"
    urls = re.findall(r'"(/static/[\w.]+\?v=[0-9a-f]{10})"', page.text)
    assert {u.split("?")[0] for u in urls} == {"/static/app.css", "/static/core.js", "/static/forms.js", "/static/auth.js"}
    for url in urls:
        r = client.get(url)
        assert r.status_code == 200
        assert "immutable" in r.headers["cache-control"] and "s-maxage" in r.headers["cache-control"]
    assert client.get("/static/core.js").headers["cache-control"] == "no-cache"   # unversioned: re-check
    assert client.get("/static/missing.js?v=1").headers["cache-control"] == "no-cache"   # 404s are not kept


def test_session_tokens_use_one_lookup(tmp_path, monkeypatch):
    svc = make(tmp_path)
    client = TestClient(create_app(svc))
    client.post("/api/users", json={"username": "boss", "password": "longenough1"})
    token = client.post("/api/login", json={"username": "boss", "password": "longenough1"}).json()["token"]
    calls = []
    original = svc.db.find_key_owner
    monkeypatch.setattr(svc.db, "find_key_owner", lambda d: calls.append(d) or original(d))
    assert client.get("/api/me", headers={"X-API-Key": token}).json()["username"] == "boss"
    assert calls == []   # an ms_ session token never touches the api_keys table


def test_batch_delete_and_user_list_in_single_statements(tmp_path):
    db = make(tmp_path).db
    owner = db.create_user("ann", "", "", "user")
    for i in range(5):
        db.add_address(f"a{i}@test.local", "A", "", owner_id=owner["id"])
    assert db.delete_addresses(["a0@test.local", "a1@test.local", "a1@test.local", "nope@x"]) == 2
    assert db.delete_addresses(["a2@test.local"], owner_id=owner["id"] + 1) == 0   # not theirs
    assert db.delete_addresses([]) == 0
    users = db.list_users()
    assert users[0]["address_count"] == 3 and "password_hash" not in users[0]
