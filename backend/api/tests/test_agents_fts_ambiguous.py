"""/v1/agents with q + sort/filters must not hit 'ambiguous column name' (agents_fts has name/category/tags)."""
import re
import sqlite3
from pathlib import Path

from api import catalog, search

SCHEMA = Path(__file__).resolve().parents[2] / "schema.sql"


def _db():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA.read_text())
    db.execute("INSERT INTO agents (slug, name, description, category, status, url) VALUES ('a','Alpha','search bot','tools','active','http://x')")
    db.commit()
    return db


def test_agents_q_with_sort_and_category_filter():
    db = _db()
    for sort in ("featured", "recent", "name"):
        where, params = ["status='active'", "t.category = ?"], ["tools"]
        catalog.add_filters(where, params, language="py", prefix="t.")
        ids, _ = search.search_ids(db, "agents", "alpha", where, params, 10, 0, order=catalog.order_by("agents", sort, "featured"))
        assert isinstance(ids, list)


def test_agents_sorts_qualified():
    for sql in catalog.SORTS["agents"].values():
        assert not re.search(r"(?<![\w.])name\b", sql)
