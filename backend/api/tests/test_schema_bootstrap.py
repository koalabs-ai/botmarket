"""A fresh checkout must be able to start from backend/schema.sql alone.

The catalog DB is not versioned (it is rebuilt by the ingesters), so the
schema file is the only way a new deployment or a public clone gets tables.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import api.db
from api.main import app
from api.rate_limit import limiter

SCHEMA = Path(__file__).resolve().parents[2] / "schema.sql"


@pytest.fixture()
def empty_db(tmp_path, monkeypatch):
    db_file = tmp_path / "fresh.db"
    conn = sqlite3.connect(db_file)
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    conn.close()
    monkeypatch.setattr(api.db, "DB_PATH", str(db_file))
    limiter.enabled = False
    yield db_file
    limiter.enabled = True


def test_schema_applies_twice(tmp_path):
    conn = sqlite3.connect(tmp_path / "x.db")
    sql = SCHEMA.read_text(encoding="utf-8")
    conn.executescript(sql)
    conn.executescript(sql)  # idempotent: IF NOT EXISTS everywhere
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for t in ("mcp_servers", "agents", "skills", "tools", "protocols", "submissions",
              "mcp_servers_fts"):
        assert t in tables


def test_schema_covers_every_table_the_test_fixtures_define(tmp_path):
    """conftest.py carries the hand-written schema the API is tested against;
    every table it defines must exist in the shipped schema.sql too."""
    import re

    conftest = (Path(__file__).parent / "conftest.py").read_text(encoding="utf-8")
    wanted = set(re.findall(r"CREATE TABLE(?: IF NOT EXISTS)? (\w+)", conftest))
    conn = sqlite3.connect(tmp_path / "y.db")
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    have = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert wanted and wanted <= have, sorted(wanted - have)


def test_api_answers_on_an_empty_schema(empty_db):
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        stats = client.get("/v1/stats")
        assert stats.status_code == 200
        assert stats.json()["mcps"] == 0
        assert client.get("/v1/search", params={"q": "postgres"}).status_code == 200
