#!/usr/bin/env python3
"""agent_ai.py — best-effort ingest of agent.ai into the agents table.

Status (verified live 2026-08-01): agent.ai sits behind a Cloudflare
challenge — every route probed (``/``, ``/agents``, ``/api/agents``,
``/sitemap.xml``) returns 403 with the "Just a moment..." interstitial for
a plain httpx client. This scraper is therefore written to DEGRADE
GRACEFULLY:

- fetch failure (403 challenge, timeout, DNS) -> warn + yield nothing,
  exit 0 with ``fetched=0`` (a blocked source is not a total failure);
- page fetched but no recognizable agent listing (site redesign) -> warn
  "format changed" + yield nothing.

Parsing strategies, in order (agent.ai is a Next.js app; agents live at
``https://agent.ai/agent/<slug>``):

1. ``__NEXT_DATA__`` JSON: recursive search for the largest list of dicts
   carrying a ``name`` key; entry fields are read tolerantly
   (name/slug/description/shortDescription/tagline/website/url/logo/icon).
2. Anchor fallback: ``href="/agent/<slug>"`` links; name is derived from
   the slug, description left empty.

CLI: behind ``--source agent-ai`` for interface uniformity with the other
multi-source ingest modules (only one source exists here).

Usage:
    python3 -m api.scripts.ingest.agent_ai --source agent-ai --limit 3 --dry-run
    python3 -m api.scripts.ingest.agent_ai --source agent-ai
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from typing import Any, Callable, Iterator

from api.scripts.ingest import base
from api.scripts.ingest.git_skills import fetch_text

SOURCE_LABEL = "agent-ai"
SITE = "https://agent.ai"
BASE = f"{SITE}/agents"

_NEXT_DATA_RE = re.compile(
    r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
    re.DOTALL)
_ANCHOR_RE = re.compile(r'href="/agent/([a-z0-9][a-z0-9-]*)"')
_MIN_LIST = 3  # a name-carrying list shorter than this is not the catalog


def _find_agent_list(node: Any) -> list[dict[str, Any]]:
    """Largest list of dicts with a 'name' key anywhere in a JSON tree."""
    best: list[dict[str, Any]] = []

    def walk(o: Any) -> None:
        nonlocal best
        if isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            if (len(o) >= _MIN_LIST and len(o) > len(best)
                    and all(isinstance(e, dict) and e.get("name") for e in o)):
                best = o
            for v in o:
                walk(v)

    walk(node)
    return best


def parse_next_data(html: str) -> list[dict[str, Any]]:
    """Entries from the embedded __NEXT_DATA__ JSON, [] when absent."""
    m = _NEXT_DATA_RE.search(html)
    if not m:
        return []
    try:
        data = json.loads(m.group(1))
    except ValueError:
        return []
    return _find_agent_list(data)


def parse_anchors(html: str) -> list[dict[str, Any]]:
    """Minimal entries from /agent/<slug> anchors, [] when none."""
    slugs = sorted(set(_ANCHOR_RE.findall(html)))
    return [{"slug": s, "name": s.replace("-", " ").title()} for s in slugs]


def map_agent(entry: dict[str, Any]) -> dict[str, Any] | None:
    """Map one parsed agent.ai entry to an agents item dict."""
    name = (entry.get("name") or "").strip()
    slug = (entry.get("slug") or entry.get("handle") or "").strip()
    if not name:
        return None
    desc = (entry.get("description") or entry.get("shortDescription")
            or entry.get("tagline") or "")
    desc = desc.strip() or None
    url = (entry.get("website") or entry.get("url") or "").strip()
    if not url and slug:
        url = f"{SITE}/agent/{slug}"
    if not url:
        return None
    return {
        "name": name,
        "slug": slug or base.slugify(name),
        "description": desc,
        "url": url,
        "icon_url": (entry.get("logo") or entry.get("icon") or "").strip() or None,
        "category": base.categorize(name, desc),
        "protocol": "web",
        "agent_card": json.dumps(entry),
        "source": SOURCE_LABEL,
        "source_url": BASE,
    }


def scrape(
    limit: int = 0,
    verbose: bool = False,
    fetch_raw: Callable[..., str] = fetch_text,
) -> Iterator[dict[str, Any]]:
    """Yield agent items from agent.ai. Any fetch or format problem is a
    graceful skip (warning on stderr, zero items), never a crash."""
    try:
        html = fetch_raw(BASE)
    except Exception as exc:  # noqa: BLE001 — blocked source != total failure
        print(f"  [warn] agent-ai: fetch failed ({exc}) — "
              "Cloudflare challenge or site down; source skipped",
              file=sys.stderr)
        return
    entries = parse_next_data(html)
    strategy = "__NEXT_DATA__"
    if not entries:
        entries = parse_anchors(html)
        strategy = "anchors"
    if not entries:
        print("  [warn] agent-ai: page fetched but no recognizable agent "
              "listing (__NEXT_DATA__ nor /agent/ anchors) — format "
              "changed? source skipped", file=sys.stderr)
        return
    if verbose:
        print(f"  [parse] {len(entries)} agents via {strategy}")
    seen = 0
    for entry in entries:
        item = map_agent(entry)
        if item is None:
            continue
        yield item
        seen += 1
        if limit and seen >= limit:
            return


def main(argv: list[str] | None = None) -> int:
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--source", choices=[SOURCE_LABEL], default=SOURCE_LABEL)
    _ns, rest = pre.parse_known_args(argv)
    return base.run_scraper(scrape, SOURCE_LABEL, rest, table="agents")


if __name__ == "__main__":
    sys.exit(main())
