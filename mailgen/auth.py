"""API-key authentication and the request principal."""
import hashlib
import secrets
from dataclasses import dataclass

KEY_PREFIX = "mg_"
SESSION_PREFIX = "ms_"
SCRYPT = {"n": 2**14, "r": 8, "p": 1}


@dataclass(frozen=True)
class Principal:
    """Who is calling. `user_id` is None for the env API_KEY ("root") and for open mode."""
    user_id: int | None
    username: str
    role: str

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


ROOT = Principal(None, "root", "admin")
ANONYMOUS = Principal(None, "anonymous", "admin")


def hash_key(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def new_key() -> tuple[str, str, str]:
    """Return (secret shown once, short prefix kept for display, sha256 kept for lookup)."""
    secret = KEY_PREFIX + secrets.token_urlsafe(32)
    return secret, secret[:len(KEY_PREFIX) + 8], hash_key(secret)


def same(a: str, b: str) -> bool:
    return secrets.compare_digest(a.encode(), b.encode())


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **SCRYPT)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    """Constant-time check; an empty/garbled `stored` (no password set) never matches."""
    try:
        scheme, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        calc = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), **SCRYPT)
        return secrets.compare_digest(calc, bytes.fromhex(digest))
    except ValueError:
        return False


DUMMY_HASH = hash_password(secrets.token_urlsafe(8))   # burn the same time for unknown usernames


def new_session_token() -> str:
    return SESSION_PREFIX + secrets.token_urlsafe(32)
