#!/usr/bin/env python3
"""mcp_registry.py — ingest the Official MCP Registry into mcp_servers.

Source (verified live 2026-08-01):
    GET https://registry.modelcontextprotocol.io/v0/servers?version=latest&limit=100
    Cursor pagination via response ``metadata.nextCursor`` (pass as
    ``&cursor=<value>``; absent when the listing is exhausted). ~3k servers.

Item shape::
    {
      "servers": [
        {"server": {
            "name": "ac.tandem/docs-mcp",          # namespace/server-name
            "title": "Tandem Docs MCP",            # optional display name
            "description": "...",
            "version": "0.3.2",
            "repository": {"url": "https://github.com/frumu-ai/tandem",
                           "source": "github"},    # optional (~60% of items)
            "websiteUrl": "https://tandem.ac/docs-mcp",  # optional
            "remotes": [{"type": "streamable-http", "url": "https://..."}],
            "packages": [...]                      # optional
          },
         "_meta": {"io.modelcontextprotocol.registry/official": {...}}}
      ],
      "metadata": {"nextCursor": "...", "count": 100}
    }

Mapping: name = title or name; slug from the registry ``name``; github_url =
repository.url; url = websiteUrl else first remote URL else repository.url;
install_kind/install_command/install_needs from remotes and packages
(api.quality.registry_install, which refuses anything unsafe to paste);
author = namespace portion of the registry name; category via
base.categorize(). Source label: ``mcp-registry``.

Usage:
    python3 -m api.scripts.ingest.mcp_registry --limit 10 --dry-run --verbose
    python3 -m api.scripts.ingest.mcp_registry            # full re-sync
"""

from __future__ import annotations

import json
import sys
from typing import Any, Callable, Iterator
from urllib.parse import quote

from api import quality
from api.scripts.ingest import base

SOURCE_LABEL = "mcp-registry"
BASE = "https://registry.modelcontextprotocol.io/v0/servers"
PAGE_SIZE = 100


def map_server(entry: dict[str, Any]) -> dict[str, Any] | None:
    """Map one registry entry to an item dict. None if unusable."""
    s = entry.get("server") or {}
    raw_name = (s.get("name") or "").strip()
    if not raw_name:
        return None
    repo = s.get("repository") or {}
    repo_url = (repo.get("url") or "").strip() or None
    remotes = s.get("remotes") or []
    remote_url = (remotes[0].get("url") or "").strip() if remotes else ""
    url = (
        (s.get("websiteUrl") or "").strip()
        or remote_url
        or repo_url
        or None
    )
    name = (s.get("title") or "").strip() or raw_name
    kind, command, needs = quality.registry_install(s)
    return {
        "install_kind": kind,
        "install_command": command,
        "install_needs": json.dumps(needs) if needs else None,
        "name": name,
        "slug": base.slugify(raw_name),
        "description": (s.get("description") or "").strip() or None,
        "url": url,
        "github_url": repo_url,
        "category": base.categorize(name, s.get("description")),
        "author": raw_name.split("/", 1)[0] if "/" in raw_name else None,
        "source": SOURCE_LABEL,
        "source_url": BASE,
    }


def scrape(
    limit: int = 0,
    verbose: bool = False,
    fetch: Callable[..., Any] = base.fetch_json,
) -> Iterator[dict[str, Any]]:
    """Yield item dicts from the Official MCP Registry (cursor pagination)."""
    cursor: str | None = None
    seen = 0
    while True:
        url = f"{BASE}?version=latest&limit={PAGE_SIZE}"
        if cursor:
            url += f"&cursor={quote(cursor, safe='')}"
        page = fetch(url)
        entries = page.get("servers") or []
        if verbose:
            print(f"  [page] {len(entries)} entries (cursor={cursor!r})")
        for entry in entries:
            item = map_server(entry)
            if item is None:
                continue
            yield item
            seen += 1
            if limit and seen >= limit:
                return
        cursor = (page.get("metadata") or {}).get("nextCursor")
        if not cursor or not entries:
            return


def main(argv: list[str] | None = None) -> int:
    return base.run_scraper(scrape, SOURCE_LABEL, argv, table="mcp_servers")


if __name__ == "__main__":
    sys.exit(main())
