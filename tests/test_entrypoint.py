"""Deploy entrypoint: hosts such as Vercel import a module-level FastAPI `app` from app.py."""
import importlib

from fastapi import FastAPI
from fastapi.testclient import TestClient

from mailgen.config import SERVERLESS_DB, Settings


def test_vercel_defaults_use_tmp_and_skip_periodic_check(monkeypatch):
    for name in ("DB_PATH", "DOMAIN_CHECK_HOURS", "MAIL_DOMAIN", "MAIL_DOMAINS", "INGEST_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("VERCEL", "1")
    s = Settings.from_env()
    assert s.db_path == SERVERLESS_DB
    assert s.domain_check_hours == 0


def test_explicit_env_wins_on_vercel(monkeypatch):
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("DB_PATH", "custom.db")
    monkeypatch.setenv("DOMAIN_CHECK_HOURS", "3")
    s = Settings.from_env()
    assert (s.db_path, s.domain_check_hours) == ("custom.db", 3)


def test_root_app_module_exposes_fastapi_app(monkeypatch, tmp_path):
    for name in ("VERCEL", "MAIL_DOMAIN", "MAIL_DOMAINS", "INGEST_TOKEN", "API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DB_PATH", str(tmp_path / "entry.db"))
    monkeypatch.setenv("DOMAIN_CHECK_HOURS", "0")
    module = importlib.reload(importlib.import_module("app"))
    assert isinstance(module.app, FastAPI)
    with TestClient(module.app) as client:
        assert client.get("/login").status_code == 200
        assert client.get("/static/core.js").status_code == 200


def test_no_database_url_in_source():
    # The connection string holds the DB password: it comes from the DATABASE_URL variable only.
    # A default here would also point every test at that real database.
    assert Settings().database_url == ""
