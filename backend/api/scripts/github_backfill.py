#!/usr/bin/env python3
"""github_backfill.py — real stars, language, licence and repo status from GitHub.

Most catalog rows carry a repository URL and no figures, because the source that listed them had
none. Ranking on stars was mostly ranking on zeros. GraphQL takes 100 repositories per query at
one rate-limit point, so the whole catalog costs well under one hour of the 5000-point budget.

Also resolves mcp.so rows, whose listing has no repo URL: author + slug name a repository, and
when GitHub confirms it exists the row gets that URL and its real numbers.

`repo_status` is ok, archived, fork or gone. Only a NOT_FOUND answer from GitHub counts as gone.

Usage (needs GITHUB_TOKEN):
    python3 -m api.scripts.github_backfill --limit 500
    python3 -m api.scripts.github_backfill                # rows not checked in 30 days
"""

from __future__ import annotations

import argparse
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterable, Optional

import httpx

from api import quality
from api.db import get_db

GRAPHQL = "https://api.github.com/graphql"
BATCH = 100
RECHECK_DAYS = 30
_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
_FIELDS = (
    "nameWithOwner stargazerCount forkCount pushedAt isArchived isFork "
    "primaryLanguage { name } licenseInfo { spdxId } repositoryTopics(first: 10) { nodes { topic { name } } }"
)

Poster = Callable[[str], dict[str, Any]]


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_query(repos: list[str]) -> str:
    """One aliased lookup per repo. Names are third-party, so they must match _NAME to get here."""
    parts = []
    for i, repo in enumerate(repos):
        owner, name = repo.split("/", 1)
        parts.append(f'r{i}: repository(owner: "{owner}", name: "{name}") {{ {_FIELDS} }}')
    return "query { " + " ".join(parts) + " rateLimit { remaining resetAt } }"


def valid_repo(repo: Optional[str]) -> bool:
    if not repo or repo.count("/") != 1:
        return False
    owner, name = repo.split("/")
    return bool(_NAME.match(owner) and _NAME.match(name)) and name not in (".", "..")


def parse_response(repos: list[str], payload: dict[str, Any]) -> dict[str, Optional[dict[str, Any]]]:
    """repo -> its data, or None when GitHub said NOT_FOUND. Other errors leave the repo out."""
    data = payload.get("data") or {}
    missing = {
        e["path"][0] for e in payload.get("errors") or []
        if e.get("type") == "NOT_FOUND" and e.get("path")
    }
    out: dict[str, Optional[dict[str, Any]]] = {}
    for i, repo in enumerate(repos):
        alias = f"r{i}"
        if data.get(alias):
            out[repo] = data[alias]
        elif alias in missing:
            out[repo] = None
    return out


def fetch_batch(repos: list[str], post: Poster) -> dict[str, Optional[dict[str, Any]]]:
    """Look up a batch. GitHub times out on some big batches: split and retry instead of failing."""
    try:
        return parse_response(repos, post(build_query(repos)))
    except (httpx.HTTPError, ValueError) as exc:
        if len(repos) == 1:
            print(f"warn: skipped {repos[0]}: {type(exc).__name__}", file=sys.stderr)
            return {}
        mid = len(repos) // 2
        return {**fetch_batch(repos[:mid], post), **fetch_batch(repos[mid:], post)}


def _status(info: Optional[dict[str, Any]]) -> str:
    if info is None:
        return "gone"
    if info.get("isArchived"):
        return "archived"
    return "fork" if info.get("isFork") else "ok"


def candidates(db: Any, cutoff: str) -> dict[str, list[tuple[str, int, bool]]]:
    """repo -> [(table, id, url_is_a_guess)] for rows that are due."""
    due: dict[str, list[tuple[str, int, bool]]] = {}

    def add(repo: Optional[str], table: str, row_id: int, guess: bool) -> None:
        if valid_repo(repo):
            due.setdefault(repo, []).append((table, row_id, guess))  # type: ignore[arg-type]

    db_filter = "(repo_checked_at IS NULL OR repo_checked_at < ?)"
    for row in db.execute(
        f"SELECT id, github_url, url, source, author, slug FROM mcp_servers WHERE status='active' AND {db_filter}",
        (cutoff,),
    ):
        repo = quality.repo_key(row["github_url"]) or quality.repo_key(row["url"])
        if repo:
            add(repo, "mcp_servers", row["id"], False)
        elif row["source"] == "mcp.so":
            add(quality.mcpso_repo_guess(dict(row)), "mcp_servers", row["id"], True)
    for row in db.execute(f"SELECT id, url FROM skills WHERE url IS NOT NULL AND {db_filter}", (cutoff,)):
        add(quality.repo_key(row["url"]), "skills", row["id"], False)
    return due


