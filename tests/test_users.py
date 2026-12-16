from fastapi.testclient import TestClient

from mailgen.api import create_app
from mailgen.config import Settings
from mailgen.service import MailService


def client_for(tmp_path, **kw):
    svc = MailService(Settings(db_path=str(tmp_path / "u.db"), mailpit_url="", domains=("test.local",), **kw))
    return TestClient(create_app(svc))


def hdr(key):
    return {"X-API-Key": key}


def new_user(client, root, username, role="user", **extra):
    body = {"username": username, "display_name": username.title(), "email": f"{username}@x.io",
            "role": role, **extra}
    r = client.post("/api/users", json=body, headers=hdr(root))
    assert r.status_code == 201, r.text
    return r.json()


def test_open_mode_first_user_becomes_admin_and_locks_api(tmp_path):
    c = client_for(tmp_path)
    assert c.get("/api/me").json()["auth_required"] is False
    made = c.post("/api/users", json={"username": "boss", "role": "user"}).json()
    assert made["user"]["role"] == "admin"
    key = made["key"]["key"]
    assert c.get("/api/addresses").status_code == 401
    me = c.get("/api/me", headers=hdr(key)).json()
    assert me["username"] == "boss" and me["role"] == "admin" and me["auth_required"] is True


def test_users_are_isolated_and_non_admin_is_limited(tmp_path):
    c = client_for(tmp_path, api_key="root")
    ann, bob = new_user(c, "root", "ann"), new_user(c, "root", "bob")
    a_addr = c.post("/api/addresses", json={}, headers=hdr(ann["key"]["key"])).json()[0]["address"]
    assert len(c.get("/api/addresses", headers=hdr(ann["key"]["key"])).json()["items"]) == 1
    assert c.get("/api/addresses", headers=hdr(bob["key"]["key"])).json()["items"] == []
    assert c.get(f"/api/addresses/{a_addr}/messages", headers=hdr(bob["key"]["key"])).status_code == 404
    assert c.post("/api/addresses/delete", json={"addresses": [a_addr]},
                  headers=hdr(bob["key"]["key"])).json() == {"deleted": 0}
    assert len(c.get("/api/addresses", headers=hdr("root")).json()["items"]) == 1
    assert c.get("/api/users", headers=hdr(ann["key"]["key"])).status_code == 403
    assert c.post("/api/cleanup", json={"days": 0}, headers=hdr(ann["key"]["key"])).status_code == 403
    assert c.get("/api/export.csv", headers=hdr(bob["key"]["key"])).text.count("\n") == 1


def test_key_lifecycle_never_leaks_secrets(tmp_path):
    c = client_for(tmp_path, api_key="root")
    ann = new_user(c, "root", "ann")
    uid, first = ann["user"]["id"], ann["key"]["key"]
    assert first.startswith("mg_")
    second = c.post(f"/api/users/{uid}/keys", json={"name": "ci"}, headers=hdr(first)).json()
    keys = c.get(f"/api/users/{uid}/keys", headers=hdr(first)).json()["items"]
    assert len(keys) == 2 and all("key" not in k and "key_hash" not in k for k in keys)
    assert c.delete(f"/api/users/{uid}/keys/{second['id']}", headers=hdr(first)).status_code == 204
    assert c.get("/api/me", headers=hdr(second["key"])).status_code == 401
    assert c.get("/api/me", headers=hdr(first)).status_code == 200


def test_disabled_user_and_delete_orphans_addresses(tmp_path):
    c = client_for(tmp_path, api_key="root")
    ann = new_user(c, "root", "ann")
    key, uid = ann["key"]["key"], ann["user"]["id"]
    c.post("/api/addresses", json={}, headers=hdr(key))
    assert c.patch(f"/api/users/{uid}", json={"active": False}, headers=hdr("root")).status_code == 200
    assert c.get("/api/me", headers=hdr(key)).status_code == 401
    assert c.delete(f"/api/users/{uid}", headers=hdr("root")).status_code == 204
    assert c.get(f"/api/users/{uid}/keys", headers=hdr("root")).status_code == 404
    assert len(c.get("/api/addresses", headers=hdr("root")).json()["items"]) == 1


def test_validation_duplicates_and_self_edit(tmp_path):
    c = client_for(tmp_path, api_key="root")
    ann = new_user(c, "root", "ann")
    bad = c.post("/api/users", json={"username": "A b"}, headers=hdr("root"))
    assert bad.status_code == 422
    assert c.post("/api/users", json={"username": "ANN"}, headers=hdr("root")).status_code == 409
    key, uid = ann["key"]["key"], ann["user"]["id"]
    ok = c.patch(f"/api/users/{uid}", json={"display_name": "Ann L"}, headers=hdr(key))
    assert ok.status_code == 200 and ok.json()["display_name"] == "Ann L"
    assert c.patch(f"/api/users/{uid}", json={"role": "admin"}, headers=hdr(key)).status_code == 403
    bob = new_user(c, "root", "bob")
    assert c.patch(f"/api/users/{bob['user']['id']}", json={"display_name": "x"},
                   headers=hdr(key)).status_code == 403


def test_cannot_remove_last_admin_without_root_key(tmp_path):
    c = client_for(tmp_path)
    boss = c.post("/api/users", json={"username": "boss"}).json()
    key, uid = boss["key"]["key"], boss["user"]["id"]
    assert c.patch(f"/api/users/{uid}", json={"role": "user"}, headers=hdr(key)).status_code == 400
    assert c.patch(f"/api/users/{uid}", json={"active": False}, headers=hdr(key)).status_code == 400
    assert c.delete(f"/api/users/{uid}", headers=hdr(key)).status_code == 400


def test_user_and_admin_get_separate_pages(tmp_path):
    c = client_for(tmp_path)
    user_page, admin_page = c.get("/").text, c.get("/admin").text
    assert 'data-page="user"' in user_page and 'data-page="admin"' in admin_page
    assert "view-users" not in user_page and "view-mail" not in admin_page
    assert "admin.js" not in user_page and "mail.js" not in admin_page
