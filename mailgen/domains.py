"""Mail-domain health: can a domain still receive mail? Checked through its MX records.

A domain is only marked `broken` on a definite DNS answer (domain gone, no MX, or MX that no
longer points at Cloudflare when mail arrives through the Cloudflare Worker). If the check itself
cannot run (no network, DNS-over-HTTPS down) the previous status is kept, so a flaky check never
takes a working domain out of rotation.
"""
from collections.abc import Callable
from dataclasses import dataclass

import httpx

DOH_URL = "https://cloudflare-dns.com/dns-query"
CLOUDFLARE_MX_SUFFIX = ".mx.cloudflare.net"
# Reserved / private TLDs never resolve publicly: used with a local Mailpit, not checked.
LOCAL_TLDS = frozenset({"local", "test", "localhost", "example", "invalid", "internal", "lan", "home.arpa"})

NXDOMAIN = 3


class LookupFailed(Exception):
    """The DNS query could not be completed; says nothing about the domain itself."""


@dataclass(frozen=True)
class MxAnswer:
    exists: bool              # False when DNS says the domain does not exist (NXDOMAIN)
    hosts: tuple[str, ...]    # MX targets, lowercase, without the trailing dot


Resolver = Callable[[str], MxAnswer]


def doh_resolver(http: httpx.Client) -> Resolver:
    """MX lookup over DNS-over-HTTPS (JSON API), using the app's HTTP client."""
    def resolve(name: str) -> MxAnswer:
        try:
            r = http.get(DOH_URL, params={"name": name, "type": "MX"},
                         headers={"accept": "application/dns-json"})
            r.raise_for_status()
            data = r.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise LookupFailed(str(exc)) from exc
        if data.get("Status") == NXDOMAIN:
            return MxAnswer(False, ())
        targets = (a["data"].split()[-1].rstrip(".").lower()
                   for a in data.get("Answer") or [] if a.get("type") == 15)
        # A "null MX" ("0 .", RFC 7505) has an empty target: the domain refuses all mail.
        return MxAnswer(True, tuple(t for t in targets if t))
    return resolve


def is_local(name: str) -> bool:
    return any(name == tld or name.endswith("." + tld) for tld in LOCAL_TLDS)


def diagnose(name: str, resolve: Resolver, via_cloudflare: bool) -> tuple[str, str] | None:
    """(status, detail) for a domain, or None when the check could not run."""
    if is_local(name):
        return "local", "Local domain (Mailpit), not checked"
    try:
        answer = resolve(name)
    except LookupFailed:
        return None
    if not answer.exists:
        return "broken", "Domain does not exist (NXDOMAIN)"
    if not answer.hosts:
        return "broken", "No MX record: mail cannot be delivered"
    mx = ", ".join(answer.hosts)
    if via_cloudflare and not any(h.endswith(CLOUDFLARE_MX_SUFFIX) for h in answer.hosts):
        return "broken", f"MX does not point to Cloudflare Email Routing: {mx}"
    return "ok", f"MX: {mx}"
