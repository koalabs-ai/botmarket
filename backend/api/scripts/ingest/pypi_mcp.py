#!/usr/bin/env python3
"""pypi_mcp.py — weekly download counts for MCP servers that ship on PyPI.

PyPI has no search API, so unlike npm_mcp.py this is not independent
discovery: it is an ENRICHMENT pass over ``mcp_servers`` rows the DB
already has, from two sources of a PyPI package name:

1. Rows mcp_registry.py already ingested with ``install_kind='pypi'`` — the
   Official MCP Registry already told us the package name
   (``install_command`` = ``"uvx <name>"``, see ``api.quality.registry_install``).
2. Python GitHub repos already in the DB (``language='Python'``,
   ``github_url`` set, no ``downloads_weekly`` yet) that publish a
   ``pyproject.toml`` with a ``[project] name`` — fetched from
   raw.githubusercontent.com (tries ``main`` then ``master``) and parsed
   with ``tomllib``.

For each package name found:
    GET https://pypistats.org/api/packages/<name>/recent
    -> {"data": {"last_day": N, "last_week": N, "last_month": N}, ...}

Mapping: name/slug from the package name; url = pypi.org project page;
github_url carried over from the candidate (for canonical_key merge back
into the row that produced it); downloads_weekly = last_week. Source label
``pypi`` is not in ``base.PRIMARY_SOURCES``, so ``upsert_item`` only fills
``downloads_weekly`` when empty — it never clobbers a number npm/github
already established.

Usage:
    python3 -m api.scripts.ingest.pypi_mcp --limit 20 --dry-run --verbose
    python3 -m api.scripts.ingest.pypi_mcp            # full sync
"""

from __future__ import annotations

import re
import sys
import time
import tomllib
from typing import Any, Callable, Iterator
from urllib.parse import quote

from api.db import get_db
from api.scripts.ingest import base

SOURCE_LABEL = "pypi"
STATS_BASE = "https://pypistats.org/api/packages"
RAW_BASE = "https://raw.githubusercontent.com"
REQUEST_DELAY_S = 0.2
# Cap how many Python repos get a pyproject.toml lookup per run — each is an
# extra network round-trip against raw.githubusercontent.com, unbounded
# otherwise since the catalog only grows.
GITHUB_SCAN_LIMIT = 500

_UVX_RE = re.compile(r"^uvx\s+([A-Za-z0-9][A-Za-z0-9._-]*)$")
_PYPROJECT_NAME_RE = re.compile(r'(?m)^\s*name\s*=\s*"([^"]+)"')
_GH_REPO_RE = re.compile(r"github\.com/(?P<owner>[\w.-]+)/(?P<repo>[\w.-]+?)/?$")


def _owner_repo(github_url: str | None) -> tuple[str, str] | None:
    m = _GH_REPO_RE.search(github_url or "")
    return (m.group("owner"), m.group("repo")) if m else None


def _fetch_text_default(url: str) -> str | None:
    """Plain GET for raw text (pyproject.toml is not JSON). None on any
    failure — a missing/unreadable file never aborts the run."""
    import httpx

    try:
        resp = httpx.get(
            url, timeout=10, follow_redirects=True, headers={"User-Agent": base.UA}
        )
    except Exception:
        return None
    return resp.text if resp.status_code == 200 else None


def registry_candidates(conn) -> Iterator[dict[str, Any]]:
    """PyPI package names the Official MCP Registry already pinned
    (install_kind='pypi', install_command="uvx <name>")."""
    rows = conn.execute(
        "SELECT github_url, url, install_command FROM mcp_servers "
        "WHERE install_kind = 'pypi' AND install_command IS NOT NULL"
    ).fetchall()
    for row in rows:
        m = _UVX_RE.match((row["install_command"] or "").strip())
        if not m:
            continue
        yield {
            "package": m.group(1),
            "github_url": row["github_url"],
            "url": row["url"],
        }


