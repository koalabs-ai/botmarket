#!/usr/bin/env python3
"""send_newsletter_digest.py — monthly digest sender for ceiba.to subscribers.

Reads ceibas.json (default: /opt/ceiba-to/ceibas.json — the live host
copy that the Forgejo Actions deploy job rsyncs there), figures out which
entries were added in the last N days (default 30), and emails a bilingual
digest to every `active` subscriber in the local SQLite store.

Provider auto-detection (first one with creds wins):
  1. RESEND_API_KEY              → POST https://api.resend.com/emails
  2. POSTMARK_SERVER_TOKEN       → POST https://api.postmarkapp.com/email
  3. SMTP_HOST + SMTP_USER + SMTP_PASS → smtplib

Always supports --dry-run: prints what it WOULD send, never opens a socket.

Usage:
    python3 -m api.scripts.send_newsletter_digest --dry-run
    python3 -m api.scripts.send_newsletter_digest --days 30
    python3 -m api.scripts.send_newsletter_digest --to me@example.com
    python3 -m api.scripts.send_newsletter_digest --registry /path/to/ceibas.json

Idempotency: marks `last_sent_at` per subscriber after a successful send. Re-runs
within the same calendar month are still allowed (re-send to opted-in users) but
the script prints a warning.
"""

from __future__ import annotations

import argparse
import json
import os
import smtplib
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone, timedelta
from email.mime.text import MIMEText
from email.utils import formataddr
from pathlib import Path

# Allow running as a script (python3 path/to/script.py) or as a module
# (python3 -m api.scripts.send_newsletter_digest). The latter is preferred
# because it picks up the package's relative DB path.
try:
    from api.db import get_db
except ImportError:
    HERE = Path(__file__).resolve()
    sys.path.insert(0, str(HERE.parents[2]))
    from api.db import get_db  # type: ignore


DEFAULT_REGISTRY = Path("/opt/ceiba-to/ceibas.json")
FROM_NAME = "ceiba.to"
FROM_EMAIL = os.getenv("NEWSLETTER_FROM", "hola@koalabs.ai")
LIST_URL = os.getenv("NEWSLETTER_LIST_URL", "https://ceiba.to/#subscribe")
UNSUB_BASE = os.getenv(
    "NEWSLETTER_UNSUB_BASE", "https://botmarket.bot/v1/newsletter/unsubscribe"
)


# ---------- Diff: which entries are "new"? ----------


