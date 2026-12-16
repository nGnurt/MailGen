from email.message import EmailMessage

import httpx
import pytest
from fastapi.testclient import TestClient

from mailgen.api import create_app
from mailgen.cli import main
from mailgen.config import Settings
from mailgen.extract import extract
from mailgen.generator import ascii_slug
from mailgen.service import MailService


def make(tmp_path, handler=None, **kw):
    kw.setdefault("mailpit_url", "http://mailpit" if handler else "")
    http = httpx.Client(transport=httpx.MockTransport(handler)) if handler else None
    return MailService(Settings(db_path=str(tmp_path / "t.db"), domains=("test.local",), **kw), http)


def test_slug():
    assert ascii_slug("Đặng Thị Huệ") == "dangthihue"


def test_create_unique_and_delete(tmp_path):
    client = TestClient(create_app(make(tmp_path)))
    items = client.post("/api/addresses", json={"count": 100, "label": "a"}).json()
    assert len({i["address"] for i in items}) == 100
    assert all(i["address"].isascii() and i["address"].endswith("@test.local") for i in items)
    assert client.post("/api/addresses", json={"count": 101}).status_code == 422
    assert client.delete(f"/api/addresses/{items[0]['address']}").status_code == 204
    assert client.get(f"/api/addresses/{items[0]['address']}/messages").status_code == 404
    assert client.post("/api/cleanup", json={"days": 0}).json() == {"deleted": 99}


def test_bulk_delete(tmp_path):
    client = TestClient(create_app(make(tmp_path)))
    items = [i["address"] for i in client.post("/api/addresses", json={"count": 5}).json()]
    body = {"addresses": [items[0].upper(), items[1], items[1], "ghost@test.local"]}
    assert client.post("/api/addresses/delete", json=body).json() == {"deleted": 2}
    assert len(client.get("/api/addresses").json()["items"]) == 3
    assert client.post("/api/addresses/delete", json={"addresses": []}).status_code == 422


def test_mailpit_sync_once(tmp_path):
    state = {"address": "", "detail_calls": 0}

    def handler(request):
        if request.url.path == "/api/v1/search":
            return httpx.Response(200, json={"messages": [
                {"ID": "m1", "To": [{"Address": state["address"]}]},
                {"ID": "m2", "To": [{"Address": "x" + state["address"]}]},
            ]})
        state["detail_calls"] += 1
        return httpx.Response(200, json={"From": {"Address": "a@b.c"}, "Subject": "OTP",
                                         "Text": "Mã của bạn: 123456", "HTML": ""})

    svc = make(tmp_path, handler)
    state["address"] = svc.create()[0]["address"]
    assert svc.latest(state["address"])["codes"] == ["123456"]
    assert len(svc.messages(state["address"])) == 1
    assert state["detail_calls"] == 1


def test_mailpit_down_does_not_crash(tmp_path):
    def handler(request):
        raise httpx.ConnectError("down")

    svc = make(tmp_path, handler)
    assert svc.latest(svc.create()[0]["address"]) is None


def test_extract():
    r = extract("Xác nhận", "", '<style>.a{width:6000px}</style><p>Mã OTP: <b>004521</b></p>'
                '<a href="https://x.test/v?id=998877&amp;a=1">Kích hoạt</a>')
    assert r == {"codes": ["004521"], "links": ["https://x.test/v?id=998877&a=1"]}
    assert extract("", "Your code is 778899.", "")["codes"] == ["778899"]
    assert extract("", "Giá 1.500.000đ", "")["codes"] == []


def test_auth_and_ingest(tmp_path):
    svc = make(tmp_path, api_key="k", ingest_token="t")
    client = TestClient(create_app(svc))
    assert client.get("/api/addresses").status_code == 401
    address = client.post("/api/addresses", json={}, headers={"X-API-Key": "k"}).json()[0]["address"]
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = "a@b.c", address, "Mã xác nhận"
    msg.set_content("Mã xác nhận: 654321")
    headers = {"X-Ingest-Token": "t", "X-Rcpt-To": address}
    bad = {**headers, "X-Ingest-Token": "no"}
    assert client.post("/ingest", content=msg.as_bytes(), headers=bad).status_code == 401
    assert client.post("/ingest", content=msg.as_bytes(), headers=headers).json() == {"stored": True}
    assert client.post("/ingest", content=msg.as_bytes(), headers=headers).json() == {"stored": False}
    assert client.post("/ingest", content=b"x" * 2_000_001, headers=headers).status_code == 413
    r = client.get(f"/api/addresses/{address}/latest", headers={"X-API-Key": "k"}).json()
    assert r["codes"] == ["654321"] and r["subject"] == "Mã xác nhận"


def test_config_guards():
    with pytest.raises(ValueError):
        Settings(domain="gmail.com")
    with pytest.raises(ValueError):
        Settings(ingest_token="t")


def test_cli_and_csv(tmp_path, capsys):
    svc = make(tmp_path)
    assert main(["new", "-n", "2", "-l", "=1+1"], svc) == 0
    out = tmp_path / "a.csv"
    main(["export", str(out)], svc)
    assert "'=1+1" in out.read_text(encoding="utf-8-sig")
    assert main(["otp", svc.db.list_addresses()[0]["address"], "-w", "0"], svc) == 1
