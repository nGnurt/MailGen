"""Mail-domain and provider-mailbox storage, mixed into `Database` (needs its `connect()`)."""
from .timeutil import now

# A removed domain stays in the table (removed = 1) so that MAIL_DOMAINS does not add it back.
LIVE = "removed = 0"


def _domain(row) -> dict:
    return {**dict(row), "active": bool(row["active"]), "removed": bool(row["removed"])}


class DomainStore:
    # --- domains ------------------------------------------------------------------------
    def seed_domain(self, name: str, provider: str = "") -> None:
        """Add a configured domain once; never brings back one an admin removed."""
        with self.connect() as c:
            c.execute("INSERT OR IGNORE INTO domains (name, provider, created_at) VALUES (?, ?, ?)",
                      (name, provider, now()))

    def add_domain(self, name: str, provider: str = "") -> bool:
        """Admin add: new, or restore a removed one. False if it is already in the list."""
        with self.connect() as c:
            if c.execute("INSERT OR IGNORE INTO domains (name, provider, created_at) VALUES (?, ?, ?)",
                         (name, provider, now())).rowcount:
                return True
            return c.execute(f"UPDATE domains SET removed = 0, active = 1, provider = ? WHERE name = ? AND NOT ({LIVE})",
                             (provider, name)).rowcount == 1

    def get_domain(self, name: str) -> dict | None:
        with self.connect() as c:
            row = c.execute(f"SELECT * FROM domains WHERE name = ? AND {LIVE}", (name,)).fetchone()
            return _domain(row) if row else None

    def list_domains(self, provider: str | None = None) -> list[dict]:
        """Live domains with their address count and the time of the last mail they received."""
        where, args = LIVE, []
        if provider is not None:
            where, args = where + " AND provider = ?", [provider]
        with self.connect() as c:
            rows = c.execute(
                "SELECT d.*,"
                " (SELECT COUNT(*) FROM addresses a WHERE a.address LIKE '%@' || d.name) AS address_count,"
                " (SELECT MAX(m.received_at) FROM messages m WHERE m.address LIKE '%@' || d.name) AS last_mail_at"
                f" FROM domains d WHERE {where} ORDER BY d.created_at, d.name", args).fetchall()
            return [_domain(r) for r in rows]

    def usable_domains(self) -> list[dict]:
        """Domains new addresses may use: live, switched on and not failing their last check."""
        with self.connect() as c:
            return [{"name": r["name"], "provider": r["provider"]} for r in c.execute(
                f"SELECT name, provider FROM domains WHERE {LIVE} AND active = 1 AND status != 'broken'"
                " ORDER BY created_at, name")]

    def set_domain_active(self, name: str, active: bool) -> bool:
        with self.connect() as c:
            return c.execute(f"UPDATE domains SET active = ? WHERE name = ? AND {LIVE}",
                             (int(active), name)).rowcount == 1

    def set_domain_status(self, name: str, status: str, detail: str) -> None:
        with self.connect() as c:
            c.execute("UPDATE domains SET status = ?, detail = ?, checked_at = ? WHERE name = ?",
                      (status, detail, now(), name))

    def delete_domain(self, name: str) -> bool:
        """Remove from use and from the list; its addresses and mail stay."""
        with self.connect() as c:
            return c.execute(f"UPDATE domains SET removed = 1, active = 0 WHERE name = ? AND {LIVE}",
                             (name,)).rowcount == 1

    # --- provider mailboxes (e.g. mail.tm) ----------------------------------------------
    def add_provider_account(self, address: str, provider: str, account_id: str, password: str) -> None:
        with self.connect() as c:
            c.execute("INSERT INTO provider_accounts (address, provider, account_id, password) VALUES (?, ?, ?, ?)",
                      (address, provider, account_id, password))

    def get_provider_account(self, address: str) -> dict | None:
        with self.connect() as c:
            row = c.execute("SELECT * FROM provider_accounts WHERE address = ?", (address,)).fetchone()
            return dict(row) if row else None

    def set_provider_token(self, address: str, token: str) -> None:
        with self.connect() as c:
            c.execute("UPDATE provider_accounts SET token = ? WHERE address = ?", (token, address))
