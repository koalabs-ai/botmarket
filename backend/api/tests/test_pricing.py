"""Tests for the pricing facet (T-4.1):

(a) `?pricing=` filter on /v1/mcps and /v1/agents.
(b) Pure classification rules used by scripts/backfill_pricing.py.

Seed values (see conftest._seed): postgres-mcp=free, filesystem-mcp=unknown,
alpha-agent=free, beta-agent=freemium.
"""
import pytest

from api.scripts.backfill_pricing import classify_agent_pricing, classify_mcp_pricing


# ---------- endpoint ?pricing= ----------

def test_mcps_pricing_free(client):
    r = client.get("/v1/mcps", params={"pricing": "free"})
    assert r.status_code == 200
    data = r.json()
    assert {m["slug"] for m in data} == {"postgres-mcp"}
    assert all(m["pricing_model"] == "free" for m in data)


def test_mcps_pricing_unknown(client):
    r = client.get("/v1/mcps", params={"pricing": "unknown"})
    assert r.status_code == 200
    assert {m["slug"] for m in r.json()} == {"filesystem-mcp"}


def test_mcps_no_pricing_returns_all_with_field(client):
    r = client.get("/v1/mcps")
    assert r.status_code == 200
    data = r.json()
    assert len(data) == 2
    assert all("pricing_model" in m for m in data)


def test_mcps_pricing_no_match(client):
    r = client.get("/v1/mcps", params={"pricing": "paid"})
    assert r.status_code == 200
    assert r.json() == []


def test_agents_pricing_free(client):
    r = client.get("/v1/agents", params={"pricing": "free"})
    assert r.status_code == 200
    data = r.json()
    assert {a["slug"] for a in data} == {"alpha-agent"}
    assert all(a["pricing_model"] == "free" for a in data)


def test_agents_pricing_freemium(client):
    r = client.get("/v1/agents", params={"pricing": "freemium"})
    assert r.status_code == 200
    assert {a["slug"] for a in r.json()} == {"beta-agent"}


def test_agents_pricing_combines_with_category(client):
    r = client.get("/v1/agents", params={"category": "research", "pricing": "free"})
    assert r.status_code == 200
    assert {a["slug"] for a in r.json()} == {"alpha-agent"}
    r2 = client.get("/v1/agents", params={"category": "coding", "pricing": "free"})
    assert r2.json() == []


# ---------- classify_mcp_pricing ----------

@pytest.mark.parametrize(
    "github_url,install_command,url,expected",
    [
        ("https://github.com/org/repo", None, None, "free"),
        ("https://github.com/org/repo", "npx foo", "https://foo.dev", "free"),
        ("", "npx foo-mcp", None, "free"),
        (None, "uvx bar", "", "free"),
        # hosted SaaS without repo/install -> freemium
        (None, None, "https://api.example.com/mcp", "freemium"),
        ("", "", "https://saas.example.io", "freemium"),
        # nothing to go on -> unknown (conservative)
        (None, None, None, "unknown"),
        ("", "", "", "unknown"),
        ("   ", None, None, "unknown"),
    ],
)
def test_classify_mcp_pricing(github_url, install_command, url, expected):
    assert classify_mcp_pricing(github_url, install_command, url) == expected


# ---------- classify_agent_pricing ----------

@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://github.com/org/agent", "free"),
        ("https://gitlab.com/org/agent", "free"),
        ("https://huggingface.co/spaces/org/agent", "free"),
        # hosted services -> freemium
        ("https://coinnect.bot", "freemium"),
        ("https://api.theautonomy.ai", "freemium"),
        # no URL -> unknown (mejor unknown que inventar)
        (None, "unknown"),
        ("", "unknown"),
    ],
)
def test_classify_agent_pricing(url, expected):
    assert classify_agent_pricing(url) == expected


def test_ensure_pricing_facets_adds_skills_column_default_free():
    import sqlite3
    from api import main

    db = sqlite3.connect(":memory:")
    db.executescript(
        "CREATE TABLE mcp_servers(id INTEGER PRIMARY KEY);"
        "CREATE TABLE agents(id INTEGER PRIMARY KEY);"
        "CREATE TABLE skills(id INTEGER PRIMARY KEY, name TEXT);"
        "INSERT INTO skills(name) VALUES ('a');"
    )
    main._ensure_pricing_facets(db)
    main._ensure_pricing_facets(db)  # idempotent
    cols = {r[1] for r in db.execute("PRAGMA table_info(skills)")}
    assert "pricing_model" in cols
    assert db.execute("SELECT pricing_model FROM skills").fetchone()[0] == "free"
