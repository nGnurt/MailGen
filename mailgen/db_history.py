"""Address lifetime and history.

Every address expires (`expires_at`); expired ones are deleted with their mail to keep the
database small. Each address also gets one row in `address_history` when it is created. That row
is never deleted: it keeps who made the address, when, on which domain, and when, why and by whom
it was removed, so old addresses can still be traced.
"""
from .paging import paginate
from .timeutil import now

HISTORY_STATUSES = ("all", "active", "deleted")
HISTORY_COLUMNS = ("id", "address", "domain", "provider", "label", "owner_id", "owner_username", "created_at",
                   "expires_at", "deleted_at", "delete_reason", "deleted_by", "message_count")

# Removal reasons stored in address_history.delete_reason.
EXPIRED, DELETED, CLEANUP = "expired", "deleted", "cleanup"

# Addresses that existed before the history table get one row each (domain = text after "@").
# `{domain}` differs per dialect: SQLite has no split_part, Postgres has no instr.
BACKFILL_HISTORY = """
INSERT INTO address_history (address, domain, provider, label, owner_id, owner_username, created_at, expires_at)
SELECT a.address, {domain}, COALESCE(p.provider, ''), a.label, a.owner_id, COALESCE(u.username, ''),
       a.created_at, a.expires_at
FROM addresses a
LEFT JOIN users u ON u.id = a.owner_id
LEFT JOIN provider_accounts p ON p.address = a.address
WHERE NOT EXISTS (SELECT 1 FROM address_history h WHERE h.address = a.address AND h.deleted_at IS NULL)
"""
SQLITE_DOMAIN = "substr(a.address, instr(a.address, '@') + 1)"
PG_DOMAIN = "split_part(a.address, '@', 2)"


def _like(text: str) -> str:
    """`text` as a LIKE pattern matching it anywhere, with its own % and _ taken literally."""
    escaped = text.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


class HistoryStore:
    """Mixed into Database: needs `self.connect(atomic)`."""

    @staticmethod
    def _log_created(c, row: dict) -> None:
        c.execute(
            "INSERT INTO address_history (address, domain, provider, label, owner_id, owner_username,"
            " created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (row["address"], row["address"].partition("@")[2], row["provider"], row["label"], row["owner_id"],
             row["owner_username"], row["created_at"], row["expires_at"]))

    @staticmethod
    def _remove(c, where: str, args: list, reason: str, actor: str) -> int:
        """Delete the addresses matching `where` (their mail goes with them) and close their
        history rows first, while the mail can still be counted. Call inside one transaction."""
        c.execute(
            "UPDATE address_history SET deleted_at = ?, delete_reason = ?, deleted_by = ?,"
            " message_count = (SELECT COUNT(*) FROM messages m WHERE m.address = address_history.address)"
            f" WHERE deleted_at IS NULL AND address IN (SELECT address FROM addresses WHERE {where})",  # noqa: S608
            (now(), reason, actor, *args))
        return c.execute(f"DELETE FROM addresses WHERE {where}", args).rowcount  # noqa: S608 - fixed SQL

    def purge_expired(self) -> int:
        """Delete every address whose lifetime is over. Returns how many went."""
        with self.connect(atomic=True) as c:
            return self._remove(c, "expires_at <= ?", [now()], EXPIRED, "system")

    @staticmethod
    def _history_filter(query: str, status: str) -> tuple[str, list]:
        where, args = [], []
        if query.strip():
            where.append("(lower(address) LIKE ? ESCAPE '\\' OR lower(owner_username) LIKE ? ESCAPE '\\'"
                         " OR lower(label) LIKE ? ESCAPE '\\')")
            args += [_like(query.strip())] * 3
        if status == "active":
            where.append("deleted_at IS NULL")
        elif status == "deleted":
            where.append("deleted_at IS NOT NULL")
        return (" WHERE " + " AND ".join(where)) if where else "", args

    def list_history(self, query: str = "", status: str = "all", limit: int | None = 50, offset: int = 0) -> dict:
        """Newest first. `query` matches address, creator or label; `status`: all | active | deleted."""
        where, args = self._history_filter(query, status)
        cols = ", ".join(HISTORY_COLUMNS)
        with self.connect() as c:
            page = paginate(c, f"SELECT {cols} FROM address_history{where} ORDER BY created_at DESC, id DESC",  # noqa: S608
                            args, limit, offset)
            return {"total": page.total, "items": page.items}
