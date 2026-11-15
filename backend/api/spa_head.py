"""Per-page <head> for the static SPA: canonical, Open Graph, JSON-LD (no JavaScript needed).

Why: the SvelteKit build is adapter-static; detail pages (/skill/x, /mcp/x, /agent/x) are
client-rendered shells, so a crawler that does not run JS saw the generic head of the home page
(no canonical, no OG, wrong title). ``serve-spa.py`` calls :func:`render` on every HTML response.

Stdlib only: serve-spa runs with the system python3 on the VM, without the venv.

Rules
* Every value that lands in the HTML is escaped (``html.escape``); JSON-LD escapes ``<``.
* Slugs are validated before they are put in an API URL.
* Enrichment is best effort: if the API is down or slow (2 s), the generic head is served and
  nothing is cached. Only a clean 404 from the API turns into a 404 page (no soft-404s).
* A request that is not a known page and not a detail route is left untouched.
"""

from __future__ import annotations

import html
import json
import re
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Optional

SITE = "https://botmarket.bot"
OG_IMAGE = f"{SITE}/og.png"
SITE_NAME = "BotMarket"

# route prefix -> (API path, schema.org type)
DETAIL_ROUTES: dict[str, tuple[str, str]] = {
    "skill": ("/v1/skill/", "SoftwareSourceCode"),
    "mcp": ("/v1/mcp/", "SoftwareApplication"),
    "agent": ("/v1/agent/", "SoftwareApplication"),
}
_SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$")
_ROUTE = re.compile(r"^/(skill|mcp|agent)/([^/]+)/?$")

FETCH_TIMEOUT = 2.0
CACHE_TTL = 600.0
MISSING_TTL = 60.0
CACHE_MAX = 512
# The SPA must never depend on the API being healthy: after a failed lookup (timeout, 5xx, 429)
# the API is skipped for BREAKER_SECONDS, and at most MAX_INFLIGHT lookups run at once; anything
# beyond that gets the generic page immediately. A random-slug flood therefore cannot pile up.
BREAKER_SECONDS = 15.0
MAX_INFLIGHT = 8
_breaker_until = 0.0
_inflight = threading.BoundedSemaphore(MAX_INFLIGHT)

_cache: dict[str, tuple[float, str, Optional[dict[str, Any]]]] = {}

Fetcher = Callable[[str, float], tuple[int, Optional[bytes]]]


def clear_cache() -> None:
    global _breaker_until
    _cache.clear()
    _breaker_until = 0.0


# Pages the client router renders from a slug. Their shell answers 200; other unknown paths are 404.
_CLIENT_ROUTE = re.compile(r"^/(skill|mcp|agent|protocol|service|quest)/[^/]+/?$")


def is_client_route(path: str) -> bool:
    return bool(_CLIENT_ROUTE.match(path.split("?", 1)[0]))


def detail_route(path: str) -> Optional[tuple[str, str]]:
    """('skill', slug) for /skill/<slug>, else None. The slug is validated, never trusted."""
    m = _ROUTE.match(path.split("?", 1)[0])
    if not m:
        return None
    slug = m.group(2)
    return (m.group(1), slug) if _SLUG.match(slug) else None


