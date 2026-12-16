"""Storage behaviour that must match on SQLite and on Postgres (TEST_DATABASE_URL, see conftest)."""
from datetime import timedelta

import pytest

from mailgen.db import Database
from mailgen.sql_pg import translate

from .conftest import PG_URL, _pg_database


@pytest.fixture
def db(tmp_path):
    return _pg_database() if PG_URL else Database(str(tmp_path / "s.db"))


def test_username_is_unique_ignoring_case(db):
    db.create_user("Alice", "", "", "user", "h")
    with pytest.raises(db.IntegrityError):
        db.create_user("alice", "", "", "user", "h")
    assert db.find_login("ALICE")["password_hash"] == "h"


def test_counts_and_null_safe_comparison(db):
    admin = db.create_user("root", "", "", "admin")
    assert db.count_active_admins() == 1
    assert db.count_active_admins(excluding=admin["id"]) == 0
    db.create_session(admin["id"], "keep", timedelta(hours=1))
    db.create_session(admin["id"], "drop", timedelta(hours=1))
    db.delete_sessions(admin["id"], keep="keep")
    assert db.find_session_owner("keep") and not db.find_session_owner("drop")


def test_import_from_sqlite_keeps_ids_and_continues_numbering(db, tmp_path):
    source = Database(str(tmp_path / "old.db"))
    for name in ("u1", "u2", "u3"):
        source.create_user(name, name.upper(), "", "user", "hash-" + name)
    source.delete_user(2)                       # a gap: ids 1 and 3
    source.create_key(3, "ci", "mk_x", "digest")
    source.add_address("a@x.com", "A", "", owner_id=3)
    source.add_message("m1", "a@x.com", "s@x.com", "Hi", "code 123456", "")
    source.seed_domain("x.com")

    counts = db.import_from(source)
    assert counts["users"] == 2 and counts["messages"] == 1
    assert [u["id"] for u in db.list_users()] == [3, 1]   # newest first
    assert db.find_login("u3")["password_hash"] == "hash-u3"
    assert db.list_keys(3)[0]["prefix"] == "mk_x"
    assert db.list_messages("a@x.com")[0]["subject"] == "Hi"
    assert db.import_from(source)["users"] == 2       # running again skips existing rows
    assert db.create_user("new", "", "", "user")["id"] == 4   # numbering goes on after the copy


def test_translate_sqlite_dialect_to_postgres():
    assert translate("INSERT OR IGNORE INTO t (a) VALUES (?)", True) == \
        "INSERT INTO t (a) VALUES (%s) ON CONFLICT DO NOTHING"
    assert translate("SELECT 1 WHERE x IS NOT ? AND y LIKE '%@' || z", True) == \
        "SELECT 1 WHERE x IS DISTINCT FROM %s AND y LIKE '%%@' || z"
    assert translate("SELECT '%' FROM t", False) == "SELECT '%' FROM t"


@pytest.mark.skipif(not PG_URL, reason="Postgres only")
def test_postgres_tables_have_row_level_security(db):
    with db.connect() as c:
        rows = c.execute("SELECT relname, relrowsecurity FROM pg_class WHERE relkind = 'r'"
                         " AND relnamespace = 'public'::regnamespace AND relname IN"
                         " ('users', 'sessions', 'api_keys', 'addresses', 'messages', 'domains',"
                         " 'provider_accounts')").fetchall()
    assert len(rows) == 7 and all(r["relrowsecurity"] for r in rows)


def test_supabase_url_parameters_libpq_rejects_are_dropped():
    import psycopg

    from mailgen.sql_pg import clean_url

    url = clean_url("postgres://u:p%40ss@h.pooler.supabase.com:6543/postgres?sslmode=require&supa=base-pooler.x")
    assert url == "postgres://u:p%40ss@h.pooler.supabase.com:6543/postgres?sslmode=require"
    assert psycopg.conninfo.conninfo_to_dict(url)["password"] == "p@ss"   # libpq accepts it now
