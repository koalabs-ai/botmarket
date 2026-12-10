"""scripts/qualify_submissions.py: read-only report by default, --apply writes."""

from __future__ import annotations

import hashlib
import sqlite3

from api.scripts import qualify_submissions as q


def _make_db(path):
    db = sqlite3.connect(path)
    db.execute(
        "CREATE TABLE submissions(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, "
        "url TEXT NOT NULL, payload_json TEXT, status TEXT NOT NULL DEFAULT 'pending_review', "
        "contact TEXT, ip_address TEXT, created_at TEXT DEFAULT (datetime('now')))"
    )
    db.execute("CREATE TABLE x402_services(url TEXT)")
    db.execute("INSERT INTO x402_services VALUES ('https://listed.example.com/')")
    rows = [("service", "https://hm.example/.well-known/x402-service.json", None, "2026-11-01 10:00:00")]
    rows += [("service", "https://hm.example/.well-known/x402-service.json", None, f"2026-11-{d:02d} 10:00:00")
             for d in range(2, 8)]
    rows += [("service", f"https://spam{i}.example", "x@bulk.example", "2026-11-17 10:00:00")
             for i in range(11)]
    rows += [("agent", "https://agent.example.com", "dev@agent.example.com", "2026-11-03 09:00:00"),
             ("mcp", "https://listed.example.com", None, "2026-11-04 09:00:00")]
    db.executemany("INSERT INTO submissions(kind, url, contact, created_at) VALUES (?,?,?,?)", rows)
    db.execute("UPDATE submissions SET status='approved' WHERE url='https://agent.example.com'")
    db.commit()
    db.close()


def _sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def test_report_is_read_only_and_counts(tmp_path):
    path = tmp_path / "q.db"
    _make_db(path)
    before = _sha(path)
    out = tmp_path / "report.md"
    assert q.main(["--db", str(path), "--out", str(out), "--recipients"]) == 0
    assert _sha(path) == before
    text = out.read_text()
    assert "- Rows: 20 - unique normalised URLs: 14" in text
    assert "- **duplicate**: 6" in text
    assert "- **bulk-sender**: 11" in text
    assert "- **likely-genuine**: 3" in text
    assert "contact:bulk.example" in text
    # Genuine table: kind, URL, contact yes/no, first seen, in catalog.
    assert "| service | https://hm.example/.well-known/x402-service.json | no | 2026-11-01 | no |" in text
    assert "| mcp | https://listed.example.com | no | 2026-11-04 | yes |" in text
    assert "dev@agent.example.com: #" in text
    assert "x@bulk.example" not in text.split("## Notification recipients")[1]


def test_apply_writes_only_pending_duplicate_and_bulk(tmp_path):
    path = tmp_path / "q.db"
    _make_db(path)
    assert q.main(["--db", str(path), "--out", str(tmp_path / "r.md"), "--apply"]) == 0
    db = sqlite3.connect(path)
    counts = dict(db.execute("SELECT status, COUNT(*) FROM submissions GROUP BY status").fetchall())
    # the mcp row for a catalog URL is now a duplicate too (pre-screen rule)
    assert counts == {"duplicate": 7, "spam": 11, "pending_review": 1, "approved": 1}
    reason = db.execute("SELECT review_reason FROM submissions WHERE status='spam' LIMIT 1").fetchone()[0]
    assert reason.startswith("qualify_submissions: sender filed 11 different sites")
    assert db.execute("SELECT COUNT(*) FROM submissions WHERE status='pending_review' "
                      "AND reviewed_at IS NOT NULL").fetchone()[0] == 0
    db.close()
    # Idempotent: a second run changes nothing.
    q.main(["--db", str(path), "--out", str(tmp_path / "r2.md"), "--apply"])
    db = sqlite3.connect(path)
    assert dict(db.execute("SELECT status, COUNT(*) FROM submissions GROUP BY status").fetchall()) == counts
    db.close()


def _prescreen_db(path):
    _make_db(path)
    db = sqlite3.connect(path)
    db.execute("UPDATE submissions SET status='approved' WHERE url LIKE '%hm.example%' AND id=1")
    db.execute("INSERT INTO submissions(kind,url,contact,created_at) VALUES "
               "('agent','https://dead.example.com/agent','a@d.example','2026-11-10 10:00:00'),"
               "('agent','https://dead2.example.com/','b@d.example','2026-11-10 10:00:00'),"
               "('agent','https://alive.example.com/x','c@d.example','2026-11-10 10:00:00')")
    db.commit()
    db.close()


