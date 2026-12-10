#!/usr/bin/env python3
"""npm_mcp.py — discover MCP servers published to npm, independent of any
closed catalog (no Glama seed list — this is primary discovery against the
npm registry itself).

    GET https://registry.npmjs.org/-/v1/search?text=keywords:<kw>&size=250&from=N
    GET https://api.npmjs.org/downloads/point/last-week/<pkg>   (one pkg; the
        bulk comma-separated form only accepts un-scoped names and <=128 at
        once, so scoped packages — most MCP servers are ``@org/name`` — go
        through this per-package endpoint)

Keywords searched (each its own query, results deduped by package name):
``mcp-server``, ``modelcontextprotocol``, and ``mcp`` (gated: kept only if
the package name/description mentions "model context protocol" / "mcp
server" / "mcp-server" — bare "mcp" also matches unrelated packages).

Mapping: name=package name; description; url=npm package page;
github_url=links.repository (normalized to an https://github.com/owner/repo
URL when it's a git/git+https/ssh remote); author; stars=None (npm has no
stars — left for GitHub to fill via canonical_key merge); downloads_weekly;
license; pushed_at=package.date (last publish). Source label: ``npm``.

Usage:
    python3 -m api.scripts.ingest.npm_mcp --limit 20 --dry-run --verbose
    python3 -m api.scripts.ingest.npm_mcp            # full sync
"""

from __future__ import annotations

import re
import sys
import time
from typing import Any, Callable, Iterator
from urllib.parse import quote

from api.db import get_db
from api.scripts.ingest import base

SOURCE_LABEL = "npm"
SEARCH_BASE = "https://registry.npmjs.org/-/v1/search"
DOWNLOADS_BASE = "https://api.npmjs.org/downloads/point/last-week"
PAGE_SIZE = 250
KEYWORDS = ["mcp-server", "modelcontextprotocol", "mcp"]
GATED_KEYWORDS = {"mcp": ("model context protocol", "mcp server", "mcp-server")}
DOWNLOAD_DELAY_S = 0.15  # npmjs.org has no documented limit; be polite anyway

_GIT_URL_RE = re.compile(
    r"github\.com[:/]+(?P<owner>[\w.-]+)/(?P<repo>[\w.-]+?)(?:\.git)?/?$"
)
# npm's own shorthand form: "github:owner/repo" (also "owner/repo" bare,
# which package.json's `repository` field also accepts).
_GIT_SHORTHAND_RE = re.compile(r"^(?:github:)?(?P<owner>[\w.-]+)/(?P<repo>[\w.-]+?)(?:\.git)?/?$")


def _github_url(repository: Any) -> str | None:
    if isinstance(repository, dict):
        url = repository.get("url") or ""
    else:
        url = str(repository or "")
    m = _GIT_URL_RE.search(url)
    if m:
        return f"https://github.com/{m.group('owner')}/{m.group('repo')}"
    # "github:owner/repo" shorthand, or bare "owner/repo" (both accepted by
    # npm's own `repository` field) — the regex requires no scheme/colon
    # before the single "/" separator, so a non-GitHub host URL (which
    # always has a "://") never falls through to a false match here.
    m = _GIT_SHORTHAND_RE.match(url)
    if m:
        return f"https://github.com/{m.group('owner')}/{m.group('repo')}"
    return None


def _mentions(text: str, needles: tuple[str, ...]) -> bool:
    low = text.lower()
    return any(n in low for n in needles)


def map_package(pkg: dict[str, Any], *, downloads_weekly: int | None = None) -> dict[str, Any] | None:
    meta = pkg.get("package") or pkg
    name = str(meta.get("name") or "").strip()
    if not name:
        return None
    version = meta.get("version")
    desc = (meta.get("description") or "").strip() or None
    links = meta.get("links") or {}
    npm_url = links.get("npm") or f"https://www.npmjs.com/package/{quote(name)}"
    publisher = meta.get("publisher") or {}
    author_field = meta.get("author")
    author_name = author_field.get("name") if isinstance(author_field, dict) else author_field
    author = publisher.get("username") or (author_name if isinstance(author_name, str) else None)
    license_ids = meta.get("license")
    return {
        "name": name,
        "slug": f"npm-{base.slugify(name)}",
        "description": desc,
        "url": npm_url,
        "github_url": _github_url(links.get("repository") or meta.get("repository")),
        "author": author if isinstance(author, str) else None,
        "category": base.categorize(name, desc),
        "tags": ",".join(str(k).lower() for k in (meta.get("keywords") or []) if k) or None,
        "install_command": f"npx {name}" if not version else f"npx {name}@{version}",
        "license": license_ids if isinstance(license_ids, str) else None,
        "pushed_at": meta.get("date"),
        "downloads_weekly": downloads_weekly,
        "is_open": None,  # set once a GitHub license is known (merge, or a future run)
        "source": SOURCE_LABEL,
        "source_url": SEARCH_BASE,
    }


def fetch_downloads(
    pkg_name: str,
    *,
    fetch: Callable[[str], Any] = base.fetch_json,
) -> int | None:
    """Weekly download count for one package (scoped-safe). None on any
    failure (unpublished, deleted, registry hiccup) — never aborts the run."""
    try:
        data = fetch(f"{DOWNLOADS_BASE}/{quote(pkg_name, safe='')}")
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    downloads = data.get("downloads")
    return int(downloads) if isinstance(downloads, int) else None


def _search_keyword(
    keyword: str,
    fetch: Callable[..., Any],
) -> Iterator[dict[str, Any]]:
    frm = 0
    while True:
        url = f"{SEARCH_BASE}?text=keywords:{quote(keyword)}&size={PAGE_SIZE}&from={frm}"
        page = fetch(url)
        objects = page.get("objects") or []
        total = int(page.get("total") or 0)
        if not objects:
            return
        for obj in objects:
            yield obj
        frm += len(objects)
        if frm >= total:
            return


def scrape(
    limit: int = 0,
    verbose: bool = False,
    *,
    fetch: Callable[..., Any] = base.fetch_json,
    fetch_downloads_fn: Callable[[str], int | None] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    with_downloads: bool = True,
) -> Iterator[dict[str, Any]]:
    if fetch_downloads_fn is None:
        fetch_downloads_fn = lambda name: fetch_downloads(name, fetch=fetch)  # noqa: E731

    seen: set[str] = set()
    yielded = 0
    for kw in KEYWORDS:
        gate = GATED_KEYWORDS.get(kw)
        for obj in _search_keyword(kw, fetch):
            meta = obj.get("package") or {}
            name = str(meta.get("name") or "")
            if not name or name in seen:
                continue
            if gate:
                text = f"{name} {meta.get('description') or ''}"
                if not _mentions(text, gate):
                    continue
            seen.add(name)
            downloads = None
            if with_downloads:
                downloads = fetch_downloads_fn(name)
                if sleep and fetch is base.fetch_json:
                    sleep(DOWNLOAD_DELAY_S)
            item = map_package(obj, downloads_weekly=downloads)
            if item is None:
                continue
            if verbose:
                print(f"  [{kw}] {name} downloads_weekly={downloads}")
            yield item
            yielded += 1
            if limit and yielded >= limit:
                return


def main(argv: list[str] | None = None) -> int:
    db = get_db()
    try:
        base.ensure_columns(db, "mcp_servers", base.CATALOG_FRESHNESS_COLUMNS)
        db.commit()
    finally:
        db.close()
    return base.run_scraper(scrape, SOURCE_LABEL, argv, table="mcp_servers")


if __name__ == "__main__":
    sys.exit(main())