def apply_result(db: Any, targets: Iterable[tuple[str, int, bool]], info: Optional[dict[str, Any]]) -> None:
    now = _now()
    status = _status(info)
    for table, row_id, guess in targets:
        if guess and info is None:
            # Our guess was wrong, which says nothing about the listing. Just do not ask again soon.
            db.execute(f"UPDATE {table} SET repo_checked_at=? WHERE id=?", (now, row_id))
            continue
        if info is None:
            db.execute(f"UPDATE {table} SET repo_status=?, repo_checked_at=? WHERE id=?", (status, now, row_id))
            continue
        license_id = (info.get("licenseInfo") or {}).get("spdxId")
        license_id = license_id if license_id and license_id != "NOASSERTION" else None
        db.execute(
            f"UPDATE {table} SET stars=?, forks=?, pushed_at=?, language=COALESCE(?, language), "
            f"license=COALESCE(?, license), is_open=COALESCE(?, is_open), repo_status=?, repo_checked_at=? "
            "WHERE id=?",
            (info["stargazerCount"], info.get("forkCount"), info.get("pushedAt"),
             (info.get("primaryLanguage") or {}).get("name"), license_id, 1 if license_id else None,
             status, now, row_id),
        )
        # Topics are the author's own words for what this is: search and categories use them.
        topics = ",".join(
            n["topic"]["name"] for n in (info.get("repositoryTopics") or {}).get("nodes") or []
        )
        if topics:
            db.execute(f"UPDATE {table} SET tags=? WHERE id=? AND COALESCE(tags, '')=''", (topics, row_id))
        if guess:
            db.execute(
                f"UPDATE {table} SET github_url=? WHERE id=?",
                (f"https://github.com/{info['nameWithOwner']}", row_id),
            )


def http_poster(token: str) -> Poster:
    client = httpx.Client(
        timeout=httpx.Timeout(60),
        headers={"Authorization": f"bearer {token}", "User-Agent": "BotMarket-Bot/3.0 (+https://botmarket.bot)"},
    )

    def post(query: str) -> dict[str, Any]:
        resp = client.post(GRAPHQL, json={"query": query})
        if resp.status_code in (403, 429):  # secondary rate limit
            time.sleep(int(resp.headers.get("Retry-After") or 60))
            resp = client.post(GRAPHQL, json={"query": query})
        resp.raise_for_status()
        payload = resp.json()
        limit = (payload.get("data") or {}).get("rateLimit") or {}
        if limit.get("remaining", 1000) < 50:
            reset = datetime.fromisoformat(limit["resetAt"].replace("Z", "+00:00"))
            time.sleep(max((reset - datetime.now(timezone.utc)).total_seconds(), 0) + 5)
        return payload

    return post


def run(db: Any, post: Poster, limit: int = 0, pause: float = 0.3) -> dict[str, int]:
    quality.ensure_schema(db)
    cutoff = (datetime.now(timezone.utc) - timedelta(days=RECHECK_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    due = candidates(db, cutoff)
    repos = sorted(due)[:limit] if limit else sorted(due)
    counts = {"repos": len(repos), "ok": 0, "archived": 0, "fork": 0, "gone": 0, "unanswered": 0}
    for start in range(0, len(repos), BATCH):
        batch = repos[start:start + BATCH]
        results = fetch_batch(batch, post)
        for repo in batch:
            if repo not in results:
                counts["unanswered"] += 1
                continue
            counts[_status(results[repo])] += 1
            apply_result(db, due[repo], results[repo])
        db.commit()
        if start % 5000 == 0:
            print(f"{start}/{len(repos)} {counts}", flush=True)
        time.sleep(pause)
    return counts


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--limit", type=int, default=0, help="at most N repositories")
    args = ap.parse_args(argv)
    token = os.getenv("GITHUB_TOKEN")
    if not token:
        print("GITHUB_TOKEN is not set; nothing done", file=sys.stderr)
        return 0
    db = get_db()
    try:
        print(run(db, http_poster(token), args.limit))
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
