#!/usr/bin/env python3
"""mcpso.py — ingest mcp.so (~19-21k servers) into mcp_servers.

The site changed stack since the original briefing (verified live
2026-08-01): it no longer serves Next.js ``_next/data/<buildId>/`` JSON —
the home page carries no ``__NEXT_DATA__``/``buildId``. It is now a
TanStack Start app whose server-rendered pages embed a dehydrated JS
payload (NOT JSON: object literals with ``$R[n]=`` refs, ``void 0``,
``!0``/``!1``). The scraper therefore tries three strategies in order and
degrades gracefully (log + zero items, exit 0) when none matches — a
format change must never crash the run:

1. ``next``  — legacy briefing path: ``buildId`` extracted from the home
   page, then ``/_next/data/<buildId>/servers.json?page=N``. Currently
   inactive (no buildId on the live site); kept as best-effort with a
   defensive shape check.
2. ``tsr``   — current live path: ``GET /servers?page=N`` HTML contains
   ``servers:$R[k]=[...]`` with ~30 objects per page
   ``{id, slug, name, tagline, iconUrl, authorName, stars, verified,
   featured, categoryName, categorySlug, status, isRemote, ...}``.
   Fields are extracted per-object with regexes and JS-unescaped.
   Pagination stops on the first page with zero server objects
   (hard-capped at ``--max-pages``, default 900).
3. ``sitemap`` — degraded stub mode: ``GET /sitemap.xml`` lists
   ``?section=servers&page=N`` sub-sitemaps, each with 1000
   ``<loc>https://mcp.so/servers/<slug></loc>`` (19 pages live). Slugs
   become stub items (name=slug, no description/stars) so coverage
   survives a listing-format break. Marked ``mode=sitemap-stubs``.

Known limitation: the listing payload carries no repository URL, so
``github_url`` is empty and ``canonical_key`` falls back to the
``mcp.so/servers/<slug>`` page URL — cross-source dedupe against
GitHub-keyed rows from other scrapers will not merge these.

mcp.so's own ``stars``/``name`` fields are not trustworthy (verified live
2026-10-08): several unrelated tools from the official
``modelcontextprotocol/servers`` monorepo (Time, Redis, Sequential
Thinking, AWS KB Retrieval) all carry that monorepo's own star count
instead of a per-tool figure, and at least one entry's dehydrated payload
has ``name``/``authorName`` swapped at the source — e.g. slug
``firecrawl-firecrawl`` ships ``name:"Umut Naci"`` (a fork's GitHub owner)
with ``authorName:"firecrawl"`` baked into mcp.so's own page data, not a
parsing artifact of this scraper (confirmed by reading the raw ``$R[n]=``
payload directly). Since this scraper cannot tell a good mcp.so
``stars`` figure from a bad one, it does not emit ``stars`` at all —
popularity now comes only from a PRIMARY_SOURCES scraper
(``github_repos``/``npm_mcp``, see ``api.scripts.ingest.base``), merged in
by canonical_key when the same server also has a GitHub repo.

Slugs are prefixed ``mcpso-`` so a bare mcp.so slug can never false-merge
with a same-named row from another source via the slug fallback.

Usage:
    python3 -m api.scripts.ingest.mcpso --limit 10 --dry-run --verbose
    python3 -m api.scripts.ingest.mcpso            # capped sync
    python3 -m api.scripts.ingest.mcpso --full     # ignore page cap
"""

from __future__ import annotations

import argparse
import re
import sys
from typing import Any, Callable, Iterator

import httpx

from api.scripts.ingest import base

SOURCE_LABEL = "mcp.so"
HOME = "https://mcp.so/"
LIST_BASE = "https://mcp.so/servers"
SITEMAP = "https://mcp.so/sitemap.xml"
DEFAULT_MAX_PAGES = 900  # ~19k servers / ~30 per page, with headroom

_BUILD_ID_RE = re.compile(r'"buildId"\s*:\s*"([^"]+)"')
_SERVERS_ARRAY_RE = re.compile(r"servers:\$R\[\d+\]=\[")
_OBJ_START_RE = re.compile(r'\$R\[\d+\]=\{id:"(?:srv_)?[0-9a-f-]{36}",')
_STR_FIELD = r'((?:"(?:[^"\\]|\\.)*")|void 0|null)'
_SITEMAP_SECTION_RE = re.compile(
    r"<loc>https://mcp\.so/sitemap\.xml\?section=servers&amp;page=(\d+)</loc>")
_SITEMAP_LOC_RE = re.compile(r"<loc>https://mcp\.so/servers/([^<]+)</loc>")

_JS_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\", "/": "/"}


