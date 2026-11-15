#!/usr/bin/env python3
"""agents_a2a.py — ingest A2A agent registries into the agents table.

Two sources, one module (select with ``--source``):

1. ``a2a-registry`` — a2aregistry.org (verified live 2026-08-01, 184 agents):
       GET https://a2aregistry.org/api/agents?limit=100&offset=N
       Paginated object ``{agents: [...], total, limit, offset}``; items are
       full A2A agent cards: name, description, url, wellKnownURI, version,
       iconUrl, provider {organization, url}, skills [{id, name, ...}],
       capabilities, protocolVersion.

2. ``a2alist`` — a2alist.ai (verified live 2026-08-01, 101 agents):
       GET https://a2alist.ai/api/agents?per_page=200&page=N
       Paginated object ``{agents: [...], total, page, per_page}``; items:
       id, name, slug, description, category, url, agent_card_url (often
       null), skills [str], auth_type, provider, github_url, verified.

NOTE — shape divergences from the original briefing: a2aregistry.org does
NOT return a bare JSON list, it returns a paginated ``{agents, total,
limit, offset}`` object (and caps ``limit`` at 100). a2alist.ai items
frequently have ``agent_card_url: null`` — the mapping falls back to the
item's ``url``.

Mapping (both): protocol='a2a'; agent_card = full JSON blob; url =
wellKnownURI/url (registry) or agent_card_url -> url (a2alist); provider_*
from provider; skills_count = len(skills). The skills arrays themselves are
kept inside the agent_card blob only — they are NOT fanned out into the
skills table (skills rows there have no repo/URL identity worth gating on;
revisit if a2a skills become addressable). Source labels: ``a2a-registry``
and ``a2alist``.

Usage:
    python3 -m api.scripts.ingest.agents_a2a --source registry --limit 10 --dry-run
    python3 -m api.scripts.ingest.agents_a2a --source a2alist
    python3 -m api.scripts.ingest.agents_a2a --source all        # default
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Callable, Iterator

from api.scripts.ingest import base

REGISTRY_LABEL = "a2a-registry"
REGISTRY_BASE = "https://a2aregistry.org/api/agents"
REGISTRY_PAGE = 100  # server caps limit at 100 (verified 2026-08-01)

A2ALIST_LABEL = "a2alist"
A2ALIST_BASE = "https://a2alist.ai/api/agents"
A2ALIST_PAGE = 200


def map_registry_agent(card: dict[str, Any]) -> dict[str, Any] | None:
    """Map one a2aregistry.org agent card to an agents item dict."""
    name = (card.get("name") or "").strip()
    url = (card.get("url") or "").strip() or (card.get("wellKnownURI") or "").strip()
    if not name or not url:
        return None
    provider = card.get("provider") or {}
    desc = (card.get("description") or "").strip() or None
    skills = card.get("skills") or []
    return {
        "name": name,
        "slug": base.slugify(name),
        "description": desc,
        "url": url,
        "icon_url": (card.get("iconUrl") or "").strip() or None,
        "category": base.categorize(name, desc),
        "protocol": "a2a",
        "version": (card.get("version") or "").strip() or None,
        "provider_name": (provider.get("organization") or "").strip() or None,
        "provider_url": (provider.get("url") or "").strip() or None,
        "agent_card": json.dumps(card),
        "skills_count": len(skills),
        "source": REGISTRY_LABEL,
        "source_url": REGISTRY_BASE,
    }


def map_a2alist_agent(e: dict[str, Any]) -> dict[str, Any] | None:
    """Map one a2alist.ai entry to an agents item dict."""
    name = (e.get("name") or "").strip()
    url = (e.get("agent_card_url") or "").strip() or (e.get("url") or "").strip()
    if not name or not url:
        return None
    desc = (e.get("description") or "").strip() or None
    skills = e.get("skills") or []
    return {
        "name": name,
        "slug": base.slugify((e.get("slug") or "").strip() or name),
        "description": desc,
        "url": url,
        "category": (e.get("category") or "").strip() or base.categorize(name, desc),
        "protocol": "a2a",
        "version": (e.get("version") or "").strip() or None,
        "provider_name": (e.get("provider") or "").strip() or None,
        "agent_card": json.dumps(e),
        "skills_count": len(skills),
        "is_verified": 1 if e.get("verified") else 0,
        "source": A2ALIST_LABEL,
        "source_url": A2ALIST_BASE,
    }


def scrape_registry(
    limit: int = 0,
    verbose: bool = False,
    fetch: Callable[..., Any] = base.fetch_json,
) -> Iterator[dict[str, Any]]:
    """Yield agent items from a2aregistry.org (offset pagination)."""
    offset = 0
    seen = 0
    while True:
        url = f"{REGISTRY_BASE}?limit={REGISTRY_PAGE}&offset={offset}"
        page = fetch(url)
        entries = page.get("agents") or []
        if verbose:
            print(f"  [page] {len(entries)} agents (offset={offset}, "
                  f"total={page.get('total')})")
        for card in entries:
            item = map_registry_agent(card)
            if item is None:
                continue
            yield item
            seen += 1
            if limit and seen >= limit:
                return
        offset += len(entries)
        total = page.get("total") or 0
        if not entries or offset >= total:
            return


def scrape_a2alist(
    limit: int = 0,
    verbose: bool = False,
    fetch: Callable[..., Any] = base.fetch_json,
) -> Iterator[dict[str, Any]]:
    """Yield agent items from a2alist.ai (page pagination)."""
    page_num = 1
    seen = 0
    while True:
        url = f"{A2ALIST_BASE}?per_page={A2ALIST_PAGE}&page={page_num}"
        page = fetch(url)
        entries = page.get("agents") or []
        if verbose:
            print(f"  [page] {len(entries)} agents (page={page_num}, "
                  f"total={page.get('total')})")
        for e in entries:
            item = map_a2alist_agent(e)
            if item is None:
                continue
            yield item
            seen += 1
            if limit and seen >= limit:
                return
        total = page.get("total") or 0
        if not entries or page_num * A2ALIST_PAGE >= total:
            return
        page_num += 1


_SOURCES = {
    "registry": (scrape_registry, REGISTRY_LABEL),
    "a2alist": (scrape_a2alist, A2ALIST_LABEL),
}


def main(argv: list[str] | None = None) -> int:
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--source", choices=[*_SOURCES, "all"], default="all")
    ns, rest = pre.parse_known_args(argv)
    rc = 0
    for key, (fn, label) in _SOURCES.items():
        if ns.source in (key, "all"):
            rc = max(rc, base.run_scraper(fn, label, rest, table="agents"))
    return rc


if __name__ == "__main__":
    sys.exit(main())
