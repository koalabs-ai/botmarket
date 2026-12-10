"""Private review list for /v1/submit submissions (20-nov-2026).

Internal only: loopback, tailnet (100.64.0.0/10) or the libvirt bridge as the
real client AND an internal Host header. Public traffic (Host botmarket.bot,
a public real client IP, or any Cloudflare header) gets a plain 404, for the
page and for its POST endpoints. Contact emails are shown only here.

Publishing path: ``GET /v1/community`` lists rows with status='approved'.
Approving a URL therefore sets exactly ONE row (the oldest) of that url_norm
to 'approved' and marks its other open rows 'duplicate'; rejecting marks all
open rows of the URL 'spam'. Nothing is ever deleted.
"""

from __future__ import annotations

import html
import ipaddress
import json
from urllib.parse import parse_qs, urlencode, urlsplit

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from . import submission_review as sr
from .client_ip import client_ip as real_client_ip
from .db import get_db

router = APIRouter(include_in_schema=False)

_INTERNAL_NETS = (
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("192.0.2.0/24"),
    ipaddress.ip_network("127.0.0.0/8"),
)
_INTERNAL_HOSTS = ("localhost", "koa", "internal-a", "internal-b")
_OPEN = (sr.STATUS_PENDING, sr.STATUS_PR_OPENED)
_STATUS_RANK = {sr.STATUS_APPROVED: 0, sr.STATUS_PENDING: 1, sr.STATUS_PR_OPENED: 2}
_KINDS = ("agent", "mcp", "service")
_STATUSES = ("pending_review", "approved", "pr_opened", "spam", "rejected", "duplicate")


def _is_internal_ip(value: str) -> bool:
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return False
    return any(ip.version == n.version and ip in n for n in _INTERNAL_NETS)


def _host_internal(host: str) -> bool:
    host = host.lower().strip()
    if host.startswith("["):
        host = host[1:].split("]")[0]
    elif host.count(":") == 1:
        host = host.split(":")[0]
    return host in _INTERNAL_HOSTS or _is_internal_ip(host)


def review_gate(request: Request) -> None:
    """404 unless the request is internal on every axis."""
    h = request.headers
    if h.get("cf-connecting-ip") or h.get("cf-ray"):
        raise HTTPException(status_code=404)
    if not _is_internal_ip(real_client_ip(request)):
        raise HTTPException(status_code=404)
    if not _host_internal(h.get("host") or ""):
        raise HTTPException(status_code=404)
    origin = h.get("origin")
    if request.method == "POST" and origin and origin != "null":
        if not _host_internal(urlsplit(origin).netloc):
            raise HTTPException(status_code=404)


def _groups(db) -> list[dict]:
    from .main import _ensure_submissions_table

    _ensure_submissions_table(db)
    rows = db.execute(
        "SELECT id, kind, url, url_norm, payload_json, status, contact, created_at, reviewed_at, review_reason "
        "FROM submissions ORDER BY id"
    ).fetchall()
    by: dict[str, dict] = {}
    for r in rows:
        key = r["url_norm"] or sr.normalize_url(r["url"])
        g = by.setdefault(key, {"url_norm": key, "rows": []})
        g["rows"].append(r)
    out = []
    for key, g in by.items():
        rs = g["rows"]
        last = rs[-1]
        for pref in (sr.STATUS_APPROVED, sr.STATUS_PENDING, sr.STATUS_PR_OPENED):
            if any(r["status"] == pref for r in rs):
                status = pref
                break
        else:
            status = last["status"]
        try:
            meta = json.loads(last["payload_json"] or "{}")
        except ValueError:
            meta = {}
        out.append({
            "url_norm": key,
            "url": last["url"],
            "count": len(rs),
            "kind": last["kind"],
            "name": str(meta.get("name") or "").strip()[:120],
            "first": rs[0]["created_at"],
            "last": last["created_at"],
            "status": status,
            "contacts": sorted({r["contact"] for r in rs if r["contact"]})[:3],
            "reason": next((r["review_reason"] for r in reversed(rs) if r["review_reason"]), ""),
        })
    out.sort(key=lambda g: (g["last"] or "", g["url_norm"]), reverse=True)
    return out


def _e(v) -> str:
    return html.escape(str(v if v is not None else ""), quote=True)


def _safe_href(url: str) -> str:
    return url if url.lower().startswith(("http://", "https://")) else ""