def test_known_duplicates_catalog_and_approved(tmp_path):
    path = tmp_path / "p.db"
    _prescreen_db(path)
    db = q._open(str(path), write=False)
    rows = q.load_rows(db)
    classes = q.sr.classify(rows)
    extra = q.known_duplicates(rows, classes, q.catalog_urls(db), q.approved_norms(db))
    db.close()
    reasons = {r for _, _, r in extra}
    assert any("already in the catalog" in r for r in reasons)
    assert all(s == "duplicate" for _, s, _ in extra)


def test_dead_links_need_two_failures_and_apply_marks_rejected(tmp_path):
    path = tmp_path / "p.db"
    _prescreen_db(path)
    calls = {}

    def fake(url):
        calls[url] = calls.get(url, 0) + 1
        if "dead.example" in url:
            return "dead"
        if "flaky" in url:
            return "dead" if calls[url] == 1 else "alive"
        return "alive"

    assert q.dead_links(["https://dead.example.com/a", "https://flaky.example/b", "https://ok.example/"],
                        check=fake, sleep=lambda _s: None) == {"https://dead.example.com/a"}
    assert calls["https://flaky.example/b"] == 2 and calls["https://ok.example/"] == 1

    db = q._open(str(path), write=False)
    rows = q.load_rows(db)
    classes = q.sr.classify(rows)
    dec = q.link_decisions(rows, classes, set(), check_fn=lambda u: "dead" if "dead.example.com" in u else "alive")
    db.close()
    assert [d[1:] for d in dec] == [("rejected", "dead link")]
    # dry-run writes nothing; apply writes only the rule's rows and never approves
    before = _sha(path)
    q.main(["--db", str(path), "--out", str(tmp_path / "r.md")])
    assert _sha(path) == before
    db = q._open(str(path), write=True)
    done = q.apply_statuses(db, classes, dec)
    assert done["rejected"] == 1 and done["approved"] == 0
    row = db.execute("SELECT status, review_reason FROM submissions WHERE url='https://dead.example.com/agent'").fetchone()
    assert tuple(row) == ("rejected", "dead link")
    db.close()


def test_check_link_root_404_is_alive(monkeypatch):
    import httpx
    from api import netguard

    class T(httpx.BaseTransport):
        def handle_request(self, request):
            return httpx.Response(404)

    monkeypatch.setattr(netguard, "PublicOnlySyncTransport", lambda: T())
    assert q.check_link("https://x.example/") == "alive"
    assert q.check_link("https://x.example/agent") == "dead"


def test_known_duplicate_of_approved_url(tmp_path):
    path = tmp_path / "a.db"
    _make_db(path)
    db = sqlite3.connect(path)
    # an approved row for a URL whose only pending row is a later, different-case submission
    db.execute("INSERT INTO submissions(kind,url,created_at,status) VALUES ('agent','https://appr.example.com/a','2026-10-01 10:00:00','approved')")
    db.execute("INSERT INTO submissions(kind,url,created_at) VALUES ('agent','https://appr.example.com/a/','2026-11-20 10:00:00')")
    db.commit()
    db.close()
    db = q._open(str(path), write=False)
    rows = q.load_rows(db)
    extra = q.known_duplicates(rows, q.sr.classify(rows), set(), q.approved_norms(db))
    db.close()
    # classify already treats the later row as a plain duplicate of the approved one; none is double-written
    assert len({d[0] for d in extra}) == len(extra)


def test_check_links_apply_end_to_end(tmp_path, monkeypatch):
    path = tmp_path / "e.db"
    _prescreen_db(path)
    monkeypatch.setattr(q, "check_link", lambda u: "dead" if "dead.example.com" in u else "alive")
    monkeypatch.setattr(q.time, "sleep", lambda _s: None)
    before = _sha(path)
    q.main(["--db", str(path), "--out", str(tmp_path / "r.md"), "--check-links"])
    assert _sha(path) == before  # dry-run with --check-links still writes nothing
    q.main(["--db", str(path), "--out", str(tmp_path / "r.md"), "--check-links", "--apply"])
    db = sqlite3.connect(path)
    counts = dict(db.execute("SELECT status, COUNT(*) FROM submissions GROUP BY status").fetchall())
    assert counts["rejected"] == 1 and counts["approved"] == 2  # only the dead one; nobody newly approved
    assert db.execute("SELECT COUNT(*) FROM submissions WHERE url LIKE '%alive.example.com%' AND status='pending_review'").fetchone()[0] == 1
    db.close()


def test_check_link_dns_failure_is_dead(monkeypatch):
    from api import netguard

    monkeypatch.setattr(netguard, "resolve_public_ips_sync", lambda *a: ([], "url host does not resolve"))
    assert q.check_link("https://nope.invalid/") == "dead"
    monkeypatch.setattr(netguard, "resolve_public_ips_sync", lambda *a: ([], "url host is not public"))
    assert q.check_link("https://10.0.0.1/x") == "unknown"
