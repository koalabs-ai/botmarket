"""Tests for the F2 agents scrapers: awesome_ai_agents, agent_ai.

Each scraper is tested against small hand-written fixtures that mirror the
real shapes verified live on 2026-08-01 (see module docstrings). Network is
never touched: ``scrape(..., fetch=fake)`` / ``fetch_raw=fake`` injects the
fixture. agent.ai is additionally tested for its graceful-skip contract
(fetch failure and unrecognized HTML both yield zero items + a warning).

aiagentsdirectory was removed 2026-10-08 (closed source, ToS prohibits
"unauthorized data collection") — see api.sources.REMOVED_SOURCES.
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from api.scripts.ingest import (
    agent_ai,
    awesome_ai_agents,
    base,
)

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
    is_featured INTEGER DEFAULT 0,
    is_verified INTEGER DEFAULT 0,
    status TEXT DEFAULT 'active',
    source TEXT,
    registered_at TEXT DEFAULT (datetime('now')),
    source_url TEXT,
    sources TEXT,
    canonical_key TEXT,
    ingested_at TEXT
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
    source_url TEXT,
    sources TEXT,
    canonical_key TEXT,
    ingested_at TEXT
);
"""

# --- awesome_ai_agents fixtures (layout verified live 2026-08-01) -------------

AAA_README = """<!--
TBD comment block is ignored
-->
<h1 align="center">Awesome AI Agents</h1>

## Have anything to add?

This intro section has no entries.

# Open-source projects

## [AutoGen](https://github.com/microsoft/autogen)
Multi-agent framework with diversity of agents
<details>

![Image](https://example.com/img.png)

### Category
General purpose, Build your own, Multi-agent

### Description
- A framework for developing LLM applications with multiple conversational agents.
- These agents can collaborate to solve tasks.

### Links
- [Website](https://microsoft.github.io/autogen/)
- [GitHub](https://github.com/microsoft/autogen)

</details>

## [AgentGPT](https://agentgpt.reworkd.ai/)
Assemble, configure, and deploy autonomous AI agents in your browser
<details>

### Category
General purpose

### Description
- Browser-based autonomous agent platform.

### Links
- [Website](https://agentgpt.reworkd.ai/)

</details>

# Closed-source projects and companies

## [Cognosys](https://www.cognosys.ai/)
Web based autonomous agent
<details>

### Category
General purpose, Productivity

### Description
- Closed-source agent.

### Links
- [Website](https://www.cognosys.ai/)

</details>

## [Bare Entry](https://example.com/bare)
Entry with no details block at all

# Unrelated trailing section

## [Ignore Me](https://example.com/ignore)
This entry is outside the catalog sections
"""

# --- agent.ai fixtures ---------------------------------------------------------

AGENTAI_NEXT_DATA = """
<html><head></head><body>
<script id="__NEXT_DATA__" type="application/json">
{"props": {"pageProps": {
  "featured": [{"name": "Decoy One"}, {"name": "Decoy Two"}],
  "agents": [
    {"name": "Research Bot", "slug": "research-bot",
     "description": "Researches topics and writes summaries.",
     "website": "https://researchbot.example",
     "logo": "https://agent.ai/logos/research-bot.png"},
    {"name": "Cardless Bot", "slug": "cardless-bot",
     "description": "", "website": ""},
    {"name": "Third Bot", "slug": "third-bot",
     "description": "Writes blog posts and marketing copy.",
     "website": "https://third.example"}
  ]}},
 "page": "/agents"}
</script>
</body></html>
"""

AGENTAI_ANCHORS = """
<html><body>
<a href="/agent/cool-bot">Cool Bot</a>
<a href="/agent/cool-bot">duplicate anchor</a>
<a href="/agent/other-bot">Other</a>
</body></html>
"""

AGENTAI_GARBAGE = "<html><body><p>Nothing recognizable here.</p></body></html>"


@pytest.fixture()
def conn():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.executescript(_SCHEMA)
    yield db
    db.close()


def _fake_fetch(pages: dict[str, object]):
    def fetch(url: str, **_kw):
        assert url in pages, f"unexpected fetch: {url}"
        return pages[url]
    return fetch


# --- awesome_ai_agents ---------------------------------------------------------


def test_awesome_parse_readme_sections_and_blocks():
    entries = awesome_ai_agents.parse_readme(AAA_README)
    names = [e["name"] for e in entries]
    assert names == ["AutoGen", "AgentGPT", "Cognosys", "Bare Entry"]
    autogen, agentgpt, cognosys, bare = entries
    assert autogen["section"] == "open"
    assert cognosys["section"] == "closed"
    assert autogen["tagline"].startswith("Multi-agent framework")
    assert autogen["category_text"] == "General purpose, Build your own, Multi-agent"
    assert "collaborate to solve tasks" in autogen["description"]
    assert ("Website", "https://microsoft.github.io/autogen/") in autogen["links"]
    assert bare["tagline"] == "Entry with no details block at all"
    assert bare["description"] == ""
    assert bare["links"] == []


def test_awesome_framework_routing():
    entries = awesome_ai_agents.parse_readme(AAA_README)
    by_name = {e["name"]: e for e in entries}
    assert awesome_ai_agents.is_framework(by_name["AutoGen"])
    assert not awesome_ai_agents.is_framework(by_name["AgentGPT"])
    assert not awesome_ai_agents.is_framework(by_name["Cognosys"])
    assert not awesome_ai_agents.is_framework(by_name["Bare Entry"])


