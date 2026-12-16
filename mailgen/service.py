"""Nghiệp vụ dùng chung cho API và CLI."""
import csv
import hashlib
import io
import logging
import secrets
import time
from datetime import timedelta
from email import message_from_bytes, policy

import httpx

from .config import Settings
from .db import Database
from .db_history import HISTORY_COLUMNS
from .domains import Resolver, diagnose, doh_resolver
from .extract import extract
from .generator import random_identity
from .mailtm import PROVIDER as MAILTM, MailTm, MailTmError
from .paging import Paged

log = logging.getLogger("mailgen")


# Fixed texts: the web UI translates them, the CLI prints its own message.
DOMAIN_UNAVAILABLE = "This domain is switched off, broken or unknown"
NO_USABLE_DOMAIN = "No usable mail domain left: all are switched off or broken"
PROVIDER_DOWN = "The mail provider for this domain is not responding"

# Expired addresses are deleted at most this often per process. Vercel runs no background job,
# so the purge rides on API requests; expired addresses are hidden from the API in the meantime.
PURGE_EVERY = 300.0
HISTORY_CSV_LIMIT = 50_000


def csv_safe(value) -> str:
    """Neutralise CSV/formula injection when the file is opened in Excel."""
    text = "" if value is None else str(value)
    return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


class NoDomainAvailable(Exception):
    """No mail domain can take new addresses (all switched off or broken), or the one asked for can't."""


class ProviderUnavailable(Exception):
    """The mail provider behind the requested domain (e.g. mail.tm) refused or did not answer."""


