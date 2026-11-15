"""Tests for the Phase F1-F5 endpoint surface (health, rankings, skills,
service detail, generalized submit) + a regression on /v1/agents?health=.
"""

from __future__ import annotations

import api.db
import api.registry_pr as registry_pr


# ---------- Swagger un-shadow (T-5.1) ----------


def test_swagger_at_docs_api(client):
    r = client.get("/docs-api")
    assert r.status_code == 200
    assert "swagger" in r.text.lower()


def test_openapi_still_served(client):
    r = client.get("/openapi.json")
    assert r.status_code == 200
    assert "/v1/submit" in r.json()["paths"]


def test_default_docs_path_not_owned_by_api(client):
    # /docs belongs to the SPA in prod; the API must not claim it.
    assert client.get("/docs").status_code == 404


# ---------- /v1/categories (T-1.1 facetas) ----------


def test_categories_endpoint(client):
    r = client.get("/v1/categories")
    assert r.status_code == 200
    body = r.json()
    assert isinstance(body, list)
    # Every category in the table is present, even with zero counts.
    assert len(body) == 5
    for cat in body:
        assert set(cat) == {"slug", "entity_type", "counts"}
        assert set(cat["counts"]) == {"mcps", "agents", "tools"}
        assert all(isinstance(v, int) for v in cat["counts"].values())
    by_slug = {c["slug"]: c for c in body}
    assert by_slug["research"]["entity_type"] == "all"
    assert by_slug["research"]["counts"] == {"mcps": 0, "agents": 1, "tools": 0}
    assert by_slug["database"]["entity_type"] == "mcp"
    assert by_slug["database"]["counts"] == {"mcps": 1, "agents": 0, "tools": 0}
    assert by_slug["empty-cat"]["counts"] == {"mcps": 0, "agents": 0, "tools": 0}
    # Ordered by total count DESC.
    totals = [sum(c["counts"].values()) for c in body]
    assert totals == sorted(totals, reverse=True)


def test_agents_protocol_normalized_on_startup(client):
    # Startup migration lowercases agents.protocol (seed sets beta to 'A2A').
    import sqlite3

    db = sqlite3.connect(api.db.DB_PATH)
    try:
        rows = db.execute("SELECT slug, protocol FROM agents").fetchall()
    finally:
        db.close()
    assert dict(rows)["beta-agent"] == "a2a"
    assert all(p == p.lower() for _, p in rows)


# ---------- /v1/health/summary ----------


def test_health_summary_fields_and_counts(client):
    r = client.get("/v1/health/summary")
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {
        "agents_total",
        "up",
        "down",
        "stale",
        "avg_latency_ms",
        "p50_latency_ms",
        "last_check_at",
    }
    # Seed: agent 1 fresh+up (120ms), agent 2 stale (never probed).
    assert body["agents_total"] == 2
    assert body["up"] == 1
    assert body["down"] == 0
    assert body["stale"] == 1
    assert body["up"] + body["down"] + body["stale"] == body["agents_total"]
    assert body["avg_latency_ms"] == 120
    assert body["p50_latency_ms"] == 120
    assert body["last_check_at"] is not None


# ---------- /v1/rankings ----------


def test_rankings_lists_and_mcp_order(client):
    r = client.get("/v1/rankings")
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"top_mcps", "top_agents", "top_frameworks"}
    mcps = body["top_mcps"]
    assert [m["slug"] for m in mcps] == ["postgres-mcp", "filesystem-mcp"]
    assert [m["stars"] for m in mcps] == sorted(
        [m["stars"] for m in mcps], reverse=True
    )
    assert [f["slug"] for f in body["top_frameworks"]] == ["langgraph"]
    # Healthy agent ranks above the stale one.
    assert body["top_agents"][0]["slug"] == "alpha-agent"


# ---------- /v1/skills ----------


def test_skills_returns_seeded_skill(client):
    r = client.get("/v1/skills")
    assert r.status_code == 200
    skills = r.json()
    assert len(skills) == 1
    assert skills[0]["name"] == "web-scraping"
    assert skills[0]["agent_slug"] == "alpha-agent"
    # koa-cli reads the SKILL.md from here, so the list must carry it.
    assert skills[0]["url"].endswith("/SKILL.md")
    assert skills[0]["source"] == "git"


def test_skills_q_filter(client):
    assert len(client.get("/v1/skills", params={"q": "scraping"}).json()) == 1
    assert client.get("/v1/skills", params={"q": "no-such-skill"}).json() == []


# ---------- /v1/service/{slug} ----------


def test_service_detail_known_slug(client):
    r = client.get("/v1/service/echo-pay")
    assert r.status_code == 200
    assert r.json()["slug"] == "echo-pay"
    assert r.json()["price"] == "0.01"


def test_service_detail_unknown_slug_404(client):
    assert client.get("/v1/service/nope").status_code == 404


# ---------- POST /v1/submit (fetch layer mocked — no network) ----------


