"""Private submissions review page: internal-only gate, grouping, approve/reject."""

from __future__ import annotations

import sqlite3

import pytest
from fastapi.testclient import TestClient

import api.db
import api.main as main_mod
from api import submission_review as sr


def _seed(rows):
    db = sqlite3.connect(api.db.DB_PATH)
    try:
        main_mod._ensure_submissions_table(db)
        for kind, url, status, contact, ts in rows:
            db.execute(
                "INSERT INTO submissions(kind,url,url_norm,payload_json,status,contact,created_at) VALUES (?,?,?,?,?,?,?)",
                (kind, url, sr.normalize_url(url), '{"name": "Svc <b>"}', status, contact, ts),
            )
        db.commit()
    finally:
        db.close()


def _statuses():
    db = sqlite3.connect(api.db.DB_PATH)
    try:
        return [r[0] for r in db.execute("SELECT status FROM submissions ORDER BY id")]
    finally:
        db.close()


@pytest.fixture()
def seeded(client):
    _seed([
        ("service", "https://a.example.com/x", "pending_review", "secret@mail.example", "2026-11-01 10:00:00"),
        ("service", "https://www.a.example.com/x/", "pending_review", "secret@mail.example", "2026-11-03 10:00:00"),
        ("agent", "https://b.example.com", "pending_review", None, "2026-11-02 10:00:00"),
        ("mcp", "https://c.example.com", "approved", None, "2026-11-04 10:00:00"),
    ])
    main_mod._COMMUNITY_CACHE.clear()
    return client


def _tail(app_client_ip="100.64.1.1", host="100.64.1.1:8251"):
    return TestClient(main_mod.app, client=(app_client_ip, 5000), headers={"host": host})


def test_tailnet_lists_unique_urls_newest_first_with_contact(seeded):
    c = _tail()
    r = c.get("/review/submissions")
    assert r.status_code == 200
    t = r.text
    assert "3 unique URLs" in t
    assert t.index("c.example.com") < t.index("a.example.com") < t.index("b.example.com")
    assert "secret@mail.example" in t
    assert "Svc &lt;b&gt;" in t and "Svc <b>" not in t
    assert "<td>2</td>" in t  # a.example.com submitted twice


def test_filters(seeded):
    c = _tail()
    t = c.get("/review/submissions?status=approved").text
    assert "c.example.com" in t and "b.example.com" not in t
    t = c.get("/review/submissions?kind=agent").text
    assert "b.example.com" in t and "c.example.com" not in t


@pytest.mark.parametrize("ip,host,extra", [
    ("203.0.113.9", "botmarket.bot", {}),                         # public client + public host
    ("100.64.1.1", "botmarket.bot", {}),                       # via the Caddy/vmfwd peer, public Host
    ("100.64.1.1", "botmarket.bot", {"x-forwarded-for": "203.0.113.9"}),
    ("100.64.1.1", "100.64.1.1:8251", {"cf-connecting-ip": "203.0.113.9"}),
    ("203.0.113.9", "100.64.1.1:8251", {}),                       # spoofed Host from a public peer
])
def test_public_gets_404_on_page_and_posts(seeded, ip, host, extra):
    c = TestClient(main_mod.app, client=(ip, 5000), headers={"host": host, **extra})
    assert c.get("/review/submissions").status_code == 404
    for path in ("approve", "reject"):
        r = c.post(f"/review/submissions/{path}", content="url_norm=https%3A%2F%2Fa.example.com%2Fx",
                   headers={"content-type": "application/x-www-form-urlencoded"}, follow_redirects=False)
        assert r.status_code == 404
    assert _statuses() == ["pending_review", "pending_review", "pending_review", "approved"]


def test_testclient_default_is_404(seeded):
    assert seeded.get("/review/submissions").status_code == 404


def test_approve_publishes_one_row_and_dupes_the_rest(seeded):
    c = _tail()
    r = c.post("/review/submissions/approve", content="url_norm=https%3A%2F%2Fa.example.com%2Fx",
               headers={"content-type": "application/x-www-form-urlencoded"}, follow_redirects=False)
    assert r.status_code == 303
    assert _statuses() == ["approved", "duplicate", "pending_review", "approved"]
    recent = seeded.get("/v1/community?days=7").json()["recent"]
    assert sorted(e["url"] for e in recent) == ["https://a.example.com/x", "https://c.example.com"]
    assert "secret@mail" not in seeded.get("/v1/community").text


def test_reject_marks_all_open_rows_spam_and_never_touches_approved(seeded):
    c = _tail()
    h = {"content-type": "application/x-www-form-urlencoded"}
    c.post("/review/submissions/reject", content="url_norm=https%3A%2F%2Fa.example.com%2Fx", headers=h)
    c.post("/review/submissions/reject", content="url_norm=https%3A%2F%2Fc.example.com", headers=h)
    assert _statuses() == ["spam", "spam", "pending_review", "approved"]


def test_reason_is_stored_shown_and_pending_count(seeded):
    c = _tail()
    assert "2 pending review" in c.get("/review/submissions").text
    assert 'name="reason"' in c.get("/review/submissions").text
    r = c.post("/review/submissions/reject", content="url_norm=https%3A%2F%2Fb.example.com&reason=looks+like+%3Cb%3Eads%3C%2Fb%3E",
               headers={"content-type": "application/x-www-form-urlencoded"}, follow_redirects=False)
    assert r.status_code == 303
    t = c.get("/review/submissions?status=spam").text
    assert "rejected in review page: looks like &lt;b&gt;ads&lt;/b&gt;" in t
    assert "1 pending review" in c.get("/review/submissions").text
    c.post("/review/submissions/approve", content="url_norm=https%3A%2F%2Fa.example.com%2Fx",
           headers={"content-type": "application/x-www-form-urlencoded"}, follow_redirects=False)
    t = c.get("/review/submissions?status=approved").text
    assert "approved in review page" in t
