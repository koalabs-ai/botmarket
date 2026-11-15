"""Skill detail + install helpers (botmarket skills, plan botmarket-skills-mcp-marketplace).

Design, from what the live catalog actually contains (2026-11-04, 500 sampled rows):
95 % of the skill rows point at the ROOT of a GitHub repo (collections, dotfiles),
5 % at a concrete ``SKILL.md`` or a skill folder. So:

* BotMarket never stores or serves skill bodies. The install command always points
  at the author's repo; BotMarket only shows a short, read-only preview fetched on
  demand. No redistribution, no licence question, nothing to keep in sync.
* Everything that ends up inside a shell command is validated against a strict
  allowlist first (GitHub URL shape, path characters, directory name), then
  shell-quoted anyway.
* The preview fetch is the only outbound request. It goes through
  ``netguard.PublicOnlyTransport`` (no private/tailnet IPs, IP pinned), to a single
  allowlisted host, with no redirects, a short timeout and a hard size cap.
"""

from __future__ import annotations

import hashlib
import re
import shlex
import time
from typing import Any, Callable, Optional

import httpx

from .netguard import PublicOnlyTransport

RAW_HOST = "raw.githubusercontent.com"
MAX_PREVIEW_BYTES = 32 * 1024
FETCH_TIMEOUT = 8.0
CACHE_TTL = 300.0
CACHE_MAX = 256

# Skill slugs in the catalog look like `github-owner-repo` or `davila7-...`.
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,119}$")

# Single-segment ref only (HEAD, main, a tag): a ref with slashes is ambiguous
# against the path, so such rows fall back to the repo-level install.
_GH_URL = re.compile(
    r"^https://github\.com/"
    r"(?P<owner>[A-Za-z0-9][A-Za-z0-9._-]{0,38})/"
    r"(?P<repo>[A-Za-z0-9._-]{1,100}?)(?:\.git)?"
    r"(?:/(?P<kind>blob|tree)/(?P<ref>[A-Za-z0-9._-]{1,100})(?:/(?P<path>[A-Za-z0-9._/-]{1,300}))?)?/?$"
)
# Refs we can vouch for. Any other ref could be a branch name containing slashes
# ("feature/x"), which is indistinguishable from ref + path, so those rows fall back
# to the repo-level install instead of guessing a raw URL that may 404.
_TRUSTED_REF = re.compile(r"^(?:HEAD|main|master|v?\d+(?:\.\d+){0,3})$")
_DIR_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,79}$")


def valid_slug(slug: str) -> bool:
    return bool(SLUG_RE.match(slug or ""))


def _dir_name(*candidates: Optional[str]) -> str:
    """First candidate that sanitises to a safe directory name."""
    for c in candidates:
        if not c:
            continue
        d = re.sub(r"[^a-z0-9]+", "-", c.lower()).strip("-")[:80]
        if _DIR_RE.match(d):
            return d
    return "skill"


def classify(url: Optional[str], slug: str = "") -> dict[str, Any]:
    """Describe where the skill lives. Never raises; unknown shapes -> kind 'unsupported'."""
    m = _GH_URL.match((url or "").strip())
    if not m:
        return {"kind": "unsupported", "origin_url": None, "raw_url": None}
    owner, repo = m["owner"], m["repo"]
    repo_url = f"https://github.com/{owner}/{repo}"
    kind, ref, path = m["kind"], m["ref"], m["path"]
    if ".." in (path or "").split("/") or ".." in (ref or ""):
        return {"kind": "unsupported", "origin_url": None, "raw_url": None}
    if kind and not _TRUSTED_REF.match(ref or ""):
        kind = ref = path = None  # untrusted/ambiguous ref -> treat as a plain repo

    if kind == "blob" and path and path.rsplit("/", 1)[-1] == "SKILL.md":
        parent = path.rsplit("/", 1)[0] if "/" in path else ""
        return {
            "kind": "skill_file", "origin_url": url, "repo_url": repo_url,
            "raw_url": f"https://{RAW_HOST}/{owner}/{repo}/{ref}/{path}",
            "dir": _dir_name(parent.rsplit("/", 1)[-1] if parent else None, repo, slug),
        }
    if kind == "tree" and path:
        return {
            "kind": "skill_dir", "origin_url": url, "repo_url": repo_url,
            "raw_url": f"https://{RAW_HOST}/{owner}/{repo}/{ref}/{path.rstrip('/')}/SKILL.md",
            "dir": _dir_name(path.rstrip("/").rsplit("/", 1)[-1], repo, slug),
        }
    # Repo root (or a blob/tree of something else): a whole repository.
    return {
        "kind": "repo", "origin_url": repo_url, "repo_url": repo_url,
        # Best-effort: many single-skill repos keep SKILL.md at the root.
        "raw_url": f"https://{RAW_HOST}/{owner}/{repo}/HEAD/SKILL.md",
        "dir": _dir_name(repo, slug),
    }


