"""Tests for api.export — the public JSONL/CSV catalog dump.

Exercises the pure logic (which rows are exported, the allowlisted columns,
the JSONL and CSV serialisation) against small on-disk SQLite DBs. Never
touches the live catalog DB and never writes to it.
"""

from __future__ import annotations

import csv
import io
import json
import sqlite3

import pytest

from api import export as ex

_SCHEMA = """
CREATE TABLE mcp_servers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL, slug TEXT UNIQUE NOT NULL, description TEXT,
    url TEXT, github_url TEXT, category TEXT, stars INTEGER,
    source TEXT, status TEXT DEFAULT 'active', source_url TEXT, sources TEXT,
    listed INTEGER DEFAULT 1
);
CREATE TABLE agents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL, slug TEXT UNIQUE NOT NULL, description TEXT,
    url TEXT, github_url TEXT, category TEXT, stars INTEGER,
    source TEXT, status TEXT DEFAULT 'active', source_url TEXT, sources TEXT
);
CREATE TABLE skills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL, slug TEXT UNIQUE NOT NULL, description TEXT,
    url TEXT, source TEXT, source_url TEXT, sources TEXT,
    status TEXT DEFAULT 'active', listed INTEGER DEFAULT 1
);
"""


def _mk(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    return conn


@pytest.fixture()
def db(tmp_path):
    path = str(tmp_path / "export.db")
    conn = _mk(path)
    conn.commit()
    conn.close()
    return path


def _conn(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


# ---------------------------------------------------------------------------
# META
# ---------------------------------------------------------------------------

def test_meta_carries_licence_and_attribution():
    assert "CC-BY" in ex.META["license"]
    assert ex.META.get("attribution")


# ---------------------------------------------------------------------------
# records()
# ---------------------------------------------------------------------------

def test_records_only_exports_active_rows(db):
    conn = _conn(db)
    conn.execute(
        "INSERT INTO mcp_servers(name, slug, source, status) VALUES (?,?,?,?)",
        ("Live", "live", "glama", "active"),
    )
    conn.execute(
        "INSERT INTO mcp_servers(name, slug, source, status) VALUES (?,?,?,?)",
        ("Dead", "dead", "glama", "inactive"),
    )
    conn.commit()
    recs = ex.records(conn, "mcps")
    assert [r["slug"] for r in recs] == ["live"]
    conn.close()


def test_records_skips_unlisted_rows_when_listed_column_exists(db):
    conn = _conn(db)
    conn.execute(
        "INSERT INTO mcp_servers(name, slug, source, status, listed) VALUES (?,?,?,?,?)",
        ("Shown", "shown", "glama", "active", 1),
    )
    conn.execute(
        "INSERT INTO mcp_servers(name, slug, source, status, listed) VALUES (?,?,?,?,?)",
        ("Hidden", "hidden", "glama", "active", 0),
    )
    conn.commit()
    recs = ex.records(conn, "mcps")
    assert [r["slug"] for r in recs] == ["shown"]
    conn.close()


def test_records_only_exports_allowlisted_columns(db):
    conn = _conn(db)
    conn.execute(
        "INSERT INTO mcp_servers(name, slug, description, url, github_url, category,"
        " stars, source, status, source_url, sources)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        ("A", "a", "d", "u", "g", "c", 5, "glama", "active", "https://x/a", '["glama"]'),
    )
    conn.commit()
    rec = ex.records(conn, "mcps")[0]
    assert set(rec) <= set(ex.ALLOWED_COLUMNS)
    assert "id" not in rec and "status" not in rec and "listed" not in rec
    assert rec["source"] == "glama"
    assert rec["source_url"] == "https://x/a"
    assert rec["sources"] == '["glama"]'
    conn.close()


def test_records_are_ordered_by_id(db):
    conn = _conn(db)
    for i, slug in enumerate(["c", "a", "b"]):
        conn.execute(
            "INSERT INTO mcp_servers(name, slug, source, status) VALUES (?,?,?,?)",
            (slug.upper(), slug, "glama", "active"),
        )
    conn.commit()
    recs = ex.records(conn, "mcps")
    assert [r["slug"] for r in recs] == ["c", "a", "b"]
    conn.close()


def test_records_works_for_agents_and_skills(db):
    conn = _conn(db)
    conn.execute(
        "INSERT INTO agents(name, slug, source, status) VALUES (?,?,?,?)",
        ("Agent A", "agent-a", "github", "active"),
    )
    conn.execute(
        "INSERT INTO skills(name, slug, source, status, listed) VALUES (?,?,?,?,?)",
        ("Skill A", "skill-a", "git", "active", 1),
    )
    conn.commit()
    assert ex.records(conn, "agents")[0]["slug"] == "agent-a"
    assert ex.records(conn, "skills")[0]["slug"] == "skill-a"
    conn.close()


def test_records_unknown_kind_raises(db):
    conn = _conn(db)
    with pytest.raises(ValueError):
        ex.records(conn, "nope")
    conn.close()


def test_records_missing_table_is_empty(db):
    conn = _conn(db)
    conn.execute("DROP TABLE mcp_servers")
    conn.commit()
    assert ex.records(conn, "mcps") == []
    conn.close()


# ---------------------------------------------------------------------------
# to_jsonl() / to_csv()
# ---------------------------------------------------------------------------

def test_to_jsonl_one_object_per_line():
    recs = [{"name": "A", "slug": "a"}, {"name": "B", "slug": "b"}]
    lines = ex.to_jsonl(recs).splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["name"] == "A"


def test_to_jsonl_empty_is_empty_string():
    assert ex.to_jsonl([]) == ""


def test_to_csv_has_header_and_escapes_names():
    recs = [{"name": "A, B", "slug": "a", "description": 'say "hi"'}]
    rows = list(csv.DictReader(io.StringIO(ex.to_csv(recs))))
    assert len(rows) == 1
    assert rows[0]["name"] == "A, B"
    assert rows[0]["slug"] == "a"
    assert rows[0]["description"] == 'say "hi"'


def test_to_csv_header_lists_the_columns():
    header = ex.to_csv([{"name": "A"}]).splitlines()[0]
    assert header.split(",") == list(ex.CSV_COLUMNS)