class MailService:
    def __init__(self, settings: Settings, http: httpx.Client | None = None, resolver: Resolver | None = None,
                 mailtm: MailTm | None = None):
        self.settings = settings
        self.db = Database(settings.database)
        self.http = http or httpx.Client(timeout=10)
        self.resolve = resolver or doh_resolver(self.http)
        self.mailtm = mailtm or MailTm(self.http)
        self._next_purge = 0.0
        for name in settings.domains:   # configured once; a domain an admin removed stays removed
            self.db.seed_domain(name)

    def pick_domain(self, wanted: str | None = None, skip: frozenset = frozenset()) -> dict:
        """`wanted` if it can take new addresses, else a random healthy domain (failover)."""
        usable = [d for d in self.db.usable_domains() if d["name"] not in skip]
        if wanted:
            match = [d for d in usable if d["name"] == wanted]
            if not match:
                raise NoDomainAvailable(DOMAIN_UNAVAILABLE)
            return match[0]
        if not usable:
            raise NoDomainAvailable(NO_USABLE_DOMAIN)
        return secrets.choice(usable)

    def purge_expired(self, force: bool = False) -> int:
        """Delete expired addresses (history rows stay). Throttled unless `force`; never raises."""
        if not force and time.monotonic() < self._next_purge:
            return 0
        self._next_purge = time.monotonic() + PURGE_EVERY
        try:
            gone = self.db.purge_expired()
        except Exception:   # housekeeping must never break the request it rides on
            log.exception("Dọn địa chỉ hết hạn thất bại")
            return 0
        if gone:
            log.info("Đã xoá %d địa chỉ hết hạn", gone)
        return gone

    def create(self, count: int = 1, label: str = "", owner_id: int | None = None,
               domain: str | None = None, ttl_days: int | None = None, owner_username: str = "") -> list[dict]:
        """`ttl_days`: lifetime of the new addresses (default ADDRESS_TTL_DAYS); `owner_username`
        is written to the history so the creator stays known even if the account is deleted."""
        ttl = timedelta(days=ttl_days or self.settings.address_ttl_days)
        created, attempts, failing = [], 0, set()
        while len(created) < count:
            attempts += 1
            if attempts > count * 5:
                raise RuntimeError("Không sinh đủ địa chỉ không trùng")
            picked = self.pick_domain(domain, frozenset(failing))
            name, address = random_identity(picked["name"])
            if self.db.get_address(address):
                continue
            if picked["provider"] == MAILTM:
                local, _, host = address.partition("@")
                address = f"{local.replace('.', '')}@{host}"   # mail.tm keeps no dots in usernames
                if self.db.get_address(address):
                    continue
                try:
                    password = secrets.token_urlsafe(18)
                    account_id, address = self.mailtm.create_account(address, password)
                except MailTmError as exc:
                    if exc.status == 422:      # address already taken at mail.tm: draw another
                        continue
                    if domain:
                        raise ProviderUnavailable(PROVIDER_DOWN) from exc
                    log.warning("mail.tm lỗi khi tạo %s (%s): chuyển sang domain khác", address, exc)
                    failing.add(picked["name"])   # failover inside this request
                    continue
            if self.db.add_address(address, name, label, owner_id, ttl=ttl, provider=picked["provider"],
                                   owner_username=owner_username):
                if picked["provider"] == MAILTM:
                    self.db.add_provider_account(address, MAILTM, account_id, password)
                created.append(self.db.get_address(address))
        return created

    def sync(self, address: str) -> None:
        """Kéo thư mới của một địa chỉ về SQLite: từ mail.tm nếu hộp thư nằm ở đó, không thì từ Mailpit."""
        account = self.db.get_provider_account(address)
        if account and account["provider"] == MAILTM:
            self.sync_mailtm(account)
            return
        base = self.settings.mailpit_url
        if not base:
            return
        try:
            r = self.http.get(f"{base}/api/v1/search",
                              params={"query": f'addressed:"{address}"', "limit": 50})
            r.raise_for_status()
            for item in r.json().get("messages") or []:
                recipients = {
                    (p.get("Address") or "").lower()
                    for key in ("To", "Cc", "Bcc") for p in item.get(key) or []
                }
                if address not in recipients or self.db.has_message(item["ID"], address):
                    continue
                d = self.http.get(f"{base}/api/v1/message/{item['ID']}")
                d.raise_for_status()
                m = d.json()
                self.db.add_message(
                    item["ID"], address, (m.get("From") or {}).get("Address", ""),
                    m.get("Subject", ""), m.get("Text", ""), m.get("HTML", ""),
                )
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("Không đọc được Mailpit: %s", exc)

    def sync_mailtm(self, account: dict) -> None:
        address = account["address"]

        def fresh_token() -> str:
            token = self.mailtm.token(address, account["password"])
            self.db.set_provider_token(address, token)
            return token

        try:
            token = account["token"] or fresh_token()
            try:
                listing = self.mailtm.messages(token)
            except MailTmError as exc:
                if exc.status != 401:       # expired token: log in again once
                    raise
                token = fresh_token()
                listing = self.mailtm.messages(token)
            for item in listing:
                source = f"{MAILTM}:{item['id']}"
                if self.db.has_message(source, address):
                    continue
                m = self.mailtm.message(token, item["id"])
                self.db.add_message(source, address, (m.get("from") or {}).get("address", ""),
                                    m.get("subject", ""), m.get("text", ""), "\n".join(m.get("html") or []),
                                    m.get("createdAt"))
        except MailTmError as exc:
            log.warning("Không đọc được hộp thư mail.tm của %s: %s", address, exc)

    def ingest_raw(self, recipient: str, sender: str, raw: bytes) -> bool:
        """Lưu thư thô (RFC 822) do Cloudflare Worker gửi đến. Bỏ qua địa chỉ chưa tạo."""
        recipient = recipient.strip().lower()
        if not self.db.get_address(recipient):
            return False
        msg = message_from_bytes(raw, policy=policy.default)

        def body(kind):
            part = msg.get_body(preferencelist=(kind,))
            if part is None:
                return ""
            try:
                return part.get_content()
            except (LookupError, ValueError):  # charset lạ
                return (part.get_payload(decode=True) or b"").decode("utf-8", "replace")

        return self.db.add_message(
            hashlib.sha256(raw).hexdigest(), recipient, str(msg.get("From", sender)),
            str(msg.get("Subject", "")), body("plain"), body("html"),
        )

    def messages(self, address: str) -> list[dict]:
        return self.page_messages(address).items

    def page_messages(self, address: str, limit: int | None = None, offset: int = 0) -> Paged:
        """Fetch new mail first, then one page of the inbox (newest first) with codes and links."""
        self.sync(address)
        page = self.db.page_messages(address, limit, offset)
        return Paged([{**m, **extract(m["subject"], m["body_text"], m["body_html"])} for m in page.items], page.total)

    def latest(self, address: str, wait: float = 0, interval: float = 1.0) -> dict | None:
        """Thư mới nhất; nếu chưa có thì chờ tối đa `wait` giây."""
        deadline = time.monotonic() + wait
        while True:
            found = self.messages(address)
            if found:
                return found[0]
            if time.monotonic() >= deadline:
                return None
            time.sleep(interval)

    def enable_mailtm(self) -> list[dict]:
        """Add every public mail.tm domain (restoring ones an admin removed earlier)."""
        for d in self.mailtm.domains():
            self.db.add_domain(d["domain"].lower(), MAILTM)
        return self.sync_mailtm_domains()

    def sync_mailtm_domains(self) -> list[dict]:
        """Mark mail.tm domains ok/broken from mail.tm's own list; new ones are added."""
        try:
            offered = {d["domain"].lower(): d.get("isActive", True) for d in self.mailtm.domains()}
        except MailTmError as exc:
            log.warning("Không lấy được danh sách domain của mail.tm: %s", exc)
            return self.db.list_domains()
        for name in offered:
            self.db.seed_domain(name, MAILTM)
        for d in self.db.list_domains(provider=MAILTM):
            if d["name"] not in offered:
                self.db.set_domain_status(d["name"], "broken", "No longer offered by mail.tm")
            elif not offered[d["name"]]:
                self.db.set_domain_status(d["name"], "broken", "Disabled by mail.tm")
            else:
                self.db.set_domain_status(d["name"], "ok", "Hosted by mail.tm")
        return self.db.list_domains()

    def check_domains(self, names: list[str] | None = None) -> list[dict]:
        """Re-check own domains' MX records (a failed lookup keeps the old status); mail.tm domains
        are checked against mail.tm's list."""
        if not names and self.db.list_domains(provider=MAILTM):
            self.sync_mailtm_domains()
        via_cloudflare = bool(self.settings.ingest_token)
        own = [d["name"] for d in self.db.list_domains(provider="")]
        for name in [n for n in (names or own) if n in own]:
            result = diagnose(name, self.resolve, via_cloudflare)
            if result is None:
                log.warning("Không kiểm tra được domain %s (lỗi tra DNS), giữ trạng thái cũ", name)
                continue
            if result[0] == "broken":
                log.warning("Domain %s hỏng: %s", name, result[1])
            self.db.set_domain_status(name, *result)
        return self.db.list_domains()

    def export_csv(self, owner_id: int | None = None) -> str:
        cols = ("address", "name", "label", "created_at", "expires_at")
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(cols)
        for a in self.db.list_addresses(owner_id=owner_id):
            writer.writerow([csv_safe(a[k]) for k in cols])
        return out.getvalue()

    def history_csv(self, query: str = "", status: str = "all") -> str:
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(HISTORY_COLUMNS)
        for row in self.db.list_history(query, status, HISTORY_CSV_LIMIT, 0)["items"]:
            writer.writerow([csv_safe(row[k]) for k in HISTORY_COLUMNS])
        return out.getvalue()
