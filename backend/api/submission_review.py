"""Submission hygiene shared by /v1/submit, /v1/community and the qualification
script (scripts/qualify_submissions.py).

Measured 18-nov-2026 on the live queue: 706 rows but 219 unique URLs. One
URL (an x402-service.json) was re-submitted almost daily by a bot (459 rows),
one contact filed ~30 unrelated sites as kind=service (link spam), and one
site filed 63 product pages in an hour. Nobody can review that by hand, and
counting raw rows would make a "submissions per day" chart a lie.

Pure functions only (no DB, no network) so the API, the script and the tests
agree on the same rules:

- ``normalize_url``: the dedupe key.
- ``site_key``: groups hosts that belong to one site/owner, also on shared
  hosting suffixes (``foo.restockalarm.workers.dev`` -> ``restockalarm.workers.dev``).
- ``classify``: duplicate / bulk-sender / likely-genuine, with the reason.
"""

from __future__ import annotations

import os
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

DUPLICATE = "duplicate"
BULK = "bulk-sender"
GENUINE = "likely-genuine"

# Statuses a human (or --apply) has already given a row.
STATUS_PENDING = "pending_review"
STATUS_APPROVED = "approved"
STATUS_DUPLICATE = "duplicate"
STATUS_SPAM = "spam"
STATUS_REJECTED = "rejected"
STATUS_PR_OPENED = "pr_opened"
REJECTED_STATUSES = (STATUS_SPAM, STATUS_REJECTED, "removed")

# A sender is "bulk" when it files many UNRELATED sites (link spam) or a
# burst of pages from one site. Agentdiet's 17 genuine x402 services in one
# day share one site key, so they stay under both thresholds.
BULK_DISTINCT_SITES = int(os.getenv("BOTMARKET_BULK_DISTINCT_SITES", "10"))
BULK_URLS_PER_DAY = int(os.getenv("BOTMARKET_BULK_URLS_PER_DAY", "20"))

# Shared-hosting suffixes: the owner is the label right before the suffix.
SHARED_SUFFIXES = (
    "workers.dev", "pages.dev", "run.app", "vercel.app", "netlify.app",
    "onrender.com", "github.io", "up.railway.app", "railway.app", "supabase.co",
    "web.app", "firebaseapp.com", "surge.sh", "herokuapp.com", "fly.dev",
    "appdeploy.ai", "hostc.app", "chatgpt.site", "duckdns.org", "deno.dev",
    "glitch.me", "replit.app", "ngrok-free.app", "trycloudflare.com",
    "azurewebsites.net", "cloudfunctions.net",
)
_SECOND_LEVEL = {"co", "com", "net", "org", "gov", "ac", "edu"}

_TRACKING_EXACT = {"ref", "fbclid", "gclid", "mc_cid", "mc_eid"}


def normalize_url(url: str) -> str:
    """Dedupe key: lowercase host without www/default port, https, no
    fragment, no trailing slash, tracking params dropped, query sorted."""
    raw = (url or "").strip()
    if not raw:
        return ""
    if "://" not in raw:
        raw = "https://" + raw
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError:
        return raw.lower()
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower().rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    if port and not ((scheme == "https" and port == 443) or (scheme == "http" and port == 80)):
        host = f"{host}:{port}"
    path = parts.path or ""
    while path.endswith("/"):
        path = path[:-1]
    query = sorted(
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not (k.lower().startswith("utm_") or k.lower() in _TRACKING_EXACT)
    )
    # http and https are the same listing.
    return urlunsplit(("https", host, path, urlencode(query), ""))


def host_of(url: str) -> str:
    try:
        return (urlsplit(normalize_url(url)).hostname or "").lower()
    except ValueError:
        return ""