def install_block(info: dict[str, Any]) -> dict[str, Any]:
    """The copy-paste install instructions. Commands only use validated parts."""
    kind = info["kind"]
    if kind in ("skill_file", "skill_dir"):
        d = info["dir"]
        target = f"~/.claude/skills/{d}"
        cmd = (
            f"mkdir -p {target} && "
            f"curl -fsSL {shlex.quote(info['raw_url'])} -o {target}/SKILL.md"
        )
        return {
            "kind": kind, "command": cmd, "path": f"{target}/SKILL.md",
            "origin_url": info["origin_url"],
            "note": "Downloaded straight from the author's repo, not from BotMarket. "
                    "A skill is instructions your agent will follow: read it before installing.",
        }
    if kind == "repo":
        return {
            "kind": "repo", "command": f"git clone --depth 1 {shlex.quote(info['repo_url'] + '.git')}",
            "path": None, "origin_url": info["origin_url"],
            "note": "This listing points to a whole repository, not to a single skill. Review it, "
                    "then copy the skill folder(s) you want into ~/.claude/skills/.",
        }
    return {
        "kind": "unsupported", "command": None, "path": None, "origin_url": None,
        "note": "No installable source recorded for this listing.",
    }


# --- preview (the only outbound request) --------------------------------------

_cache: dict[str, tuple[float, dict[str, Any]]] = {}


def _cache_get(key: str) -> Optional[dict[str, Any]]:
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < CACHE_TTL:
        return hit[1]
    _cache.pop(key, None)
    return None


def _cache_put(key: str, value: dict[str, Any]) -> None:
    if len(_cache) >= CACHE_MAX:
        _cache.pop(next(iter(_cache)))
    _cache[key] = (time.monotonic(), value)


def clear_cache() -> None:
    _cache.clear()


async def fetch_preview(
    raw_url: Optional[str],
    client_factory: Callable[[], httpx.AsyncClient] | None = None,
) -> dict[str, Any]:
    """Fetch the first MAX_PREVIEW_BYTES of a SKILL.md. Never raises."""
    if not raw_url or not raw_url.startswith(f"https://{RAW_HOST}/"):
        return {"found": False, "reason": "no_source"}
    cached = _cache_get(raw_url)
    if cached is not None:
        return cached

    def make() -> httpx.AsyncClient:
        return httpx.AsyncClient(
            headers={"User-Agent": "BotMarket-SkillPreview/1.0"},
            transport=PublicOnlyTransport(),
            timeout=FETCH_TIMEOUT,
            follow_redirects=False,
        )

    result: dict[str, Any]
    try:
        async with (client_factory or make)() as client:
            async with client.stream("GET", raw_url) as resp:
                code = resp.status_code
                if code != 200:
                    # Redirects are not followed (a redirect target would bypass the host allowlist).
                    reason = "not_found" if code == 404 or 300 <= code < 400 else f"upstream_{code}"
                    result = {"found": False, "reason": reason}
                else:
                    buf = bytearray()
                    truncated = False
                    async for chunk in resp.aiter_bytes():
                        buf.extend(chunk)
                        if len(buf) > MAX_PREVIEW_BYTES:
                            truncated = True
                            del buf[MAX_PREVIEW_BYTES:]
                            break
                    result = {
                        "found": True, "truncated": truncated, "bytes": len(buf),
                        "sha256": hashlib.sha256(bytes(buf)).hexdigest(),
                        "content": bytes(buf).decode("utf-8", "replace"),
                    }
    except (httpx.RequestError, httpx.HTTPError):
        return {"found": False, "reason": "unreachable"}  # not cached: transient
    _cache_put(raw_url, result)
    return result