def fetch_html(url: str, *, timeout: float = 15) -> str:
    """GET `url` and return the response body as text. Raises on failure."""
    with httpx.Client(timeout=httpx.Timeout(timeout), follow_redirects=True) as client:
        resp = client.get(url, headers={"User-Agent": base.UA})
        resp.raise_for_status()
        return resp.text


def js_unescape(raw: str) -> str:
    """Decode the escape sequences found in TanStack dehydrated strings."""

    def sub(m: re.Match[str]) -> str:
        seq = m.group(1)
        if seq.startswith("x") and len(seq) == 3:
            return chr(int(seq[1:], 16))
        if seq.startswith("u") and len(seq) == 5:
            return chr(int(seq[1:], 16))
        return _JS_ESCAPES.get(seq, seq)

    return re.sub(r"\\(x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4}|.)", sub, raw)


def _str_value(chunk: str, field: str) -> str | None:
    m = re.search(rf"\b{field}:{_STR_FIELD}", chunk)
    if not m or m.group(1) in ("void 0", "null"):
        return None
    return js_unescape(m.group(1)[1:-1])


def _int_value(chunk: str, field: str) -> int | None:
    m = re.search(rf"\b{field}:(\d+)", chunk)
    return int(m.group(1)) if m else None


def detect_format(html: str) -> str | None:
    """Classify a /servers page: 'tsr' payload, 'next' build, or None."""
    if _SERVERS_ARRAY_RE.search(html):
        return "tsr"
    if _BUILD_ID_RE.search(html):
        return "next"
    return None


def extract_build_id(html: str) -> str | None:
    """Next.js build id from the home page HTML, or None."""
    m = _BUILD_ID_RE.search(html)
    return m.group(1) if m else None


def parse_tsr_servers(html: str) -> list[dict[str, Any]]:
    """Parse server objects out of the dehydrated /servers payload."""
    anchor = _SERVERS_ARRAY_RE.search(html)
    if not anchor:
        return []
    seg = html[anchor.start():]
    starts = [m.start() for m in _OBJ_START_RE.finditer(seg)]
    out = []
    for i, start in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else start + 20000
        chunk = seg[start:end]
        slug = _str_value(chunk, "slug")
        name = _str_value(chunk, "name")
        if not slug or not name:
            continue
        out.append({
            "slug": slug,
            "name": name,
            "tagline": _str_value(chunk, "tagline"),
            "author": _str_value(chunk, "authorName"),
            "stars": _int_value(chunk, "stars"),
        })
    return out


def map_server(e: dict[str, Any]) -> dict[str, Any] | None:
    """Map one parsed listing entry to an item dict. None if unusable.

    No ``stars`` key is emitted — see the module docstring: mcp.so's own
    star figures are not trustworthy (shared across unrelated tools, or
    swapped with other fields on at least one verified entry), so
    ``base.upsert_item`` never touches ``stars`` for this source (the key is
    simply absent from the item dict, not zero).
    """
    slug = (e.get("slug") or "").strip()
    name = (e.get("name") or "").strip()
    if not slug or not name:
        return None
    tagline = (e.get("tagline") or "").strip() or None
    return {
        "name": name,
        "slug": f"mcpso-{slug}",
        "description": tagline,
        "url": f"{LIST_BASE}/{slug}",
        "category": base.categorize(name, tagline),
        "author": (e.get("author") or "").strip() or None,
        "source": SOURCE_LABEL,
        "source_url": LIST_BASE,
    }


def map_stub(slug: str) -> dict[str, Any]:
    """Sitemap fallback: slug-only stub item (degraded mode). No ``stars``
    — see map_server()."""
    return {
        "name": slug,
        "slug": f"mcpso-{slug}",
        "description": None,
        "url": f"{LIST_BASE}/{slug}",
        "category": base.categorize(slug, None),
        "source": SOURCE_LABEL,
        "source_url": SITEMAP,
    }


def _scrape_next(build_id: str, limit: int, verbose: bool,
                 fetch: Callable[..., Any]) -> Iterator[dict[str, Any]]:
    """Legacy Next.js _next/data path (best-effort, currently inactive)."""
    seen = 0
    page_num = 1
    while True:
        url = f"https://mcp.so/_next/data/{build_id}/servers.json?page={page_num}"
        page = fetch(url)
        entries = ((page.get("pageProps") or {}).get("servers")
                   if isinstance(page, dict) else None)
        if not isinstance(entries, list):
            print(f"warning: _next/data shape unexpected at page {page_num}; "
                  "stopping (format changed?)", file=sys.stderr)
            return
        for e in entries:
            if not isinstance(e, dict):
                continue
            item = map_server(e)
            if item is None:
                continue
            yield item
            seen += 1
            if limit and seen >= limit:
                return
        if not entries:
            return
        page_num += 1


