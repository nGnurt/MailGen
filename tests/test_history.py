"""Address lifetime (expires_at), automatic purge, and the address history kept after deletion."""
import sqlite3
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from mailgen.api import create_app
from mailgen.cli import main
from mailgen.config import Settings
from mailgen.db import Database
from mailgen.service import MailService
from tests.conftest import PG_URL


def make(tmp_path, **kw):
    return MailService(Settings(db_path=str(tmp_path / "h.db"), mailpit_url="", domains=("test.local",), **kw))


def expire(svc: MailService, address: str) -> None:
    """Move an address's expiry into the past, as if its days were over."""
    with svc.db.connect() as c:
        c.execute("UPDATE addresses SET expires_at = ? WHERE address = ?", ("2000-01-01T00:00:00+00:00", address))


def history(svc: MailService, **kw) -> dict:
    """History rows keyed by address (latest row per address)."""
    return {h["address"]: h for h in reversed(svc.db.list_history(limit=200, **kw)["items"])}


def lifetime(row: dict) -> timedelta:
    return datetime.fromisoformat(row["expires_at"]) - datetime.fromisoformat(row["created_at"])


def admin_and_user(tmp_path):
    """An app with an admin "boss" and a plain user "ann"; returns (service, admin client, user client)."""
    svc = make(tmp_path)
    app = create_app(svc)
    root = TestClient(app)
    boss = root.post("/api/users", json={"username": "boss", "role": "admin"}).json()["key"]["key"]
    ann = TestClient(app).post("/api/users", json={"username": "ann"}, headers={"X-API-Key": boss}).json()
    return svc, TestClient(app, headers={"X-API-Key": boss}), TestClient(app, headers={"X-API-Key": ann["key"]["key"]})


def test_new_addresses_expire_after_the_default_or_chosen_days(tmp_path):
    client = TestClient(create_app(make(tmp_path)))
    default = client.post("/api/addresses", json={}).json()[0]
    longest = client.post("/api/addresses", json={"ttl_days": 10}).json()[0]
    assert lifetime(default) == timedelta(days=7)
    assert lifetime(longest) == timedelta(days=10)
    for bad in (6, 11):
        assert client.post("/api/addresses", json={"ttl_days": bad}).status_code == 422
    assert client.get("/api/me").json()["ttl"] == {"default": 7, "min": 7, "max": 10}


def test_default_lifetime_comes_from_settings(tmp_path):
    svc = make(tmp_path, address_ttl_days=9)
    assert lifetime(svc.create()[0]) == timedelta(days=9)
    with pytest.raises(ValueError):
        Settings(db_path="x.db", address_ttl_days=30)


def test_creation_is_logged_with_its_creator(tmp_path):
    svc, admin, user = admin_and_user(tmp_path)
    made = user.post("/api/addresses", json={"label": "signup"}).json()[0]
    row = history(svc)[made["address"]]
    assert row["owner_username"] == "ann" and row["domain"] == "test.local" and row["label"] == "signup"
    assert row["expires_at"] == made["expires_at"] and row["deleted_at"] is None


def test_expired_addresses_are_hidden_then_purged_with_their_mail(tmp_path):
    svc = make(tmp_path)
    client = TestClient(create_app(svc))
    old, fresh = (a["address"] for a in client.post("/api/addresses", json={"count": 2}).json())
    svc.db.add_message("m1", old, "x@y.z", "Code 123456", "Your code is 123456", "")
    svc.db.add_message("m2", old, "x@y.z", "Again", "hello", "")
    expire(svc, old)
    # Expired but not purged yet: already gone from the API and no longer accepts mail.
    assert [a["address"] for a in client.get("/api/addresses").json()["items"]] == [fresh]
    assert client.get(f"/api/addresses/{old}/messages").status_code == 404
    assert svc.ingest_raw(old, "x@y.z", b"Subject: late\r\n\r\nhi") is False

    assert svc.purge_expired(force=True) == 1
    with svc.db.connect() as c:
        assert c.execute("SELECT COUNT(*) AS n FROM messages").fetchone()["n"] == 0
    row = history(svc)[old]
    assert (row["delete_reason"], row["deleted_by"], row["message_count"]) == ("expired", "system", 2)
    assert row["deleted_at"]
    assert history(svc)[fresh]["deleted_at"] is None


def test_api_requests_purge_expired_addresses(tmp_path):
    svc = make(tmp_path)
    client = TestClient(create_app(svc))
    address = client.post("/api/addresses", json={}).json()[0]["address"]
    expire(svc, address)
    svc._next_purge = 0          # the throttle window is over
    client.get("/api/addresses")
    assert history(svc)[address]["delete_reason"] == "expired"
    expire(svc, client.post("/api/addresses", json={}).json()[0]["address"])
    client.get("/api/addresses")  # within the window: no second purge yet
    assert len(history(svc, status="active")) == 1


