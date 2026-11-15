"""Tests for api.scripts.ingest.pulsemcp_sunset — freeze of the dead source.

Fully offline: the script never touches the network (it is a DB-side
maintenance update, not a scraper), so tests run against a throwaway
in-memory SQLite DB with the relevant mcp_servers columns.
"""

from __future__ import annotations

import sqlite3

import pytest

from api.scripts.ingest import pulsemcp_sunset

_SCHEMA = """
CREATE TABLE mcp_servers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    slug TEXT UNIQUE NOT NULL,
    description TEXT,
    url TEXT,
    github_url TEXT,
    category TEXT DEFAULT 'general',
    author TEXT,
    stars INTEGER DEFAULT 0,
    source TEXT,
    status TEXT DEFAULT 'active',
    created_at TEXT DEFAULT (datetime('now')),
    source_url TEXT,
    sources TEXT,
    canonical_key TEXT,
    ingested_at TEXT
);
"""

_ROWS = [
    # (slug, source, sources, status)
    ("pulse-fetch", "pulsemcp", '["pulsemcp"]', "active"),
    ("pulse-git", "pulsemcp", '["pulsemcp"]', "active"),
    ("pulse-old", "pulsemcp", '["pulsemcp"]', "deprecated"),  # already frozen
    ("smithery-fetch", "smithery", '["smithery", "pulsemcp"]', "active"),
    ("glama-git", "glama.ai", '["glama.ai"]', "active"),
]


@pytest.fixture()
def conn():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript(_SCHEMA)
    for i, (slug, source, sources, status) in enumerate(_ROWS):
        db.execute(
            "INSERT INTO mcp_servers (name, slug, url, source, sources, status)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (f"Server {i}", slug, f"https://example.com/{slug}",
             source, sources, status),
        )
    db.commit()  # main()'s dry-run path rolls back; keep the seed durable
    yield db
    db.close()


def test_dry_run_reports_without_writing(conn):
    counts = pulsemcp_sunset.mark_deprecated(conn, dry_run=True)
    assert counts == {"scanned": 3, "deprecated": 2, "already_deprecated": 1}
    statuses = {
        r["slug"]: r["status"]
        for r in conn.execute("SELECT slug, status FROM mcp_servers")
    }
    assert statuses["pulse-fetch"] == "active"  # unchanged
    assert statuses["pulse-git"] == "active"


def test_apply_marks_only_pulsemcp_active_rows(conn):
    counts = pulsemcp_sunset.mark_deprecated(conn, dry_run=False)
    assert counts == {"scanned": 3, "deprecated": 2, "already_deprecated": 1}
    statuses = {
        r["slug"]: r["status"]
        for r in conn.execute("SELECT slug, status FROM mcp_servers")
    }
    assert statuses["pulse-fetch"] == "deprecated"
    assert statuses["pulse-git"] == "deprecated"
    assert statuses["pulse-old"] == "deprecated"
    # merged rows from other sources stay active even with 'pulsemcp'
    # inside their sources JSON — their own scraper keeps them fresh
    assert statuses["smithery-fetch"] == "active"
    assert statuses["glama-git"] == "active"
    # nothing deleted
    assert conn.execute("SELECT COUNT(*) FROM mcp_servers").fetchone()[0] == 5


def test_apply_is_idempotent(conn):
    pulsemcp_sunset.mark_deprecated(conn, dry_run=False)
    second = pulsemcp_sunset.mark_deprecated(conn, dry_run=False)
    assert second == {"scanned": 3, "deprecated": 0, "already_deprecated": 3}


def test_verbose_lists_marked_slugs(conn, capsys):
    pulsemcp_sunset.mark_deprecated(conn, dry_run=True, verbose=True)
    out = capsys.readouterr().out
    assert "pulse-fetch" in out and "pulse-git" in out
    assert "pulse-old" not in out  # already deprecated -> not listed
    assert "smithery-fetch" not in out


def test_summary_line_format():
    line = pulsemcp_sunset.summary_line(
        {"scanned": 3, "deprecated": 2, "already_deprecated": 1})
    assert line == ("source=pulsemcp-sunset scanned=3 deprecated=2 "
                    "already_deprecated=1 errors=0")


def _file_db(tmp_path, monkeypatch):
    """Seed a real file DB and point the script's get_db() at it.

    main() closes its connection, so post-conditions are checked through a
    fresh connection instead of the one the script used."""
    path = tmp_path / "test.db"
    db = sqlite3.connect(path)
    db.executescript(_SCHEMA)
    for i, (slug, source, sources, status) in enumerate(_ROWS):
        db.execute(
            "INSERT INTO mcp_servers (name, slug, url, source, sources, status)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (f"Server {i}", slug, f"https://example.com/{slug}",
             source, sources, status),
        )
    db.commit()
    db.close()
    monkeypatch.setattr(pulsemcp_sunset, "get_db", lambda: sqlite3.connect(path))
    return path


def test_main_defaults_to_dry_run(tmp_path, monkeypatch, capsys):
    path = _file_db(tmp_path, monkeypatch)
    assert pulsemcp_sunset.main([]) == 0
    out = capsys.readouterr().out
    assert "dry-run" in out and "deprecated=2" in out
    check = sqlite3.connect(path)
    row = check.execute(
        "SELECT status FROM mcp_servers WHERE slug='pulse-fetch'").fetchone()
    assert row[0] == "active"  # rolled back, nothing written
    check.close()


def test_main_apply_writes(tmp_path, monkeypatch, capsys):
    path = _file_db(tmp_path, monkeypatch)
    assert pulsemcp_sunset.main(["--apply"]) == 0
    out = capsys.readouterr().out
    assert "source=pulsemcp-sunset" in out and "dry-run" not in out
    check = sqlite3.connect(path)
    n = check.execute(
        "SELECT COUNT(*) FROM mcp_servers"
        " WHERE source='pulsemcp' AND status='deprecated'").fetchone()[0]
    assert n == 3
    check.close()
