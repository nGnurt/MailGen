import os
import re
from dataclasses import dataclass

DOMAIN_RE = re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)+")
PUBLIC_PROVIDERS = frozenset({
    "gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "msn.com", "yahoo.com",
    "icloud.com", "me.com", "aol.com", "proton.me", "protonmail.com", "gmx.com", "mail.com", "yandex.com",
})


def check_domain_name(name: str) -> str:
    """Normalise and validate a mail domain; raises ValueError with a readable reason."""
    name = name.strip().lower().rstrip(".")
    if not DOMAIN_RE.fullmatch(name) or len(name) > 253:
        raise ValueError(f"Domain không hợp lệ: {name!r}")
    if name in PUBLIC_PROVIDERS:
        raise ValueError(f"{name} là nhà cung cấp email công cộng: chỉ dùng domain bạn sở hữu")
    return name


# Every address expires: after this many days it (and its mail) is deleted; only a history row stays.
TTL_MIN_DAYS, TTL_MAX_DAYS = 7, 10

SERVERLESS_DB = "/tmp/mailgen.db"   # only writable place on Vercel; wiped when the instance is recycled


@dataclass(frozen=True)
class Settings:
    domain: str = ""                      # MAIL_DOMAIN: one domain (kept for compatibility); none by default
    domains: tuple[str, ...] = ()         # MAIL_DOMAINS: several, comma separated; wins over `domain`
    db_path: str = "mailgen.db"
    database_url: str = ""                # DATABASE_URL env only (secret): postgres://… e.g. Supabase; wins over db_path
    mailpit_url: str = ""  # để trống nếu chỉ dùng Cloudflare
    api_key: str = ""
    ingest_token: str = ""
    domain_check_hours: float = 6         # DOMAIN_CHECK_HOURS: 0 turns the periodic MX check off
    address_ttl_days: int = TTL_MIN_DAYS  # ADDRESS_TTL_DAYS: default lifetime of a new address (7-10)

    @property
    def database(self) -> str:
        """Where data lives: the Postgres URL when set, else the SQLite file."""
        return self.database_url or self.db_path

    def __post_init__(self):
        configured = self.domains or ((self.domain,) if self.domain.strip() else ())
        names = tuple(dict.fromkeys(check_domain_name(d) for d in configured))
        object.__setattr__(self, "domains", names)   # may be empty: domains then come from the admin page / mail.tm
        object.__setattr__(self, "domain", names[0] if names else "")
        if self.domain_check_hours < 0:
            raise ValueError("DOMAIN_CHECK_HOURS phải >= 0")
        if not TTL_MIN_DAYS <= self.address_ttl_days <= TTL_MAX_DAYS:
            raise ValueError(f"ADDRESS_TTL_DAYS phải từ {TTL_MIN_DAYS} đến {TTL_MAX_DAYS}")
        # Nhận thư từ Cloudflare nghĩa là app lộ ra Internet -> bắt buộc khoá API quản lý.
        if self.ingest_token and not self.api_key:
            raise ValueError("Đã đặt INGEST_TOKEN thì phải đặt cả API_KEY")

    @classmethod
    def from_env(cls) -> "Settings":
        env = os.environ.get
        # Serverless (Vercel sets VERCEL=1): the code folder is read-only, only /tmp is writable,
        # and no process stays alive to run the periodic MX check.
        serverless = bool(env("VERCEL"))
        return cls(
            domain=env("MAIL_DOMAIN", cls.domain).strip().lower(),
            domains=tuple(d for d in env("MAIL_DOMAINS", "").split(",") if d.strip()),
            db_path=env("DB_PATH", SERVERLESS_DB if serverless else cls.db_path),
            database_url=env("DATABASE_URL", "").strip(),
            mailpit_url=env("MAILPIT_URL", cls.mailpit_url).rstrip("/"),
            api_key=env("API_KEY", ""),
            ingest_token=env("INGEST_TOKEN", ""),
            domain_check_hours=float(env("DOMAIN_CHECK_HOURS", 0 if serverless else cls.domain_check_hours)),
            address_ttl_days=int(env("ADDRESS_TTL_DAYS", cls.address_ttl_days)),
        )
