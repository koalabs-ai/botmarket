"""Who gathered each record — visible attribution for every BotMarket item.

BotMarket is a non-profit directory by KOA Labs: it re-gathers public
catalogs so people can compare them in one place. Every record credits the
catalog(s) it came from, with a link back — to the record's own page there
when we can build it, otherwise to the catalog.

Policy (2026-10-08, "open sources only", authorized by the maintainer): BotMarket only
re-gathers catalogs whose terms allow systematic reuse/scraping. Every entry
in ``SOURCES`` carries ``open: bool`` — ``run-ingest-weekly.sh`` is only
allowed to list scrapers whose source is ``open: True``
(``test_sources.py::test_weekly_sources_are_all_open`` enforces this).
``REMOVED_SOURCES`` documents what was taken out and why/when; their rows
were deleted from the catalog in the 2026-10-08 rebuild
(``api/scripts/rebuild_catalog.py``) and their scraper modules were deleted
from the repo. Their ``SOURCES`` entries are kept (``open: False``) only so
``attribution()`` still renders sensibly for any stray historical row.

`attribution(row)` returns ``[{"label", "name", "url"}]`` for a DB row (dict)
that carries ``source`` and optionally ``sources`` (JSON list), ``url`` and
``github_url``. `with_attribution(rows)` maps it over a list.
"""

from __future__ import annotations

import json
import re
from typing import Any, Iterable