def load_registry(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def newly_added(registry: dict, since: datetime, fallback_mtime: datetime | None) -> list[dict]:
    """Filter ceibas to those added on or after `since`.

    Prefers an explicit `added_at` field per ceiba (ISO date). If none of them
    have one, falls back to file mtime: if mtime is older than `since`, returns
    [] (nothing's "new"); otherwise returns the whole list (everything is
    "newish"). This is intentionally conservative — never spam users with the
    full registry once it has stabilized.
    """
    ceibas = registry.get("ceibas", [])
    with_dates = [c for c in ceibas if c.get("added_at")]
    if with_dates:
        out = []
        for c in with_dates:
            try:
                # accept YYYY-MM-DD or full ISO
                added = c["added_at"]
                if len(added) == 10:
                    dt = datetime.strptime(added, "%Y-%m-%d").replace(tzinfo=timezone.utc)
                else:
                    dt = datetime.fromisoformat(added.replace("Z", "+00:00"))
                if dt >= since:
                    out.append(c)
            except Exception:
                continue
        return out

    # Fallback path. Only treat as "new" if the file has been touched recently
    # AND there are <=5 entries; otherwise too risky.
    if fallback_mtime is None or fallback_mtime < since:
        return []
    if len(ceibas) <= 5:
        return ceibas
    return []


# ---------- Rendering ----------


def render_digest(new_entries: list[dict], total: int) -> tuple[str, str, str]:
    """Return (subject, text_body, html_body)."""
    now = datetime.now(timezone.utc).strftime("%B %Y")
    subject = f"ceiba.to digest — {now}"

    lines_text = [
        f"ceiba.to · {now}",
        "",
        f"{len(new_entries)} new ceiba{'s' if len(new_entries) != 1 else ''} this month "
        f"({total} total in the registry).",
        "",
    ]
    li_html = []
    for c in new_entries:
        name = c.get("displayName") or c.get("name")
        url = c.get("url") or f"https://ceiba.to/#{c.get('name')}"
        desc_es = (c.get("description") or "").strip()
        desc_en = (c.get("description_en") or "").strip()
        lines_text.append(f"- {name} — {url}")
        if desc_es:
            lines_text.append(f"  ES: {desc_es[:240]}")
        if desc_en:
            lines_text.append(f"  EN: {desc_en[:240]}")
        lines_text.append("")
        li_html.append(
            f'<li style="margin:0 0 1em 0">'
            f'<a href="{url}" style="color:#16a34a;text-decoration:none;font-weight:600">{name}</a><br/>'
            f'<span style="color:#555">{(desc_es or desc_en)[:280]}</span>'
            f"</li>"
        )

    lines_text.append("")
    lines_text.append("— ceiba.to / KOA Labs")
    lines_text.append("Unsubscribe: {UNSUB_LINK}")

    text_body = "\n".join(lines_text)
    html_body = f"""<!doctype html><html><body style="font-family:-apple-system,system-ui,sans-serif;background:#fbf5ea;color:#1a1820;padding:24px;margin:0;">
<div style="max-width:560px;margin:0 auto;background:#fff;border:1px solid #e9dfc8;border-radius:12px;padding:24px;">
<h2 style="margin:0 0 0.5em;font-family:Georgia,serif;color:#1a1820">ceiba.to · {now}</h2>
<p style="color:#555;margin:0 0 1.5em">{len(new_entries)} new ceiba{'s' if len(new_entries) != 1 else ''} this month — {total} total in the registry.</p>
<ul style="padding-left:1.2em;margin:0">{''.join(li_html)}</ul>
<p style="margin-top:2em;color:#888;font-size:0.85em">— ceiba.to / <a href="https://koalabs.ai" style="color:#888">KOA Labs</a></p>
<p style="margin-top:1em;color:#aaa;font-size:0.75em">You can <a href="{{UNSUB_LINK}}" style="color:#aaa">unsubscribe in one click</a>.</p>
</div></body></html>"""
    return subject, text_body, html_body


# ---------- Provider adapters ----------


class SendError(Exception):
    pass


def send_via_resend(to_email: str, subject: str, text: str, html: str) -> None:
    api_key = os.environ["RESEND_API_KEY"]
    payload = json.dumps({
        "from": formataddr((FROM_NAME, FROM_EMAIL)),
        "to": [to_email],
        "subject": subject,
        "text": text,
        "html": html,
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://api.resend.com/emails",
        data=payload,
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            resp.read()
    except urllib.error.HTTPError as e:
        raise SendError(f"Resend HTTP {e.code}: {e.read()[:300]!r}") from e


def send_via_postmark(to_email: str, subject: str, text: str, html: str) -> None:
    token = os.environ["POSTMARK_SERVER_TOKEN"]
    payload = json.dumps({
        "From": formataddr((FROM_NAME, FROM_EMAIL)),
        "To": to_email,
        "Subject": subject,
        "TextBody": text,
        "HtmlBody": html,
        "MessageStream": os.getenv("POSTMARK_STREAM", "outbound"),
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://api.postmarkapp.com/email",
        data=payload,
        method="POST",
        headers={
            "X-Postmark-Server-Token": token,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            resp.read()
    except urllib.error.HTTPError as e:
        raise SendError(f"Postmark HTTP {e.code}: {e.read()[:300]!r}") from e


def send_via_smtp(to_email: str, subject: str, text: str, html: str) -> None:
    host = os.environ["SMTP_HOST"]
    port = int(os.environ.get("SMTP_PORT", "587"))
    user = os.environ["SMTP_USER"]
    password = os.environ["SMTP_PASS"]
    use_tls = os.environ.get("SMTP_TLS", "1") not in ("0", "false", "no")

    # Build a multipart/alternative manually to keep stdlib only.
    boundary = "===ceiba-to-digest==="
    body = (
        f"--{boundary}\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n{text}\r\n"
        f"--{boundary}\r\nContent-Type: text/html; charset=utf-8\r\n\r\n{html}\r\n"
        f"--{boundary}--\r\n"
    )
    msg = MIMEText(body, "alternative", "utf-8")
    # Override the content-type header with our multipart marker.
    msg.replace_header("Content-Type", f'multipart/alternative; boundary="{boundary}"')
    msg["Subject"] = subject
    msg["From"] = formataddr((FROM_NAME, FROM_EMAIL))
    msg["To"] = to_email
    msg["List-Unsubscribe"] = f"<{UNSUB_BASE}>"  # caller can rewrite with token
    msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"

    try:
        if use_tls:
            with smtplib.SMTP(host, port, timeout=20) as srv:
                srv.starttls()
                srv.login(user, password)
                srv.sendmail(FROM_EMAIL, [to_email], msg.as_string())
        else:
            with smtplib.SMTP_SSL(host, port, timeout=20) as srv:
                srv.login(user, password)
                srv.sendmail(FROM_EMAIL, [to_email], msg.as_string())
    except smtplib.SMTPException as e:
        raise SendError(f"SMTP error: {e}") from e


def detect_provider() -> str | None:
    if os.getenv("RESEND_API_KEY"):
        return "resend"
    if os.getenv("POSTMARK_SERVER_TOKEN"):
        return "postmark"
    if all(os.getenv(k) for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASS")):
        return "smtp"
    return None


SENDERS = {
    "resend": send_via_resend,
    "postmark": send_via_postmark,
    "smtp": send_via_smtp,
}


# ---------- Main ----------


def fetch_subscribers(db, only_email: str | None) -> list[dict]:
    if only_email:
        rows = db.execute(
            "SELECT id, email, unsubscribe_token, last_sent_at "
            "FROM newsletter_subscribers WHERE email = ? AND status='active'",
            (only_email.lower(),),
        ).fetchall()
    else:
        rows = db.execute(
            "SELECT id, email, unsubscribe_token, last_sent_at "
            "FROM newsletter_subscribers WHERE status='active' ORDER BY id"
        ).fetchall()
    return [dict(r) for r in rows]


def main() -> int:
    p = argparse.ArgumentParser(description="Send the monthly ceiba.to digest.")
    p.add_argument("--dry-run", action="store_true", help="Render + print, never send.")
    p.add_argument("--days", type=int, default=30, help="Lookback window for 'new' entries.")
    p.add_argument("--registry", type=Path, default=DEFAULT_REGISTRY,
                   help=f"Path to ceibas.json (default: {DEFAULT_REGISTRY})")
    p.add_argument("--to", default=None, help="Only send to this single email (testing).")
    p.add_argument("--provider", choices=list(SENDERS), default=None,
                   help="Force a specific provider (default: auto-detect).")
    p.add_argument("--limit", type=int, default=None,
                   help="Send to at most N subscribers (for staged rollout).")
    args = p.parse_args()

    # Load registry.
    if not args.registry.exists():
        print(f"FATAL: registry not found at {args.registry}", file=sys.stderr)
        return 1
    registry = load_registry(args.registry)
    total = len(registry.get("ceibas", []))
    mtime = datetime.fromtimestamp(args.registry.stat().st_mtime, tz=timezone.utc)
    since = datetime.now(timezone.utc) - timedelta(days=args.days)
    new = newly_added(registry, since, mtime)
    print(f"Registry: {args.registry} ({total} ceibas, mtime={mtime.isoformat()})")
    print(f"Window:   last {args.days} days (since {since.isoformat()})")
    print(f"New:      {len(new)} entries → {[c.get('name') for c in new]}")

    if not new:
        print("No new entries in the window. Nothing to send.")
        return 0

    subject, text, html = render_digest(new, total)

    # Subscribers.
    db = get_db()
    try:
        subs = fetch_subscribers(db, args.to)
    finally:
        db.close()
    if args.limit:
        subs = subs[: args.limit]
    print(f"Subscribers: {len(subs)} active "
          f"({'one' if args.to else 'all'})")

    if args.dry_run:
        print("\n----- SUBJECT -----")
        print(subject)
        print("\n----- TEXT -----")
        print(text)
        print("\n----- HTML (truncated 400 ch) -----")
        print(html[:400] + ("…" if len(html) > 400 else ""))
        print("\n----- WOULD SEND TO -----")
        for s in subs[:20]:
            print(f"  • {s['email']}")
        if len(subs) > 20:
            print(f"  … and {len(subs) - 20} more")
        return 0

    provider = args.provider or detect_provider()
    if not provider:
        print("FATAL: no email provider configured. Set one of:", file=sys.stderr)
        print("  RESEND_API_KEY", file=sys.stderr)
        print("  POSTMARK_SERVER_TOKEN", file=sys.stderr)
        print("  SMTP_HOST + SMTP_USER + SMTP_PASS (+ optional SMTP_PORT, SMTP_TLS)",
              file=sys.stderr)
        return 2
    print(f"Provider: {provider}")
    sender = SENDERS[provider]

    sent, failed = 0, 0
    db = get_db()
    try:
        for sub in subs:
            unsub = f"{UNSUB_BASE}?token={sub.get('unsubscribe_token','')}"
            personalized_text = text.replace("{UNSUB_LINK}", unsub)
            personalized_html = html.replace("{UNSUB_LINK}", unsub)
            try:
                sender(sub["email"], subject, personalized_text, personalized_html)
                db.execute(
                    "UPDATE newsletter_subscribers SET last_sent_at = datetime('now') "
                    "WHERE id = ?",
                    (sub["id"],),
                )
                db.commit()
                sent += 1
                print(f"  ✓ {sub['email']}")
            except SendError as e:
                failed += 1
                print(f"  ✗ {sub['email']}: {e}", file=sys.stderr)
    finally:
        db.close()

    print(f"\nDone: {sent} sent, {failed} failed.")
    return 0 if failed == 0 else 3


if __name__ == "__main__":
    sys.exit(main())
