"""Run the whole suite against Postgres when TEST_DATABASE_URL is set (e.g. a local container):

    docker run -d --name mailgen-pg -e POSTGRES_PASSWORD=test -p 127.0.0.1:55432:5432 postgres:17-alpine
    TEST_DATABASE_URL=postgresql://postgres:test@127.0.0.1:55432/postgres python -m pytest -q

Every MailService then shares one Postgres database, emptied before each test, instead of a
temporary SQLite file. Without the variable the suite uses SQLite, as before.
"""
import os

import pytest

PG_URL = os.environ.get("TEST_DATABASE_URL", "")
_shared = {}


def _pg_database():
    from mailgen.db import Database

    if "db" not in _shared:
        _shared["db"] = Database(PG_URL)
    return _shared["db"]


@pytest.fixture(autouse=True)
def postgres_backend(monkeypatch):
    if not PG_URL:
        yield
        return
    db = _pg_database()
    with db.connect() as c:
        c.execute("TRUNCATE sessions, provider_accounts, messages, addresses, api_keys, users, domains, address_history"
                  " RESTART IDENTITY CASCADE")
    monkeypatch.setattr("mailgen.service.Database", lambda _target: db)
    yield


def pytest_sessionfinish(session, exitstatus):
    if "db" in _shared:
        _shared["db"].close()
