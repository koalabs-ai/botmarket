"""Item ac03a6c7: /v1/agents protocol filter, ingest mapping and the backfill."""
import sqlite3
import subprocess
import sys
from pathlib import Path

from api.scripts.ingest import github_repos

BACKEND = Path(__file__).resolve().parents[2]


def _set_protocols(db_path: str) -> None:
    db = sqlite3.connect(db_path)
    db.execute("UPDATE agents SET protocol='a2a' WHERE slug='alpha-agent'")
    db.execute("UPDATE agents SET protocol='web' WHERE slug='beta-agent'")
    db.commit()
    db.close()


def test_protocol_filter_splits_callable_from_projects(client):
    import api.db
    _set_protocols(api.db.DB_PATH)
    a2a = client.get("/v1/agents", params={"protocol": "a2a"}).json()
    web = client.get("/v1/agents", params={"protocol": "web"}).json()
    rows = lambda r: r.get("items", r.get("data", r)) if isinstance(r, dict) else r
    assert [a["slug"] for a in rows(a2a)] == ["alpha-agent"]
    assert [a["slug"] for a in rows(web)] == ["beta-agent"]


def test_protocol_filter_rejects_unknown_value(client):
    assert client.get("/v1/agents", params={"protocol": "x"}).status_code == 422


def test_github_repo_maps_to_web_not_a2a():
    repo = {"full_name": "o/agent", "name": "agent", "description": "an AI agent",
            "html_url": "https://github.com/o/agent", "stargazers_count": 3, "topics": []}
    item = github_repos.map_repo(repo, table="agents")
    assert item is not None and item["protocol"] == "web"


def _backfill_db(tmp_path) -> Path:
    db_path = tmp_path / "bf.db"
    db = sqlite3.connect(db_path)
    db.execute("CREATE TABLE agents (id INTEGER PRIMARY KEY, slug TEXT, source TEXT,"
               " protocol TEXT, agent_card TEXT)")
    db.executemany("INSERT INTO agents(slug, source, protocol, agent_card) VALUES (?,?,?,?)", [
        ("repo-1", "github", "a2a", None),        # fixed
        ("repo-2", "github", "a2a", ""),          # fixed
        ("carded", "github", "a2a", '{"name":"x"}'),  # has a card: stays a2a
        ("reg", "a2a-registry", "a2a", None),     # other source: untouched
    ])
    db.commit()
    db.close()
    return db_path


def _run(db_path: Path, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-m", "api.scripts.backfill_github_agent_protocol",
                           "--db", str(db_path), *extra],
                          cwd=BACKEND, capture_output=True, text=True, check=True)


def _protocols(db_path: Path) -> dict[str, str]:
    db = sqlite3.connect(db_path)
    try:
        return dict(db.execute("SELECT slug, protocol FROM agents").fetchall())
    finally:
        db.close()


def test_backfill_dry_run_writes_nothing(tmp_path):
    db_path = _backfill_db(tmp_path)
    _run(db_path)
    assert set(_protocols(db_path).values()) == {"a2a"}
    assert not list(tmp_path.glob("*pre-agent-protocol-backfill*"))


def test_backfill_apply_backs_up_fixes_only_cardless_github_rows_and_is_idempotent(tmp_path):
    db_path = _backfill_db(tmp_path)
    out = _run(db_path, "--apply").stdout
    assert _protocols(db_path) == {"repo-1": "web", "repo-2": "web", "carded": "a2a", "reg": "a2a"}
    backups = list(tmp_path.glob("*pre-agent-protocol-backfill*"))
    assert len(backups) == 1 and set(_protocols(backups[0]).values()) == {"a2a"}
    assert "before:" in out and "after:" in out
    again = _run(db_path, "--apply").stdout
    assert "Applied 0 updates" in again


def test_agent_facets_are_scoped_to_the_view(client):
    import api.db
    _set_protocols(api.db.DB_PATH)
    db = sqlite3.connect(api.db.DB_PATH)
    db.execute("UPDATE agents SET language='Python', license='MIT' WHERE slug='alpha-agent'")
    db.execute("UPDATE agents SET language='Go', license='Apache-2.0' WHERE slug='beta-agent'")
    db.commit()
    db.close()
    whole = client.get("/v1/facets", params={"kind": "agents"}).json()
    call = client.get("/v1/facets", params={"kind": "agents", "protocol": "a2a"}).json()
    proj = client.get("/v1/facets", params={"kind": "agents", "protocol": "web"}).json()
    assert {c["value"]: c["count"] for c in whole["categories"]} == {"research": 1, "coding": 1}
    assert {c["value"]: c["count"] for c in call["categories"]} == {"research": 1}
    assert {c["value"]: c["count"] for c in proj["categories"]} == {"coding": 1}
    assert [x["value"] for x in call["languages"]] == ["Python"]
    assert [x["value"] for x in call["licenses"]] == ["MIT"]
    assert [x["value"] for x in proj["languages"]] == ["Go"]
    assert [x["value"] for x in proj["licenses"]] == ["Apache-2.0"]
    assert client.get("/v1/facets", params={"kind": "agents", "protocol": "x"}).status_code == 422