def _scrape_tsr(limit: int, verbose: bool, fetch_html_fn: Callable[..., str],
                max_pages: int, full: bool,
                first_page: str | None = None) -> Iterator[dict[str, Any]]:
    """Current live path: paginate /servers and parse the TSR payload.

    ``first_page`` is an already-fetched page-1 body (avoids a duplicate
    request when scrape() fetched it for format detection)."""
    seen_slugs: set[str] = set()
    seen = 0
    page_num = 1
    while True:
        if not full and page_num > max_pages:
            if verbose:
                print(f"  [cap] stopping at {max_pages} pages "
                      "(use --full to ignore)")
            return
        if page_num == 1 and first_page is not None:
            html = first_page
        else:
            html = fetch_html_fn(f"{LIST_BASE}?page={page_num}")
        entries = parse_tsr_servers(html)
        if verbose:
            print(f"  [page] {len(entries)} servers (page={page_num})")
        if not entries:
            return
        for e in entries:
            if e["slug"] in seen_slugs:
                continue
            seen_slugs.add(e["slug"])
            item = map_server(e)
            if item is None:
                continue
            yield item
            seen += 1
            if limit and seen >= limit:
                return
        page_num += 1


def _scrape_sitemap(limit: int, verbose: bool,
                    fetch_html_fn: Callable[..., str]) -> Iterator[dict[str, Any]]:
    """Degraded fallback: slug-only stubs from the servers sitemap."""
    index = fetch_html_fn(SITEMAP)
    pages = sorted({int(p) for p in _SITEMAP_SECTION_RE.findall(index)})
    if not pages:
        print("warning: sitemap index has no servers sections; giving up",
              file=sys.stderr)
        return
    seen = 0
    for p in pages:
        xml = fetch_html_fn(f"{SITEMAP}?section=servers&page={p}")
        slugs = _SITEMAP_LOC_RE.findall(xml)
        if verbose:
            print(f"  [sitemap] {len(slugs)} slugs (section page={p})")
        for slug in slugs:
            yield map_stub(slug)
            seen += 1
            if limit and seen >= limit:
                return


# Mode of the last scrape() call, reported by main() after the summary line.
LAST_MODE: str | None = None


def scrape(
    limit: int = 0,
    verbose: bool = False,
    fetch: Callable[..., Any] = base.fetch_json,
    fetch_html_fn: Callable[..., str] = fetch_html,
    max_pages: int = DEFAULT_MAX_PAGES,
    full: bool = False,
) -> Iterator[dict[str, Any]]:
    """Yield mcp.so items via the best available strategy (see docstring).

    Never raises on format changes: an unrecognized site means zero items
    and a warning on stderr, so the CLI summary stays exit-0.
    """
    global LAST_MODE
    LAST_MODE = None
    home = fetch_html_fn(HOME)
    build_id = extract_build_id(home)
    if build_id:
        try:
            items = _scrape_next(build_id, limit, verbose, fetch)
            first = next(items, None)
            if first is not None:
                LAST_MODE = "next"
                yield first
                yield from items
                return
        except Exception as exc:  # _next/data broken -> try live format
            print(f"warning: _next/data path failed ({exc}); "
                  "falling back to HTML parsing", file=sys.stderr)

    first_page = fetch_html_fn(f"{LIST_BASE}?page=1")
    if detect_format(first_page) == "tsr":
        LAST_MODE = "tsr"
        yield from _scrape_tsr(limit, verbose, fetch_html_fn, max_pages, full,
                               first_page=first_page)
        return

    print("warning: /servers format not recognized "
          "(no buildId, no TSR payload); trying sitemap stubs",
          file=sys.stderr)
    try:
        stubs = _scrape_sitemap(limit, verbose, fetch_html_fn)
        first = next(stubs, None)
        if first is not None:
            LAST_MODE = "sitemap-stubs"
            yield first
            yield from stubs
            return
    except Exception as exc:  # sitemap broken too -> graceful zero
        print(f"warning: sitemap fallback failed ({exc})", file=sys.stderr)
    print("warning: mcp.so yielded no items this run (format changed?)",
          file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--full", action="store_true",
                     help="ignore the page cap (default: "
                          f"{DEFAULT_MAX_PAGES} pages)")
    pre.add_argument("--max-pages", type=int, default=DEFAULT_MAX_PAGES,
                     help="hard cap on listing pages fetched (default: %(default)s)")
    ns, rest = pre.parse_known_args(argv)
    fn = (lambda limit=0, verbose=False:
          scrape(limit=limit, verbose=verbose,
                 max_pages=ns.max_pages, full=ns.full))
    rc = base.run_scraper(fn, SOURCE_LABEL, rest, table="mcp_servers")
    print(f"mode: {LAST_MODE or 'none (format changed?)'}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
