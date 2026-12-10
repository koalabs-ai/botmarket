"""Qualify the /v1/submit review queue: duplicate / bulk-sender / likely-genuine.

Read-only by default (the DB is opened with mode=ro). Prints a Markdown
report: counts per class and kind, then every likely-genuine unique entry
with kind, URL, whether a contact was left, first seen, and whether the URL
is already in the catalog. Rules live in api/submission_review.py (shared
with /v1/submit and /v1/community).

    python -m api.scripts.qualify_submissions --db /tmp/copy.db [--probe] [--out report.md]
    python -m api.scripts.qualify_submissions --db data/botmarket.db --apply

--probe   fetch x402 evidence for likely-genuine kind=service entries (network).
--apply   WRITE statuses on rows still 'pending_review': duplicate -> 'duplicate',
          bulk-sender -> 'spam', with review_reason + reviewed_at. Likely-genuine
          rows are never touched: approving is a human decision.
--check-links  also test the first-seen URL of every still-pending, likely-genuine
          entry (network): DNS failure, or 404/410 on two checks a few seconds
          apart -> 'rejected' with reason 'dead link' (written only with --apply).
Pre-screen rule, in full: docs/submission-prescreen.md.
--recipients  also list contacts of likely-genuine rows (for a notification;
          nothing is sent).
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sqlite3
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from api import submission_review as sr

DEFAULT_DB = os.getenv(
    "BOTMARKET_DB", str(Path(__file__).resolve().parents[2] / "data" / "botmarket.db")
)

APPLY_STATUS = {sr.DUPLICATE: sr.STATUS_DUPLICATE, sr.BULK: sr.STATUS_SPAM}


# (id, status, review_reason) written by --apply.
Decision = tuple[int, str, str]
DEAD_HTTP = (404, 410)
LINK_GAP_SECONDS = 5.0


def approved_norms(db: sqlite3.Connection) -> set[str]:
    return {
        sr.normalize_url(r[0])
        for r in db.execute("SELECT url FROM submissions WHERE status=?", (sr.STATUS_APPROVED,))
    }


def known_duplicates(
    rows: list[dict[str, Any]], classes: list[dict[str, Any]],
    in_catalog: set[str], approved: set[str],
) -> list[Decision]:
    """Still-pending first submissions whose URL is already approved or in the catalog."""
    by_id = {r["id"]: r for r in rows}
    out: list[Decision] = []
    for c in classes:
        if c["class"] != sr.GENUINE or by_id[c["id"]]["status"] != sr.STATUS_PENDING:
            continue
        if c["url_norm"] in in_catalog:
            out.append((c["id"], sr.STATUS_DUPLICATE, "qualify_submissions: already in the catalog"))
        elif c["url_norm"] in approved:
            out.append((c["id"], sr.STATUS_DUPLICATE, "qualify_submissions: same URL already approved"))
    return out


def check_link(url: str) -> str:
    """'dead' | 'alive' | 'unknown' for one URL, one attempt (network).

    dead = the host does not resolve, or the page answers 404/410 and the URL
    has a path (a bare host answering 404 at "/" is a normal API base: alive).
    Timeouts, 5xx, TLS errors, non-public hosts are 'unknown', never dead."""
    import httpx
    from urllib.parse import urlsplit

    from api.netguard import BlockedURL, PublicOnlySyncTransport

    path = urlsplit(url).path
    try:
        with httpx.Client(
            headers={"User-Agent": "BotMarket-Submit/1.0"}, transport=PublicOnlySyncTransport(),
            timeout=8.0, follow_redirects=True, max_redirects=3,
        ) as client:
            with client.stream("GET", url) as resp:
                if resp.status_code in DEAD_HTTP and path not in ("", "/"):
                    return "dead"
                return "alive"
    except BlockedURL as e:
        return "dead" if "does not resolve" in str(e) else "unknown"
    except Exception:
        return "unknown"


def dead_links(
    urls: list[str], check=check_link, sleep=time.sleep, gap: float = LINK_GAP_SECONDS,
) -> set[str]:
    """URLs dead on two checks `gap` seconds apart."""
    urls = list(dict.fromkeys(urls))
    with ThreadPoolExecutor(max_workers=8) as ex:
        first = dict(zip(urls, ex.map(check, urls)))
        suspects = [u for u, v in first.items() if v == "dead"]
        if not suspects:
            return set()
        sleep(gap)
        second = dict(zip(suspects, ex.map(check, suspects)))
    return {u for u in suspects if second[u] == "dead"}


def link_decisions(
    rows: list[dict[str, Any]], classes: list[dict[str, Any]], skip: set[int], check_fn=None,
) -> list[Decision]:
    by_id = {r["id"]: r for r in rows}
    cands = [
        c for c in classes
        if c["class"] == sr.GENUINE and c["id"] not in skip and by_id[c["id"]]["status"] == sr.STATUS_PENDING
    ]
    dead = dead_links([by_id[c["id"]]["url"] for c in cands], check=check_fn or check_link,
                      sleep=(lambda _s: None) if check_fn else time.sleep)
    return [(c["id"], sr.STATUS_REJECTED, "dead link") for c in cands if by_id[c["id"]]["url"] in dead]


def _open(db_path: str, write: bool) -> sqlite3.Connection:
    if write:
        db = sqlite3.connect(db_path)
    else:
        db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def load_rows(db: sqlite3.Connection) -> list[dict[str, Any]]:
    return [
        dict(r)
        for r in db.execute(
            "SELECT id, kind, url, contact, created_at, status FROM submissions ORDER BY id"
        ).fetchall()
    ]


def catalog_urls(db: sqlite3.Connection) -> set[str]:
    """Normalised URLs already in the catalog (tables that exist only)."""
    have = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    out: set[str] = set()
    for table, cols in (("x402_services", ("url",)), ("agents", ("url",)),
                        ("mcp_servers", ("url", "github_url"))):
        if table not in have:
            continue
        tcols = {r[1] for r in db.execute(f"PRAGMA table_info({table})")}
        for col in cols:
            if col not in tcols:
                continue
            for (u,) in db.execute(f"SELECT {col} FROM {table} WHERE {col} IS NOT NULL AND {col} != ''"):
                out.add(sr.normalize_url(u))
    return out


async def probe_evidence(urls: list[str]) -> dict[str, str]:
    import httpx

    from api.netguard import PublicOnlyTransport
    from api.registry_pr import find_x402_evidence

    sem = asyncio.Semaphore(8)
    out: dict[str, str] = {}
    async with httpx.AsyncClient(
        headers={"User-Agent": "BotMarket-Submit/1.0"}, transport=PublicOnlyTransport()
    ) as client:
        async def one(u: str) -> None:
            async with sem:
                try:
                    ev, err = await find_x402_evidence(client, u)
                except Exception as e:  # never let one host break the report
                    ev, err = None, f"{type(e).__name__}"
                out[u] = ev if ev else (f"none ({err})" if err else "none")

        await asyncio.gather(*(one(u) for u in urls))
    return out


def build_report(
    rows: list[dict[str, Any]],
    classes: list[dict[str, Any]],
    in_catalog: set[str],
    evidence: Optional[dict[str, str]] = None,
    source: str = "",
    recipients: bool = False,
) -> str:
    by_id = {r["id"]: r for r in rows}
    cls_count = Counter(c["class"] for c in classes)
    kind_cls = Counter((by_id[c["id"]]["kind"], c["class"]) for c in classes)
    reasons = Counter((c["class"], c["reason"]) for c in classes if c["class"] == sr.BULK)
    dup_targets = Counter(c["url_norm"] for c in classes if c["class"] == sr.DUPLICATE)
    unique_urls = len({c["url_norm"] for c in classes})
    status_count = Counter(r["status"] for r in rows)

    lines: list[str] = []
    w = lines.append
    w(f"Source: {source or 'submissions table'} - generated "
      f"{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}")
    w("")
    w("## Counts")
    w("")
    w(f"- Rows: {len(rows)} - unique normalised URLs: {unique_urls}")
    w(f"- Current status: " + ", ".join(f"{k} {v}" for k, v in sorted(status_count.items())))
    for name in (sr.DUPLICATE, sr.BULK, sr.GENUINE):
        w(f"- **{name}**: {cls_count.get(name, 0)}")
    w("")
    w("| kind | duplicate | bulk-sender | likely-genuine |")
    w("|---|---:|---:|---:|")
    for kind in sorted({r["kind"] for r in rows}):
        w(f"| {kind} | {kind_cls.get((kind, sr.DUPLICATE), 0)} | "
          f"{kind_cls.get((kind, sr.BULK), 0)} | {kind_cls.get((kind, sr.GENUINE), 0)} |")
    w("")
    w("## Bulk senders")
    w("")
    senders: dict[str, list[int]] = defaultdict(list)
    for c in classes:
        if c["class"] == sr.BULK:
            senders[c["sender"]].append(c["id"])
    for s, ids in sorted(senders.items(), key=lambda kv: -len(kv[1])):
        reason = next(c["reason"] for c in classes if c["sender"] == s and c["class"] == sr.BULK)
        label = s.split(":", 1)[0] + ":" + (s.split("@")[-1] if "@" in s else s.split(":", 1)[1])
        w(f"- `{label}` - {len(ids)} rows - {reason} - ids {min(ids)}..{max(ids)}")
    w("")
    w("## Most repeated URLs")
    w("")
    for u, n in dup_targets.most_common(5):
        w(f"- {n} repeats: {u}")
    w("")
    w("## Likely-genuine unique entries")
    w("")
    w("Still need a human review before listing (this script never approves).")
    w("")
    head = "| # | kind | URL | contact | first seen | in catalog |"
    sep = "|---:|---|---|---|---|---|"
    if evidence is not None:
        head += " x402 evidence |"
        sep += "---|"
    w(head)
    w(sep)
    for c in classes:
        if c["class"] != sr.GENUINE:
            continue
        r = by_id[c["id"]]
        line = (f"| {r['id']} | {r['kind']} | {r['url']} | "
                f"{'yes' if (r.get('contact') or '').strip() else 'no'} | "
                f"{(r['created_at'] or '')[:10]} | "
                f"{'yes' if c['url_norm'] in in_catalog else 'no'} |")
        if evidence is not None:
            ev = evidence.get(r["url"], "n/a" if r["kind"] != "service" else "not probed")
            line += f" {ev} |"
        w(line)
    if recipients:
        w("")
        w("## Notification recipients (likely-genuine rows with a contact; nothing sent)")
        w("")
        per_contact: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for c in classes:
            r = by_id[c["id"]]
            contact = (r.get("contact") or "").strip()
            if c["class"] == sr.GENUINE and contact:
                per_contact[contact.lower()].append(r)
        w(f"{len(per_contact)} distinct contacts, "
          f"{sum(len(v) for v in per_contact.values())} submissions.")
        w("")
        for contact, rs in sorted(per_contact.items()):
            w(f"- {contact}: " + ", ".join(f"#{r['id']} {r['kind']} {r['url']}" for r in rs))
    return "\n".join(lines) + "\n"


def apply_statuses(
    db: sqlite3.Connection, classes: list[dict[str, Any]], extra: list[Decision] = (),
) -> Counter:
    from api.main import _ensure_submissions_table

    _ensure_submissions_table(db)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    decisions: list[Decision] = [
        (c["id"], APPLY_STATUS[c["class"]], f"qualify_submissions: {c['reason']}")
        for c in classes if c["class"] in APPLY_STATUS
    ] + list(extra)
    done: Counter = Counter()
    for rid, status, reason in decisions:
        cur = db.execute(
            "UPDATE submissions SET status=?, review_reason=?, reviewed_at=? "
            "WHERE id=? AND status=?",
            (status, reason, now, rid, sr.STATUS_PENDING),
        )
        done[status] += cur.rowcount
    db.commit()
    return done


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--db", default=DEFAULT_DB)
    ap.add_argument("--out", help="write the Markdown report here (default stdout)")
    ap.add_argument("--probe", action="store_true", help="fetch x402 evidence for genuine services")
    ap.add_argument("--recipients", action="store_true", help="append contacts of genuine rows")
    ap.add_argument("--check-links", action="store_true", help="dead-link check (network, 2 tries)")
    ap.add_argument("--apply", action="store_true", help="WRITE duplicate/spam statuses")
    args = ap.parse_args(argv)

    db = _open(args.db, write=args.apply)
    try:
        rows = load_rows(db)
        classes = sr.classify(rows)
        evidence = None
        if args.probe:
            by_id = {r["id"]: r for r in rows}
            urls = sorted({
                by_id[c["id"]]["url"] for c in classes
                if c["class"] == sr.GENUINE and by_id[c["id"]]["kind"] == "service"
            })
            evidence = asyncio.run(probe_evidence(urls))
        in_cat = catalog_urls(db)
        extra = known_duplicates(rows, classes, in_cat, approved_norms(db))
        if args.check_links:
            extra += link_decisions(rows, classes, {d[0] for d in extra})
        report = build_report(rows, classes, in_cat, evidence,
                              source=Path(args.db).name, recipients=args.recipients)
        if args.out:
            Path(args.out).write_text(report)
        else:
            sys.stdout.write(report)
        if args.apply:
            done = apply_statuses(db, classes, extra)
            print(f"applied: {dict(done)}", file=sys.stderr)
        else:
            planned = Counter(d[1] for d in extra)
            pend = sum(1 for r in rows if r["status"] == sr.STATUS_PENDING)
            print(f"dry-run (nothing written): pending rows {pend}; would also mark "
                  f"{dict(planned)} beyond duplicate/spam above"
                  + ("" if args.check_links else " (dead-link check not run: add --check-links)"),
                  file=sys.stderr)
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