def test_manual_deletes_record_reason_and_who(tmp_path):
    svc, admin, user = admin_and_user(tmp_path)
    one, two, three = (a["address"] for a in user.post("/api/addresses", json={"count": 3}).json())
    user.delete(f"/api/addresses/{one}")
    admin.post("/api/addresses/delete", json={"addresses": [two]})
    admin.post("/api/cleanup", json={"days": 0})
    rows = history(svc)
    assert (rows[one]["delete_reason"], rows[one]["deleted_by"]) == ("deleted", "ann")
    assert (rows[two]["delete_reason"], rows[two]["deleted_by"]) == ("deleted", "boss")
    assert (rows[three]["delete_reason"], rows[three]["deleted_by"]) == ("cleanup", "boss")


def test_users_cannot_close_history_of_addresses_they_do_not_own(tmp_path):
    svc, admin, user = admin_and_user(tmp_path)
    theirs = admin.post("/api/addresses", json={}).json()[0]["address"]
    assert user.post("/api/addresses/delete", json={"addresses": [theirs]}).json() == {"deleted": 0}
    assert history(svc)[theirs]["deleted_at"] is None


def test_history_outlives_the_user(tmp_path):
    svc, admin, user = admin_and_user(tmp_path)
    made = user.post("/api/addresses", json={}).json()[0]["address"]
    ann_id = next(u["id"] for u in admin.get("/api/users").json()["items"] if u["username"] == "ann")
    admin.delete(f"/api/users/{ann_id}")
    assert history(svc)[made]["owner_username"] == "ann"


def test_history_api_is_admin_only_and_filters(tmp_path):
    svc, admin, user = admin_and_user(tmp_path)
    keep = user.post("/api/addresses", json={"count": 3, "label": "promo_x"}).json()
    gone = admin.post("/api/addresses", json={"count": 2}).json()
    admin.post("/api/addresses/delete", json={"addresses": [a["address"] for a in gone]})

    assert user.get("/api/history").status_code == 403
    assert admin.get("/api/history").json()["total"] == 5
    assert admin.get("/api/history", params={"status": "deleted"}).json()["total"] == 2
    assert admin.get("/api/history", params={"status": "active"}).json()["total"] == 3
    assert admin.get("/api/history", params={"q": "ANN"}).json()["total"] == 3          # by creator
    assert admin.get("/api/history", params={"q": "promo_x"}).json()["total"] == 3      # by label
    assert admin.get("/api/history", params={"q": "promo%"}).json()["total"] == 0       # % is literal
    assert admin.get("/api/history", params={"q": keep[0]["address"]}).json()["total"] == 1
    page = admin.get("/api/history", params={"limit": 2, "offset": 4}).json()
    assert page["total"] == 5 and len(page["items"]) == 1
    assert admin.get("/api/history", params={"status": "nope"}).status_code == 422

    csv = admin.get("/api/history.csv", params={"status": "deleted"})
    assert csv.headers["content-type"].startswith("text/csv")
    lines = csv.text.strip().splitlines()
    assert lines[0].startswith("id,address,domain") and len(lines) == 3


def test_cli_purge_and_history(tmp_path, capsys):
    svc = make(tmp_path)
    address = svc.create(owner_username="cli")[0]["address"]
    expire(svc, address)
    assert main(["purge"], svc) == 0
    assert "1" in capsys.readouterr().out
    assert main(["history", "--status", "deleted"], svc) == 0
    assert address in capsys.readouterr().out


@pytest.mark.skipif(bool(PG_URL), reason="migrates an old SQLite file")
def test_old_sqlite_files_get_expiry_and_history(tmp_path):
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as c:   # the addresses table as it was before expiry existed
        c.execute("CREATE TABLE addresses (address TEXT PRIMARY KEY, name TEXT NOT NULL,"
                  " label TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL)")
        c.execute("INSERT INTO addresses VALUES ('a@old.dev', 'A', 'x', '2026-12-01T10:00:00+00:00')")
    db = Database(str(path))
    with db.connect() as c:
        row = dict(c.execute("SELECT * FROM addresses").fetchone())
    assert row["expires_at"] == "2026-12-08T10:00:00+00:00"
    [h] = db.list_history()["items"]
    assert (h["address"], h["domain"], h["expires_at"]) == ("a@old.dev", "old.dev", row["expires_at"])
    Database(str(path))   # opening again does not log the address twice
    assert db.list_history()["total"] == 1
