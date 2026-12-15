import sqlite3
from contextlib import contextmanager
from datetime import timedelta

from .db_domains import DomainStore
from .sql_pg import PostgresBackend, is_postgres_url
from .timeutil import now

SCHEMA = """
CREATE TABLE IF NOT EXISTS addresses (
    address    TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    label      TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    id          INTEGER PRIMARY KEY,
    source_id   TEXT NOT NULL,
    address     TEXT NOT NULL REFERENCES addresses(address) ON DELETE CASCADE,
    sender      TEXT NOT NULL,
    subject     TEXT NOT NULL,
    body_text   TEXT NOT NULL,
    body_html   TEXT NOT NULL,
    received_at TEXT NOT NULL,
    UNIQUE (source_id, address)
);
CREATE TABLE IF NOT EXISTS users (
    id           INTEGER PRIMARY KEY,
    username     TEXT NOT NULL UNIQUE COLLATE NOCASE,
    display_name TEXT NOT NULL DEFAULT '',
    email        TEXT NOT NULL DEFAULT '',
    role         TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('admin', 'user')),
    active       INTEGER NOT NULL DEFAULT 1,
    created_at   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS api_keys (
    id           INTEGER PRIMARY KEY,
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name         TEXT NOT NULL DEFAULT '',
    prefix       TEXT NOT NULL,
    key_hash     TEXT NOT NULL UNIQUE,
    created_at   TEXT NOT NULL,
    last_used_at TEXT,
    revoked_at   TEXT
);
CREATE TABLE IF NOT EXISTS domains (
    name       TEXT PRIMARY KEY,
    active     INTEGER NOT NULL DEFAULT 1,           -- admin switch: 0 = never pick for new addresses
    status     TEXT NOT NULL DEFAULT 'unknown',      -- ok | broken | unknown | local (last MX check)
    detail     TEXT NOT NULL DEFAULT '',
    checked_at TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS provider_accounts (     -- mailboxes hosted by a provider such as mail.tm
    address    TEXT PRIMARY KEY REFERENCES addresses(address) ON DELETE CASCADE,
    provider   TEXT NOT NULL,
    account_id TEXT NOT NULL,
    password   TEXT NOT NULL,                     -- random, only opens that throwaway mailbox
    token      TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at TEXT NOT NULL
);
"""

USER_FIELDS = ("display_name", "email", "role", "active")
# A user with their key and address counts (password_hash is dropped before it leaves db.py).
USER_SELECT = (
    "SELECT u.*,"
    " (SELECT COUNT(*) FROM api_keys k WHERE k.user_id = u.id AND k.revoked_at IS NULL) AS key_count,"
    " (SELECT COUNT(*) FROM addresses a WHERE a.owner_id = u.id) AS address_count"
    " FROM users u")
# Copy order for `import_from`: parents before the rows that reference them.
TABLES = ("users", "api_keys", "addresses", "messages", "domains", "provider_accounts", "sessions")


class SqliteBackend:
    integrity_error = sqlite3.IntegrityError

    def __init__(self, path: str):
        self.path = path
        with self.connect() as c:
            _sqlite_schema(c)

    @contextmanager
    def connect(self, atomic: bool = False):   # every SQLite block is one transaction already
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def reset_identities(self, conn) -> None:   # SQLite ids follow MAX(id) by themselves
        pass

    def close(self) -> None:
        pass


def _sqlite_schema(c) -> None:
    """Create the tables, and add columns that older mailgen.db files do not have yet."""
    c.executescript(SCHEMA)
    if "owner_id" not in {r["name"] for r in c.execute("PRAGMA table_info(addresses)")}:
        c.execute("ALTER TABLE addresses ADD COLUMN owner_id INTEGER")
    if "password_hash" not in {r["name"] for r in c.execute("PRAGMA table_info(users)")}:
        c.execute("ALTER TABLE users ADD COLUMN password_hash TEXT NOT NULL DEFAULT ''")
    domain_cols = {r["name"] for r in c.execute("PRAGMA table_info(domains)")}
    if "provider" not in domain_cols:   # '' = own domain (MX -> Cloudflare / Mailpit)
        c.execute("ALTER TABLE domains ADD COLUMN provider TEXT NOT NULL DEFAULT ''")
    if "removed" not in domain_cols:    # soft delete: config never re-adds a removed domain
        c.execute("ALTER TABLE domains ADD COLUMN removed INTEGER NOT NULL DEFAULT 0")
    c.execute("CREATE INDEX IF NOT EXISTS idx_addresses_owner ON addresses(owner_id)")