def github_candidates(conn, *, scan_limit: int = GITHUB_SCAN_LIMIT) -> Iterator[dict[str, Any]]:
    """Python GitHub repos already in the DB with no known downloads yet —
    candidates for a pyproject.toml package-name lookup."""
    rows = conn.execute(
        "SELECT github_url FROM mcp_servers "
        "WHERE language = 'Python' AND github_url IS NOT NULL "
        "AND (downloads_weekly IS NULL OR downloads_weekly = 0) "
        "LIMIT ?",
        (scan_limit,),
    ).fetchall()
    for row in rows:
        yield {"github_url": row["github_url"]}


def fetch_pyproject_name(
    github_url: str,
    *,
    fetch_text: Callable[[str], str | None] = _fetch_text_default,
) -> str | None:
    """PyPI ``[project] name`` from a repo's pyproject.toml. Tries the
    ``main`` branch, then ``master``. None if there is no pyproject.toml,
    it has no `[project]` table, or the repo URL doesn't parse."""
    repo = _owner_repo(github_url)
    if repo is None:
        return None
    owner, name = repo
    for branch in ("main", "master"):
        text = fetch_text(f"{RAW_BASE}/{owner}/{name}/{branch}/pyproject.toml")
        if not text:
            continue
        try:
            data = tomllib.loads(text)
        except Exception:
            data = None
        if isinstance(data, dict):
            proj_name = (data.get("project") or {}).get("name")
            if isinstance(proj_name, str) and proj_name.strip():
                return proj_name.strip()
        m = _PYPROJECT_NAME_RE.search(text)
        if m:
            return m.group(1).strip()
    return None


def fetch_downloads_weekly(
    package: str,
    *,
    fetch: Callable[[str], Any] = base.fetch_json,
) -> int | None:
    """Weekly download count for one PyPI package. None on any failure
    (unlisted, deleted, pypistats hiccup) — never aborts the run."""
    try:
        data = fetch(f"{STATS_BASE}/{quote(package)}/recent")
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    last_week = (data.get("data") or {}).get("last_week")
    return int(last_week) if isinstance(last_week, int) else None


def map_candidate(candidate: dict[str, Any], *, downloads_weekly: int | None) -> dict[str, Any] | None:
    package = (candidate.get("package") or "").strip()
    if not package:
        return None
    return {
        "name": package,
        "slug": f"pypi-{base.slugify(package)}",
        "url": candidate.get("url") or f"https://pypi.org/project/{package}/",
        "github_url": candidate.get("github_url"),
        "downloads_weekly": downloads_weekly,
        "source": SOURCE_LABEL,
        "source_url": f"{STATS_BASE}/{package}/recent",
    }


def scrape(
    limit: int = 0,
    verbose: bool = False,
    *,
    conn: Any = None,
    fetch: Callable[..., Any] = base.fetch_json,
    fetch_text: Callable[[str], str | None] = _fetch_text_default,
    fetch_downloads_fn: Callable[[str], int | None] | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> Iterator[dict[str, Any]]:
    owns_conn = conn is None
    if owns_conn:
        conn = get_db()
    if fetch_downloads_fn is None:
        fetch_downloads_fn = lambda pkg: fetch_downloads_weekly(pkg, fetch=fetch)  # noqa: E731

    try:
        seen: set[str] = set()
        yielded = 0

        def _candidates() -> Iterator[tuple[str, dict[str, Any]]]:
            for candidate in registry_candidates(conn):
                yield "registry", candidate
            for candidate in github_candidates(conn):
                name = fetch_pyproject_name(candidate["github_url"], fetch_text=fetch_text)
                if not name:
                    continue
                yield "github", {**candidate, "package": name}

        for label, candidate in _candidates():
            package = candidate.get("package")
            if not package or package in seen:
                continue
            seen.add(package)
            downloads = fetch_downloads_fn(package)
            if sleep and fetch is base.fetch_json:
                sleep(REQUEST_DELAY_S)
            item = map_candidate(candidate, downloads_weekly=downloads)
            if item is None:
                continue
            if verbose:
                print(f"  [{label}] {package} downloads_weekly={downloads}")
            yield item
            yielded += 1
            if limit and yielded >= limit:
                return
    finally:
        if owns_conn:
            conn.close()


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
