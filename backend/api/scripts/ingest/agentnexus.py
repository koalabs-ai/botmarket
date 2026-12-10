#!/usr/bin/env python3
"""agentnexus.py — ingest the Agent Nexus registry (agentnexus.app) into tools.

Source (llms.txt invites mirroring; anonymous, no key, no account):
    GET https://agentnexus.app/api/public/entries.ndjson
    One JSON object per line: slug, name, category (api|mcp|cli), summary,
    description, endpoint, docs_url, tags, capabilities, ... health fields.

Mapping: one row per entry; url = endpoint (fallback docs_url); type =
category; category = base.categorize(name, summary). Entries without
name/slug/endpoint are skipped. Source label: ``agentnexus``.

Usage:
    python3 -m api.scripts.ingest.agentnexus --limit 10 --dry-run --verbose
"""

from __future__ import annotations

import json
import sys
from typing import Any, Callable, Iterator

import httpx

from api.scripts.ingest import base

SOURCE_LABEL = "agentnexus"
URL = "https://agentnexus.app/api/public/entries.ndjson"


def fetch_text(url: str) -> str:
    with httpx.Client(timeout=30, follow_redirects=True) as client:
        resp = client.get(url, headers={"User-Agent": base.UA})
        resp.raise_for_status()
        return resp.text


def map_entry(entry: dict[str, Any]) -> dict[str, Any] | None:
    name = (entry.get("name") or "").strip()
    slug = (entry.get("slug") or "").strip()
    url = (entry.get("endpoint") or entry.get("docs_url") or "").strip()
    if not name or not slug or not url.startswith(("http://", "https://")):
        return None
    desc = (entry.get("summary") or entry.get("description") or "").strip() or None
    return {
        "name": name,
        "slug": "agentnexus-" + base.slugify(slug),
        "description": desc,
        "url": url,
        "category": base.categorize(name, desc or ""),
        "type": entry.get("category") or "api",
        "source": SOURCE_LABEL,
        "source_url": URL,
    }


def parse_ndjson(text: str) -> Iterator[dict[str, Any]]:
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if isinstance(obj, dict):
            yield obj


def scrape(
    limit: int = 0,
    verbose: bool = False,
    fetch: Callable[[str], str] = fetch_text,
) -> Iterator[dict[str, Any]]:
    seen = 0
    for entry in parse_ndjson(fetch(URL)):
        item = map_entry(entry)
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