# label (as stored in `source`/`sources`) → catalog credit.
# `record_host`: when the row's url lives on this host, it IS the record page.
# `open`: True if this catalog's terms allow systematic reuse/scraping (the
# only kind of source `run-ingest-weekly.sh` may run). `terms`: link to the
# terms page (present on every source, open or not, for the /sources page).
SOURCES: dict[str, dict[str, Any]] = {
    "mcp.so": {"name": "mcp.so", "home": "https://mcp.so", "record_host": "mcp.so",
               "kind": "mcp", "open": True, "terms": "https://mcp.so"},
    "mcp-registry": {"name": "Official MCP Registry",
                     "home": "https://registry.modelcontextprotocol.io", "kind": "mcp",
                     "open": True,
                     "terms": "https://github.com/modelcontextprotocol/registry/blob/main/LICENSE"},
    "huggingface": {"name": "Hugging Face Spaces",
                    "home": "https://huggingface.co/spaces?filter=mcp-server",
                    "record_host": "huggingface.co", "kind": "mcp", "open": True,
                    "terms": "https://huggingface.co/terms-of-service"},
    "pulsemcp": {"name": "PulseMCP", "home": "https://www.pulsemcp.com", "kind": "mcp",
                 "open": False,  # frozen 2026-09-18 (v0beta sunset), not a ToS removal
                 "terms": "https://www.pulsemcp.com"},
    "official": {"name": "Model Context Protocol servers",
                 "home": "https://github.com/modelcontextprotocol/servers", "kind": "mcp",
                 "open": True, "terms": "https://github.com/modelcontextprotocol/servers/blob/main/LICENSE"},
    "modelcontextprotocol/servers": {"name": "Model Context Protocol servers",
                                     "home": "https://github.com/modelcontextprotocol/servers",
                                     "kind": "mcp", "open": True,
                                     "terms": "https://github.com/modelcontextprotocol/servers/blob/main/LICENSE"},
    "docker-mcp": {"name": "Docker MCP Catalog", "home": "https://hub.docker.com/mcp",
                   "record_host": "hub.docker.com", "kind": "mcp", "open": True,
                   "terms": "https://www.docker.com/legal/docker-terms-of-service/"},
    "docker-mcp-registry": {"name": "Docker MCP Registry",
                            "home": "https://github.com/docker/mcp-registry",
                            "record_host": "hub.docker.com", "kind": "mcp", "open": True,
                            "terms": "https://github.com/docker/mcp-registry/blob/main/LICENSE"},
    "awesome-wong2": {"name": "awesome-mcp-servers (wong2)",
                      "home": "https://github.com/wong2/awesome-mcp-servers", "kind": "mcp",
                      "open": True,
                      "terms": "https://github.com/wong2/awesome-mcp-servers/blob/main/LICENSE"},
    "awesome-mcp-servers": {"name": "awesome-mcp-servers (punkpeye)",
                            "home": "https://github.com/punkpeye/awesome-mcp-servers",
                            "kind": "mcp", "open": True,
                            "terms": "https://github.com/punkpeye/awesome-mcp-servers/blob/main/LICENSE"},
    "awesome-appcypher": {"name": "awesome-mcp-servers (appcypher)",
                          "home": "https://github.com/appcypher/awesome-mcp-servers",
                          "kind": "mcp", "open": True,
                          "terms": "https://github.com/appcypher/awesome-mcp-servers/blob/main/LICENSE"},
    "cline": {"name": "Cline MCP Marketplace", "home": "https://github.com/cline/mcp-marketplace",
              "kind": "mcp", "open": True,
              "terms": "https://github.com/cline/mcp-marketplace/blob/main/LICENSE"},
    "xpay": {"name": "xpay", "home": None, "kind": "mcp", "open": True, "terms": None},
    "a2a-registry": {"name": "A2A Registry", "home": "https://a2aregistry.org", "kind": "agents",
                     "open": True, "terms": "https://a2aregistry.org"},
    "a2alist": {"name": "A2A List", "home": "https://a2alist.ai", "kind": "agents",
               "open": True, "terms": "https://a2alist.ai"},
    "awesome-ai-agents": {"name": "awesome-ai-agents (E2B)",
                          "home": "https://github.com/e2b-dev/awesome-ai-agents",
                          "kind": "agents", "open": True,
                          "terms": "https://github.com/e2b-dev/awesome-ai-agents/blob/main/LICENSE"},
    "awesome-a2a": {"name": "awesome-a2a", "home": "https://github.com/ai-boost/awesome-a2a",
                    "kind": "agents", "open": True,
                    "terms": "https://github.com/ai-boost/awesome-a2a/blob/main/LICENSE"},
    "a2aproject": {"name": "A2A Project", "home": "https://github.com/a2aproject",
                   "kind": "frameworks", "open": True, "terms": "https://github.com/a2aproject"},
    "davila7-templates": {"name": "Claude Code Templates (davila7)",
                          "home": "https://github.com/davila7/claude-code-templates",
                          "kind": "skills", "open": True,
                          "terms": "https://github.com/davila7/claude-code-templates/blob/main/LICENSE"},
    "wshobson-agents": {"name": "wshobson/agents", "home": "https://github.com/wshobson/agents",
                        "kind": "skills", "open": True,
                        "terms": "https://github.com/wshobson/agents/blob/main/LICENSE"},
    "apewisdom-mcp": {"name": "ApeWisdom (MCP mentions)", "home": "https://apewisdom.io/api/v1.0?ticker=mcp",
                      "kind": "signals", "open": True, "cost": "free",
                      "terms": "https://apewisdom.io/api/"},
    "anthropics-skills": {"name": "Anthropic Skills", "home": "https://github.com/anthropics/skills",
                          "kind": "skills", "open": True,
                          "terms": "https://github.com/anthropics/skills/blob/main/LICENSE"},
    "obra-superpowers": {"name": "Superpowers (obra)", "home": "https://github.com/obra/superpowers",
                         "kind": "skills", "open": True,
                         "terms": "https://github.com/obra/superpowers/blob/main/LICENSE"},
    "x402-bazaar": {"name": "x402 Bazaar (Coinbase)",
                    "home": "https://docs.cdp.coinbase.com/x402/bazaar", "kind": "x402",
                    "open": True, "terms": "https://www.coinbase.com/legal/developer-platform/terms-of-service"},
    "apis-guru": {"name": "APIs.guru", "home": "https://apis.guru", "kind": "tools",
                  "open": True, "terms": "https://github.com/APIs-guru/openapi-directory/blob/main/LICENSE"},
    "agentnexus": {"name": "Agent Nexus registry", "home": "https://agentnexus.app",
                   "record_host": "agentnexus.app", "kind": "tools", "open": True,
                   "terms": "https://agentnexus.app/llms.txt"},
    "github": {"name": "GitHub (public repository search)", "home": "https://github.com",
               "record_host": "github.com", "kind": "any", "open": True,
               "terms": "https://docs.github.com/en/site-policy/github-terms/github-terms-of-service"},
    "npm": {"name": "npm registry", "home": "https://www.npmjs.com", "record_host": "npmjs.com",
            "kind": "mcp", "open": True, "terms": "https://docs.npmjs.com/policies/npm-api-terms-of-use"},
    "web_search": {"name": "BotMarket research", "home": "https://botmarket.bot/sources",
                   "kind": "any", "open": True, "terms": None},
    "curated": {"name": "BotMarket (curated)", "home": "https://botmarket.bot/sources",
                "kind": "any", "open": True, "terms": None},

    # --- Removed 2026-10-08 (see REMOVED_SOURCES): kept here, open=False,
    # only so attribution() still renders a sane label for any stray row the
    # rebuild missed. No scraper module for these exists anymore.
    "glama.ai": {"name": "Glama", "home": "https://glama.ai/mcp/servers",
                 "terms": "https://glama.ai/policies/terms-of-service", "kind": "mcp",
                 "open": False},
    "smithery": {"name": "Smithery", "home": "https://smithery.ai",
                 "record_host": "smithery.ai", "kind": "mcp", "open": False,
                 "terms": "https://smithery.ai"},
    "skillsmp": {"name": "SkillsMP", "home": "https://skillsmp.com", "kind": "skills",
                 "open": False, "terms": "https://skillsmp.com"},
    "aiagentsdirectory": {"name": "AI Agents Directory", "home": "https://aiagentsdirectory.com",
                          "kind": "agents", "open": False, "terms": "https://aiagentsdirectory.com"},
    "apify": {"name": "Apify Store", "home": "https://apify.com/store",
              "record_host": "apify.com", "kind": "tools", "open": False,
              "terms": "https://apify.com/terms-of-use"},
}

