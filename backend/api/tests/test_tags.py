"""Tests for the use-case tags facet (T-5.1):

- `classify_tags` pure keyword→tag classification (seed_tags.py).
- `?tag=` filter on /v1/mcps and /v1/agents.
- `GET /v1/tags?kind=mcps|agents` shape + counts.
- FTS5 rebuild: tags column indexed; INSERT/UPDATE propagate via triggers.
"""

from __future__ import annotations

import sqlite3

import api.db
from api.scripts.seed_tags import classify_tags


# ---------- pure classification ----------


def test_classify_tags_transcription_and_audio():
    tags = classify_tags("Whisper MCP", "Transcribe audio files to text", None, "audio")
    assert "transcription" in tags
    assert "audio" in tags


def test_classify_tags_database_and_filesystem():
    assert "database" in classify_tags("Postgres MCP", "Query postgres databases", None, "database")
    assert "filesystem" in classify_tags("FS tools", "Read and write files on the filesystem", None, "fs")


def test_classify_tags_payments_crypto():
    tags = classify_tags("x402 pay", "Accept USDC payments on ethereum", None, "payments")
    assert "payments" in tags
    assert "crypto" in tags


def test_classify_tags_none_for_empty():
    assert classify_tags("", "", None, None) == []


def test_classify_tags_sorted_lowercase():
    tags = classify_tags("Git PDF", "Parse PDF and git repos", None, "devtools")
    assert tags == sorted(tags)
    assert all(t == t.lower() for t in tags)


# ---------- ?tag= filter ----------


def test_mcps_filter_by_tag(client):
    rows = client.get("/v1/mcps", params={"tag": "database"}).json()
    slugs = {r["slug"] for r in rows}
    assert "postgres-mcp" in slugs
    assert "filesystem-mcp" not in slugs
    # tags surface in the payload
    assert rows[0]["tags"]


def test_mcps_filter_by_tag_no_substring_false_positive(client):
    # 'base' is a substring of 'database' but is not a tag — must match 0.
    rows = client.get("/v1/mcps", params={"tag": "base"}).json()
    assert rows == []


def test_agents_filter_by_tag(client):
    rows = client.get("/v1/agents", params={"tag": "research"}).json()
    slugs = {r["slug"] for r in rows}
    assert "alpha-agent" in slugs
    assert "beta-agent" not in slugs


# ---------- /v1/tags ----------


def test_tags_endpoint_shape_and_counts(client):
    rows = client.get("/v1/tags", params={"kind": "mcps"}).json()
    assert isinstance(rows, list) and rows
    first = rows[0]
    assert set(first) == {"tag", "count"}
    # postgres-mcp(database,sql) + filesystem-mcp(filesystem,files)
    by_tag = {r["tag"]: r["count"] for r in rows}
    assert by_tag["database"] == 1
    assert by_tag["filesystem"] == 1
    # sorted by count desc, then tag asc
    counts = [r["count"] for r in rows]
    assert counts == sorted(counts, reverse=True)


def test_tags_endpoint_agents_kind(client):
    rows = client.get("/v1/tags", params={"kind": "agents"}).json()
    by_tag = {r["tag"]: r["count"] for r in rows}
    assert by_tag.get("research") == 1


def test_tags_endpoint_bad_kind(client):
    assert client.get("/v1/tags", params={"kind": "nope"}).status_code == 422


# ---------- FTS5 rebuild: tags indexed + trigger sync ----------


def _insert_mcp(slug: str, tags: str) -> None:
    db = sqlite3.connect(api.db.DB_PATH)
    try:
        db.execute(
            "INSERT INTO mcp_servers(name, slug, description, category, tags, status)"
            " VALUES (?,?,?,?,?, 'active')",
            (f"{slug} name", slug, "unrelated description", "general", tags),
        )
        db.commit()
    finally:
        db.close()


def test_fts_schema_includes_tags(client):
    # Startup migration rebuilt the FTS tables with the tags column.
    db = sqlite3.connect(api.db.DB_PATH)
    try:
        for fts in ("mcp_servers_fts", "agents_fts"):
            cols = {r[1] for r in db.execute(f"PRAGMA table_info({fts})")}
            assert "tags" in cols, f"{fts} missing tags column"
    finally:
        db.close()


def test_fts_search_matches_by_tag_on_insert(client):
    _insert_mcp("zz-whisper", "transcription,audio")
    res = client.get("/v1/search", params={"q": "transcription", "types": "mcps"}).json()
    slugs = {m["slug"] for m in res["mcps"]}
    assert "zz-whisper" in slugs


def test_fts_search_matches_by_tag_on_update(client):
    _insert_mcp("zz-speech", "audio")
    db = sqlite3.connect(api.db.DB_PATH)
    try:
        db.execute("UPDATE mcp_servers SET tags = 'audio,tts' WHERE slug = 'zz-speech'")
        db.commit()
    finally:
        db.close()
    res = client.get("/v1/search", params={"q": "tts", "types": "mcps"}).json()
    slugs = {m["slug"] for m in res["mcps"]}
    assert "zz-speech" in slugs
