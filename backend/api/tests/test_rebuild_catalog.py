"""Tests for api.scripts.rebuild_catalog — the 2026-10-08 open-sources
catalog rebuild. Exercises the pure logic (which rows get preserved/wiped,
slug-restore, coverage measurement, the swap's 50% gate) against small
on-disk SQLite DBs. Never invokes a real scraper subprocess or network.
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from api.scripts import rebuild_catalog as rc

_SCHEMA = """
CREATE TABLE mcp_servers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL, slug TEXT UNIQUE NOT NULL, description TEXT,
    url TEXT, github_url TEXT, category TEXT, stars INTEGER,
    source TEXT, status TEXT DEFAULT 'active',
    created_at TEXT DEFAULT (datetime('now')), source_url TEXT, sources TEXT,
    canonical_key TEXT, ingested_at TEXT
);
CREATE TABLE agents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL, slug TEXT UNIQUE NOT NULL, source TEXT,
    sources TEXT, canonical_key TEXT, registered_at TEXT DEFAULT (datetime('now'))
);
CREATE TABLE skills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_id INTEGER, name TEXT NOT NULL, slug TEXT UNIQUE NOT NULL,
    source TEXT, sources TEXT, canonical_key TEXT
);
"""


def _mk(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    return conn


def _ins(conn, table, **kw):
    cols = ",".join(kw)
    conn.execute(f"INSERT INTO {table}({cols}) VALUES({','.join('?' * len(kw))})",
                tuple(kw.values()))


@pytest.fixture()
def db(tmp_path):
    path = str(tmp_path / "t.db")
    conn = _mk(path)
    conn.commit()
    conn.close()
    return path


# ---------------------------------------------------------------------------
# row_labels / count_by_source
# ---------------------------------------------------------------------------

def test_row_labels_source_and_sources_merged():
    assert rc.row_labels("glama.ai", json.dumps(["glama.ai", "mcp.so"])) == {"glama.ai", "mcp.so"}
    assert rc.row_labels(None, None) == {""}
    assert rc.row_labels("", "not json") == {""}


def test_count_by_source(db):
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    _ins(conn, "mcp_servers", name="A", slug="a", source="mcp.so")
    _ins(conn, "mcp_servers", name="B", slug="b", source="glama.ai",
        sources=json.dumps(["glama.ai", "mcp.so"]))
    conn.commit()
    counts = rc.count_by_source(conn, "mcp_servers")
    assert counts["mcp.so"] == 2 and counts["glama.ai"] == 1
    conn.close()


# ---------------------------------------------------------------------------
# clear_catalog_table: preserve manual rows, wipe regeneratable ones
# ---------------------------------------------------------------------------

def test_clear_catalog_table_preserves_manual_rows(db):
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    _ins(conn, "mcp_servers", name="Official pick", slug="official-pick", source="official")
    _ins(conn, "mcp_servers", name="Curated", slug="curated-1", source="curated")
    _ins(conn, "mcp_servers", name="Hand seed", slug="hand-seed", source=None)
    _ins(conn, "mcp_servers", name="Glama row", slug="glama-x", source="glama.ai")
    _ins(conn, "mcp_servers", name="mcp.so row", slug="mcpso-x", source="mcp.so")
    conn.commit()

    result = rc.clear_catalog_table(conn, "mcp_servers")
    conn.commit()
    assert result == {"deleted": 2, "preserved": 3}
    remaining = {r[0] for r in conn.execute("SELECT slug FROM mcp_servers")}
    assert remaining == {"official-pick", "curated-1", "hand-seed"}
    conn.close()


def test_clear_catalog_table_mixed_source_row_is_wiped(db):
    """A row merged across a manual label AND a scraped label is NOT free —
    any scraped label in its sources list means it gets regenerated."""
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    _ins(conn, "mcp_servers", name="Mixed", slug="mixed", source="official",
        sources=json.dumps(["official", "mcp.so"]))
    conn.commit()
    result = rc.clear_catalog_table(conn, "mcp_servers")
    assert result == {"deleted": 1, "preserved": 0}
    conn.close()


def test_clear_catalog_table_missing_table_is_noop(db):
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    assert rc.clear_catalog_table(conn, "frameworks") == {"deleted": 0, "preserved": 0}
    conn.close()


# ---------------------------------------------------------------------------
# slug snapshot + restore
# ---------------------------------------------------------------------------

def test_restore_public_slugs_renames_on_canonical_key_match(db):
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    _ins(conn, "mcp_servers", name="Firecrawl", slug="glama-firecrawl",
        source="glama.ai", canonical_key="acme/firecrawl")
    conn.commit()
    snapshot = rc.snapshot_canonical_slugs(conn, "mcp_servers")
    assert snapshot == {"acme/firecrawl": "glama-firecrawl"}

    rc.clear_catalog_table(conn, "mcp_servers")
    _ins(conn, "mcp_servers", name="Firecrawl", slug="github-acme-firecrawl",
        source="github", canonical_key="acme/firecrawl")
    conn.commit()

    res = rc.restore_public_slugs(conn, "mcp_servers", snapshot)
    conn.commit()
    assert res == {"renamed": 1, "collisions": 0}
    row = conn.execute("SELECT slug FROM mcp_servers WHERE canonical_key='acme/firecrawl'").fetchone()
    assert row["slug"] == "glama-firecrawl"  # old public slug preserved
    conn.close()


def test_restore_public_slugs_skips_real_collision(db):
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    # Old public slug "glama-firecrawl" now happens to be taken by an
    # unrelated row (pathological but must not crash or steal the slug).
    _ins(conn, "mcp_servers", name="Unrelated", slug="glama-firecrawl",
        source="official", canonical_key="other/thing")
    _ins(conn, "mcp_servers", name="Firecrawl", slug="github-acme-firecrawl",
        source="github", canonical_key="acme/firecrawl")
    conn.commit()
    snapshot = {"acme/firecrawl": "glama-firecrawl"}
    res = rc.restore_public_slugs(conn, "mcp_servers", snapshot)
    assert res == {"renamed": 0, "collisions": 1}
    row = conn.execute("SELECT slug FROM mcp_servers WHERE canonical_key='acme/firecrawl'").fetchone()
    assert row["slug"] == "github-acme-firecrawl"  # kept the new slug, no crash
    conn.close()


def test_restore_public_slugs_noop_without_snapshot(db):
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    assert rc.restore_public_slugs(conn, "mcp_servers", {}) == {"renamed": 0, "collisions": 0}
    conn.close()


# ---------------------------------------------------------------------------
# removed-source coverage measurement
# ---------------------------------------------------------------------------

def test_removed_source_coverage_measures_overlap(tmp_path):
    old_path = str(tmp_path / "old.db")
    new_path = str(tmp_path / "new.db")
    old = _mk(old_path)
    _ins(old, "mcp_servers", name="A", slug="glama-a", source="glama.ai",
        canonical_key="x/a")
    _ins(old, "mcp_servers", name="B", slug="glama-b", source="glama.ai",
        canonical_key="x/b")
    _ins(old, "mcp_servers", name="C", slug="mcpso-c", source="mcp.so",
        canonical_key="x/c")
    old.commit()
    old.close()

    new = _mk(new_path)
    _ins(new, "mcp_servers", name="A", slug="github-x-a", source="github",
        canonical_key="x/a")  # covered
    _ins(new, "mcp_servers", name="C", slug="mcpso-c", source="mcp.so",
        canonical_key="x/c")
    new.commit()
    new.close()

    old_conn = sqlite3.connect(old_path)
    old_conn.row_factory = sqlite3.Row
    new_conn = sqlite3.connect(new_path)
    new_conn.row_factory = sqlite3.Row
    cov = rc.removed_source_coverage(old_conn, new_conn, "mcp_servers")
    assert cov == {"removed_source_keys": 2, "covered_by_open_source": 1}
    old_conn.close()
    new_conn.close()


# ---------------------------------------------------------------------------
# build_report / print_report (smoke — real sqlite files, no scrapers)
# ---------------------------------------------------------------------------

def test_build_report_structure_and_gate(tmp_path):
    old_path = str(tmp_path / "old.db")
    new_path = str(tmp_path / "new.db")
    old = _mk(old_path)
    for i in range(10):
        _ins(old, "mcp_servers", name=f"G{i}", slug=f"glama-{i}", source="glama.ai")
    for i in range(4):
        _ins(old, "mcp_servers", name=f"M{i}", slug=f"mcpso-{i}", source="mcp.so")
    old.commit()
    old.close()

    new = _mk(new_path)
    for i in range(4):
        _ins(new, "mcp_servers", name=f"M{i}", slug=f"mcpso-{i}", source="mcp.so")
    for i in range(1):
        _ins(new, "mcp_servers", name=f"H{i}", slug=f"github-{i}", source="github")
    new.commit()
    new.close()

    report = rc.build_report(old_path, new_path)
    data = report["tables"]["mcp_servers"]
    assert data["old_total"] == 14
    assert data["old_total_minus_removed_sources"] == 4  # glama excluded from baseline
    assert data["new_total"] == 5
    # 5 >= 50% of 4 -> gate passes even though raw total dropped a lot
    assert data["passes_50pct_gate_vs_old_minus_removed"] is True
    rc.print_report(report)  # smoke: must not raise


def test_build_report_gate_fails_when_open_source_coverage_collapses(tmp_path):
    old_path = str(tmp_path / "old.db")
    new_path = str(tmp_path / "new.db")
    old = _mk(old_path)
    for i in range(10):
        _ins(old, "mcp_servers", name=f"M{i}", slug=f"mcpso-{i}", source="mcp.so")
    old.commit()
    old.close()
    new = _mk(new_path)
    _ins(new, "mcp_servers", name="M0", slug="mcpso-0", source="mcp.so")
    new.commit()
    new.close()

    report = rc.build_report(old_path, new_path)
    data = report["tables"]["mcp_servers"]
    assert data["passes_50pct_gate_vs_old_minus_removed"] is False


# ---------------------------------------------------------------------------
# swap_table: per-table transaction + 50% gate
# ---------------------------------------------------------------------------

def test_swap_table_moves_rows_and_updates_sequence(tmp_path):
    prod_path = str(tmp_path / "prod.db")
    staging_path = str(tmp_path / "staging.db")
    prod = _mk(prod_path)
    _ins(prod, "mcp_servers", name="Old", slug="old-row", source="glama.ai")
    prod.commit()
    prod.close()

    staging = _mk(staging_path)
    for i in range(3):
        _ins(staging, "mcp_servers", name=f"New{i}", slug=f"new-{i}", source="mcp.so")
    staging.commit()
    staging.close()

    outcome = rc.swap_table(prod_path, staging_path, "mcp_servers", min_ratio=0.0)
    assert outcome == "swapped"

    check = sqlite3.connect(prod_path)
    rows = check.execute("SELECT slug FROM mcp_servers ORDER BY slug").fetchall()
    assert [r[0] for r in rows] == ["new-0", "new-1", "new-2"]
    seq = check.execute("SELECT seq FROM sqlite_sequence WHERE name='mcp_servers'").fetchone()
    assert seq[0] == check.execute("SELECT MAX(id) FROM mcp_servers").fetchone()[0]
    check.close()


def test_swap_table_skips_when_below_ratio_gate(tmp_path):
    prod_path = str(tmp_path / "prod.db")
    staging_path = str(tmp_path / "staging.db")
    prod = _mk(prod_path)
    for i in range(10):
        _ins(prod, "mcp_servers", name=f"Old{i}", slug=f"old-{i}", source="mcp.so")
    prod.commit()
    prod.close()

    staging = _mk(staging_path)
    _ins(staging, "mcp_servers", name="New0", slug="new-0", source="mcp.so")
    staging.commit()
    staging.close()

    outcome = rc.swap_table(prod_path, staging_path, "mcp_servers", min_ratio=0.5)
    assert outcome == "skipped-gate"
    check = sqlite3.connect(prod_path)
    assert check.execute("SELECT COUNT(*) FROM mcp_servers").fetchone()[0] == 10  # untouched
    check.close()


def test_swap_table_missing_table_is_skipped(tmp_path):
    prod_path = str(tmp_path / "prod.db")
    staging_path = str(tmp_path / "staging.db")
    _mk(prod_path).close()
    _mk(staging_path).close()
    # drop a table from prod to simulate "doesn't exist here"
    conn = sqlite3.connect(prod_path)
    conn.execute("DROP TABLE skills")
    conn.commit()
    conn.close()
    assert rc.swap_table(prod_path, staging_path, "skills") == "skipped-missing"


# ---------------------------------------------------------------------------
# NO_SCRAPER_PRESERVE_LABELS / DROP_IF_UNMERGED_LABELS sanity
# ---------------------------------------------------------------------------

def test_removed_sources_are_drop_not_preserve():
    from api.sources import REMOVED_SOURCES
    removed = {r["label"] for r in REMOVED_SOURCES}
    assert removed <= rc.DROP_IF_UNMERGED_LABELS
    assert not (removed & rc.NO_SCRAPER_PRESERVE_LABELS)


def test_pulsemcp_is_drop_if_unmerged_not_preserved():
    assert "pulsemcp" in rc.DROP_IF_UNMERGED_LABELS
    assert "pulsemcp" not in rc.NO_SCRAPER_PRESERVE_LABELS
