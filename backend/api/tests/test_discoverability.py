"""Discoverability: per-page head (api/spa_head.py + serve-spa.py), sitemap lastmod, llms.txt.

No external network: the API that serve-spa asks for metadata is a local stub.
"""

from __future__ import annotations

import json
import re
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

import api.db
from api import main as api_main
from api import spa_head

PAGE = (
    '<!doctype html><html><head><title>BotMarket — AI agents, MCPs, protocols</title>'
    '<meta name="description" content="Open marketplace for AI agents." />'
    "</head><body></body></html>"
)


@pytest.fixture(autouse=True)
def _fresh():
    spa_head.clear_cache()
    yield
    spa_head.clear_cache()


def fetcher(status=200, body=None, calls=None):
    def f(url, timeout):
        if calls is not None:
            calls.append(url)
        return status, (json.dumps(body).encode() if body is not None else None)
    return f


# ---------- detail_route ----------

@pytest.mark.parametrize("path,expected", [
    ("/skill/2d-games", ("skill", "2d-games")), ("/mcp/io.github.x-y", ("mcp", "io.github.x-y")),
    ("/agent/a", ("agent", "a")), ("/skill/2d-games/", ("skill", "2d-games")),
])
def test_detail_routes(path, expected):
    assert spa_head.detail_route(path) == expected


@pytest.mark.parametrize("path", ["/", "/skills", "/skill", "/skill/", "/skill/../etc", "/skill/a b",
                                  "/skill/a/b", "/skill/-x", "/skill/" + "x" * 130, "/protocol/x", "/skill/%2e%2e"])
def test_non_routes_and_invalid_slugs(path):
    assert spa_head.detail_route(path) is None


# ---------- render ----------

def test_static_page_gets_self_canonical_and_og_from_its_own_head():
    status, out = spa_head.render(PAGE, "/", "http://api")
    assert status == 200
    assert '<link rel="canonical" href="https://botmarket.bot/" />' in out
    assert 'property="og:title" content="BotMarket — AI agents, MCPs, protocols"' in out
    assert 'property="og:description" content="Open marketplace for AI agents."' in out
    assert 'property="og:image" content="https://botmarket.bot/og.png"' in out
    assert 'property="og:type" content="website"' in out
    _, out2 = spa_head.render(PAGE, "/about?x=1", "http://api")
    assert 'href="https://botmarket.bot/about"' in out2  # query string dropped


def test_detail_page_is_enriched_from_the_api():
    meta = {"name": "2D Games", "description": "Sprites & tilemaps",
            "install": {"origin_url": "https://github.com/o/r/blob/HEAD/a/SKILL.md"}}
    status, out = spa_head.render(PAGE, "/skill/2d-games", "http://api", fetcher(200, meta))
    assert status == 200
    assert "<title>2D Games — BotMarket</title>" in out
    assert '<meta name="description" content="Sprites &amp; tilemaps" />' in out
    assert '<link rel="canonical" href="https://botmarket.bot/skill/2d-games" />' in out
    ld = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', out, re.S).group(1))
    assert ld["@type"] == "SoftwareSourceCode" and ld["name"] == "2D Games"
    assert ld["url"] == "https://botmarket.bot/skill/2d-games"
    assert ld["codeRepository"].startswith("https://github.com/")
    assert out.count("<title>") == 1 and out.count('name="description"') == 1  # replaced, not duplicated


def test_hostile_metadata_cannot_break_out_of_the_head():
    meta = {"name": '"><script>alert(1)</script>', "description": '</script><img src=x onerror=alert(1)>"',
            "install": {"origin_url": "javascript:alert(1)"}}
    _, out = spa_head.render(PAGE, "/skill/x", "http://api", fetcher(200, meta))
    head = out.split("</head>")[0]
    # the only script tag in the head is our JSON-LD, and it is closed exactly once
    assert head.count("<script") == 1 and head.count("</script>") == 1
    assert "<img" not in head and "<script>alert" not in head
    ld = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', out, re.S).group(1))
    assert "codeRepository" not in ld  # non-github origin is dropped