def test_submit_dry_run_returns_preview(client, monkeypatch):
    async def fake_validate(url):
        return {
            "name": "Alpha Agent",
            "slug": "alpha-agent",
            "description": "Healthy test agent",
            "url": url,
        }, []

    monkeypatch.setattr(registry_pr, "validate_agent_submission", fake_validate)
    r = client.post(
        "/v1/submit",
        json={"kind": "agent", "url": "https://alpha.example", "dry_run": True},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "preview"
    assert body["kind"] == "agent"
    assert body["preview"]["slug"] == "alpha-agent"


def test_submit_invalid_payload_422(client, monkeypatch):
    async def fake_validate(url):
        return None, ["agent-card.json: missing field 'name'"]

    monkeypatch.setattr(registry_pr, "validate_agent_submission", fake_validate)
    r = client.post(
        "/v1/submit",
        json={"kind": "agent", "url": "https://broken.example", "dry_run": True},
    )
    assert r.status_code == 422


def test_submit_bad_kind_400(client):
    r = client.post("/v1/submit", json={"kind": "widget", "url": "https://x.example"})
    assert r.status_code == 400


# ---------- Regression: /v1/agents?health= ----------


def test_agents_health_filter(client):
    up = client.get("/v1/agents", params={"health": "up"}).json()
    assert [a["slug"] for a in up] == ["alpha-agent"]
    down = client.get("/v1/agents", params={"health": "down"}).json()
    assert [a["slug"] for a in down] == ["beta-agent"]
    assert len(client.get("/v1/agents").json()) == 2


# ---------- FTS + search/stats latency verification (T-ec3a20) ----------


def test_verify_fts_integrity_and_latency(client):
    from api.scripts.verify_fts import main
    db_path = str(api.db.DB_PATH)
    rc = main(["--rebuild", "--check-latency", "--budget-ms", "500", "--json",
               "--db", db_path])
    assert rc == 0


def test_verify_fts_json_output_is_parseable(client):
    import json, io, contextlib
    from api.scripts.verify_fts import main
    db_path = str(api.db.DB_PATH)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = main(["--rebuild", "--check-latency", "--budget-ms", "500", "--json",
                   "--db", db_path])
    assert rc == 0
    results = json.loads(buf.getvalue())
    expected_names = {
        "fts_rebuild_ms",
        "mcp_servers→mcp_servers_fts",
        "agents→agents_fts",
        "skills→skills_fts",
        "protocols→protocols_fts",
        "tools→tools_fts",
        "mcp_servers_fts has tags column",
        "agents_fts has tags column",
        "GET /v1/search?q=postgres",
        "GET /v1/search?q=search",
        "GET /v1/search?q=ai",
        "GET /v1/stats",
    }
    names = {c["name"] for c in results}
    assert names == expected_names
    assert all(c["ok"] for c in results), [
        c["name"] for c in results if not c["ok"]
    ]
    fts_row = next(c for c in results if c["name"] == "fts_rebuild_ms")
    assert float(fts_row["value"].split("ms")[0]) < 2000
    postgres = next(c for c in results if c["name"] == "GET /v1/search?q=postgres")
    assert float(postgres["value"].split("ms")[0]) < 500
    stats = next(c for c in results if c["name"] == "GET /v1/stats")
    assert float(stats["value"].split("ms")[0]) < 500


# ---------- Statistical SLA audit (T-ec3a20) ----------
# verify_fts proves integrity; perf_audit proves the SLA percentile holds
# across N iterations. p95 < 200ms is the explicit threshold the review note
# asked for; p99 < 500ms keeps the legacy catastrophic-outlier ceiling.


def test_perf_audit_passes_default_sla(client):
    from api.scripts.perf_audit import main
    db_path = str(api.db.DB_PATH)
    # 5 iterations keeps the test fast; the script defaults to 20 in prod.
    rc = main(["--iterations", "5", "--json", "--db", db_path])
    assert rc == 0, "perf_audit default SLA must hold"


def test_perf_audit_json_shape(client):
    import json, io, contextlib
    from api.scripts.perf_audit import main
    db_path = str(api.db.DB_PATH)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = main(["--iterations", "5", "--json", "--db", db_path])
    assert rc == 0
    payload = json.loads(buf.getvalue())
    # Top-level shape.
    assert payload["iterations"] == 5
    assert payload["probes"] == ["postgres", "search", "ai"]
    # /v1/search has 3 probes × 5 iterations = 15 samples.
    assert payload["search_samples_n"] == 15
    # /v1/stats has 1 endpoint × 5 iterations = 5 samples.
    assert payload["stats_samples_n"] == 5
    # The six percentile checks must all be present and pass.
    expected = {
        "search_p50_ms", "search_p95_ms", "search_p99_ms",
        "stats_p50_ms", "stats_p95_ms", "stats_p99_ms",
    }
    names = {c["name"] for c in payload["checks"]}
    assert expected <= names
    p95 = next(c for c in payload["checks"] if c["name"] == "search_p95_ms")
    assert p95["ok"], f"search p95 SLA failed: {p95['value']}"
    p99 = next(c for c in payload["checks"] if c["name"] == "search_p99_ms")
    assert p99["ok"], f"search p99 ceiling failed: {p99['value']}"


def test_perf_audit_fails_when_budget_unrealistic(client):
    """A 0.001ms p95 budget must fail — proves the gate is actually enforcing."""
    from api.scripts.perf_audit import main
    db_path = str(api.db.DB_PATH)
    rc = main(["--iterations", "3", "--budget-p95-ms", "0.001", "--json",
               "--db", db_path])
    assert rc != 0, "an impossible p95 budget must trigger rc != 0"