def render(groups: list[dict], status: str, kind: str, notice: str = "") -> str:
    counts: dict[str, int] = {}
    for g in groups:
        counts[g["status"]] = counts.get(g["status"], 0) + 1
    shown = [g for g in groups if (not status or g["status"] == status) and (not kind or g["kind"] == kind)]

    def link(label, st, kd):
        q = urlencode({k: v for k, v in (("status", st), ("kind", kd)) if v})
        return f'<a href="/review/submissions{"?" + q if q else ""}">{_e(label)}</a>'

    nav = " | ".join(
        [link(f"all ({len(groups)})", "", kind)]
        + [link(f"{s} ({counts.get(s, 0)})", s, kind) for s in _STATUSES if counts.get(s)]
    )
    knav = " | ".join([link("any kind", status, "")] + [link(k, status, k) for k in _KINDS])
    body = []
    for g in shown:
        href = _safe_href(g["url"])
        u = f'<a href="{_e(href)}" rel="noreferrer noopener" target="_blank">{_e(g["url"])}</a>' if href else _e(g["url"])
        buttons = ""
        if g["status"] == sr.STATUS_PENDING:
            hidden = f'<input type="hidden" name="url_norm" value="{_e(g["url_norm"])}">'
            buttons = (
                f'<form method="post" action="/review/submissions/approve" style="display:inline">{hidden}'
                f'<input type="hidden" name="status" value="{_e(status)}"><input type="hidden" name="kind" value="{_e(kind)}">'
                '<input name="reason" maxlength="200" placeholder="reason (optional)" size="18"> '
                '<button>approve</button></form> '
                f'<form method="post" action="/review/submissions/reject" style="display:inline">{hidden}'
                f'<input type="hidden" name="status" value="{_e(status)}"><input type="hidden" name="kind" value="{_e(kind)}">'
                '<input name="reason" maxlength="200" placeholder="reason (optional)" size="18"> '
                '<button>reject (spam)</button></form>'
            )
        body.append(
            "<tr>"
            f"<td>{_e(g['status'])}</td><td>{_e(g['kind'])}</td><td>{_e(g['name'])}</td><td>{u}</td>"
            f"<td>{g['count']}</td><td>{_e(g['first'])}</td><td>{_e(g['last'])}</td>"
            f"<td>{_e(', '.join(g['contacts']))}</td><td>{_e(g['reason'])}</td><td>{buttons}</td></tr>"
        )
    return (
        '<!doctype html><html><head><meta charset="utf-8"><meta name="robots" content="noindex,nofollow">'
        "<title>botmarket submissions (private)</title>"
        "<style>body{font:14px system-ui;margin:1.5rem}table{border-collapse:collapse;width:100%}"
        "td,th{border-bottom:1px solid #ccc;padding:4px 8px;text-align:left;vertical-align:top;word-break:break-all}"
        "button{cursor:pointer}</style></head><body>"
        "<h1>Submissions (private, tailnet only)</h1>"
        f"<p>{len(groups)} unique URLs. <b>{counts.get(sr.STATUS_PENDING, 0)} pending review.</b> Status: {nav}</p><p>Kind: {knav}</p>"
        f"<p><b>{_e(notice)}</b></p>"
        f"<p>Showing {len(shown)}. Approve publishes one row on /v1/community; reject marks all rows of the URL as spam.</p>"
        "<table><tr><th>status</th><th>kind</th><th>name</th><th>url</th><th>count</th><th>first seen</th>"
        "<th>last seen</th><th>contact</th><th>reason</th><th></th></tr>" + "".join(body) + "</table></body></html>"
    )


@router.get("/review/submissions", response_class=HTMLResponse)
async def review_list(request: Request, status: str = "", kind: str = "", done: str = ""):
    review_gate(request)
    db = get_db()
    try:
        groups = _groups(db)
    finally:
        db.close()
    notice = {"approve": "Approved.", "reject": "Rejected as spam."}.get(done, "")
    return HTMLResponse(
        render(groups, status, kind, notice),
        headers={"Cache-Control": "no-store", "X-Robots-Tag": "noindex"},
    )


def clean_reason(raw: str) -> str:
    """One line, no control characters, max 200 chars."""
    return " ".join("".join(ch if ch.isprintable() else " " for ch in (raw or "")).split())[:200]


def _apply(url_norm: str, action: str, reason: str = "") -> int:
    from . import main as main_mod

    reason = clean_reason(reason)
    suffix = f": {reason}" if reason else ""
    db = get_db()
    try:
        main_mod._ensure_submissions_table(db)
        db.execute("BEGIN IMMEDIATE")
        ph = ",".join("?" * len(_OPEN))
        rows = db.execute(
            f"SELECT id FROM submissions WHERE url_norm=? AND status IN ({ph}) ORDER BY id", (url_norm, *_OPEN)
        ).fetchall()
        ids = [r["id"] for r in rows]
        if not ids:
            db.rollback()
            return 0
        if action == "approve":
            db.execute(
                "UPDATE submissions SET status=?, reviewed_at=datetime('now'), review_reason=? WHERE id=?",
                (sr.STATUS_APPROVED, "approved in review page" + suffix, ids[0]),
            )
            rest = ids[1:]
            if rest:
                db.execute(
                    f"UPDATE submissions SET status=?, reviewed_at=datetime('now'), review_reason=? "
                    f"WHERE id IN ({','.join('?' * len(rest))})",
                    (sr.STATUS_DUPLICATE, "same URL approved in review page" + suffix, *rest),
                )
        else:
            db.execute(
                f"UPDATE submissions SET status=?, reviewed_at=datetime('now'), review_reason=? "
                f"WHERE id IN ({','.join('?' * len(ids))})",
                (sr.STATUS_SPAM, "rejected in review page" + suffix, *ids),
            )
        db.commit()
    finally:
        db.close()
    main_mod._COMMUNITY_CACHE.clear()
    return len(ids)


async def _act(request: Request, action: str):
    review_gate(request)
    form = parse_qs((await request.body()).decode("utf-8", "replace"))
    url_norm = (form.get("url_norm") or [""])[0]
    if not url_norm:
        raise HTTPException(status_code=400, detail="url_norm required")
    _apply(url_norm, action, (form.get("reason") or [""])[0])
    q = urlencode({k: (form.get(k) or [""])[0] for k in ("status", "kind") if (form.get(k) or [""])[0]} | {"done": action})
    return RedirectResponse(f"/review/submissions?{q}", status_code=303)


@router.post("/review/submissions/approve")
async def review_approve(request: Request):
    return await _act(request, "approve")


@router.post("/review/submissions/reject")
async def review_reject(request: Request):
    return await _act(request, "reject")