def site_key(host: str) -> str:
    host = (host or "").lower().strip(".")
    if not host:
        return ""
    for suffix in SHARED_SUFFIXES:
        if host == suffix:
            return host
        if host.endswith("." + suffix):
            owner = host[: -len(suffix) - 1].split(".")[-1]
            return f"{owner}.{suffix}"
    labels = host.split(".")
    if len(labels) >= 3 and labels[-2] in _SECOND_LEVEL and len(labels[-1]) == 2:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def sender_key(contact: Optional[str], url: str) -> str:
    """Who filed it: the contact when given, else the site itself."""
    c = (contact or "").strip().lower()
    if c:
        return "contact:" + c
    return "site:" + site_key(host_of(url))


def _day(ts: Optional[str]) -> str:
    return (ts or "")[:10]


def classify(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Classify submissions (dicts with id, kind, url, contact, created_at).

    Order of precedence, oldest row first:
      1. duplicate      - its normalised URL was already submitted earlier
      2. bulk-sender    - its sender filed >= BULK_DISTINCT_SITES different
                          sites overall, or >= BULK_URLS_PER_DAY distinct URLs
                          in one UTC day
      3. likely-genuine - everything else (still needs a human review)
    Returns one dict per row: id, class, reason, url_norm, sender, first_seen.
    """
    rows = sorted(rows, key=lambda r: (r.get("created_at") or "", r.get("id") or 0))

    sites_by_sender: dict[str, set[str]] = defaultdict(set)
    urls_by_sender_day: dict[tuple[str, str], set[str]] = defaultdict(set)
    for r in rows:
        s = sender_key(r.get("contact"), r.get("url") or "")
        n = normalize_url(r.get("url") or "")
        sites_by_sender[s].add(site_key(host_of(n)))
        urls_by_sender_day[(s, _day(r.get("created_at")))].add(n)

    bulk_reason: dict[str, str] = {}
    for s, sites in sites_by_sender.items():
        if s.startswith("contact:") and len(sites) >= BULK_DISTINCT_SITES:
            bulk_reason[s] = f"sender filed {len(sites)} different sites"
    for (s, day), urls in urls_by_sender_day.items():
        if len(urls) >= BULK_URLS_PER_DAY and s not in bulk_reason:
            bulk_reason[s] = f"sender filed {len(urls)} URLs on {day}"

    first: dict[str, dict[str, Any]] = {}
    out: list[dict[str, Any]] = []
    for r in rows:
        n = normalize_url(r.get("url") or "")
        s = sender_key(r.get("contact"), r.get("url") or "")
        item = {
            "id": r.get("id"),
            "url_norm": n,
            "sender": s,
            "first_seen": r.get("created_at"),
        }
        if n in first:
            orig = first[n]
            item["class"] = DUPLICATE
            item["reason"] = f"same URL as #{orig['id']} ({_day(orig.get('created_at'))})"
            item["first_seen"] = orig.get("created_at")
        elif s in bulk_reason:
            first[n] = r
            item["class"] = BULK
            item["reason"] = bulk_reason[s]
        else:
            first[n] = r
            item["class"] = GENUINE
            item["reason"] = "first submission of this URL, sender not bulk"
        out.append(item)
    return out


def daily_unique_genuine(
    rows: Iterable[dict[str, Any]], days: int, now: Optional[datetime] = None,
) -> list[dict[str, Any]]:
    """Zero-filled per-day counts of likely-genuine first submissions (unique
    URLs), skipping rows a human rejected. Oldest day first."""
    now = now or datetime.now(timezone.utc)
    rows = list(rows)
    rejected = {r.get("id") for r in rows if (r.get("status") or "") in REJECTED_STATUSES}
    counts: dict[str, int] = defaultdict(int)
    for c in classify(rows):
        if c["class"] == GENUINE and c["id"] not in rejected:
            counts[_day(c["first_seen"])] += 1
    start = (now - timedelta(days=days - 1)).date()
    out = []
    for i in range(days):
        d = (start + timedelta(days=i)).isoformat()
        out.append({"date": d, "count": counts.get(d, 0)})
    return out
