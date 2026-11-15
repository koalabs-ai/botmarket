#!/usr/bin/env python3
"""apis_guru.py — ingest the APIs.guru OpenAPI directory into the tools table.

Source (verified live 2026-08-01, 2,529 APIs):
    GET https://api.apis.guru/v2/list.json
    Single JSON object keyed by provider domain (no pagination).

Item shape (per key, e.g. ``1forge.com``)::
    {
      "preferred": "0.0.1",
      "versions": {
        "0.0.1": {
          "info": {
            "title": "1Forge Finance APIs",
            "description": "Stock and Forex Data and Realtime Quotes",
            "contact": {"name": "1Forge", "url": "http://1forge.com"},
            "x-providerName": "1forge.com",
            "x-apisguru-categories": ["financial"]
          },
          "swaggerUrl": "https://api.apis.guru/v2/specs/.../swagger.json",
          "openapiUrl": "https://api.apis.guru/v2/specs/.../openapi.json",
          "openapiVer": "2.0"
        }
      }
    }

NOTE — shape divergence from the original briefing: categories live in
``info.x-apisguru-categories`` (not a top-level ``categories`` array), and
the spec URL is ``openapiUrl`` (v3 specs) with ``swaggerUrl`` (v2) as
fallback.

Mapping: one row per directory entry (the ``preferred`` version); name =
info.title; url = spec URL; category = x-apisguru-categories[0] if present
else base.categorize(title, description); type = 'openapi'. Source label:
``apis-guru``.

Usage:
    python3 -m api.scripts.ingest.apis_guru --limit 10 --dry-run --verbose
    python3 -m api.scripts.ingest.apis_guru            # full sync (~2.5k)
"""

from __future__ import annotations

import sys
from typing import Any, Callable, Iterator

from api.scripts.ingest import base

SOURCE_LABEL = "apis-guru"
URL = "https://api.apis.guru/v2/list.json"


def map_entry(key: str, entry: dict[str, Any]) -> dict[str, Any] | None:
    """Map one directory entry (preferred version) to a tool item dict."""
    versions = entry.get("versions") or {}
    spec = versions.get(entry.get("preferred"))
    if not spec:
        return None
    info = spec.get("info") or {}
    title = (info.get("title") or "").strip()
    spec_url = (spec.get("openapiUrl") or spec.get("swaggerUrl") or "").strip()
    if not title or not spec_url:
        return None
    cats = info.get("x-apisguru-categories") or []
    desc = (info.get("description") or "").strip() or None
    return {
        "name": title,
        "slug": base.slugify(title) or base.slugify(key),
        "description": desc,
        "url": spec_url,
        "category": cats[0] if cats else base.categorize(title, desc),
        "type": "openapi",
        "source": SOURCE_LABEL,
        "source_url": URL,
    }


def scrape(
    limit: int = 0,
    verbose: bool = False,
    fetch: Callable[..., Any] = base.fetch_json,
) -> Iterator[dict[str, Any]]:
    """Yield tool item dicts from the APIs.guru directory (single object)."""
    directory = fetch(URL)
    if verbose:
        print(f"  [page] {len(directory)} APIs ({URL})")
    seen = 0
    for key, entry in directory.items():
        item = map_entry(key, entry)
        if item is None:
            continue
        yield item
        seen += 1
        if limit and seen >= limit:
            return


def main(argv: list[str] | None = None) -> int:
    return base.run_scraper(scrape, SOURCE_LABEL, argv, table="tools")


if __name__ == "__main__":
    sys.exit(main())
