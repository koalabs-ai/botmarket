#!/usr/bin/env python3
"""awesome_ai_agents.py — parse the e2b-dev/awesome-ai-agents README into the
agents and frameworks tables.

Source (verified live 2026-08-01, ~212 KB markdown):

    GET https://raw.githubusercontent.com/e2b-dev/awesome-ai-agents/main/README.md

Layout: two top-level sections, ``# Open-source projects`` (~2900 lines)
and ``# Closed-source projects and companies``. Each entry is::

    ## [Name](https://github.com/owner/repo)
    One-line tagline
    <details>
    ### Category
    General purpose, Multi-agent
    ### Description
    - bullet
    - bullet
    ### Links
    - [Website](https://...)
    - [GitHub](https://github.com/...)
    </details>

Parsing is a line-based state machine: entries are collected only inside
the two known top-level sections; the tagline is the first content line
after the ``## [..](..)`` heading; ``### Category``/``### Description``/
``### Links`` blocks are captured until the next heading.

Routing: an entry whose name/tagline/category/description mentions
"framework" (word-boundary) is clearly a framework and goes to the
``frameworks`` table INSTEAD of ``agents`` (category='framework', matching
the 22 curated rows already there). Everything else goes to ``agents``
with protocol='web' (README projects are software/services, not A2A
agents). The parsed entry is kept in agent_card for agents; frameworks
have no blob column.

Selection: ``--source agents|frameworks|all`` (default all). Each table
gets its own summary line, matching the one-label-per-run pattern of
base.run_scraper; the README is fetched once per table run (2 fetches of
a 212 KB raw file — deliberately simple, same trade-off as git_skills
per-repo runs).

Usage:
    python3 -m api.scripts.ingest.awesome_ai_agents --source agents --limit 3 --dry-run
    python3 -m api.scripts.ingest.awesome_ai_agents --source frameworks --verbose
    python3 -m api.scripts.ingest.awesome_ai_agents            # both tables
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from typing import Any, Callable, Iterator

from api.scripts.ingest import base
from api.scripts.ingest.git_skills import fetch_text

SOURCE_LABEL = "awesome-ai-agents"
README_URL = ("https://raw.githubusercontent.com/e2b-dev/"
              "awesome-ai-agents/main/README.md")
REPO_URL = "https://github.com/e2b-dev/awesome-ai-agents"

_ENTRY_RE = re.compile(r"^## \[([^\]]+)\]\(([^)\s]+)\)")
_SECTION_RE = re.compile(r"^# (.+?)\s*$")
_SUBSECTION_RE = re.compile(r"^### (.+?)\s*$")
_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_FRAMEWORK_RE = re.compile(r"\bframework\b", re.IGNORECASE)
_GITHUB_RE = re.compile(r"^https?://(?:www\.)?github\.com/[^/]+/[^/?#]+/?$")

# Only these two top-level sections hold catalog entries; the README header
# ("Have anything to add?", etc.) and footer are ignored.
_SECTION_KINDS = {
    "open-source projects": "open",
    "closed-source projects and companies": "closed",
}


def parse_readme(md: str) -> list[dict[str, Any]]:
    """Parse the README into entry dicts: name, url, tagline, section
    ('open'|'closed'), category_text, description, links [(label, url)]."""
    entries: list[dict[str, Any]] = []
    section: str | None = None
    entry: dict[str, Any] | None = None
    block: str | None = None  # current ### subsection inside <details>
    blocks: dict[str, list[str]] = {}

    def flush() -> None:
        nonlocal entry, blocks
        if entry is None:
            return
        cat = " ".join(l.strip() for l in blocks.get("category", []))
        desc_lines = []
        for l in blocks.get("description", []):
            l = re.sub(r"^[-*]\s+", "", l.strip())
            if l:
                desc_lines.append(l)
        links = []
        for l in blocks.get("links", []):
            links.extend((m.group(1), m.group(2)) for m in _LINK_RE.finditer(l))
        entry["category_text"] = cat.strip()
        entry["description"] = " ".join(desc_lines)
        entry["links"] = links
        entries.append(entry)
        entry, blocks = None, {}

    for line in md.splitlines():
        m = _SECTION_RE.match(line)
        if m:
            flush()
            section = _SECTION_KINDS.get(m.group(1).lower())
            block = None
            continue
        m = _ENTRY_RE.match(line)
        if m:
            flush()
            if section is not None:
                entry = {"name": m.group(1).strip(), "url": m.group(2).strip(),
                         "section": section, "tagline": ""}
                blocks = {}
            block = None
            continue
        if entry is None:
            continue
        m = _SUBSECTION_RE.match(line)
        if m:
            block = m.group(1).strip().lower()
            continue
        if block is not None:
            blocks.setdefault(block, []).append(line)
        elif not entry["tagline"]:
            stripped = line.strip()
            if stripped and not stripped.startswith("<"):
                entry["tagline"] = stripped
    flush()
    return entries


def _github_url(entry: dict[str, Any]) -> str | None:
    if _GITHUB_RE.match(entry["url"]):
        return entry["url"]
    for label, url in entry["links"]:
        if _GITHUB_RE.match(url) and label.lower() in ("github", "source", "code"):
            return url
    return None


def _website_url(entry: dict[str, Any]) -> str | None:
    """Best non-GitHub URL: an explicit Website/Homepage link first, then any
    non-GitHub link, then the entry URL itself when it is not a repo."""
    for label, url in entry["links"]:
        if label.lower() in ("website", "homepage", "web", "docs",
                             "documentation"):
            return url
    for _label, url in entry["links"]:
        if not _GITHUB_RE.match(url):
            return url
    if not _GITHUB_RE.match(entry["url"]):
        return entry["url"]
    return None


def is_framework(entry: dict[str, Any]) -> bool:
    """True when the entry clearly describes a framework (word-boundary match
    over name + tagline + category + description)."""
    text = " ".join([entry["name"], entry["tagline"],
                     entry["category_text"], entry["description"]])
    return bool(_FRAMEWORK_RE.search(text))


def map_framework(entry: dict[str, Any]) -> dict[str, Any] | None:
    """Map one parsed entry to a frameworks item dict."""
    name = entry["name"]
    desc = entry["tagline"] or entry["description"] or None
    url = _website_url(entry) or _github_url(entry)
    if not name or not url:
        return None
    return {
        "name": name,
        "slug": base.slugify(name),
        "description": desc,
        "url": url,
        "github_url": _github_url(entry),
        "category": "framework",
        "source": SOURCE_LABEL,
        "source_url": REPO_URL,
    }


def map_agent(entry: dict[str, Any]) -> dict[str, Any] | None:
    """Map one parsed entry to an agents item dict."""
    name = entry["name"]
    url = _website_url(entry) or _github_url(entry)
    if not name or not url:
        return None
    desc = entry["tagline"] or entry["description"] or None
    cat_text = " ".join([entry["tagline"], entry["category_text"],
                         entry["description"]])
    return {
        "name": name,
        "slug": base.slugify(name),
        "description": desc,
        "url": url,
        "category": base.categorize(name, cat_text),
        "protocol": "web",
        "agent_card": json.dumps(entry),
        "source": SOURCE_LABEL,
        "source_url": REPO_URL,
    }


def _scrape(
    mapper: Callable[[dict[str, Any]], dict[str, Any] | None],
    skip: Callable[[dict[str, Any]], bool],
    limit: int = 0,
    verbose: bool = False,
    fetch_raw: Callable[..., str] = fetch_text,
) -> Iterator[dict[str, Any]]:
    md = fetch_raw(README_URL)
    entries = parse_readme(md)
    if verbose:
        print(f"  [parse] {len(entries)} README entries")
    seen = 0
    for entry in entries:
        if skip(entry):
            continue
        item = mapper(entry)
        if item is None:
            continue
        yield item
        seen += 1
        if limit and seen >= limit:
            return


def scrape_agents(
    limit: int = 0,
    verbose: bool = False,
    fetch_raw: Callable[..., str] = fetch_text,
) -> Iterator[dict[str, Any]]:
    """Yield agents-table items (non-framework entries)."""
    yield from _scrape(map_agent, is_framework,
                       limit=limit, verbose=verbose, fetch_raw=fetch_raw)


def scrape_frameworks(
    limit: int = 0,
    verbose: bool = False,
    fetch_raw: Callable[..., str] = fetch_text,
) -> Iterator[dict[str, Any]]:
    """Yield frameworks-table items (entries matching is_framework)."""
    yield from _scrape(map_framework, lambda e: not is_framework(e),
                       limit=limit, verbose=verbose, fetch_raw=fetch_raw)


_TARGETS = {
    "agents": (scrape_agents, "agents"),
    "frameworks": (scrape_frameworks, "frameworks"),
}


def main(argv: list[str] | None = None) -> int:
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--source", choices=[*_TARGETS, "all"], default="all")
    ns, rest = pre.parse_known_args(argv)
    rc = 0
    for key, (fn, table) in _TARGETS.items():
        if ns.source in (key, "all"):
            rc = max(rc, base.run_scraper(fn, SOURCE_LABEL, rest, table=table))
    return rc


if __name__ == "__main__":
    sys.exit(main())