class Database(DomainStore):
    """All storage. `target` is a SQLite file path, or a postgres:// URL (e.g. Supabase)."""

    def __init__(self, target: str):
        self.target = target
        self.backend = PostgresBackend(target) if is_postgres_url(target) else SqliteBackend(target)
        self.IntegrityError = self.backend.integrity_error   # e.g. username already taken

    def connect(self, atomic: bool = False):
        """A connection for one method. Postgres runs each statement on its own unless `atomic`."""
        return self.backend.connect(atomic)

    def close(self) -> None:
        self.backend.close()

    def import_from(self, source: "Database") -> dict[str, int]:
        """Copy every row of `source` into this (empty) database, keeping ids. Rows that already
        exist are skipped, so running it twice is harmless. Returns the number of rows per table."""
        counts = {}
        with source.connect() as src, self.connect(atomic=True) as dst:
            for table in TABLES:
                rows = [dict(r) for r in src.execute(f"SELECT * FROM {table}")]  # noqa: S608 - fixed names
                for row in rows:
                    cols = ", ".join(row)
                    marks = ", ".join("?" * len(row))
                    dst.execute(f"INSERT OR IGNORE INTO {table} ({cols}) VALUES ({marks})",  # noqa: S608
                                tuple(row.values()))
                counts[table] = len(rows)
            self.backend.reset_identities(dst)
        return counts

    def add_address(self, address: str, name: str, label: str, owner_id: int | None = None) -> bool:
        with self.connect() as c:
            cur = c.execute(
                "INSERT OR IGNORE INTO addresses (address, name, label, created_at, owner_id)"
                " VALUES (?, ?, ?, ?, ?)",
                (address, name, label, now(), owner_id),
            )
            return cur.rowcount == 1

    def get_address(self, address: str):
        with self.connect() as c:
            row = c.execute("SELECT * FROM addresses WHERE address = ?", (address,)).fetchone()
            return dict(row) if row else None

    def list_addresses(self, label: str | None = None, owner_id: int | None = None):
        """`owner_id=None` lists everything; pass an id to see only that user's addresses."""
        where, args = [], []
        if label is not None:
            where.append("label = ?")
            args.append(label)
        if owner_id is not None:
            where.append("owner_id = ?")
            args.append(owner_id)
        sql = "SELECT * FROM addresses" + (" WHERE " + " AND ".join(where) if where else "")
        with self.connect() as c:
            return [dict(r) for r in c.execute(sql + " ORDER BY created_at DESC", args)]

    def delete_address(self, address: str) -> bool:
        with self.connect() as c:
            return c.execute("DELETE FROM addresses WHERE address = ?", (address,)).rowcount == 1

    def delete_addresses(self, addresses: list[str], owner_id: int | None = None) -> int:
        """One statement for the whole batch (the API caps it at 500 addresses)."""
        unique = list(dict.fromkeys(addresses))
        if not unique:
            return 0
        sql = f"DELETE FROM addresses WHERE address IN ({', '.join('?' * len(unique))})"  # noqa: S608 - only ?s
        args = unique
        if owner_id is not None:
            sql, args = sql + " AND owner_id = ?", [*unique, owner_id]
        with self.connect() as c:
            return c.execute(sql, args).rowcount

    def add_message(self, source_id, address, sender, subject, text, html, received_at=None) -> bool:
        with self.connect() as c:
            cur = c.execute(
                "INSERT OR IGNORE INTO messages (source_id, address, sender, subject, body_text,"
                " body_html, received_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (source_id, address, sender, subject, text, html, received_at or now()),
            )
            return cur.rowcount == 1

    def has_message(self, source_id: str, address: str) -> bool:
        with self.connect() as c:
            return c.execute(
                "SELECT 1 FROM messages WHERE source_id = ? AND address = ?", (source_id, address)
            ).fetchone() is not None

    def list_messages(self, address: str):
        with self.connect() as c:
            return [dict(r) for r in c.execute(
                "SELECT * FROM messages WHERE address = ? ORDER BY received_at DESC, id DESC",
                (address,),
            )]

    def cleanup(self, days: int) -> int:
        """Xoá địa chỉ (kèm thư) được tạo cách đây quá `days` ngày."""
        with self.connect() as c:
            return c.execute(
                "DELETE FROM addresses WHERE created_at <= ?", (now(-timedelta(days=days)),)
            ).rowcount

    # --- users -------------------------------------------------------------------------
    def create_user(self, username: str, display_name: str, email: str, role: str,
                    password_hash: str = "") -> dict:
        """Raises self.IntegrityError when the username is taken (case-insensitive)."""
        with self.connect() as c:
            new_id = c.execute(
                "INSERT INTO users (username, display_name, email, role, password_hash, created_at)"
                " VALUES (?, ?, ?, ?, ?, ?) RETURNING id",
                (username, display_name, email, role, password_hash, now())).fetchone()["id"]
            return self._user(c, new_id)

    @staticmethod
    def _public_user(row) -> dict:
        user = {k: v for k, v in dict(row).items() if k != "password_hash"}
        return {**user, "active": bool(row["active"]), "has_password": bool(row["password_hash"])}

    @classmethod
    def _user(cls, c, user_id: int) -> dict | None:
        row = c.execute(USER_SELECT + " WHERE u.id = ?", (user_id,)).fetchone()
        return cls._public_user(row) if row else None

    def get_user(self, user_id: int) -> dict | None:
        with self.connect() as c:
            return self._user(c, user_id)

    def list_users(self) -> list[dict]:
        with self.connect() as c:
            return [self._public_user(r) for r in c.execute(USER_SELECT + " ORDER BY u.created_at, u.id")]

    def has_users(self) -> bool:
        with self.connect() as c:
            return c.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None

    def count_active_admins(self, excluding: int | None = None) -> int:
        with self.connect() as c:
            return c.execute(
                "SELECT COUNT(*) AS n FROM users WHERE role = 'admin' AND active = 1 AND id IS NOT ?",
                (excluding,)).fetchone()["n"]

    def update_user(self, user_id: int, **fields) -> dict | None:
        changes = {k: v for k, v in fields.items() if k in USER_FIELDS and v is not None}
        with self.connect() as c:
            if changes:
                sets = ", ".join(f"{k} = ?" for k in changes)
                c.execute(f"UPDATE users SET {sets} WHERE id = ?",  # noqa: S608 - keys are whitelisted
                          (*[int(v) if k == "active" else v for k, v in changes.items()], user_id))
            return self._user(c, user_id)

    def delete_user(self, user_id: int) -> bool:
        """Removes the user and their keys; their addresses are kept but become unowned."""
        with self.connect(atomic=True) as c:
            c.execute("UPDATE addresses SET owner_id = NULL WHERE owner_id = ?", (user_id,))
            return c.execute("DELETE FROM users WHERE id = ?", (user_id,)).rowcount == 1

    # --- API keys ----------------------------------------------------------------------
    def create_key(self, user_id: int, name: str, prefix: str, key_hash: str) -> dict:
        with self.connect() as c:
            new_id = c.execute(
                "INSERT INTO api_keys (user_id, name, prefix, key_hash, created_at) VALUES (?, ?, ?, ?, ?)"
                " RETURNING id", (user_id, name, prefix, key_hash, now())).fetchone()["id"]
            return self._key(c, new_id)

    @staticmethod
    def _key(c, key_id: int) -> dict | None:
        row = c.execute("SELECT id, user_id, name, prefix, created_at, last_used_at, revoked_at"
                        " FROM api_keys WHERE id = ?", (key_id,)).fetchone()
        return dict(row) if row else None

    def list_keys(self, user_id: int) -> list[dict]:
        with self.connect() as c:
            return [dict(r) for r in c.execute(
                "SELECT id, user_id, name, prefix, created_at, last_used_at, revoked_at"
                " FROM api_keys WHERE user_id = ? ORDER BY id DESC", (user_id,))]

    def revoke_key(self, user_id: int, key_id: int) -> bool:
        with self.connect() as c:
            return c.execute(
                "UPDATE api_keys SET revoked_at = ? WHERE id = ? AND user_id = ? AND revoked_at IS NULL",
                (now(), key_id, user_id)).rowcount == 1

    def find_key_owner(self, key_hash: str) -> dict | None:
        """The active user behind a non-revoked key, or None. Also stamps last_used_at."""
        with self.connect() as c:
            row = c.execute(
                "SELECT k.id AS key_id, u.id AS user_id, u.username, u.role FROM api_keys k"
                " JOIN users u ON u.id = k.user_id"
                " WHERE k.key_hash = ? AND k.revoked_at IS NULL AND u.active = 1", (key_hash,)).fetchone()
            if row:
                c.execute("UPDATE api_keys SET last_used_at = ? WHERE id = ?", (now(), row["key_id"]))
            return dict(row) if row else None

    # --- passwords & sessions ----------------------------------------------------------
    def find_login(self, username: str) -> dict | None:
        """Id, password hash, and active flag for a username (case-insensitive), or None."""
        with self.connect() as c:
            row = c.execute("SELECT id, password_hash, active FROM users WHERE lower(username) = lower(?)",
                            (username,)).fetchone()
            return dict(row) if row else None

    def set_password(self, user_id: int, password_hash: str) -> bool:
        with self.connect() as c:
            return c.execute("UPDATE users SET password_hash = ? WHERE id = ?",
                             (password_hash, user_id)).rowcount == 1

    def create_session(self, user_id: int, token_hash: str, ttl: timedelta) -> None:
        with self.connect() as c:
            c.execute("DELETE FROM sessions WHERE expires_at < ?", (now(),))
            c.execute("INSERT INTO sessions (token_hash, user_id, expires_at) VALUES (?, ?, ?)",
                      (token_hash, user_id, now(ttl)))

    def find_session_owner(self, token_hash: str) -> dict | None:
        with self.connect() as c:
            row = c.execute(
                "SELECT u.id AS user_id, u.username, u.role FROM sessions s JOIN users u ON u.id = s.user_id"
                " WHERE s.token_hash = ? AND s.expires_at > ? AND u.active = 1",
                (token_hash, now())).fetchone()
            return dict(row) if row else None

    def delete_sessions(self, user_id: int, keep: str | None = None) -> None:
        """Sign a user out everywhere, except the session whose hash is `keep`."""
        with self.connect() as c:
            c.execute("DELETE FROM sessions WHERE user_id = ? AND token_hash IS NOT ?", (user_id, keep))

    def delete_session(self, token_hash: str) -> None:
        with self.connect() as c:
            c.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