def _default_fetch(url: str, timeout: float) -> tuple[int, Optional[bytes]]:
    req = urllib.request.Request(url, headers={"User-Agent": "BotMarket-SPA/1.0", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read(262_144)
    except urllib.error.HTTPError as exc:
        return exc.code, None
    except (urllib.error.URLError, TimeoutError, OSError):
        return 0, None


def lookup(kind: str, slug: str, api_base: str, fetch: Fetcher = _default_fetch) -> tuple[str, Optional[dict[str, Any]]]:
    """('ok', meta) | ('missing', None) | ('error', None). Only ok/missing are cached."""
    global _breaker_until
    key = f"{kind}/{slug}"
    hit = _cache.get(key)
    if hit and time.monotonic() < hit[0]:
        return hit[1], hit[2]
    _cache.pop(key, None)

    if time.monotonic() < _breaker_until:
        return "error", None  # API recently failed: do not even try
    if not _inflight.acquire(blocking=False):
        return "error", None  # too many lookups in flight: serve the generic page
    try:
        status, body = fetch(api_base.rstrip("/") + DETAIL_ROUTES[kind][0] + slug, FETCH_TIMEOUT)
    finally:
        _inflight.release()

    result: tuple[str, Optional[dict[str, Any]]]
    ttl = CACHE_TTL
    if status == 404:
        result, ttl = ("missing", None), MISSING_TTL
    elif status == 200 and body:
        try:
            data = json.loads(body)
        except ValueError:
            data = None
        if not isinstance(data, dict):
            _breaker_until = time.monotonic() + BREAKER_SECONDS
            return "error", None
        result = ("ok", data)
    else:
        _breaker_until = time.monotonic() + BREAKER_SECONDS  # timeout / 5xx / 429
        return "error", None
    if len(_cache) >= CACHE_MAX:
        _cache.pop(next(iter(_cache)))
    _cache[key] = (time.monotonic() + ttl, result[0], result[1])
    return result


def _clean(text: Any, limit: int) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()[:limit]


def _meta_tags(*, canonical: Optional[str], title: Optional[str], description: Optional[str],
               ld: Optional[dict[str, Any]], noindex: bool = False) -> str:
    e = lambda s: html.escape(s, quote=True)  # noqa: E731
    out: list[str] = []
    if noindex:
        out.append('<meta name="robots" content="noindex" />')
    if canonical:
        out.append(f'<link rel="canonical" href="{e(canonical)}" />')
    if title:
        out.append(f'<meta property="og:title" content="{e(title)}" />')
        out.append('<meta name="twitter:card" content="summary_large_image" />')
    if description:
        out.append(f'<meta property="og:description" content="{e(description)}" />')
    if canonical:
        out.append(f'<meta property="og:url" content="{e(canonical)}" />')
    out.append('<meta property="og:type" content="website" />')
    out.append(f'<meta property="og:site_name" content="{SITE_NAME}" />')
    out.append(f'<meta property="og:image" content="{OG_IMAGE}" />')
    if ld:
        out.append('<script type="application/ld+json">' + json.dumps(ld, ensure_ascii=False).replace("<", "\\u003c") + "</script>")
    return "\n\t\t".join(out)


_TITLE = re.compile(r"<title>.*?</title>", re.S)
_DESC = re.compile(r'<meta\s+name="description"\s+content="[^"]*"\s*/?>', re.S)


def _base_title(page: str) -> str:
    m = _TITLE.search(page)
    return html.unescape(re.sub(r"</?title>", "", m.group(0))) if m else SITE_NAME


def _base_desc(page: str) -> str:
    m = re.search(r'<meta\s+name="description"\s+content="([^"]*)"', page, re.S)
    return html.unescape(m.group(1)) if m else ""


def render(page: str, path: str, api_base: str, fetch: Fetcher = _default_fetch) -> tuple[int, str]:
    """Return (status, html) for a page that serve-spa already decided to serve."""
    clean_path = path.split("?", 1)[0].rstrip("/") or "/"
    route = detail_route(clean_path)

    if route is None:
        # A known static page (home, /skills, /about ...): self-referencing canonical + OG from its own head.
        canonical = SITE + clean_path if clean_path != "/" else SITE + "/"
        tags = _meta_tags(canonical=canonical, title=_base_title(page), description=_base_desc(page), ld=None)
        return 200, page.replace("</head>", "\t\t" + tags + "\n\t</head>", 1)

    kind, slug = route
    state, meta = lookup(kind, slug, api_base, fetch)
    canonical = f"{SITE}/{kind}/{slug}"
    if state == "missing":
        return 404, page.replace("</head>", "\t\t" + _meta_tags(canonical=None, title=None, description=None, ld=None, noindex=True) + "\n\t</head>", 1)
    if state != "ok" or not meta:
        # API unavailable: generic head + a truthful canonical, nothing invented.
        tags = _meta_tags(canonical=canonical, title=_base_title(page), description=_base_desc(page), ld=None)
        return 200, page.replace("</head>", "\t\t" + tags + "\n\t</head>", 1)

    name = _clean(meta.get("name"), 120) or slug
    desc = _clean(meta.get("description"), 200) or f"{name} on BotMarket."
    title = f"{name} — BotMarket"
    ld: dict[str, Any] = {
        "@context": "https://schema.org", "@type": DETAIL_ROUTES[kind][1],
        "name": name, "description": desc, "url": canonical, "isAccessibleForFree": True,
    }
    if kind == "skill":
        origin = (meta.get("install") or {}).get("origin_url")
        if isinstance(origin, str) and origin.startswith("https://github.com/"):
            ld["codeRepository"] = origin
    else:
        ld["applicationCategory"] = "DeveloperApplication"

    out = _TITLE.sub(lambda _m: f"<title>{html.escape(title)}</title>", page, count=1)
    new_desc = f'<meta name="description" content="{html.escape(desc, quote=True)}" />'
    out = _DESC.sub(lambda _m: new_desc, out, count=1) if _DESC.search(out) else out
    tags = _meta_tags(canonical=canonical, title=title, description=desc, ld=ld)
    return 200, out.replace("</head>", "\t\t" + tags + "\n\t</head>", 1)
