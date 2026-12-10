#!/usr/bin/env python3
"""cline_mcp.py — ingest the Cline MCP Marketplace into mcp_servers.

Source (verified live 2026-08-01, 199 entries):
    GET https://api.cline.bot/v1/mcp/marketplace
    Single JSON array (no pagination).

Item shape (per entry)::
    {
      "mcpId": "github.com/postmanlabs/postman-mcp-server",
      "githubUrl": "https://github.com/postmanlabs/postman-mcp-server",
      "name": "Postman API Tools",
      "author": "postmanlabs",
      "description": "...",
      "logoUrl": "https://...",
      "category": "developer-tools",
      "tags": ["api-management", ...],
      "requiresApiKey": false,
      "readmeContent": "..."        # huge — intentionally ignored
    }

Mapping: slug from ``mcpId`` (``github.com/owner/repo`` -> ``owner-repo``);
url = githubUrl (also github_url, so canonical_key keys on the repo);
category via base.categorize() (Cline's own category taxonomy is kept out of
the v3 taxonomy). Source label: ``cline``.

Usage:
    python3 -m api.scripts.ingest.cline_mcp --limit 10 --dry-run --verbose
    python3 -m api.scripts.ingest.cline_mcp            # full sync
"""

from __future__ import annotations

import sys
from typing import Any, Callable, Iterator

from api.scripts.ingest import base

SOURCE_LABEL = "cline"
URL = "https://api.cline.bot/v1/mcp/marketplace"


def map_entry(e: dict[str, Any]) -> dict[str, Any] | None:
    """Map one marketplace entry to an item dict. None if unusable."""
    name = (e.get("name") or "").strip()
    gh = (e.get("githubUrl") or "").strip() or None
    if not name or not gh:
        return None
    mcp_id = (e.get("mcpId") or "").strip()
    slug_src = mcp_id.removeprefix("github.com/") or name
    desc = (e.get("description") or "").strip() or None
    logo = (e.get("logoUrl") or "").strip() or None
    return {
        "name": name,
        "slug": base.slugify(slug_src),
        "description": desc,
        "url": gh,
        "github_url": gh,
        "icon_url": logo,
        "category": base.categorize(name, desc),
        "author": (e.get("author") or "").strip() or None,
        "source": SOURCE_LABEL,
        "source_url": URL,
    }


def scrape(
    limit: int = 0,
    verbose: bool = False,
    fetch: Callable[..., Any] = base.fetch_json,
) -> Iterator[dict[str, Any]]:
    """Yield item dicts from the Cline MCP Marketplace (single array)."""
    entries = fetch(URL)
    if verbose:
        print(f"  [page] {len(entries)} entries ({URL})")
    seen = 0
    for e in entries:
        item = map_entry(e)
        if item is None:
            continue
        yield item
        seen += 1
        if limit and seen >= limit:
            return


def main(argv: list[str] | None = None) -> int:
    return base.run_scraper(scrape, SOURCE_LABEL, argv, table="mcp_servers")


if __name__ == "__main__":
    sys.exit(main())
