#!/usr/bin/env python3
"""github_repos.py — discover MCP servers (and, best-effort, skills/agents
repos) on GitHub via the public Search API, independent of any closed
catalog (Glama, etc.) — this is primary discovery, not a re-scrape of
someone else's listing.

    GET https://api.github.com/search/repositories?q=<query>&per_page=100&page=N

Query building (per profile, see PROFILES below):
    - one OR-able "topic query" per topic (GitHub ANDs space-separated
      qualifiers, so each topic is its own request; results are deduped by
      repo id across all queries in a profile run).
    - "topic:mcp" is noisy (also matches Minecraft Mod Coder Pack repos), so
      it is additionally gated: kept only if name/description/topics mention
      "model context protocol" / "mcp server" / "mcp-server".
    - a free-text keyword query: '"mcp server" in:name,description'.
    - fork:false archived:false always appended.

The Search API caps any single query at 1000 results (10 pages of 100) and
returns ``total_count`` for the *unfiltered* query. When a query's
``total_count`` exceeds 1000, ``bisect_window`` recursively splits the
``created:<from>..<to>`` date range in half until each half's count is
under the cap (or the window is a single day, the recursion floor).

Two run modes:
    --since YYYY-MM-DD   incremental (weekly): ``pushed:>=<date>`` instead of
                         a created: window — catches repos that got new
                         activity, regardless of when they were created. No
                         bisection (weekly deltas are small); if a single
                         profile+topic still tips over 1000, the run warns
                         and takes the top 1000 by stars.
    (no flag)            full crawl (rebuild): bisects ``created:`` across
                         the whole GitHub history per topic/profile.

Rate limiting: reads ``GITHUB_TOKEN`` from the environment if set (sent as
``Authorization: Bearer <token>``; anonymous otherwise). After every
response, checks ``X-RateLimit-Remaining``/``X-RateLimit-Reset`` and sleeps
until reset when remaining is exhausted (also honors ``Retry-After`` on a
403/429 secondary-rate-limit response).

Mapping → item dict: name, description, url=github_url=html_url,
author=owner.login, stars=stargazers_count, forks=forks_count,
license=license.spdx_id, language, tags=topics (joined), pushed_at,
is_open=1 if license.spdx_id present else 0. Source label: ``github``.

Usage:
    python3 -m api.scripts.ingest.github_repos --profile mcp --dry-run --limit 20
    python3 -m api.scripts.ingest.github_repos --profile mcp              # full crawl
    python3 -m api.scripts.ingest.github_repos --profile mcp --since 2026-10-01
    python3 -m api.scripts.ingest.github_repos --profile skills
    python3 -m api.scripts.ingest.github_repos --profile agents
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Iterator

import httpx

from api.db import get_db
from api.scripts.ingest import base

SOURCE_LABEL = "github"
API = "https://api.github.com/search/repositories"
PER_PAGE = 100
MAX_RESULTS_PER_QUERY = 1000
GITHUB_EPOCH = date(2008, 1, 1)  # GitHub's own launch year; good enough as a floor

# profile -> (table, [plain topic queries], [(gated topic, must-mention keywords)],
#             [free-text keyword queries], min_stars-or-None)
PROFILES: dict[str, dict[str, Any]] = {
    "mcp": {
        "table": "mcp_servers",
        "topics": ["mcp-server", "model-context-protocol", "mcp-servers",
                   "modelcontextprotocol"],
        "gated_topics": {
            "mcp": ("model context protocol", "mcp server", "mcp-server"),
        },
        "keywords": ['"mcp server" in:name,description'],
        "min_stars": None,
    },
    "skills": {
        "table": "skills",
        "topics": ["claude-skills", "agent-skills", "claude-code-skills"],
        "gated_topics": {},
        "keywords": [],
        "min_stars": None,
    },
    "agents": {
        "table": "agents",
        "topics": ["a2a", "a2a-protocol"],
        "gated_topics": {},
        "keywords": [],
        # noisy generic topic: only kept above this star count
        "min_stars_topics": {"ai-agent": 20},
        "min_stars": None,
    },
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


# ---------------------------------------------------------------------------
# HTTP + rate limiting
# ---------------------------------------------------------------------------

def _headers() -> dict[str, str]:
    h = {"User-Agent": base.UA, "Accept": "application/vnd.github+json",
         "X-GitHub-Api-Version": "2022-11-28"}
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


# A full crawl is thousands of requests across one process run — one shared,
# lazily-created client avoids a fresh TCP/TLS handshake per page. Tests
# monkeypatch ``httpx.Client.get`` (a class-level patch), so reuse is
# transparent to them; `reset_shared_client()` lets a test or a long caller
# force a fresh one (e.g. after swapping a fake transport).
#
# Not thread-safe (module-level global, no lock) — fine today: this module
# is always driven by run_scraper()'s single-threaded CLI loop, never
# called concurrently from multiple threads in one process. The cached
# client's `timeout` is also fixed at first use; every current caller in
# this module passes the same default (20s), so this hasn't mattered in
# practice — a caller needing a different timeout mid-run would need
# `reset_shared_client()` first.
_shared_client: httpx.Client | None = None


def _client(timeout: float) -> httpx.Client:
    global _shared_client
    if _shared_client is None:
        _shared_client = httpx.Client(timeout=httpx.Timeout(timeout))
    return _shared_client


def reset_shared_client() -> None:
    global _shared_client
    if _shared_client is not None:
        _shared_client.close()
    _shared_client = None


def default_fetch(query: str, page: int, *, timeout: float = 20) -> dict[str, Any]:
    """GET one page of the Search API for `query`. Raises on a real failure;
    returns the parsed JSON body (including on 403/422/429 — the caller
    inspects ``resp_meta`` set by `request_with_rate_limit` for those)."""
    resp = request_with_rate_limit(query, page, timeout=timeout)
    return resp.json()


def request_with_rate_limit(
    query: str, page: int, *, timeout: float = 20,
    sleep: Callable[[float], None] = time.sleep,
) -> httpx.Response:
    """GET one page, sleeping through primary/secondary rate limits.

    Primary limit: X-RateLimit-Remaining hits 0 -> sleep until
    X-RateLimit-Reset (epoch seconds). Secondary limit (403/429 with
    Retry-After) -> sleep that many seconds and retry once.
    """
    params = {"q": query, "per_page": PER_PAGE, "page": page,
              "sort": "stars", "order": "desc"}
    client = _client(timeout)
    resp: httpx.Response | None = None
    for _attempt in range(3):
        resp = client.get(API, params=params, headers=_headers())
        retry_after = resp.headers.get("Retry-After")
        remaining = resp.headers.get("X-RateLimit-Remaining")
        reset_at = resp.headers.get("X-RateLimit-Reset")
        if resp.status_code in (403, 429) and retry_after:
            sleep(float(retry_after) + 1)
            continue
        if resp.status_code == 403 and remaining == "0" and reset_at:
            wait = max(0.0, float(reset_at) - time.time()) + 1
            sleep(wait)
            continue
        if remaining is not None and remaining.isdigit() and int(remaining) <= 1 and reset_at:
            wait = max(0.0, float(reset_at) - time.time()) + 1
            sleep(wait)
        return resp
    assert resp is not None  # range(3) always runs the loop body at least once
    return resp  # last attempt's response, even if still rate-limited


# ---------------------------------------------------------------------------
# mapping
# ---------------------------------------------------------------------------

def map_repo(repo: dict[str, Any], *, table: str) -> dict[str, Any] | None:
    full_name = str(repo.get("full_name") or "").strip()
    html_url = str(repo.get("html_url") or "").strip()
    if not full_name or not html_url:
        return None
    if repo.get("fork") or repo.get("archived"):
        return None
    name = str(repo.get("name") or full_name.split("/")[-1]).strip()
    desc = (repo.get("description") or "").strip() or None
    topics = repo.get("topics") or []
    license_info = repo.get("license") or {}
    spdx = license_info.get("spdx_id")
    spdx = spdx if spdx and spdx not in ("NOASSERTION",) else None
    item: dict[str, Any] = {
        "name": name,
        "slug": f"github-{base.slugify(full_name)}",
        "description": desc,
        "url": html_url,
        "github_url": html_url,
        "author": (repo.get("owner") or {}).get("login"),
        "stars": int(repo.get("stargazers_count") or 0),
        "forks": int(repo.get("forks_count") or 0),
        "license": spdx,
        "language": repo.get("language"),
        "pushed_at": repo.get("pushed_at"),
        "is_open": 1 if spdx else 0,
        "source": SOURCE_LABEL,
        "source_url": API,
    }
    if table == "mcp_servers":
        item["category"] = base.categorize(name, desc)
        item["tags"] = ",".join(topics) if topics else None
    elif table == "skills":
        item["tags"] = ",".join(topics) if topics else None
    elif table == "agents":
        item["category"] = base.categorize(name, desc)
        # A GitHub repo is code to install/run, not a callable agent — no
        # agent-card.json was fetched, so it cannot be a real A2A endpoint
        # (see agents_a2a.py, which sets protocol='a2a' only with a card).
        item["protocol"] = "web"
        item["tags"] = ",".join(topics) if topics else None
    return item


def _mentions(repo: dict[str, Any], needles: tuple[str, ...]) -> bool:
    text = " ".join([
        str(repo.get("name") or ""), str(repo.get("description") or ""),
        " ".join(repo.get("topics") or []),
    ]).lower()
    return any(n in text for n in needles)


# ---------------------------------------------------------------------------
# query building + date bisection
# ---------------------------------------------------------------------------

def _base_filters() -> str:
    return "fork:false archived:false"


def build_full_queries(profile: dict[str, Any]) -> list[tuple[str, tuple[str, ...] | None, int | None]]:
    """(query, gate-needles-or-None, min_stars-or-None) for the full-crawl mode."""
    out: list[tuple[str, tuple[str, ...] | None, int | None]] = []
    for t in profile["topics"]:
        out.append((f"topic:{t} {_base_filters()}", None, None))
    for t, needles in profile.get("gated_topics", {}).items():
        out.append((f"topic:{t} {_base_filters()}", needles, None))
    for t, stars in profile.get("min_stars_topics", {}).items():
        out.append((f"topic:{t} {_base_filters()}", None, stars))
    for kw in profile["keywords"]:
        out.append((f"{kw} {_base_filters()}", None, None))
    return out


def iso(d: date) -> str:
    return d.isoformat()


def bisect_window(
    query: str,
    start: date,
    end: date,
    fetch: Callable[[str, int], dict[str, Any]],
    *,
    verbose: bool = False,
) -> Iterator[dict[str, Any]]:
    """Yield raw repo dicts for `query` restricted to created:[start..end],
    recursively bisecting the date range while total_count > cap."""
    windowed = f"{query} created:{iso(start)}..{iso(end)}"
    first = fetch(windowed, 1)
    total = int(first.get("total_count") or 0)
    if verbose:
        print(f"  [window] {iso(start)}..{iso(end)} total={total} q={query!r}")
    if total == 0:
        return
    if total > MAX_RESULTS_PER_QUERY and start < end:
        mid = start + (end - start) // 2
        yield from bisect_window(query, start, mid, fetch, verbose=verbose)
        yield from bisect_window(query, mid + timedelta(days=1), end, fetch, verbose=verbose)
        return
    if total > MAX_RESULTS_PER_QUERY:
        # Recursion floor (start == end): can't bisect a single day any
        # further. Same cap-truncation warning iter_incremental gives.
        print(f"warning: github_repos single-day window {iso(start)} exceeded "
              f"{MAX_RESULTS_PER_QUERY} results (total={total}); taking the "
              f"top {MAX_RESULTS_PER_QUERY} by stars: {query!r}", file=sys.stderr)
    pages = min((total + PER_PAGE - 1) // PER_PAGE, MAX_RESULTS_PER_QUERY // PER_PAGE)
    for page in range(1, pages + 1):
        data = first if page == 1 else fetch(windowed, page)
        for repo in data.get("items") or []:
            yield repo


def iter_incremental(
    query: str, since: date, fetch: Callable[[str, int], dict[str, Any]],
    *, verbose: bool = False,
) -> Iterator[dict[str, Any]]:
    """Weekly mode: pushed:>=<since>, capped at 1000 (no bisection — a
    week's worth of pushes to any one topic should never approach the cap;
    if it does, we warn and take the top 1000 by stars)."""
    windowed = f"{query} pushed:>={iso(since)}"
    first = fetch(windowed, 1)
    total = int(first.get("total_count") or 0)
    if verbose:
        print(f"  [since={iso(since)}] total={total} q={query!r}")
    if total > MAX_RESULTS_PER_QUERY:
        print(f"warning: github_repos incremental query exceeded {MAX_RESULTS_PER_QUERY} "
              f"results (total={total}); taking the top {MAX_RESULTS_PER_QUERY} by stars: "
              f"{query!r}", file=sys.stderr)
    pages = min((total + PER_PAGE - 1) // PER_PAGE, MAX_RESULTS_PER_QUERY // PER_PAGE)
    for page in range(1, pages + 1):
        data = first if page == 1 else fetch(windowed, page)
        for repo in data.get("items") or []:
            yield repo


def scrape(
    limit: int = 0,
    verbose: bool = False,
    *,
    profile: str = "mcp",
    since: str | None = None,
    fetch: Callable[[str, int], dict[str, Any]] = default_fetch,
) -> Iterator[dict[str, Any]]:
    cfg = PROFILES[profile]
    table = cfg["table"]
    # full_name ("owner/repo") is GitHub's own unique repo identity and is
    # always present (checked below) — it is the sole dedup key across every
    # query in this profile's run.
    seen_keys: set[str] = set()
    yielded = 0

    since_date = datetime.strptime(since, "%Y-%m-%d").date() if since else None

    for query, needles, min_stars in build_full_queries(cfg):
        if since_date is not None:
            repos = iter_incremental(query, since_date, fetch, verbose=verbose)
        else:
            repos = bisect_window(query, GITHUB_EPOCH, date.today(), fetch, verbose=verbose)
        for repo in repos:
            full_name = str(repo.get("full_name") or "")
            if not full_name or full_name in seen_keys:
                continue
            if needles and not _mentions(repo, needles):
                continue
            if min_stars is not None and int(repo.get("stargazers_count") or 0) < min_stars:
                continue
            item = map_repo(repo, table=table)
            if item is None:
                continue
            seen_keys.add(full_name)
            yield item
            yielded += 1
            if limit and yielded >= limit:
                return


def main(argv: list[str] | None = None) -> int:
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--profile", choices=list(PROFILES), default="mcp")
    pre.add_argument("--since", default=None, help="YYYY-MM-DD: incremental mode (pushed:>=)")
    ns, rest = pre.parse_known_args(argv)
    fn = (lambda limit=0, verbose=False:
          scrape(limit=limit, verbose=verbose, profile=ns.profile, since=ns.since))
    table = PROFILES[ns.profile]["table"]
    db = get_db()
    try:
        base.ensure_columns(db, table, base.CATALOG_FRESHNESS_COLUMNS)
        db.commit()
    finally:
        db.close()
    return base.run_scraper(fn, SOURCE_LABEL, rest, table=table)


if __name__ == "__main__":
    sys.exit(main())
