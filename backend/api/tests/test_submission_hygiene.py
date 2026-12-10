"""Submission hygiene (18-nov-2026): URL normalisation, dedupe, per-sender cap,
x402 evidence for kind=service, the classifier, and /v1/community."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from datetime import datetime, timezone

import httpx
import pytest

import api.db
import api.main as main_mod
from api import registry_pr, submission_review as sr


# ---------- normalize_url / site_key ----------


@pytest.mark.parametrize("a,b", [
    ("https://Example.com/", "https://example.com"),
    ("http://www.example.com", "https://example.com"),
    ("https://example.com:443/x/", "https://example.com/x"),
    ("https://example.com/x#frag", "https://example.com/x"),
    ("https://example.com/x?utm_source=a&b=2&a=1", "https://example.com/x?a=1&b=2"),
    ("example.com/x", "https://example.com/x"),
])
def test_normalize_url_equivalences(a, b):
    assert sr.normalize_url(a) == sr.normalize_url(b)


def test_normalize_url_keeps_meaningful_differences():
    assert sr.normalize_url("https://a.com/x") != sr.normalize_url("https://a.com/y")
    assert sr.normalize_url("https://a.com:8443/") != sr.normalize_url("https://a.com/")
    assert sr.normalize_url("https://a.com/?reference=1") != sr.normalize_url("https://a.com/")


@pytest.mark.parametrize("host,key", [
    ("foo.restockalarm.workers.dev", "restockalarm.workers.dev"),
    ("agentdiet-1.us-central1.run.app", "us-central1.run.app"),
    ("shop.lordevo.com", "lordevo.com"),
    ("api.example.co.uk", "example.co.uk"),
    ("stayboba.com", "stayboba.com"),
])
def test_site_key(host, key):
    assert sr.site_key(host) == key


# ---------- classify ----------


def _row(i, url, contact=None, day="2026-11-10", kind="service", status="pending_review"):
    return {"id": i, "kind": kind, "url": url, "contact": contact,
            "created_at": f"{day} 12:{i % 60:02d}:00", "status": status}


def test_classify_duplicate_bulk_and_genuine():
    rows = [_row(1, "https://humanmirror.fr/.well-known/x402-service.json")]
    rows += [_row(100 + i, "https://humanmirror.fr/.well-known/x402-service.json",
                  day=f"2026-11-{10 + i:02d}") for i in range(5)]
    # Link spam: one contact, 12 unrelated sites.
    rows += [_row(200 + i, f"https://site{i}.com", contact="x@spam.example") for i in range(12)]
    # Genuine project: one contact, 15 services on ONE site key the same day.
    rows += [_row(300 + i, f"https://svc{i}-123.us-central1.run.app", contact="dev@example.com")
             for i in range(15)]
    # Burst from one site without contact: 25 product pages in a day.
    rows += [_row(400 + i, f"https://p{i}.burst.workers.dev") for i in range(25)]
    out = {c["id"]: c for c in sr.classify(rows)}
    assert out[1]["class"] == sr.GENUINE
    assert all(out[100 + i]["class"] == sr.DUPLICATE for i in range(5))
    assert "#1" in out[100]["reason"]
    assert all(out[200 + i]["class"] == sr.BULK for i in range(12))
    assert "12 different sites" in out[200]["reason"]
    assert all(out[300 + i]["class"] == sr.GENUINE for i in range(15))
    assert all(out[400 + i]["class"] == sr.BULK for i in range(25))


def test_daily_unique_genuine_counts_first_seen_only():
    rows = [
        _row(1, "https://a.com", day="2026-11-17"),
        _row(2, "https://a.com/", day="2026-11-18"),  # duplicate
        _row(3, "https://b.com", day="2026-11-18"),
        _row(4, "https://c.com", day="2026-11-18", status="spam"),  # rejected by a human
    ]
    now = datetime(2026, 11, 18, 20, tzinfo=timezone.utc)
    daily = sr.daily_unique_genuine(rows, 3, now=now)
    assert daily == [
        {"date": "2026-11-16", "count": 0},
        {"date": "2026-11-17", "count": 1},
        {"date": "2026-11-18", "count": 1},
    ]


# ---------- kind=service evidence ----------


def _mock(monkeypatch, routes):
    def handler(request: httpx.Request) -> httpx.Response:
        key = str(request.url)
        if key in routes:
            status, body, headers = routes[key]
            if isinstance(body, (dict, list)):
                return httpx.Response(status, json=body, headers=headers)
            return httpx.Response(status, text=body, headers=headers)
        return httpx.Response(404, text="not found")

    monkeypatch.setattr(registry_pr, "PublicOnlyTransport",
                        lambda: httpx.MockTransport(handler))


def _validate(url, **fields):
    fields.setdefault("price", "0.01")
    return asyncio.run(registry_pr.validate_service_submission(url, fields))


def test_service_well_known_x402_service_json_is_accepted(monkeypatch):
    url = "https://humanmirror.fr/.well-known/x402-service.json"
    _mock(monkeypatch, {url: (200, {"name": "HumanMirror", "x402": {"network": "base"}}, {})})
    preview, errors = _validate(url, price="0.001")
    assert errors == []
    assert "x402" in preview["x402_evidence"]


def test_service_402_with_payment_required_header_is_accepted(monkeypatch):
    url = "https://api.example.com/v1/data"
    _mock(monkeypatch, {url: (402, "", {"PAYMENT-REQUIRED": "eyJ4NDAy..."})})
    preview, errors = _validate(url)
    assert errors == []
    assert "402" in preview["x402_evidence"]


def test_service_402_with_accepts_body_is_accepted(monkeypatch):
    url = "https://api.example.com/v1/data"
    body = {"x402Version": 1, "accepts": [{"scheme": "exact", "payTo": "0xabc"}]}
    _mock(monkeypatch, {url: (402, body, {})})
    _, errors = _validate(url)
    assert errors == []


def test_service_html_root_falls_back_to_origin_discovery(monkeypatch):
    _mock(monkeypatch, {
        "https://shop.example.com": (200, "<html>shop</html>", {"content-type": "text/html"}),
        "https://shop.example.com/.well-known/x402": (200, {"version": 1, "resources": ["https://shop.example.com/api/x"]}, {}),
    })
    preview, errors = _validate("https://shop.example.com")
    assert errors == []
    assert "/.well-known/x402" in preview["x402_evidence"]


def test_service_plain_html_site_is_rejected(monkeypatch):
    # The Nov-2026 link-spam shape: a reachable marketing page, nothing x402.
    _mock(monkeypatch, {
        "https://homebuildbudget.com": (200, "<html>cost calculator</html>", {"content-type": "text/html"}),
    })
    preview, errors = _validate("https://homebuildbudget.com", price="1")
    assert preview is None
    assert any("no x402 evidence" in e for e in errors)


def test_service_html_mentioning_x402_is_not_enough(monkeypatch):
    _mock(monkeypatch, {
        "https://blog.example.com": (200, "<html>we love x402 and payTo</html>", {"content-type": "text/html"}),
    })
    _, errors = _validate("https://blog.example.com")
    assert any("no x402 evidence" in e for e in errors)


def test_service_json_linking_to_x402_url_only_is_not_enough(monkeypatch):
    url = "https://example.com/manifest.json"
    _mock(monkeypatch, {url: (200, {"name": "x", "start_url": "https://x402.example.com/"}, {})})
    _, errors = _validate(url)
    assert any("no x402 evidence" in e for e in errors)


@pytest.mark.parametrize("price", ["0", "0.0", "$0", "free", "0 USDC", "", "abc"])
def test_service_zero_or_missing_price_rejected_before_any_fetch(monkeypatch, price):
    def boom():
        raise AssertionError("must not fetch")
    monkeypatch.setattr(registry_pr, "PublicOnlyTransport", boom)
    preview, errors = asyncio.run(
        registry_pr.validate_service_submission("https://a.com", {"price": price}))
    assert preview is None and errors


@pytest.mark.parametrize("price", ["0.001", "19", "$0.01 per call", "from 0.001 USDC", "dynamic: spot +20%"])
def test_service_real_world_prices_pass(price):
    assert registry_pr.price_error(price) is None


def test_service_unreachable_reports_reason(monkeypatch):
    _mock(monkeypatch, {})
    _, errors = _validate("https://gone.example.com/api")
    assert any("404" in e for e in errors)


# ---------- /v1/submit dedupe + cap ----------


@pytest.fixture()
def fake_validators(monkeypatch):
    async def ok_service(url, fields):
        return {"name": "svc", "slug": "svc", "url": url, "price": "0.01"}, []

    async def ok_agent(url):
        return {"name": "agent", "slug": "agent", "url": url}, []

    monkeypatch.setattr(registry_pr, "validate_service_submission", ok_service)
    monkeypatch.setattr(registry_pr, "validate_agent_submission", ok_agent)
    monkeypatch.setattr(registry_pr, "is_enabled", lambda: False)


def _rows():
    db = sqlite3.connect(api.db.DB_PATH)
    try:
        return db.execute("SELECT id, url, url_norm, status FROM submissions ORDER BY id").fetchall()
    finally:
        db.close()


def test_submit_same_url_returns_existing(client, fake_validators):
    r1 = client.post("/v1/submit", json={"kind": "service", "url": "https://a.example.com/x402", "price": "1"})
    assert r1.status_code == 200 and r1.json()["status"] == "queued"
    sid = r1.json()["submission_id"]
    # Same URL in another spelling, even as another kind.
    r2 = client.post("/v1/submit", json={"kind": "agent", "url": "http://www.A.example.com/x402/"})
    assert r2.status_code == 200
    body = r2.json()
    assert body["status"] == "already_submitted"
    assert body["submission_id"] == sid
    assert body["review_status"] == "pending_review"
    assert len(_rows()) == 1
    assert _rows()[0][2] == "https://a.example.com/x402"


def test_submit_dedupe_skips_validation(client, monkeypatch, fake_validators):
    client.post("/v1/submit", json={"kind": "service", "url": "https://b.example.com", "price": "1"})

    async def boom(url, fields):
        raise AssertionError("duplicate must not be re-fetched")

    monkeypatch.setattr(registry_pr, "validate_service_submission", boom)
    r = client.post("/v1/submit", json={"kind": "service", "url": "https://b.example.com/", "price": "1"})
    assert r.json()["status"] == "already_submitted"


def test_submit_daily_cap_per_contact(client, monkeypatch, fake_validators):
    monkeypatch.setattr(main_mod, "SUBMIT_DAILY_CAP", 3)
    for i in range(3):
        r = client.post("/v1/submit", json={"kind": "service", "url": f"https://s{i}.example.com",
                                             "price": "1", "contact": "Bulk@Spam.example"})
        assert r.status_code == 200, r.text
    r = client.post("/v1/submit", json={"kind": "service", "url": "https://s9.example.com",
                                         "price": "1", "contact": "bulk@spam.example"})
    assert r.status_code == 429
    assert "daily submission limit" in r.json()["detail"]
    # A duplicate from a capped sender still gets the friendly 200.
    r = client.post("/v1/submit", json={"kind": "service", "url": "https://s0.example.com",
                                         "price": "1", "contact": "bulk@spam.example"})
    assert r.status_code == 200 and r.json()["status"] == "already_submitted"


def test_submit_cap_ignores_proxy_addresses(client, monkeypatch, fake_validators):
    # Rows stored before the real-IP fix carry the proxy address; they must not
    # make every new visitor share one cap.
    monkeypatch.setattr(main_mod, "SUBMIT_DAILY_CAP", 2)
    db = sqlite3.connect(api.db.DB_PATH)
    try:
        main_mod._ensure_submissions_table(db)
        for i in range(5):
            db.execute("INSERT INTO submissions(kind, url, url_norm, status, ip_address) "
                       "VALUES ('service', ?, ?, 'pending_review', '100.64.1.1')",
                       (f"https://old{i}.com", f"https://old{i}.com"))
        db.commit()
    finally:
        db.close()
    assert main_mod._sender_count_24h(sqlite3.connect(api.db.DB_PATH), "100.64.1.1", "") == (0, 0)


def test_submit_queued_message_mentions_review(client, fake_validators):
    r = client.post("/v1/submit", json={"kind": "service", "url": "https://c.example.com", "price": "1"})
    assert "reviewed" in r.json()["message"]


def test_submit_cap_holds_against_a_concurrent_burst(client, monkeypatch):
    """The cheap pre-check passes, then other requests from the same contact
    land while validation is in flight: the reservation transaction must still
    enforce the cap and no PR may be opened for the loser."""
    monkeypatch.setattr(main_mod, "SUBMIT_DAILY_CAP", 2)
    opened = []

    async def slow_validate(url, fields):
        db = sqlite3.connect(api.db.DB_PATH)
        try:
            for i in range(2):  # the "concurrent" requests, already stored
                db.execute("INSERT INTO submissions(kind, url, url_norm, status, contact) "
                           "VALUES ('service', ?, ?, 'pending_review', 'burst@x.example')",
                           (f"https://race{i}.com", f"https://race{i}.com"))
            db.commit()
        finally:
            db.close()
        return {"name": "svc", "slug": "svc", "url": url, "price": "1"}, []

    async def fake_pr(kind, preview, url, contact):
        opened.append(url)
        return "http://forgejo/pr/1", None

    monkeypatch.setattr(registry_pr, "validate_service_submission", slow_validate)
    monkeypatch.setattr(registry_pr, "is_enabled", lambda: True)
    monkeypatch.setattr(registry_pr, "open_submission_pr", fake_pr)
    r = client.post("/v1/submit", json={"kind": "service", "url": "https://late.example.com",
                                         "price": "1", "contact": "burst@x.example"})
    assert r.status_code == 429
    assert opened == []
    assert len(_rows()) == 2


def test_submit_pr_path_records_row_and_status(client, monkeypatch, fake_validators):
    async def fake_pr(kind, preview, url, contact):
        return "http://forgejo/pr/7", None

    monkeypatch.setattr(registry_pr, "is_enabled", lambda: True)
    monkeypatch.setattr(registry_pr, "open_submission_pr", fake_pr)
    r = client.post("/v1/submit", json={"kind": "service", "url": "https://pr.example.com", "price": "1"})
    assert r.json()["status"] == "pr_opened"
    rows = _rows()
    assert len(rows) == 1 and rows[0][3] == sr.STATUS_PR_OPENED
    db = sqlite3.connect(api.db.DB_PATH)
    assert "pr/7" in db.execute("SELECT payload_json FROM submissions").fetchone()[0]
    db.close()
    # Second request for the same URL: duplicate, no second PR.
    r2 = client.post("/v1/submit", json={"kind": "service", "url": "https://pr.example.com/", "price": "1"})
    assert r2.json()["status"] == "already_submitted"


def test_submit_pr_failure_leaves_row_queued(client, monkeypatch, fake_validators):
    async def bad_pr(kind, preview, url, contact):
        return None, "forgejo down"

    monkeypatch.setattr(registry_pr, "is_enabled", lambda: True)
    monkeypatch.setattr(registry_pr, "open_submission_pr", bad_pr)
    r = client.post("/v1/submit", json={"kind": "service", "url": "https://q.example.com", "price": "1"})
    assert r.json()["status"] == "queued" and "forgejo down" in r.json()["message"]
    assert _rows()[0][3] == "pending_review"


def test_migration_on_legacy_table_keeps_rows_and_is_restart_safe(tmp_path):
    db = sqlite3.connect(tmp_path / "legacy.db")
    db.execute("CREATE TABLE submissions(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, "
               "url TEXT NOT NULL, payload_json TEXT, status TEXT NOT NULL DEFAULT 'pending_review', "
               "contact TEXT, ip_address TEXT, created_at TEXT DEFAULT (datetime('now')))")
    db.executemany("INSERT INTO submissions(kind, url, contact) VALUES ('mcp', ?, ?)",
                   [("https://a.com/", "a@x"), ("http://www.b.com", None)])
    db.commit()
    for _ in range(3):  # three "restarts"
        main_mod._ensure_submissions_table(db)
    rows = db.execute("SELECT url, contact, url_norm FROM submissions ORDER BY id").fetchall()
    assert rows == [("https://a.com/", "a@x", "https://a.com"), ("http://www.b.com", None, "https://b.com")]
    cols = {r[1] for r in db.execute("PRAGMA table_info(submissions)")}
    assert {"url_norm", "review_reason", "reviewed_at"} <= cols
    db.close()


def test_startup_backfills_url_norm(tmp_path):
    db_path = tmp_path / "old.db"
    db = sqlite3.connect(db_path)
    db.execute("CREATE TABLE submissions(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, "
               "url TEXT NOT NULL, payload_json TEXT, status TEXT NOT NULL DEFAULT 'pending_review', "
               "contact TEXT, ip_address TEXT, created_at TEXT DEFAULT (datetime('now')))")
    db.execute("INSERT INTO submissions(kind, url) VALUES ('mcp', 'https://WWW.X.com/')")
    db.commit()
    main_mod._ensure_submissions_table(db)
    main_mod._ensure_submissions_table(db)  # idempotent
    assert db.execute("SELECT url_norm FROM submissions").fetchone()[0] == "https://x.com"
    db.close()


# ---------- /v1/community ----------


def _seed_submissions(rows):
    db = sqlite3.connect(api.db.DB_PATH)
    try:
        main_mod._ensure_submissions_table(db)
        for r in rows:
            db.execute(
                "INSERT INTO submissions(kind, url, url_norm, payload_json, status, contact, created_at, reviewed_at) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (r["kind"], r["url"], sr.normalize_url(r["url"]), json.dumps(r.get("payload", {})),
                 r.get("status", "pending_review"), r.get("contact"), r["created_at"], r.get("reviewed_at")),
            )
        db.commit()
    finally:
        db.close()
    main_mod._COMMUNITY_CACHE.clear()


def test_community_counts_unique_genuine_and_shows_only_approved(client):
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    rows = [
        {"kind": "service", "url": "https://approved.example.com", "status": "approved",
         "payload": {"name": "Approved Svc", "description": "does x"},
         "created_at": f"{today} 01:00:00", "reviewed_at": f"{today} 02:00:00"},
        {"kind": "mcp", "url": "https://pending-secret.example.com", "created_at": f"{today} 03:00:00"},
    ]
    rows += [{"kind": "service", "url": "https://approved.example.com/", "created_at": f"{today} 04:00:00"}
             for _ in range(5)]
    rows += [{"kind": "service", "url": f"https://spam{i}.example", "contact": "x@spam.example",
              "created_at": f"{today} 05:00:00"} for i in range(12)]
    _seed_submissions(rows)

    r = client.get("/v1/community?days=7")
    assert r.status_code == 200
    body = r.json()
    assert len(body["daily"]) == 7
    assert body["daily"][-1] == {"date": today, "count": 2}  # approved + pending genuine, not dupes/spam
    assert body["total"] == 2
    assert [e["name"] for e in body["recent"]] == ["Approved Svc"]
    assert body["recent"][0]["approved_at"] == f"{today} 02:00:00"
    text = r.text
    assert "pending-secret" not in text and "spam0" not in text
    assert "contact" not in text


def _community_fixture_rows(today):
    """One row per class: approved, pending, rejected, a bulk sender and a
    repeat of an approved URL. Only the approved + pending-genuine rows may
    reach the chart; only the approved row may reach the recent list."""
    rows = [
        {"kind": "service", "url": "https://approved.example.com", "status": "approved",
         "payload": {"name": "Approved Svc"}, "contact": "real@person.example",
         "created_at": f"{today} 01:00:00", "reviewed_at": f"{today} 02:00:00"},
        {"kind": "mcp", "url": "https://pending-only.example.com", "status": "pending_review",
         "payload": {"name": "Pending Svc"}, "contact": "p@person.example", "created_at": f"{today} 03:00:00"},
        {"kind": "mcp", "url": "https://rejected-one.example.com", "status": "rejected",
         "payload": {"name": "Rejected Svc"}, "contact": "r@person.example",
         "created_at": f"{today} 03:30:00", "reviewed_at": f"{today} 04:00:00"},
    ]
    rows += [{"kind": "service", "url": f"https://bulksite{i}.com", "status": "pending_review",
              "payload": {"name": f"Bulk {i}"}, "contact": "mass@bulk.example",
              "created_at": f"{today} 05:00:00"} for i in range(12)]
    return rows


def test_community_chart_excludes_rejected_and_bulk(client):
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    _seed_submissions(_community_fixture_rows(today))
    body = client.get("/v1/community?days=7").json()
    # approved (1) + pending genuine (1); rejected row and 12 bulk rows are out.
    assert body["daily"][-1] == {"date": today, "count": 2}
    assert body["total"] == 2


def test_community_recent_lists_only_approved(client):
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    _seed_submissions(_community_fixture_rows(today))
    r = client.get("/v1/community?days=7")
    body = r.json()
    assert [e["name"] for e in body["recent"]] == ["Approved Svc"]
    for leaked in ("pending-only", "Pending Svc", "rejected-one", "Rejected Svc", "bulk0", "Bulk 0", "mass@bulk"):
        assert leaked not in r.text


def test_community_bulk_sender_rows_never_reach_chart_or_recent(client):
    """A bulk sender's rows never inflate the chart, whatever the day mix."""
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    rows = [{"kind": "service", "url": f"https://bsite{i}.com", "contact": "m@bulk.example",
             "created_at": f"{today} 06:00:00"} for i in range(30)]
    _seed_submissions(rows)
    body = client.get("/v1/community?days=7").json()
    assert body["total"] == 0 and body["recent"] == []


def test_community_rejected_status_excluded_for_every_rejected_label(client):
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    rows = [{"kind": "service", "url": f"https://rej{i}.example.com", "status": st,
             "created_at": f"{today} 07:00:00", "reviewed_at": f"{today} 08:00:00"}
            for i, st in enumerate(sorted(sr.REJECTED_STATUSES))]
    _seed_submissions(rows)
    body = client.get("/v1/community?days=7").json()
    assert body["total"] == 0 and body["recent"] == []


def test_community_empty_queue(client):
    main_mod._COMMUNITY_CACHE.clear()
    body = client.get("/v1/community?days=7").json()
    assert body["total"] == 0 and body["recent"] == []
    assert len(body["daily"]) == 7


def test_community_rejects_bad_days(client):
    assert client.get("/v1/community?days=1").status_code == 422
