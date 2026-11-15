#!/usr/bin/env python3
"""git_skills.py — ingest Claude-style SKILL.md files from GitHub repos
into the standalone skills table.

Repos (counts verified live via the GitHub tree API 2026-08-01):
    davila7/claude-code-templates   893 SKILL.md (cli-tool/components/skills/...)
    wshobson/agents                 180 SKILL.md (plugins/...)
    obra/superpowers                 14 SKILL.md (skills/...)
    anthropics/skills                18 SKILL.md (skills/...)

Mechanism: one GitHub tree-API call per repo
(``GET https://api.github.com/repos/<owner>/<repo>/git/trees/HEAD?recursive=1``)
lists every ``SKILL.md`` path; each file is then fetched raw from
``https://raw.githubusercontent.com/<owner>/<repo>/HEAD/<path>`` (raw host
does NOT burn the 60 req/h unauthenticated API budget). Raw fetches are
capped at ``MAX_FETCH_PER_REPO`` (1000) per repo and spaced ``POLITE_DELAY``
(0.2s) apart. A 403 (rate limit) on the tree call aborts THAT repo with a
warning and continues with the next one.

Frontmatter: PyYAML is NOT in api/requirements.txt, so the leading
``--- ... ---`` block is parsed manually as simple ``key: value`` lines
(values may be single/double quoted; inline ``[a, b]`` lists are split for
``tags``). name/description fall back to the directory name when absent.

Mapping: slug = ``<owner>-<repo>-<dirname>`` (deterministic ``-2``/``-3``
suffix on same-repo collisions, paths processed sorted); url = GitHub blob
URL; tags from frontmatter when present. Source labels: ``davila7-templates``,
``wshobson-agents``, ``obra-superpowers``, ``anthropics-skills``.

Usage:
    python3 -m api.scripts.ingest.git_skills --limit 10 --dry-run --verbose
    python3 -m api.scripts.ingest.git_skills --repo obra/superpowers
    python3 -m api.scripts.ingest.git_skills            # full sync (~1.1k)
"""

from __future__ import annotations

import argparse
import re
import sys
import time
from typing import Any, Callable, Iterator

import httpx

from api.scripts.ingest import base

TREE_API = "https://api.github.com/repos/{repo}/git/trees/HEAD?recursive=1"
RAW_URL = "https://raw.githubusercontent.com/{repo}/HEAD/{path}"
BLOB_URL = "https://github.com/{repo}/blob/HEAD/{path}"

MAX_FETCH_PER_REPO = 1000
POLITE_DELAY = 0.2  # seconds between raw fetches

# (repo, source label). All four verified 2026-08-01.
REPOS: list[tuple[str, str]] = [
    ("davila7/claude-code-templates", "davila7-templates"),
    ("wshobson/agents", "wshobson-agents"),
    ("obra/superpowers", "obra-superpowers"),
    ("anthropics/skills", "anthropics-skills"),
]


def fetch_text(url: str, *, retries: int = 2, timeout: float = 15) -> str:
    """GET `url` and return the body as text (fetch_json's sibling for raw
    markdown). `retries` extra attempts with exponential backoff."""
    last_exc: Exception | None = None
    for attempt in range(1 + retries):
        try:
            with httpx.Client(
                timeout=httpx.Timeout(timeout), follow_redirects=True
            ) as client:
                resp = client.get(url, headers={"User-Agent": base.UA})
                resp.raise_for_status()
                return resp.text
        except Exception as exc:  # noqa: BLE001 — retry boundary
            last_exc = exc
            if attempt < retries:
                time.sleep(0.5 * (2 ** attempt))
    raise RuntimeError(f"fetch_text failed after {1 + retries} attempts: {url}: {last_exc}")


def parse_frontmatter(text: str) -> dict[str, str | list[str]]:
    """Parse a leading ``---`` YAML frontmatter block by hand (no PyYAML in
    requirements). Handles simple ``key: value`` lines and inline
    ``[a, b]`` lists. Returns {} when there is no frontmatter."""
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end == -1:
        return {}
    out: dict[str, str | list[str]] = {}
    for line in text[3:end].splitlines():
        m = re.match(r"^([A-Za-z_][\w-]*)\s*:\s*(.*)$", line.strip())
        if not m:
            continue
        key, val = m.group(1).lower(), m.group(2).strip()
        if val.startswith("[") and val.endswith("]"):
            out[key] = [v.strip().strip("'\"") for v in val[1:-1].split(",")
                        if v.strip()]
        else:
            out[key] = val.strip("'\"")
    return out


