"""Pagination, browse filters, facets and top-by-category on the REST lists + MCP tools."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

import api.db
import api.main


def _iso(days_ago: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture()
def seeded(client):
    db = sqlite3.connect(api.db.DB_PATH)
    db.execute("DELETE FROM mcp_servers")
    db.execute("DELETE FROM skills")
    db.execute("DELETE FROM tools")
    rows = [
        ("A", "a", "database", 30, "Python", "MIT", 1, _iso(1)),
        ("B", "b", "database", 20, "TypeScript", "MIT", 1, _iso(400)),
        ("C", "c", "search", 10, "Python", "Apache-2.0", 1, _iso(10)),
        ("D", "d", "search", 10, None, None, None, None),
        ("E", "e", "general", 5, None, None, 0, _iso(2)),
    ]
    db.executemany(
        "INSERT INTO mcp_servers(name, slug, category, stars, language, license, is_open, pushed_at, status)"
        " VALUES (?,?,?,?,?,?,?,?,'active')",
        rows,
    )
    db.execute(
        "INSERT INTO mcp_servers(name, slug, category, stars, status) VALUES ('Gone','gone','database',99,'hidden')"
    )
    db.executemany(
        "INSERT INTO skills(name, slug, stars, language, license, is_open, pushed_at) VALUES (?,?,?,?,?,?,?)",
        [
            ("S1", "s1", 5, "Python", "MIT", 1, _iso(1)),
            ("S2", "s2", 9, "Go", None, 0, _iso(30)),
            ("S3", "s3", None, None, None, None, None),
        ],
    )
    db.executemany(
        "INSERT INTO tools(name, slug, category, type, status) VALUES (?,?,?,?, 'active')",
        [("T1", "t1", "x", "api"), ("T2", "t2", "x", "cli"), ("T3", "t3", "y", "api")],
    )
    db.commit()
    db.close()
    api.main._top_by_category_cache = (0.0, [])
    return client


def _slugs(resp):
    assert resp.status_code == 200, resp.text
    return [r["slug"] for r in resp.json()]


# ---------- pagination ----------


@pytest.mark.parametrize(
    "path, expected",
    [
        ("/v1/mcps", 5),  # the hidden row is never counted
        ("/v1/skills", 3),
        ("/v1/tools", 3),
    ],
)
def test_pages_cover_every_row_once(seeded, path, expected):
    seen: list[str] = []
    offset = 0
    for _ in range(expected + 1):
        r = seeded.get(path, params={"limit": 2, "offset": offset})
        assert r.headers["X-Total-Count"] == str(expected)
        seen += _slugs(r)
        if "X-Next-Offset" not in r.headers:
            break
        offset = int(r.headers["X-Next-Offset"])
    assert len(seen) == expected
    assert len(set(seen)) == expected


def test_last_page_and_past_the_end_have_no_next_offset(seeded):
    assert "X-Next-Offset" not in seeded.get("/v1/mcps", params={"limit": 5}).headers
    r = seeded.get("/v1/mcps", params={"limit": 5, "offset": 50})
    assert r.json() == []
    assert r.headers["X-Total-Count"] == "5"
    assert "X-Next-Offset" not in r.headers


def test_stars_tie_keeps_a_stable_order_across_pages(seeded):
    # C and D both have 10 stars; the id tiebreak must keep them apart across pages.
    first = _slugs(seeded.get("/v1/mcps", params={"limit": 3}))
    second = _slugs(seeded.get("/v1/mcps", params={"limit": 3, "offset": 3}))
    assert first == ["a", "b", "c"]
    assert second == ["d", "e"]


def test_total_counts_the_filter_not_the_table(seeded):
    r = seeded.get("/v1/mcps", params={"category": "database", "limit": 1})
    assert r.headers["X-Total-Count"] == "2"
    assert r.headers["X-Next-Offset"] == "1"


def test_list_body_stays_a_plain_array_for_existing_clients(seeded):
    assert isinstance(seeded.get("/v1/mcps").json(), list)


@pytest.mark.parametrize("params", [{"offset": -1}, {"limit": 0}, {"limit": 999}])
def test_bad_paging_is_a_422(seeded, params):
    assert seeded.get("/v1/mcps", params=params).status_code == 422


def test_cors_exposes_the_paging_headers(seeded):
    r = seeded.get("/v1/mcps", headers={"Origin": "https://example.com"})
    exposed = r.headers["access-control-expose-headers"]
    assert "X-Total-Count" in exposed and "X-Next-Offset" in exposed


def test_search_offset_pages_mcps(seeded):
    db = sqlite3.connect(api.db.DB_PATH)
    db.execute("UPDATE mcp_servers SET description = 'shared word'")
    db.commit()
    db.close()
    first = seeded.get("/v1/search", params={"q": "shared", "types": "mcps", "limit": 2}).json()["mcps"]
    second = seeded.get(
        "/v1/search", params={"q": "shared", "types": "mcps", "limit": 2, "offset": 2}
    ).json()["mcps"]
    assert len(first) == 2 and len(second) == 2
    assert not {r["slug"] for r in first} & {r["slug"] for r in second}


def _shared_words(db: sqlite3.Connection) -> None:
    db.execute("UPDATE mcp_servers SET description = 'shared word'")
    db.execute("UPDATE mcp_servers SET tags = 'alpha,beta' WHERE slug = 'a'")
    db.execute("UPDATE mcp_servers SET tags = 'beta,gamma' WHERE slug = 'b'")
    db.commit()


def test_search_mcps_no_filter_matches_old_behaviour(seeded):
    db = sqlite3.connect(api.db.DB_PATH)
    _shared_words(db)
    db.close()
    assert _mcp_slugs(seeded, {"q": "shared", "types": "mcps", "limit": 10}) == ["a", "b", "c", "d", "e"]


def _mcp_slugs(client, params):
    return [r["slug"] for r in client.get("/v1/search", params=params).json()["mcps"]]


@pytest.mark.parametrize(
    "extra,expected",
    [
        ({"category": "database"}, {"a", "b"}),
        ({"license": "mit"}, {"a", "b"}),
        ({"language": "python"}, {"a", "c"}),
        ({"open": "false"}, {"e"}),
        ({"use_case": "beta"}, {"a", "b"}),
        ({"category": "database", "language": "typescript"}, {"b"}),
    ],
)
def test_search_mcps_filters_narrow_results(seeded, extra, expected):
    db = sqlite3.connect(api.db.DB_PATH)
    _shared_words(db)
    db.close()
    params = {"q": "shared", "types": "mcps", "limit": 10, **extra}
    assert set(_mcp_slugs(seeded, params)) == expected


def test_search_mcps_sort_recent_overrides_relevance_order(seeded):
    db = sqlite3.connect(api.db.DB_PATH)
    _shared_words(db)
    db.close()
    base = {"q": "shared", "types": "mcps", "limit": 10}
    assert _mcp_slugs(seeded, base) == ["a", "b", "c", "d", "e"]
    assert _mcp_slugs(seeded, {**base, "sort": "recent"}) == ["a", "e", "c", "b", "d"]


@pytest.mark.parametrize("sort", ["relevance", "bogus-sort-name", None])
def test_search_mcps_unknown_or_relevance_sort_keeps_default_order(seeded, sort):
    db = sqlite3.connect(api.db.DB_PATH)
    _shared_words(db)
    db.close()
    params = {"q": "shared", "types": "mcps", "limit": 10}
    if sort is not None:
        params["sort"] = sort
    assert _mcp_slugs(seeded, params) == ["a", "b", "c", "d", "e"]


def test_default_order_uses_the_browse_index_instead_of_sorting(seeded):
    db = sqlite3.connect(api.db.DB_PATH)
    plan = db.execute(
        "EXPLAIN QUERY PLAN SELECT t.id FROM mcp_servers t WHERE status='active' AND listed=1 "
        + "ORDER BY " + api.main.catalog.order_by("mcps", None, "stars") + " LIMIT 60"
    ).fetchall()
    db.close()
    text = " ".join(str(row[3]) for row in plan)
    assert "idx_mcp_listed_rank" in text
    assert "TEMP B-TREE" not in text


# ---------- filters ----------


def test_language_filter_ignores_case(seeded):
    assert _slugs(seeded.get("/v1/mcps", params={"language": "python"})) == ["a", "c"]


def test_license_filter(seeded):
    assert _slugs(seeded.get("/v1/mcps", params={"license": "apache-2.0"})) == ["c"]


def test_open_filter_both_ways_and_null_is_neither(seeded):
    assert _slugs(seeded.get("/v1/mcps", params={"open": "true"})) == ["a", "b", "c"]
    assert _slugs(seeded.get("/v1/mcps", params={"open": "false"})) == ["e"]


def test_updated_days_filter(seeded):
    assert _slugs(seeded.get("/v1/mcps", params={"updated_days": 30})) == ["a", "c", "e"]


def test_unknown_filter_value_is_an_empty_list_not_an_error(seeded):
    r = seeded.get("/v1/mcps", params={"language": "cobol"})
    assert r.json() == []
    assert r.headers["X-Total-Count"] == "0"


def test_filters_combine(seeded):
    params = {"language": "python", "license": "MIT", "updated_days": 30}
    assert _slugs(seeded.get("/v1/mcps", params=params)) == ["a"]


def test_skills_filters_use_the_skill_columns_not_the_agent_join(seeded):
    assert _slugs(seeded.get("/v1/skills", params={"language": "go"})) == ["s2"]
    assert _slugs(seeded.get("/v1/skills", params={"open": "true"})) == ["s1"]


def test_agents_accept_the_filters(seeded):
    db = sqlite3.connect(api.db.DB_PATH)
    db.execute("UPDATE agents SET language = 'Rust', pushed_at = ? WHERE slug = 'alpha-agent'", (_iso(1),))
    db.commit()
    db.close()
    assert _slugs(seeded.get("/v1/agents", params={"language": "rust"})) == ["alpha-agent"]
    assert _slugs(seeded.get("/v1/agents", params={"sort": "recent", "limit": 1})) == ["alpha-agent"]


# ---------- sort ----------


def test_recent_sort_puts_rows_without_a_date_last(seeded):
    assert _slugs(seeded.get("/v1/mcps", params={"sort": "recent"})) == ["a", "e", "c", "b", "d"]


def test_name_sort(seeded):
    assert _slugs(seeded.get("/v1/mcps", params={"sort": "name", "limit": 2})) == ["a", "b"]


def test_skills_popular_treats_null_stars_as_zero(seeded):
    assert _slugs(seeded.get("/v1/skills", params={"sort": "popular"})) == ["s2", "s1", "s3"]


def test_skills_agent_sort_puts_skills_without_an_agent_last(seeded):
    db = sqlite3.connect(api.db.DB_PATH)
    agent_id = db.execute("SELECT id FROM agents WHERE slug = 'alpha-agent'").fetchone()[0]
    db.execute("UPDATE skills SET agent_id = ? WHERE slug = 's3'", (agent_id,))
    db.commit()
    db.close()
    assert _slugs(seeded.get("/v1/skills", params={"sort": "agent"}))[0] == "s3"


@pytest.mark.parametrize(
    "path, sort",
    [
        ("/v1/mcps", "stars; DROP TABLE mcp_servers"),
        ("/v1/mcps", "featured"),  # an agents-only sort
        ("/v1/agents", "stars"),  # the agents table has no stars column
        ("/v1/tools", "popular"),
    ],
)
def test_unknown_sort_is_a_422(seeded, path, sort):
    assert seeded.get(path, params={"sort": sort}).status_code == 422


# ---------- facets ----------


def test_facets_list_only_values_that_exist_biggest_first(seeded):
    d = seeded.get("/v1/facets", params={"kind": "mcps"}).json()
    assert d["languages"] == [{"value": "Python", "count": 2}, {"value": "TypeScript", "count": 1}]
    assert d["licenses"] == [{"value": "MIT", "count": 2}, {"value": "Apache-2.0", "count": 1}]


def test_facets_skills_have_no_status_column(seeded):
    assert seeded.get("/v1/facets", params={"kind": "skills"}).status_code == 200


def test_facets_merge_values_that_differ_only_in_case(seeded):
    db = sqlite3.connect(api.db.DB_PATH)
    db.execute("UPDATE mcp_servers SET language = 'python' WHERE slug = 'c'")
    db.commit()
    db.close()
    langs = seeded.get("/v1/facets", params={"kind": "mcps"}).json()["languages"]
    assert langs[0] == {"value": "Python", "count": 2}
    assert len(langs) == 2


def test_skills_facets_list_only_agents_that_own_skills(seeded):
    db = sqlite3.connect(api.db.DB_PATH)
    agent_id = db.execute("SELECT id FROM agents WHERE slug = 'alpha-agent'").fetchone()[0]
    db.execute("UPDATE skills SET agent_id = ? WHERE slug = 's1'", (agent_id,))
    db.commit()
    db.close()
    d = seeded.get("/v1/facets", params={"kind": "skills"}).json()
    assert d["agents"] == [{"value": "alpha-agent", "name": "Alpha Agent", "count": 1}]


def test_facets_reject_kinds_without_those_columns(seeded):
    assert seeded.get("/v1/facets", params={"kind": "tools"}).status_code == 422


# ---------- top by category ----------


def test_top_by_category_skips_general_and_hidden_rows(seeded):
    d = seeded.get("/v1/top-by-category").json()
    assert [c["category"] for c in d] == ["database", "search"]
    assert d[0]["count"] == 2
    assert [m["slug"] for m in d[0]["top"]] == ["a", "b"]


def test_top_by_category_keeps_one_row_per_star_count(seeded):
    db = sqlite3.connect(api.db.DB_PATH)
    db.execute(
        "INSERT INTO mcp_servers(name, slug, category, stars, status) VALUES ('A2','a2','database',30,'active')"
    )
    db.commit()
    db.close()
    top = seeded.get("/v1/top-by-category").json()[0]["top"]
    assert [m["stars"] for m in top] == [30, 20]


def test_top_by_category_does_not_promote_removed_sources(seeded):
    db = sqlite3.connect(api.db.DB_PATH)
    db.execute(
        "INSERT INTO mcp_servers(name, slug, category, stars, source, status)"
        " VALUES ('Scraped','scraped','database',999,'glama.ai','active')"
    )
    db.commit()
    db.close()
    d = seeded.get("/v1/top-by-category").json()
    assert "scraped" not in [m["slug"] for c in d for m in c["top"]]
    assert d[0]["count"] == 3  # the count still matches the list the card links to


def test_top_by_category_is_cached(seeded):
    assert seeded.get("/v1/top-by-category").json()
    db = sqlite3.connect(api.db.DB_PATH)
    db.execute("DELETE FROM mcp_servers")
    db.commit()
    db.close()
    assert seeded.get("/v1/top-by-category").json()


# ---------- MCP tools ----------


def _call(client, name, **args):
    r = client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}},
    )
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    assert not result.get("isError"), result
    return json.loads(result["content"][0]["text"])


def test_mcp_search_mcps_filters_sort_and_offset(seeded):
    assert [m["slug"] for m in _call(seeded, "search_mcps", language="python")["mcps"]] == ["a", "c"]
    assert [m["slug"] for m in _call(seeded, "search_mcps", sort="recent", limit=1)["mcps"]] == ["a"]
    assert [m["slug"] for m in _call(seeded, "search_mcps", limit=1, offset=1)["mcps"]] == ["b"]


def test_mcp_search_skills_filters_and_sort(seeded):
    assert [s["slug"] for s in _call(seeded, "search_skills", license="mit")["skills"]] == ["s1"]
    assert [s["slug"] for s in _call(seeded, "search_skills", sort="name", limit=1)["skills"]] == ["s1"]
    assert [s["slug"] for s in _call(seeded, "search_skills", open=False)["skills"]] == ["s2"]
    assert [s["slug"] for s in _call(seeded, "search_skills", open="false")["skills"]] == ["s2"]


def test_mcp_search_skills_query_is_not_ambiguous_with_the_agent_join(seeded):
    assert [s["slug"] for s in _call(seeded, "search_skills", query="S1", sort="agent")["skills"]] == ["s1"]


def test_mcp_search_tools_type_filter_and_sort(seeded):
    assert [t["slug"] for t in _call(seeded, "search_tools", type="cli")["tools"]] == ["t2"]
    assert [t["slug"] for t in _call(seeded, "search_tools", sort="name", limit=1, offset=2)["tools"]] == ["t3"]


def test_mcp_unknown_sort_falls_back_to_the_default(seeded):
    assert _call(seeded, "search_mcps", sort="stars; DROP TABLE mcp_servers")["mcps"][0]["slug"] == "a"


def test_every_mcp_tool_declares_title_and_read_only_hint(seeded):
    r = seeded.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    for tool in r.json()["result"]["tools"]:
        assert tool["title"], tool["name"]
        assert tool["annotations"]["readOnlyHint"] is True, tool["name"]
