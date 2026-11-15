"""Tests for Phase F0 dedupe: canonical_key, merge_duplicates, migration.

Uses its own tmp_path SQLite fixture (same pattern as conftest.client but
without booting the FastAPI app — these exercise the ingest layer directly).
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from api.scripts import migrate_v3_provenance
from api.scripts.ingest.dedupe import canonical_key, merge_duplicates

_SCHEMA = """
CREATE TABLE agents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    slug TEXT UNIQUE NOT NULL,
    description TEXT,
    url TEXT,
    category TEXT DEFAULT 'general',
    source TEXT,
    status TEXT DEFAULT 'active',
    registered_at TEXT,
    updated_at TEXT
);
CREATE TABLE mcp_servers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    slug TEXT UNIQUE NOT NULL,
    description TEXT,
    url TEXT,
    github_url TEXT,
    category TEXT DEFAULT 'general',
    stars INTEGER DEFAULT 0,
    source TEXT,
    status TEXT DEFAULT 'active',
    created_at TEXT
);
CREATE TABLE skills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_id INTEGER REFERENCES agents(id),
    name TEXT NOT NULL,
    description TEXT,
    tags TEXT,
    created_at TEXT
);
CREATE TABLE tools (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    slug TEXT UNIQUE NOT NULL,
    description TEXT,
    url TEXT,
    category TEXT,
    source TEXT,
    status TEXT DEFAULT 'active',
    created_at TEXT
);
CREATE TABLE frameworks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    slug TEXT UNIQUE NOT NULL,
    description TEXT,
    url TEXT,
    github_url TEXT,
    stars INTEGER DEFAULT 0,
    category TEXT,
    source TEXT,
    status TEXT DEFAULT 'active',
    created_at TEXT
);
"""

# Same GitHub repo scraped by 3 sources (slug prefixes), plus 1 distinct row.
_MCP_ROWS = [
    # name, slug, description, url, github_url, category, stars, source, created_at
    ("Postgres MCP", "smithery-postgres-mcp", "short",
     "https://smithery.ai/server/postgres-mcp",
     "https://github.com/postgres/mcp.git", "database", 10,
     "smithery", "2026-01-01 00:00:00"),
    ("Postgres MCP", "pulse-postgres-mcp",
     "the longest description of the postgres mcp server",
     "https://pulsemcp.com/servers/postgres-mcp",
     "https://github.com/postgres/mcp", "database", 250,
     "pulsemcp", "2026-02-01 00:00:00"),
    ("Postgres MCP", "glama-postgres-mcp", "medium length desc",
     "https://glama.ai/mcp/servers/postgres-mcp",
     "https://www.github.com/Postgres/MCP/", "database", 40,
     "glama.ai", "2026-03-01 00:00:00"),
    ("Weather MCP", "weather-mcp", "distinct server",
     "https://example.com/weather-mcp", None, "weather", 5,
     "curated", "2026-01-15 00:00:00"),
]


@pytest.fixture()
def db(tmp_path):
    conn = sqlite3.connect(tmp_path / "dedupe-test.db")
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    conn.execute(
        "INSERT INTO agents(name, slug, url) VALUES('Coinnect', 'coinnect',"
        " 'https://coinnect.bot')"
    )
    conn.executemany(
        "INSERT INTO mcp_servers(name, slug, description, url, github_url,"
        " category, stars, source, created_at) VALUES(?,?,?,?,?,?,?,?,?)",
        _MCP_ROWS,
    )
    conn.executemany(
        "INSERT INTO skills(agent_id, name) VALUES(?, ?)",
        [(1, "Quote"), (1, "Quote"), (1, "Corridors")],  # dup name -> slug -2
    )
    conn.commit()
    migrate_v3_provenance.run(conn)  # adds provenance cols + backfills
    yield conn
    conn.close()


# ---------- canonical_key ----------


@pytest.mark.parametrize(
    "url, github_url, expected",
    [
        ("https://github.com/Owner/Repo/", None, "owner/repo"),
        ("https://github.com/owner/repo.git", None, "owner/repo"),
        ("http://www.github.com/Owner/Repo", None, "owner/repo"),
        ("https://GitHub.COM/OWNER/REPO", None, "owner/repo"),
        ("git@github.com:owner/repo.git", None, "owner/repo"),
        ("https://github.com/a/b/tree/main?x=1#readme", None, "a/b/tree/main"),
        # no-github fallback keeps the domain
        ("https://smithery.ai/servers/foo", None, "smithery.ai/servers/foo"),
        # github_url preferred over url
        ("https://example.com/x", "https://github.com/a/b", "a/b"),
        (None, None, None),
        ("", "", None),
        (None, "   ", None),
    ],
)
def test_canonical_key(url, github_url, expected):
    assert canonical_key(url, github_url) == expected


# ---------- migration ----------


def test_migration_is_idempotent(db):
    migrate_v3_provenance.run(db)  # second run must not fail or duplicate
    cols = {r[1] for r in db.execute("PRAGMA table_info(mcp_servers)")}
    assert {"source_url", "sources", "canonical_key", "ingested_at"} <= cols
    row = db.execute(
        "SELECT sources, ingested_at, canonical_key FROM mcp_servers"
        " WHERE slug='pulse-postgres-mcp'"
    ).fetchone()
    assert json.loads(row["sources"]) == ["pulsemcp"]
    assert row["ingested_at"] == "2026-02-01 00:00:00"
    assert row["canonical_key"] == "postgres/mcp"
    assert db.execute("SELECT COUNT(*) FROM mcp_servers").fetchone()[0] == 4


def test_skills_slug_generation(db):
    slugs = [
        r[0]
        for r in db.execute("SELECT slug FROM skills ORDER BY id").fetchall()
    ]
    assert slugs == ["coinnect-quote", "coinnect-quote-2", "coinnect-corridors"]
    # UNIQUE index exists
    idx = db.execute(
        "SELECT name FROM sqlite_master WHERE type='index'"
        " AND name='idx_skills_slug'"
    ).fetchone()
    assert idx is not None


# ---------- merge_duplicates ----------


def test_merge_dry_run_writes_nothing(db):
    rep = merge_duplicates(db, "mcp_servers", dry_run=True)
    assert rep["duplicate_groups"] == 1
    assert rep["rows_merged"] == 2
    assert rep["rows_after"] == 2
    grp = rep["groups"][0]
    assert grp["canonical_key"] == "postgres/mcp"
    assert db.execute("SELECT COUNT(*) FROM mcp_servers").fetchone()[0] == 4


def test_merge_apply(db):
    rep = merge_duplicates(db, "mcp_servers", dry_run=False)
    db.commit()
    assert rep["duplicate_groups"] == 1
    assert rep["rows_merged"] == 2
    assert db.execute("SELECT COUNT(*) FROM mcp_servers").fetchone()[0] == 2

    kept = db.execute(
        "SELECT * FROM mcp_servers WHERE canonical_key='postgres/mcp'"
    ).fetchone()
    # highest stars wins the keeper slot; its original source label survives
    assert kept["slug"] == "pulse-postgres-mcp"
    assert kept["source"] == "pulsemcp"
    assert kept["stars"] == 250
    assert set(json.loads(kept["sources"])) == {"smithery", "pulsemcp", "glama.ai"}
    assert kept["description"] == (
        "the longest description of the postgres mcp server"
    )
    assert kept["ingested_at"] == "2026-01-01 00:00:00"  # earliest
    assert kept["category"] == "database"

    # untouched distinct row still there
    assert db.execute(
        "SELECT COUNT(*) FROM mcp_servers WHERE slug='weather-mcp'"
    ).fetchone()[0] == 1

    # merge is itself idempotent: nothing left to merge
    rep2 = merge_duplicates(db, "mcp_servers", dry_run=False)
    assert rep2["duplicate_groups"] == 0
    assert rep2["rows_merged"] == 0


def test_merge_requires_provenance_columns(tmp_path):
    conn = sqlite3.connect(tmp_path / "raw.db")
    conn.row_factory = sqlite3.Row
    conn.execute(
        "CREATE TABLE mcp_servers (id INTEGER PRIMARY KEY, source TEXT)"
    )
    with pytest.raises(RuntimeError, match="migrate_v3_provenance"):
        merge_duplicates(conn, "mcp_servers")
    conn.close()


def test_same_source_group_is_skipped(db):
    """Monorepo guard: N distinct servers from one source sharing a repo URL
    must NOT merge (mirrors the 17 official modelcontextprotocol/servers rows).
    """
    db.executemany(
        "INSERT INTO mcp_servers(name, slug, github_url, stars, source,"
        " created_at) VALUES(?,?,?,?,?,?)",
        [
            ("Filesystem", "official-filesystem",
             "https://github.com/modelcontextprotocol/servers", 0,
             "official", "2026-01-01 00:00:00"),
            ("Slack", "official-slack",
             "https://github.com/modelcontextprotocol/servers", 0,
             "official", "2026-01-01 00:00:00"),
        ],
    )
    db.commit()
    # key the new rows like the migration backfill would
    for row in db.execute(
        "SELECT id, url, github_url FROM mcp_servers WHERE canonical_key IS NULL"
    ).fetchall():
        db.execute(
            "UPDATE mcp_servers SET canonical_key=? WHERE id=?",
            (canonical_key(row["url"], row["github_url"]), row["id"]),
        )
    db.commit()

    rep = merge_duplicates(db, "mcp_servers", dry_run=False)
    db.commit()
    assert rep["duplicate_groups"] == 1  # only the postgres cross-source group
    assert len(rep["skipped_groups"]) == 1
    assert rep["skipped_groups"][0]["canonical_key"] == (
        "modelcontextprotocol/servers"
    )
    # both monorepo rows survive; only the real dupes collapsed (6 - 2 = 4)
    assert db.execute("SELECT COUNT(*) FROM mcp_servers").fetchone()[0] == 4
    assert db.execute(
        "SELECT COUNT(*) FROM mcp_servers"
        " WHERE canonical_key='modelcontextprotocol/servers'"
    ).fetchone()[0] == 2
