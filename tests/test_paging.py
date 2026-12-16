"""Every list endpoint pages its results: 5 items by default, `limit`/`offset` to move."""
import pytest
from fastapi.testclient import TestClient

from mailgen.api import create_app
from mailgen.config import Settings
from mailgen.service import MailService


@pytest.fixture
def setup(tmp_path):
    svc = MailService(Settings(db_path=str(tmp_path / "pg.db"), mailpit_url="", domains=("test.local",)))
    client = TestClient(create_app(svc))
    boss = client.post("/api/users", json={"username": "boss", "role": "admin"}).json()
    client.headers["X-API-Key"] = boss["key"]["key"]
    return svc, client, boss["user"]["id"]


def walk(client, path: str, **params) -> list[dict]:
    """Follow the pages of `path` to the end, checking each envelope on the way."""
    seen, offset = [], 0
    while True:
        page = client.get(path, params={**params, "offset": offset}).json()
        assert set(page) >= {"items", "total", "limit", "offset"} and page["offset"] == offset
        assert len(page["items"]) <= page["limit"]
        seen += page["items"]
        offset += page["limit"]
        if offset >= page["total"]:
            assert len(seen) == page["total"]
            return seen


def test_default_page_is_five_items(setup):
    _svc, client, _ = setup
    client.post("/api/addresses", json={"count": 12})
    page = client.get("/api/addresses").json()
    assert (len(page["items"]), page["total"], page["limit"], page["offset"]) == (5, 12, 5, 0)
    last = client.get("/api/addresses", params={"offset": 10}).json()
    assert len(last["items"]) == 2 and last["total"] == 12
    addresses = [a["address"] for a in walk(client, "/api/addresses")]
    assert len(set(addresses)) == 12            # no item twice, none skipped


def test_past_the_end_and_bad_bounds(setup):
    _svc, client, _ = setup
    client.post("/api/addresses", json={"count": 3})
    beyond = client.get("/api/addresses", params={"offset": 50}).json()
    assert beyond["items"] == [] and beyond["total"] == 3   # total still known on an empty page
    assert client.get("/api/addresses", params={"limit": 20}).json()["limit"] == 20
    for bad in ({"limit": 0}, {"limit": 101}, {"offset": -1}):
        assert client.get("/api/addresses", params=bad).status_code == 422


def test_api_keys_users_and_domains_are_paged(setup):
    _svc, client, boss_id = setup
    for i in range(6):
        client.post(f"/api/users/{boss_id}/keys", json={"name": f"k{i}"})
    keys = client.get(f"/api/users/{boss_id}/keys").json()
    assert len(keys["items"]) == 5 and keys["total"] == 7                    # "default" + 6
    assert keys["items"][0]["name"] == "k5"                                   # newest first
    assert len(walk(client, f"/api/users/{boss_id}/keys")) == 7

    for i in range(6):
        client.post("/api/users", json={"username": f"user{i}"})
    users = client.get("/api/users").json()
    assert len(users["items"]) == 5 and users["total"] == 7
    assert client.get(f"/api/users/{boss_id}").json()["username"] == "boss"
    assert client.get("/api/users/999").status_code == 404

    domains = client.get("/api/domains").json()
    assert (domains["total"], domains["usable"], domains["mailtm"]) == (1, 1, 0)


def test_messages_are_paged(setup):
    svc, client, _ = setup
    address = client.post("/api/addresses", json={}).json()[0]["address"]
    for i in range(7):
        svc.db.add_message(f"m{i}", address, "x@y.z", f"Code {100000 + i}", f"code {100000 + i}", "",
                           f"2026-12-16T10:0{i}:00+00:00")
    page = client.get(f"/api/addresses/{address}/messages").json()
    assert page["total"] == 7 and [m["subject"] for m in page["items"]][0] == "Code 100006"
    assert page["items"][0]["codes"] == ["100006"]                            # extraction still applied
    assert len(client.get(f"/api/addresses/{address}/messages", params={"offset": 5}).json()["items"]) == 2


def test_history_defaults_to_five(setup):
    _svc, client, _ = setup
    client.post("/api/addresses", json={"count": 7})
    page = client.get("/api/history").json()
    assert (len(page["items"]), page["total"], page["limit"]) == (5, 7, 5)


def test_stats_count_without_lists(setup):
    _svc, client, _ = setup
    client.post("/api/users", json={"username": "ann"})
    client.post("/api/addresses", json={"count": 8})
    assert client.get("/api/stats").json() == {"users": 2, "admins": 1, "addresses": 8,
                                                "domains": {"total": 1, "usable": 1, "mailtm": 0}}


def test_every_list_puts_the_newest_first(setup):
    svc, client, boss_id = setup
    names = lambda path, key: [i[key] for i in walk(client, path)]  # noqa: E731

    for i in range(3):
        client.post("/api/users", json={"username": f"user{i}"})
        client.post(f"/api/users/{boss_id}/keys", json={"name": f"k{i}"})
    assert names("/api/users", "username") == ["user2", "user1", "user0", "boss"]
    assert names(f"/api/users/{boss_id}/keys", "name") == ["k2", "k1", "k0", "default"]

    for i, name in enumerate(("a.example.com", "b.example.com")):   # inserted directly: no DNS check
        with svc.db.connect() as c:
            c.execute("INSERT INTO domains (name, status, created_at) VALUES (?, 'ok', ?)",
                      (name, f"2030-01-0{i + 1}T00:00:00+00:00"))
    assert names("/api/domains", "name") == ["b.example.com", "a.example.com", "test.local"]

    made = [client.post("/api/addresses", json={}).json()[0]["address"] for _ in range(3)]
    assert names("/api/addresses", "address") == made[::-1]
    assert names("/api/history", "address") == made[::-1]
