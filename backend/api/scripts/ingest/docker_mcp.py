#!/usr/bin/env python3
"""docker_mcp.py — ingest the Docker Hub ``mcp/`` namespace into mcp_servers.

Source (verified live 2026-08-01, count=245):
    GET https://hub.docker.com/v2/repositories/mcp/?page_size=100
    DRF-style pagination: response ``next`` is the full URL of the next page
    (null when exhausted).

Item shape (per result)::
    {
      "name": "fetch", "namespace": "mcp",
      "description": "Fetches a URL ... as markdown",
      "is_private": false,
      "star_count": 58,
      "pull_count": 1732702,
      "last_updated": "...", "categories": [{"slug": "machine-learning-and-ai"}]
    }

Mapping: name = ``mcp/<name>``; slug = ``docker-mcp-<name>``; url =
``https://hub.docker.com/r/mcp/<name>``; stars = ``pull_count // 1000``.
NOTE on the stars proxy: Docker Hub pull counts dwarf GitHub stars by
orders of magnitude, so we scale pulls down (1 star per 1k pulls) to keep
the column roughly comparable with GitHub-sourced rows. Documented proxy,
not a real star count. Private repos are skipped. Source label:
``docker-mcp``.

Usage:
    python3 -m api.scripts.ingest.docker_mcp --limit 10 --dry-run --verbose
    python3 -m api.scripts.ingest.docker_mcp            # full sync
"""

from __future__ import annotations

import sys
from typing import Any, Callable, Iterator

from api.scripts.ingest import base

SOURCE_LABEL = "docker-mcp"
BASE = "https://hub.docker.com/v2/repositories/mcp/?page_size=100"
PULLS_PER_STAR = 1000  # stars proxy: pull_count // 1000 (see module docstring)


def map_repo(r: dict[str, Any]) -> dict[str, Any] | None:
    """Map one Docker Hub repo to an item dict. None if unusable/private."""
    if r.get("is_private"):
        return None
    name = (r.get("name") or "").strip()
    if not name:
        return None
    desc = (r.get("description") or "").strip() or None
    return {
        "name": f"mcp/{name}",
        "slug": f"docker-mcp-{base.slugify(name)}",
        "description": desc,
        "url": f"https://hub.docker.com/r/mcp/{name}",
        "github_url": None,
        "category": base.categorize(name, desc),
        "author": "docker",
        "stars": int(r.get("pull_count") or 0) // PULLS_PER_STAR,
        "source": SOURCE_LABEL,
        "source_url": BASE,
    }


def scrape(
    limit: int = 0,
    verbose: bool = False,
    fetch: Callable[..., Any] = base.fetch_json,
) -> Iterator[dict[str, Any]]:
    """Yield item dicts from Docker Hub's mcp/ namespace (next-URL pages)."""
    url: str | None = BASE
    seen = 0
    while url:
        page = fetch(url)
        results = page.get("results") or []
        if verbose:
            print(f"  [page] {len(results)} repos ({url})")
        for r in results:
            item = map_repo(r)
            if item is None:
                continue
            yield item
            seen += 1
            if limit and seen >= limit:
                return
        url = page.get("next")


def main(argv: list[str] | None = None) -> int:
    return base.run_scraper(scrape, SOURCE_LABEL, argv, table="mcp_servers")


if __name__ == "__main__":
    sys.exit(main())