def _skill_paths(tree: dict[str, Any]) -> list[str]:
    """Sorted SKILL.md paths from a git tree API response."""
    return sorted(
        t["path"] for t in tree.get("tree") or []
        if t.get("type") == "blob"
        and t.get("path", "").rsplit("/", 1)[-1].lower() == "skill.md"
    )


def map_skill(
    repo: str,
    label: str,
    path: str,
    text: str,
    slug: str,
) -> dict[str, Any]:
    """Map one raw SKILL.md to a skills item dict."""
    fm = parse_frontmatter(text)
    dirname = path.rsplit("/", 2)[-2] if "/" in path else path
    name = str(fm.get("name") or dirname).strip()
    desc = str(fm.get("description") or "").strip() or None
    tags = fm.get("tags")
    if isinstance(tags, list):
        tags = ",".join(tags)
    return {
        "name": name,
        "slug": slug,
        "description": desc,
        "url": BLOB_URL.format(repo=repo, path=path),
        "tags": tags or None,
        "source": label,
        "source_url": f"https://github.com/{repo}",
    }


def scrape_repo(
    repo: str,
    label: str,
    limit: int = 0,
    verbose: bool = False,
    fetch: Callable[..., Any] = base.fetch_json,
    fetch_raw: Callable[..., str] = fetch_text,
    sleep: Callable[[float], None] = time.sleep,
) -> Iterator[dict[str, Any]]:
    """Yield skills items for one repo. A 403 on the tree call aborts this
    repo with a warning (rate limit) instead of killing the whole run."""
    try:
        tree = fetch(TREE_API.format(repo=repo))
    except Exception as exc:
        if "403" in str(exc):
            print(f"  [warn] {repo}: tree API 403 (rate limit?) — repo skipped",
                  file=sys.stderr)
            return
        raise
    paths = _skill_paths(tree)
    if len(paths) > MAX_FETCH_PER_REPO:
        print(f"  [warn] {repo}: {len(paths)} SKILL.md files, capped at "
              f"{MAX_FETCH_PER_REPO}", file=sys.stderr)
        paths = paths[:MAX_FETCH_PER_REPO]
    if verbose:
        print(f"  [repo] {repo}: {len(paths)} SKILL.md files")
    owner, name = repo.split("/", 1)
    seen_slugs: dict[str, int] = {}
    seen = 0
    for i, path in enumerate(paths):
        if i:
            sleep(POLITE_DELAY)
        try:
            text = fetch_raw(RAW_URL.format(repo=repo, path=path))
        except Exception as exc:  # noqa: BLE001 — one bad file never aborts
            print(f"  [warn] {repo}:{path}: {exc}", file=sys.stderr)
            continue
        dirname = path.rsplit("/", 2)[-2] if "/" in path else "root"
        slug = base.slugify(f"{owner}-{name}-{dirname}")
        n = seen_slugs.get(slug, 0) + 1
        seen_slugs[slug] = n
        if n > 1:
            slug = f"{slug}-{n}"
        yield map_skill(repo, label, path, text, slug)
        seen += 1
        if limit and seen >= limit:
            return


def scrape(
    limit: int = 0,
    verbose: bool = False,
    fetch: Callable[..., Any] = base.fetch_json,
    fetch_raw: Callable[..., str] = fetch_text,
    sleep: Callable[[float], None] = time.sleep,
    repos: list[tuple[str, str]] | None = None,
) -> Iterator[dict[str, Any]]:
    """Yield skills items across all configured repos. ``limit`` applies per
    repo (SKILL.md files), not globally."""
    for repo, label in repos or REPOS:
        yield from scrape_repo(repo, label, limit=limit, verbose=verbose,
                               fetch=fetch, fetch_raw=fetch_raw, sleep=sleep)


def main(argv: list[str] | None = None) -> int:
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--repo", choices=[r for r, _ in REPOS],
                     help="ingest only this repo (default: all)")
    ns, rest = pre.parse_known_args(argv)
    repos = [(r, l) for r, l in REPOS if ns.repo in (None, r)]
    # Multi-source module: run once per repo so each gets its own label and
    # summary line (matches the one-source-per-run pattern of base.run_scraper).
    rc = 0
    for repo, label in repos:
        fn = (lambda limit=0, verbose=False, _r=repo, _l=label:
              scrape_repo(_r, _l, limit=limit, verbose=verbose))
        rc = max(rc, base.run_scraper(fn, label, rest, table="skills"))
    return rc


if __name__ == "__main__":
    sys.exit(main())
