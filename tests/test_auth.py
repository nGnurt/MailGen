from fastapi.testclient import TestClient

from mailgen.api import create_app
from mailgen.cli import main
from mailgen.config import Settings
from mailgen.service import MailService


def setup(tmp_path, **kw):
    svc = MailService(Settings(db_path=str(tmp_path / "a.db"), mailpit_url="", domains=("test.local",), **kw))
    return svc, TestClient(create_app(svc))


def login(c, username, password):
    return c.post("/api/login", json={"username": username, "password": password})


def test_cli_seeds_users_and_password_login_gives_role(tmp_path, monkeypatch):
    svc, c = setup(tmp_path)
    monkeypatch.setenv("MAILGEN_PASSWORD", "s3cret-pass")
    assert main(["user", "admin", "--role", "admin"], service=svc) == 0
    assert main(["user", "ann"], service=svc) == 0
    admin, ann = login(c, "Admin", "s3cret-pass").json(), login(c, "ann", "s3cret-pass").json()
    assert admin["role"] == "admin" and ann["role"] == "user"
    assert "password_hash" not in ann["user"] and ann["user"]["has_password"] is True
    tok = {"X-API-Key": ann["token"]}
    assert c.get("/api/me", headers=tok).json()["username"] == "ann"
    assert c.get("/api/users", headers=tok).status_code == 403
    assert c.post("/api/logout", headers=tok).status_code == 204
    assert c.get("/api/me", headers=tok).status_code == 401


def test_wrong_password_and_throttle(tmp_path, monkeypatch):
    svc, c = setup(tmp_path)
    monkeypatch.setenv("MAILGEN_PASSWORD", "s3cret-pass")
    main(["user", "ann"], service=svc)
    assert login(c, "nobody", "whatever1").status_code == 401
    for _ in range(5):
        assert login(c, "ann", "wrong-pass").status_code == 401
    assert login(c, "ann", "s3cret-pass").status_code == 429


def test_register_is_user_only_and_needs_an_admin_first(tmp_path):
    svc, c = setup(tmp_path)
    body = {"username": "eve", "password": "longenough", "role": "admin"}
    assert c.post("/api/register", json=body).status_code == 403   # open mode: no admin yet
    (tmp_path / "locked").mkdir()
    _, c2 = setup(tmp_path / "locked", api_key="root")
    made = c2.post("/api/register", json=body)
    assert made.status_code == 201 and made.json()["user"]["role"] == "user"
    assert c2.post("/api/register", json=body).status_code == 409
    assert c2.post("/api/register", json={"username": "bob", "password": "short"}).status_code == 422
    assert login(c2, "eve", "longenough").status_code == 200


def test_disabled_user_cannot_login_or_use_session(tmp_path, monkeypatch):
    svc, c = setup(tmp_path, api_key="root")
    monkeypatch.setenv("MAILGEN_PASSWORD", "s3cret-pass")
    main(["user", "ann"], service=svc)
    tok = login(c, "ann", "s3cret-pass").json()["token"]
    uid = c.get("/api/me", headers={"X-API-Key": tok}).json()["user"]["id"]
    c.patch(f"/api/users/{uid}", json={"active": False}, headers={"X-API-Key": "root"})
    assert c.get("/api/me", headers={"X-API-Key": tok}).status_code == 401
    assert login(c, "ann", "s3cret-pass").status_code == 401


def test_login_and_register_pages_exist(tmp_path):
    _, c = setup(tmp_path)
    assert 'id="loginForm"' in c.get("/login").text
    assert 'id="registerForm"' in c.get("/register").text


def test_change_own_password_needs_current_and_signs_out_other_sessions(tmp_path, monkeypatch):
    svc, c = setup(tmp_path)
    monkeypatch.setenv("MAILGEN_PASSWORD", "s3cret-pass")
    main(["user", "ann"], service=svc)
    here, there = (login(c, "ann", "s3cret-pass").json()["token"] for _ in range(2))
    uid = c.get("/api/me", headers={"X-API-Key": here}).json()["user"]["id"]
    url, h = f"/api/users/{uid}/password", {"X-API-Key": here}
    assert c.post(url, json={"current_password": "nope", "new_password": "brand-new-1"}, headers=h).status_code == 400
    assert c.post(url, json={"current_password": "s3cret-pass", "new_password": "short"}, headers=h).status_code == 422
    assert c.post(url, json={"current_password": "s3cret-pass", "new_password": "brand-new-1"},
                  headers=h).status_code == 204
    assert c.get("/api/me", headers=h).status_code == 200                       # this session stays
    assert c.get("/api/me", headers={"X-API-Key": there}).status_code == 401    # others signed out
    assert login(c, "ann", "s3cret-pass").status_code == 401
    assert login(c, "ann", "brand-new-1").status_code == 200


def test_admin_resets_password_but_users_cannot_touch_others(tmp_path, monkeypatch):
    svc, c = setup(tmp_path)
    monkeypatch.setenv("MAILGEN_PASSWORD", "s3cret-pass")
    main(["user", "boss", "--role", "admin"], service=svc)
    main(["user", "ann"], service=svc)
    main(["user", "bob"], service=svc)
    boss, ann, bob = (login(c, u, "s3cret-pass").json() for u in ("boss", "ann", "bob"))
    ann_id = ann["user"]["id"]
    body = {"new_password": "reset-by-boss"}
    assert c.post(f"/api/users/{ann_id}/password", json=body,
                  headers={"X-API-Key": bob["token"]}).status_code == 403
    assert c.post(f"/api/users/{ann_id}/password", json=body,
                  headers={"X-API-Key": boss["token"]}).status_code == 204
    assert c.get("/api/me", headers={"X-API-Key": ann["token"]}).status_code == 401
    assert login(c, "ann", "reset-by-boss").status_code == 200


def test_static_files_are_revalidated(tmp_path):
    _, c = setup(tmp_path)
    assert c.get("/static/core.js").headers["cache-control"] == "no-cache"
