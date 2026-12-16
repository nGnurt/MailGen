"""mail.tm integration against an in-memory fake of its API (no network)."""
import json

import httpx
import pytest
from fastapi.testclient import TestClient

from mailgen.api import create_app
from mailgen.config import Settings
from mailgen.domains import MxAnswer
from mailgen.mailtm import MailTm
from mailgen.service import MailService, NoDomainAvailable


class FakeMailTm:
    """Just enough of api.mail.tm: domains, accounts, tokens, messages."""

    def __init__(self):
        self.domains = [{"domain": "free.tm", "isActive": True, "isPrivate": False},
                        {"domain": "hidden.tm", "isActive": True, "isPrivate": True}]
        self.accounts, self.inbox, self.tokens, self.down, self.calls = {}, {}, {}, False, []
        self.refuse = "\0"   # usernames starting with this are refused (mail.tm rejects some names)

    def handle(self, req: httpx.Request) -> httpx.Response:
        path, method = req.url.path, req.method
        self.calls.append(f"{method} {path}")
        if self.down:
            return httpx.Response(503)
        if path == "/domains":
            return httpx.Response(200, json=self.domains)
        body = json.loads(req.content) if req.content else {}
        if path == "/accounts" and method == "POST":
            local, _, host = body["address"].partition("@")
            address = local.replace(".", "") + "@" + host         # like mail.tm: dots are dropped
            if address in self.accounts or local.startswith(self.refuse):
                return httpx.Response(422, json={"detail": "address: already used or not valid"})
            self.accounts[address] = body["password"]
            self.inbox[address] = []
            return httpx.Response(201, json={"id": "acc-" + address, "address": address})
        if path == "/token":
            if self.accounts.get(body["address"]) != body["password"]:
                return httpx.Response(401)
            token = f"tok{len(self.tokens)}"
            self.tokens[token] = body["address"]
            return httpx.Response(200, json={"token": token})
        owner = self.tokens.get(req.headers.get("authorization", "")[7:])
        if not owner:
            return httpx.Response(401)
        if path == "/messages":
            return httpx.Response(200, json=[{"id": m["id"]} for m in self.inbox[owner]])
        msg = next(m for m in self.inbox[owner] if path == f"/messages/{m['id']}")
        return httpx.Response(200, json=msg)

    def deliver(self, address, subject, text):
        box = self.inbox[address]
        box.append({"id": f"m{len(box)}", "from": {"address": "noreply@site.io"}, "subject": subject,
                    "text": text, "html": [f"<p>{text}</p>"], "createdAt": "2026-12-15T10:00:00+00:00"})


@pytest.fixture
def env(tmp_path):
    fake = FakeMailTm()
    client = MailTm(httpx.Client(transport=httpx.MockTransport(fake.handle)), min_interval=0)
    svc = MailService(Settings(db_path=str(tmp_path / "m.db"), mailpit_url="", domains=("own.com",)),
                      resolver=lambda name: MxAnswer(True, ("mx.own.com",)), mailtm=client)
    return svc, fake


def test_enable_adds_public_mailtm_domains_only(env):
    svc, _ = env
    svc.enable_mailtm()
    tm = {d["name"]: d for d in svc.db.list_domains(provider="mailtm")}
    assert list(tm) == ["free.tm"] and tm["free.tm"]["status"] == "ok"


def test_address_on_mailtm_receives_mail_and_otp_through_the_api(env):
    svc, fake = env
    svc.enable_mailtm()
    address = svc.create(1, domain="free.tm")[0]["address"]
    assert address.endswith("@free.tm") and address in fake.accounts
    assert "." not in address.split("@")[0]                   # stored exactly as mail.tm knows it
    fake.deliver(address, "Your code", "Use 482913 to sign in")
    first = svc.messages(address)
    assert first[0]["subject"] == "Your code" and "482913" in first[0]["codes"]
    assert len(svc.messages(address)) == 1                      # no duplicates on the next poll
    fake.tokens.clear()                                         # token expired at mail.tm
    fake.deliver(address, "Second", "again 777111")
    assert len(svc.messages(address)) == 2                      # logged in again by itself


def test_own_domain_unaffected_and_mailtm_outage_fails_over(env):
    svc, fake = env
    svc.enable_mailtm()
    own = svc.create(1, domain="own.com")[0]["address"]
    assert svc.db.get_provider_account(own) is None
    fake.down = True                                            # mail.tm stops answering
    made = svc.create(5)                                        # automatic: own.com takes over
    assert {a["address"].split("@")[1] for a in made} == {"own.com"}
    assert svc.messages(made[0]["address"]) == []               # Mailpit off, nothing to read


def test_removed_domain_is_not_brought_back_by_config_or_sync(env, tmp_path):
    svc, fake = env
    svc.enable_mailtm()
    svc.db.delete_domain("own.com")
    svc.db.delete_domain("free.tm")
    again = MailService(Settings(db_path=str(tmp_path / "m.db"), mailpit_url="", domains=("own.com",)),
                        mailtm=svc.mailtm)
    again.sync_mailtm_domains()
    assert again.db.list_domains() == []
    with pytest.raises(NoDomainAvailable):
        again.create(1)
    again.enable_mailtm()                                       # explicit admin action restores mail.tm
    assert [d["name"] for d in again.db.list_domains()] == ["free.tm"]


def test_mailtm_dropping_a_domain_marks_it_broken(env):
    svc, fake = env
    svc.enable_mailtm()
    fake.domains = []
    svc.check_domains()
    assert svc.db.list_domains(provider="mailtm")[0]["status"] == "broken"
    assert {a["address"].split("@")[1] for a in svc.create(4)} == {"own.com"}


def test_api_enable_is_admin_only_and_user_sees_provider(env):
    svc, _ = env
    c = TestClient(create_app(svc))
    assert c.post("/api/domains/mailtm").status_code == 200    # open mode = admin
    names = {d["name"]: d["provider"] for d in c.get("/api/domains").json()["items"]}
    assert names == {"own.com": "", "free.tm": "mailtm"}


def test_refused_username_is_redrawn(env, monkeypatch):
    svc, fake = env
    svc.enable_mailtm()
    names = iter([("Richard Harris", "richard.harris1@free.tm"), ("Emma Cook", "emma.cook2@free.tm")])
    monkeypatch.setattr("mailgen.service.random_identity", lambda domain: next(names))
    fake.refuse = "richard"
    made = svc.create(1, domain="free.tm")
    assert [a["address"] for a in made] == ["emmacook2@free.tm"] and made[0]["name"] == "Emma Cook"
