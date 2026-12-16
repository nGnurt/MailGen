import pytest
from fastapi.testclient import TestClient

from mailgen.api import create_app
from mailgen.config import Settings
from mailgen.domains import LookupFailed, MxAnswer, diagnose
from mailgen.service import MailService, NoDomainAvailable

CF = ("route1.mx.cloudflare.net", "route2.mx.cloudflare.net")


def fake_dns(table):
    """Resolver backed by a dict: name -> MxAnswer, or an exception to raise."""
    def resolve(name):
        answer = table.get(name, MxAnswer(False, ()))
        if isinstance(answer, Exception):
            raise answer
        return answer
    return resolve


def make(tmp_path, domains=("a.com", "b.com"), dns=None, **kw):
    settings = Settings(db_path=str(tmp_path / "d.db"), mailpit_url="", domains=domains, **kw)
    return MailService(settings, resolver=fake_dns(dns or {d: MxAnswer(True, CF) for d in domains}))


def domains_of(created):
    return {a["address"].split("@")[1] for a in created}


def test_settings_accept_a_list_and_reject_public_providers():
    s = Settings(domains=(" A.com ", "b.org", "a.com"))
    assert s.domains == ("a.com", "b.org") and s.domain == "a.com"
    assert Settings().domains == () and Settings().domain == ""   # nothing implicit
    with pytest.raises(ValueError):
        Settings(domains=("ok.com", "gmail.com"))
    with pytest.raises(ValueError):
        Settings(domains=("not a domain",))


def test_new_addresses_spread_over_healthy_domains_and_skip_switched_off(tmp_path):
    svc = make(tmp_path)
    assert domains_of(svc.create(40)) == {"a.com", "b.com"}
    svc.db.set_domain_active("a.com", False)
    assert domains_of(svc.create(20)) == {"b.com"}
    assert domains_of(svc.create(3, domain="b.com")) == {"b.com"}
    with pytest.raises(NoDomainAvailable):
        svc.create(1, domain="a.com")


def test_broken_domain_fails_over_and_comes_back_when_fixed(tmp_path):
    dns = {"a.com": MxAnswer(False, ()), "b.com": MxAnswer(True, CF)}
    svc = make(tmp_path, dns=dns)
    svc.check_domains()
    assert svc.db.get_domain("a.com")["status"] == "broken"
    assert domains_of(svc.create(20)) == {"b.com"}            # backup takes over
    dns["a.com"] = MxAnswer(True, CF)
    svc.check_domains()
    assert domains_of(svc.create(40)) == {"a.com", "b.com"}   # repaired domain is used again
    dns["a.com"] = dns["b.com"] = MxAnswer(True, ())
    svc.check_domains()
    with pytest.raises(NoDomainAvailable):
        svc.create(1)


def test_failed_lookup_keeps_previous_status(tmp_path):
    dns = {"a.com": MxAnswer(True, CF), "b.com": MxAnswer(True, CF)}
    svc = make(tmp_path, dns=dns)
    svc.check_domains()
    dns["a.com"] = LookupFailed("timeout")
    svc.check_domains()
    assert svc.db.get_domain("a.com")["status"] == "ok"


def test_diagnose_rules():
    ok = fake_dns({"x.com": MxAnswer(True, CF), "gone.com": MxAnswer(False, ()),
                   "nomx.com": MxAnswer(True, ()), "other.com": MxAnswer(True, ("mx.other.net",))})
    assert diagnose("x.com", ok, True)[0] == "ok"
    assert diagnose("gone.com", ok, True)[0] == "broken"
    assert diagnose("nomx.com", ok, False)[0] == "broken"
    assert diagnose("other.com", ok, True)[0] == "broken"      # mail would not reach the Worker
    assert diagnose("other.com", ok, False)[0] == "ok"         # fine without Cloudflare ingest
    assert diagnose("test.local", ok, True)[0] == "local"
    assert diagnose("x.com", fake_dns({"x.com": LookupFailed("down")}), True) is None


def test_domain_api_permissions_and_second_domain_receives_mail(tmp_path):
    svc = make(tmp_path, api_key="root", ingest_token="tok")
    c = TestClient(create_app(svc))
    root = {"X-API-Key": "root"}
    user = c.post("/api/users", json={"username": "ann"}, headers=root).json()
    ann = {"X-API-Key": user["key"]["key"]}

    assert c.post("/api/domains", json={"name": "c.com"}, headers=ann).status_code == 403
    assert c.post("/api/domains", json={"name": "gmail.com"}, headers=root).status_code == 422
    made = c.post("/api/domains", json={"name": "C.com"}, headers=root)
    assert made.status_code == 201 and made.json()["name"] == "c.com"
    assert made.json()["status"] == "broken"                   # fake DNS does not know c.com
    assert c.post("/api/domains", json={"name": "c.com"}, headers=root).status_code == 409

    assert c.patch("/api/domains/a.com", json={"active": False}, headers=root).json()["active"] is False
    assert c.get("/api/domains", headers=ann).json()["items"] == [{"name": "b.com", "provider": ""}]
    assert "status" in c.get("/api/domains", headers=root).json()["items"][0]
    assert c.post("/api/addresses", json={"domain": "a.com"}, headers=ann).status_code == 409

    address = c.post("/api/addresses", json={}, headers=ann).json()[0]["address"]
    assert address.endswith("@b.com")
    raw = b"From: x@y.z\r\nSubject: Code 123456\r\n\r\nYour code is 123456"
    stored = c.post("/ingest", content=raw, headers={"x-ingest-token": "tok", "x-rcpt-to": address})
    assert stored.json() == {"stored": True}
    b = next(d for d in c.get("/api/domains", headers=root).json()["items"] if d["name"] == "b.com")
    assert b["address_count"] == 1 and b["last_mail_at"]
    assert c.delete("/api/domains/c.com", headers=root).status_code == 204
    assert c.post("/api/domains/check", headers=ann).status_code == 403


def test_doh_resolver_parses_answers_and_null_mx():
    import httpx
    from mailgen.domains import doh_resolver

    answers = {
        "good.com": {"Status": 0, "Answer": [{"type": 15, "data": "10 route1.mx.cloudflare.net."}]},
        "nullmx.com": {"Status": 0, "Answer": [{"type": 15, "data": "0 ."}]},
        "gone.com": {"Status": 3},
    }
    transport = httpx.MockTransport(lambda req: httpx.Response(200, json=answers[req.url.params["name"]]))
    resolve = doh_resolver(httpx.Client(transport=transport))
    assert resolve("good.com") == MxAnswer(True, ("route1.mx.cloudflare.net",))
    assert diagnose("nullmx.com", resolve, False)[0] == "broken"
    assert resolve("gone.com").exists is False
    down = doh_resolver(httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(503))))
    with pytest.raises(LookupFailed):
        down("good.com")