# Sources taken out of the open-catalog rebuild (2026-10-08, authorized by
# the maintainer): their terms restrict systematic reuse/scraping, or (smithery)
# terms could not be located to confirm otherwise. Scraper modules deleted;
# rows deleted from the catalog by api/scripts/rebuild_catalog.py.
REMOVED_SOURCES: list[dict[str, str]] = [
    {"label": "glama.ai", "removed": "2026-10-08",
     "reason": "Glama's API Data License (https://glama.ai/policies/terms-of-service) "
               "includes a non-compete clause over directory products built from its data."},
    {"label": "skillsmp", "removed": "2026-10-08",
     "reason": "SkillsMP's terms prohibit systematic/automated downloading of its catalog."},
    {"label": "aiagentsdirectory", "removed": "2026-10-08",
     "reason": "AI Agents Directory's terms prohibit \"unauthorized data collection\"."},
    {"label": "apify", "removed": "2026-10-08",
     "reason": "Apify Store's terms broadly restrict redistributing store listing data."},
    {"label": "smithery", "removed": "2026-10-08",
     "reason": "Smithery's terms of service could not be located to confirm reuse is allowed."},
]

# Records with no source label: submitted to BotMarket or seeded by hand.
BOTMARKET = {"label": "botmarket", "name": "BotMarket", "url": "https://botmarket.bot/sources"}


def _labels(row: dict[str, Any]) -> list[str]:
    labels: list[str] = []
    if row.get("source"):
        labels.append(str(row["source"]))
    raw = row.get("sources")
    if raw:
        try:
            extra = json.loads(raw) if isinstance(raw, str) else list(raw)
        except (TypeError, ValueError):
            extra = []
        labels += [str(x) for x in extra if x]
    seen: set[str] = set()
    return [x for x in labels if not (x in seen or seen.add(x))]


def _record_url(label: str, meta: dict[str, Any], row: dict[str, Any]) -> str | None:
    host = meta.get("record_host")
    url = str(row.get("url") or "")
    if host and re.match(rf"^https://(www\.)?{re.escape(host)}/", url):
        return url
    return meta.get("home")


def attribution(row: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for label in _labels(row):
        meta = SOURCES.get(label, {"name": label, "home": None})
        out.append({"label": label, "name": meta["name"],
                    "url": _record_url(label, meta, row)})
    return out or [dict(BOTMARKET)]


def with_attribution(rows: Iterable[Any]) -> list[dict[str, Any]]:
    result = []
    for r in rows:
        d = dict(r)
        d["attribution"] = attribution(d)
        result.append(d)
    return result


def catalog() -> list[dict[str, Any]]:
    """Public list of catalogs (for /v1/sources and the /sources page)."""
    return [{"label": k, **{f: v.get(f) for f in ("name", "home", "terms", "kind", "open")}}
            for k, v in SOURCES.items()]