def test_awesome_map_framework():
    entries = awesome_ai_agents.parse_readme(AAA_README)
    item = awesome_ai_agents.map_framework(entries[0])
    assert item["name"] == "AutoGen"
    assert item["slug"] == "autogen"
    assert item["url"] == "https://microsoft.github.io/autogen/"  # website wins
    assert item["github_url"] == "https://github.com/microsoft/autogen"
    assert item["category"] == "framework"
    assert item["source"] == "awesome-ai-agents"


def test_awesome_map_agent():
    entries = awesome_ai_agents.parse_readme(AAA_README)
    by_name = {e["name"]: e for e in entries}
    gpt = awesome_ai_agents.map_agent(by_name["AgentGPT"])
    assert gpt["slug"] == "agentgpt"
    assert gpt["url"] == "https://agentgpt.reworkd.ai/"
    assert gpt["protocol"] == "web"
    assert gpt["source"] == "awesome-ai-agents"
    # no links at all -> entry URL fallback (non-GitHub)
    bare = awesome_ai_agents.map_agent(by_name["Bare Entry"])
    assert bare["url"] == "https://example.com/bare"


def test_awesome_scrape_partitions_tables():
    fetch_raw = lambda url, **_kw: AAA_README  # noqa: E731
    agents = list(awesome_ai_agents.scrape_agents(fetch_raw=fetch_raw))
    frameworks = list(awesome_ai_agents.scrape_frameworks(fetch_raw=fetch_raw))
    assert [a["slug"] for a in agents] == ["agentgpt", "cognosys", "bare-entry"]
    assert [f["slug"] for f in frameworks] == ["autogen"]


def test_awesome_idempotent_both_tables(conn):
    fetch_raw = lambda url, **_kw: AAA_README  # noqa: E731
    for scrape, table in ((awesome_ai_agents.scrape_agents, "agents"),
                          (awesome_ai_agents.scrape_frameworks, "frameworks")):
        first = base.ingest_items(conn, table, scrape(fetch_raw=fetch_raw),
                                  awesome_ai_agents.SOURCE_LABEL)
        assert first["inserted"] == first["fetched"] and first["errors"] == 0
        second = base.ingest_items(conn, table, scrape(fetch_raw=fetch_raw),
                                   awesome_ai_agents.SOURCE_LABEL)
        assert second["inserted"] == 0
    assert conn.execute("SELECT COUNT(*) FROM agents").fetchone()[0] == 3
    assert conn.execute("SELECT COUNT(*) FROM frameworks").fetchone()[0] == 1
    row = conn.execute(
        "SELECT * FROM frameworks WHERE slug='autogen'").fetchone()
    assert row["canonical_key"] == "microsoft/autogen"  # github preferred
    assert json.loads(row["sources"]) == ["awesome-ai-agents"]


# --- agent_ai ------------------------------------------------------------------


def test_agent_ai_parse_next_data_picks_largest_list():
    entries = agent_ai.parse_next_data(AGENTAI_NEXT_DATA)
    assert len(entries) == 3  # not the 2-item "featured" decoy
    assert entries[0]["slug"] == "research-bot"


def test_agent_ai_parse_anchors_fallback():
    entries = agent_ai.parse_anchors(AGENTAI_ANCHORS)
    assert [e["slug"] for e in entries] == ["cool-bot", "other-bot"]
    assert entries[0]["name"] == "Cool Bot"


def test_agent_ai_scrape_maps_next_data():
    items = list(agent_ai.scrape(
        fetch_raw=lambda url, **_kw: AGENTAI_NEXT_DATA))
    assert [i["slug"] for i in items] == [
        "research-bot", "cardless-bot", "third-bot"]
    first = items[0]
    assert first["url"] == "https://researchbot.example"
    assert first["icon_url"].endswith("research-bot.png")
    assert first["protocol"] == "web"
    assert first["source"] == "agent-ai"
    # empty website -> agent.ai page fallback
    assert items[1]["url"] == "https://agent.ai/agent/cardless-bot"


def test_agent_ai_scrape_anchors_when_no_next_data():
    items = list(agent_ai.scrape(
        fetch_raw=lambda url, **_kw: AGENTAI_ANCHORS))
    assert [i["slug"] for i in items] == ["cool-bot", "other-bot"]
    assert items[0]["description"] is None


def test_agent_ai_graceful_on_fetch_failure(capsys):
    def fetch_raw(url, **_kw):
        raise RuntimeError("fetch_text failed after 3 attempts: 403 Forbidden")

    assert list(agent_ai.scrape(fetch_raw=fetch_raw)) == []
    assert "source skipped" in capsys.readouterr().err


def test_agent_ai_graceful_on_format_change(capsys):
    items = list(agent_ai.scrape(fetch_raw=lambda url, **_kw: AGENTAI_GARBAGE))
    assert items == []
    err = capsys.readouterr().err
    assert "format" in err and "source skipped" in err


def test_agent_ai_idempotent(conn):
    fetch_raw = lambda url, **_kw: AGENTAI_NEXT_DATA  # noqa: E731
    first = base.ingest_items(conn, "agents", agent_ai.scrape(fetch_raw=fetch_raw),
                              agent_ai.SOURCE_LABEL)
    assert first["inserted"] == 3 and first["errors"] == 0
    second = base.ingest_items(conn, "agents", agent_ai.scrape(fetch_raw=fetch_raw),
                               agent_ai.SOURCE_LABEL)
    assert second["inserted"] == 0
    assert conn.execute(
        "SELECT COUNT(*) FROM agents WHERE source='agent-ai'").fetchone()[0] == 3
    row = conn.execute(
        "SELECT * FROM agents WHERE slug='research-bot'").fetchone()
    assert row["canonical_key"] == "researchbot.example"
