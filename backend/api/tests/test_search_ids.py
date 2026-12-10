"""search_ids(need_total=False) must preserve the AND/OR relevance fallback (item 9d6fd922:
rule-41 review worried the 0/1 flag could mis-trigger it) — same fallback decision as
need_total=True in both directions: paging past real AND matches, and no AND matches at all.
"""

from __future__ import annotations

import sqlite3

import pytest

from api import search as catalog_search

_SCHEMA = """
CREATE TABLE tools (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    slug TEXT UNIQUE NOT NULL,
    description TEXT,
    category TEXT,
    status TEXT DEFAULT 'active'
);
CREATE VIRTUAL TABLE tools_fts USING fts5(
    name, description, category, content='tools', content_rowid='id',
    tokenize='porter unicode61'
);
"""


@pytest.fixture()
def db():
    conn = sqlite3.connect(":memory:")
    conn.executescript(_SCHEMA)
    for i in range(5):
        conn.execute(
            "INSERT INTO tools(name, slug, description, status) VALUES (?,?,?,?)",
            (f"Widget Tool {i}", f"widget-tool-{i}", "a handy widget", "active"),
        )
    conn.execute(
        "INSERT INTO tools_fts(rowid, name, description, category) "
        "SELECT id, name, description, category FROM tools"
    )
    conn.commit()
    yield conn
    conn.close()


def test_offset_past_real_matches_does_not_misfire_or_fallback(db):
    # 5 rows match "widget" (AND mode); offset=10 pages past all of them, so this page is
    # empty even though real matches exist. need_total=False must still see them exist (via
    # the LIMIT 1 check) and skip the OR fallback, exactly like the exact COUNT(*) would.
    exact_ids, exact_total = catalog_search.search_ids(
        db, "tools", "widget tool", ["status='active'"], [], limit=2, offset=10,
    )
    flag_ids, flag_total = catalog_search.search_ids(
        db, "tools", "widget tool", ["status='active'"], [], limit=2, offset=10, need_total=False,
    )
    assert exact_ids == flag_ids == []
    assert exact_total == 5
    assert flag_total == 1  # not a real count, but truthy — same fallback decision


def test_no_and_match_still_falls_back_to_or(db):
    # No row has both "widget" and "zzz" (AND), but "widget" alone (OR) matches all 5 —
    # need_total=False must still trigger the same AND->OR fallback as the exact count does.
    exact_ids, exact_total = catalog_search.search_ids(
        db, "tools", "widget zzz", ["status='active'"], [], limit=10, offset=0,
    )
    flag_ids, flag_total = catalog_search.search_ids(
        db, "tools", "widget zzz", ["status='active'"], [], limit=10, offset=0, need_total=False,
    )
    assert exact_ids == flag_ids
    assert len(exact_ids) == 5
    assert exact_total == 5
    assert flag_total == 1