def test_mcp_and_agent_use_application_schema():
    for kind in ("mcp", "agent"):
        _, out = spa_head.render(PAGE, f"/{kind}/x", "http://api", fetcher(200, {"name": "N", "description": "d"}))
        ld = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', out, re.S).group(1))
        assert ld["@type"] == "SoftwareApplication" and ld["applicationCategory"] == "DeveloperApplication"


def test_unknown_slug_is_a_404_noindex_without_canonical():
    status, out = spa_head.render(PAGE, "/skill/nope", "http://api", fetcher(404))
    assert status == 404
    assert 'name="robots" content="noindex"' in out
    assert 'rel="canonical"' not in out and "ld+json" not in out


def test_api_down_serves_the_generic_page_with_a_truthful_canonical_and_never_caches_the_failure(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(spa_head.time, "monotonic", lambda: now[0])
    calls: list[str] = []
    status, out = spa_head.render(PAGE, "/skill/x", "http://api", fetcher(0, None, calls))
    assert status == 200
    assert 'href="https://botmarket.bot/skill/x"' in out and "<title>BotMarket" in out
    assert "ld+json" not in out  # nothing invented
    now[0] += spa_head.BREAKER_SECONDS + 1  # breaker window over: the failure was not cached, it asks again
    spa_head.render(PAGE, "/skill/x", "http://api", fetcher(0, None, calls))
    assert len(calls) == 2


def test_ok_and_missing_answers_are_cached():
    calls: list[str] = []
    f = fetcher(200, {"name": "N"}, calls)
    spa_head.render(PAGE, "/skill/a", "http://api", f)
    spa_head.render(PAGE, "/skill/a", "http://api", f)
    assert len(calls) == 1
    calls2: list[str] = []
    g = fetcher(404, None, calls2)
    spa_head.render(PAGE, "/skill/b", "http://api", g)
    spa_head.render(PAGE, "/skill/b", "http://api", g)
    assert len(calls2) == 1


def test_garbage_json_is_treated_as_an_error():
    f = lambda url, t: (200, b"not json")  # noqa: E731
    status, out = spa_head.render(PAGE, "/skill/x", "http://api", f)
    assert status == 200 and "ld+json" not in out


# ---------- the SPA must not depend on the API being healthy ----------

def test_a_failed_lookup_opens_the_breaker_and_stops_calling_the_api(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(spa_head.time, "monotonic", lambda: now[0])
    calls: list[str] = []
    for slug in ("a", "b", "c"):
        spa_head.lookup("skill", slug, "http://api", fetcher(0, None, calls))
    assert len(calls) == 1  # first failure tripped it; b and c never reached the API
    now[0] += spa_head.BREAKER_SECONDS + 1
    spa_head.lookup("skill", "d", "http://api", fetcher(200, {"name": "N"}, calls))
    assert len(calls) == 2  # it closes again after the window


def test_5xx_and_429_also_trip_the_breaker_but_404_does_not(monkeypatch):
    calls: list[str] = []
    spa_head.lookup("skill", "gone", "http://api", fetcher(404, None, calls))
    spa_head.lookup("skill", "other", "http://api", fetcher(404, None, calls))
    assert len(calls) == 2  # a clean 404 is an answer, not a failure
    spa_head.clear_cache()
    for status in (500, 429):
        spa_head.clear_cache()
        spa_head.lookup("skill", "x", "http://api", fetcher(status, None, calls))
        before = len(calls)
        assert spa_head.lookup("skill", "y", "http://api", fetcher(200, {"name": "N"}, calls)) == ("error", None)
        assert len(calls) == before, status


def test_inflight_lookups_are_capped_so_a_flood_cannot_pile_up(monkeypatch):
    gate = threading.Event()
    entered = []

    def slow(url, timeout):
        entered.append(url)
        gate.wait(5)
        return 200, json.dumps({"name": "N"}).encode()

    results = []
    threads = [threading.Thread(target=lambda i=i: results.append(spa_head.lookup("skill", f"s{i}", "http://api", slow)))
               for i in range(spa_head.MAX_INFLIGHT + 6)]
    for t in threads:
        t.start()
    deadline = time.time() + 3
    while len(entered) < spa_head.MAX_INFLIGHT and time.time() < deadline:
        time.sleep(0.01)
    time.sleep(0.2)
    assert len(entered) == spa_head.MAX_INFLIGHT  # the rest were refused, not queued
    gate.set()
    for t in threads:
        t.join(5)
    assert sum(1 for r in results if r == ("error", None)) == 6


# ---------- sitemap + llms.txt through the real app ----------

def _seed(rows):
    con = sqlite3.connect(api.db.DB_PATH)
    for slug, stars, created in rows:
        con.execute("INSERT INTO skills(name,description,tags,url,source,stars,slug,created_at) VALUES (?,?,?,?,?,?,?,?)",
                    (slug, "d", "", "https://github.com/o/r", "github", stars, slug, created))
    con.commit()
    con.close()


def _locs(xml_text):
    ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    root = ET.fromstring(xml_text)
    return [(u.find("s:loc", ns).text, (u.find("s:lastmod", ns).text if u.find("s:lastmod", ns) is not None else None))
            for u in root.findall("s:url", ns)]


def test_lastmod_is_only_present_where_it_is_true(client):
    _seed([("alpha", 9, "2026-10-30 10:00:00")])
    entries = dict(_locs(client.get("/sitemap.xml").text))
    for loc, lastmod in entries.items():
        assert lastmod is None or re.fullmatch(r"\d{4}-\d{2}-\d{2}", lastmod), (loc, lastmod)
    assert entries["https://botmarket.bot/skill/alpha"] == "2026-10-30"      # the row's own date
    newest = max(v for v in entries.values() if v)
    assert entries["https://botmarket.bot/skills"] == newest >= "2026-10-30"  # catalog page: newest change anywhere
    for static in ("/about", "/developers", "/submit", "/quests"):                   # no date of their own
        assert entries["https://botmarket.bot" + static] is None, static
    assert any(v for v in entries.values())  # the file still carries real dates


def test_sitemap_lists_only_the_best_skills_up_to_the_cap(client, monkeypatch):
    monkeypatch.setattr(api_main, "SITEMAP_SKILLS_LIMIT", 2)
    _seed([("low", 1, "2026-10-01"), ("top", 99, "2026-10-02"), ("mid", 50, "2026-10-03"), ("zero", 0, "2026-10-04")])
    skills = [l for l, _ in _locs(client.get("/sitemap.xml").text) if "/skill/" in l]
    assert skills == ["https://botmarket.bot/skill/top", "https://botmarket.bot/skill/mid"]


def test_sitemap_skips_skills_without_a_slug_and_stays_valid_xml(client):
    con = sqlite3.connect(api.db.DB_PATH)
    con.execute("INSERT INTO skills(name, slug) VALUES ('no slug', NULL)")
    con.execute("INSERT INTO skills(name, slug) VALUES ('empty', '')")
    con.commit()
    con.close()
    _seed([("a&b", 5, "2026-10-05")])
    locs = [l for l, _ in _locs(client.get("/sitemap.xml").text)]  # parses => & was escaped
    assert "https://botmarket.bot/skill/a&b" in locs
    assert not any(l.endswith("/skill/") for l in locs)


def test_llms_txt_has_no_placeholders_and_points_at_real_examples(client):
    _seed([("popular", 77, "2026-10-05")])
    txt = client.get("/llms.txt").text
    assert "<slug" not in txt
    assert "/v1/skill/popular" in txt and "/v1/skill/popular/preview" in txt
    assert "Skills listed: " in txt
    assert "does\nnot host them" in txt or "does not host them" in txt.replace("\n", " ")


# ---------- serve-spa.py end to end ----------

BACKEND = Path(__file__).resolve().parents[2]


class _Stub(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        if self.path == "/v1/skill/good":
            body = json.dumps({"name": "Good Skill", "description": "does good",
                               "install": {"origin_url": "https://github.com/o/r"}}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/v1/skill/boom":
            self.send_response(500)
            self.end_headers()
        elif self.path == "/v1/skill/slow":
            time.sleep(1.5)
            self.send_response(404)
            self.end_headers()
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, *a):  # noqa: D401
        pass


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture()
def spa(tmp_path):
    root = tmp_path / "build"
    (root / "_app").mkdir(parents=True)
    for name in ("index.html", "200.html", "about.html"):
        (root / name).write_text(PAGE.replace("</body>", f"<!-- {name} --></body>"), encoding="utf-8")
    (root / "_app" / "x.js").write_text("console.log(1)")
    api_srv = ThreadingHTTPServer(("127.0.0.1", 0), _Stub)
    threading.Thread(target=api_srv.serve_forever, daemon=True).start()
    port = _free_port()
    proc = subprocess.Popen(
        [sys.executable, str(BACKEND / "serve-spa.py"), str(port), str(root)],
        env={"BOTMARKET_SPA_HOST": "127.0.0.1", "BOTMARKET_API_BASE": f"http://127.0.0.1:{api_srv.server_address[1]}",
             "PATH": "/usr/bin:/bin"},
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    base = f"http://127.0.0.1:{port}"
    for _ in range(50):
        try:
            urllib.request.urlopen(base + "/about", timeout=0.5)
            break
        except Exception:
            time.sleep(0.1)
    yield base
    proc.terminate()
    proc.wait(timeout=5)
    api_srv.shutdown()


def _get(url, method="GET"):
    req = urllib.request.Request(url, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read().decode(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(), e.headers


def test_serve_spa_enriches_known_pages_and_detail_routes(spa):
    s, body, h = _get(spa + "/")
    assert s == 200 and 'rel="canonical" href="https://botmarket.bot/"' in body and "<!-- index.html -->" in body
    assert h["Content-Type"].startswith("text/html")
    s, body, _ = _get(spa + "/about")
    assert 'href="https://botmarket.bot/about"' in body
    s, body, _ = _get(spa + "/skill/good")
    assert s == 200 and "<title>Good Skill — BotMarket</title>" in body and "<!-- 200.html -->" in body
    assert 'rel="canonical" href="https://botmarket.bot/skill/good"' in body


def test_serve_spa_statuses_for_missing_and_failing_api(spa):
    s, body, _ = _get(spa + "/skill/ghost")
    assert s == 404 and "noindex" in body  # clean 404 from the API -> no soft-404
    s, body, _ = _get(spa + "/skill/boom")
    assert s == 200 and "<title>BotMarket" in body  # API error -> generic page, not a 404


def test_serve_spa_leaves_everything_else_untouched(spa):
    # The shell still loads, so a person gets the site's own 404; the status tells a bot the truth.
    s, body, _ = _get(spa + "/some/unknown/route")
    assert s == 404 and "<!-- 200.html -->" in body and "canonical" not in body
    s, body, _ = _get(spa + "/quest/some-quest")
    assert s == 200 and "<!-- 200.html -->" in body
    s, body, h = _get(spa + "/_app/x.js")
    assert s == 200 and body == "console.log(1)"
    s, body, _ = _get(spa + "/skill/..%2f..%2fetc%2fpasswd")
    assert "canonical" not in body
    s, body, h = _get(spa + "/skill/good", "HEAD")
    assert s == 200 and body == "" and int(h["Content-Length"]) > 100


def test_a_slow_api_lookup_never_stalls_static_pages_for_other_visitors(spa):
    slow = threading.Thread(target=lambda: _get(spa + "/skill/slow"))
    slow.start()
    time.sleep(0.3)  # the slow lookup is now in flight
    t0 = time.time()
    s, body, _ = _get(spa + "/about")
    elapsed = time.time() - t0
    slow.join(5)
    assert s == 200 and 'rel="canonical"' in body
    assert elapsed < 1.0, f"static page waited {elapsed:.2f}s behind the slow lookup"


def test_sitemap_sql_helpers_only_accept_allowlisted_tables():
    con = sqlite3.connect(":memory:")
    with pytest.raises(ValueError):
        api_main._date_col(con, "skills; DROP TABLE skills")
    with pytest.raises(ValueError):
        api_main._date_col(con, "agents) UNION SELECT 1 --")
    with pytest.raises(KeyError):
        api_main._ROWS_SQL[("skills; DROP TABLE x", "created_at")]
