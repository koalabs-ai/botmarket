"""Pytest fixtures: boot the FastAPI app against a TEMP SQLite DB.

Injection point: api.db.get_db() reads the module-level DB_PATH at call time,
so monkeypatching api.db.DB_PATH redirects every endpoint to the seeded temp
database. The slowapi limiter is disabled so fast test runs don't 429.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

import api.db
from api import quality
from api.main import app
from api.rate_limit import limiter

_SCHEMA = """
CREATE TABLE agents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    slug TEXT UNIQUE NOT NULL,
    description TEXT,
    url TEXT,
    icon_url TEXT,
    category TEXT DEFAULT 'general',
    protocol TEXT DEFAULT 'a2a',
    version TEXT,
    provider_name TEXT,
    provider_url TEXT,
    agent_card TEXT,
    skills_count INTEGER DEFAULT 0,
    health_ok INTEGER DEFAULT 0,
    health_latency_ms INTEGER,
    health_checked_at TEXT,
    uptime_pct REAL DEFAULT 0,
    is_featured INTEGER DEFAULT 0,
    is_verified INTEGER DEFAULT 0,
    status TEXT DEFAULT 'active',
    source TEXT,
    pricing_model TEXT,
    tags TEXT,
    registered_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now')),
    sources TEXT,
    language TEXT, license TEXT, is_open INTEGER, pushed_at TEXT,
    stars INTEGER DEFAULT 0, forks INTEGER DEFAULT 0
);
CREATE TABLE mcp_servers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    slug TEXT UNIQUE NOT NULL,
    description TEXT,
    url TEXT,
    github_url TEXT,
    category TEXT DEFAULT 'general',
    capabilities TEXT,
    install_command TEXT,
    author TEXT,
    stars INTEGER DEFAULT 0,
    source TEXT,
    status TEXT DEFAULT 'active',
    created_at TEXT DEFAULT (datetime('now')),
    compatible_clients TEXT,
    pricing_model TEXT,
    tags TEXT,
    sources TEXT,
    language TEXT, license TEXT, is_open INTEGER, pushed_at TEXT, downloads_weekly INTEGER,
    forks INTEGER, ingested_at TEXT
);
CREATE TABLE frameworks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    slug TEXT UNIQUE NOT NULL,
    description TEXT,
    url TEXT,
    github_url TEXT,
    language TEXT,
    stars INTEGER DEFAULT 0,
    category TEXT DEFAULT 'framework',
    source TEXT,
    status TEXT DEFAULT 'active',
    created_at TEXT DEFAULT (datetime('now')),
    sources TEXT
);
CREATE TABLE skills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_id INTEGER REFERENCES agents(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT,
    tags TEXT,
    created_at TEXT DEFAULT (datetime('now')),
    slug TEXT, url TEXT, source TEXT, source_url TEXT, stars INTEGER, canonical_key TEXT,
    language TEXT, license TEXT, is_open INTEGER, pushed_at TEXT
);
CREATE TABLE x402_services (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    slug TEXT UNIQUE NOT NULL,
    description TEXT,
    url TEXT,
    category TEXT DEFAULT 'general',
    wallet TEXT,
    network TEXT DEFAULT 'eip155:8453',
    price TEXT,
    currency TEXT DEFAULT 'USDC',
    icon_url TEXT,
    provider TEXT,
    status TEXT DEFAULT 'active',
    created_at TEXT,
    protocol TEXT DEFAULT 'x402',
    source TEXT, sources TEXT, calls_30d INTEGER
);
CREATE TABLE tools (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    slug TEXT UNIQUE NOT NULL,
    description TEXT,
    category TEXT,
    status TEXT DEFAULT 'active',
    created_at TEXT DEFAULT (datetime('now')),
    url TEXT, source TEXT, sources TEXT, type TEXT
);
CREATE TABLE protocols (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    kind TEXT,
    summary TEXT,
    tags TEXT
);
CREATE TABLE categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    slug TEXT UNIQUE NOT NULL,
    icon TEXT,
    description TEXT,
    entity_type TEXT DEFAULT 'all'
);
"""

# Fresh timestamps so the health summary counts them as non-stale (probe
# window is 15 min).
_FRESH = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _seed(db: sqlite3.Connection) -> None:
    db.executescript(_SCHEMA)
    quality.ensure_schema(db)
    # agent 1: healthy, fresh check, latency 120ms. agent 2: stale (never probed).
    db.execute(
        "INSERT INTO agents(name, slug, description, url, category, skills_count,"
        " health_ok, health_latency_ms, health_checked_at, is_verified, status)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        ("Alpha Agent", "alpha-agent", "Healthy test agent", "https://alpha.example",
         "research", 1, 1, 120, _FRESH, 1, "active"),
    )
    db.execute(
        "INSERT INTO agents(name, slug, description, url, category, skills_count,"
        " health_ok, health_latency_ms, health_checked_at, is_verified, status)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        ("Beta Agent", "beta-agent", "Stale test agent", "https://beta.example",
         "coding", 0, 0, None, None, 0, "active"),
    )
    db.execute(
        "INSERT INTO mcp_servers(name, slug, description, category, stars, status)"
        " VALUES (?,?,?,?,?,?)",
        ("Postgres MCP", "postgres-mcp", "Postgres tools", "database", 100, "active"),
    )
    db.execute(
        "INSERT INTO mcp_servers(name, slug, description, category, stars, status)"
        " VALUES (?,?,?,?,?,?)",
        ("Filesystem MCP", "filesystem-mcp", "FS tools", "fs", 50, "active"),
    )
    db.execute(
        "INSERT INTO frameworks(name, slug, description, language, stars)"
        " VALUES (?,?,?,?,?)",
        ("LangGraph", "langgraph", "Agent graphs", "python", 42),
    )
    db.execute(
        "INSERT INTO x402_services(name, slug, description, url, category, price,"
        " currency, network, status)"
        " VALUES (?,?,?,?,?,?,?,?,?)",
        ("Echo Pay", "echo-pay", "Paid echo endpoint", "https://echo.example",
         "utility", "0.01", "USDC", "eip155:8453", "active"),
    )
    db.execute(
        "INSERT INTO skills(agent_id, name, description, tags, url, source, stars) "
        "VALUES (?,?,?,?,?,?,?)",
        (1, "web-scraping", "Scrapes the web", "scraping,web",
         "https://github.com/x/y/blob/HEAD/skills/web-scraping/SKILL.md", "git", 5),
    )
    # beta-agent starts with a mixed-case protocol so the startup migration
    # (UPDATE agents SET protocol=lower(protocol)) has something to normalize.
    db.execute("UPDATE agents SET protocol = 'A2A' WHERE slug = 'beta-agent'")
    # Varied pricing_model seeds for the ?pricing= facet tests (T-4.1).
    db.execute("UPDATE agents SET pricing_model = 'free' WHERE slug = 'alpha-agent'")
    db.execute("UPDATE agents SET pricing_model = 'freemium' WHERE slug = 'beta-agent'")
    db.execute("UPDATE mcp_servers SET pricing_model = 'free' WHERE slug = 'postgres-mcp'")
    db.execute("UPDATE mcp_servers SET pricing_model = 'unknown' WHERE slug = 'filesystem-mcp'")
    # Use-case tags seeds for the ?tag= facet + /v1/tags tests (T-5.1).
    db.execute("UPDATE mcp_servers SET tags = 'database,sql' WHERE slug = 'postgres-mcp'")
    db.execute("UPDATE mcp_servers SET tags = 'filesystem,files' WHERE slug = 'filesystem-mcp'")
    db.execute("UPDATE agents SET tags = 'research,search' WHERE slug = 'alpha-agent'")
    # Categories: research/coding/database/fs hold seeded entities; empty-cat
    # must surface with all-zero counts.
    db.executemany(
        "INSERT INTO categories(name, slug, entity_type) VALUES (?,?,?)",
        [
            ("Research", "research", "all"),
            ("Coding", "coding", "all"),
            ("Database", "database", "mcp"),
            ("Filesystem", "fs", "mcp"),
            ("Empty", "empty-cat", "all"),
        ],
    )
    db.commit()


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db_path = tmp_path / "botmarket-test.db"
    db = sqlite3.connect(db_path)
    try:
        _seed(db)
    finally:
        db.close()
    monkeypatch.setattr(api.db, "DB_PATH", str(db_path))
    limiter.enabled = False
    try:
        # Context manager so FastAPI startup handlers (idempotent migrations)
        # run against the seeded temp DB.
        with TestClient(app) as c:
            yield c
    finally:
        limiter.enabled = True
