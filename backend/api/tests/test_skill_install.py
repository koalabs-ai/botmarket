"""Skill detail + install (api/skill_install.py, GET /v1/skill/{slug}[/preview]). No network."""

from __future__ import annotations

import asyncio
import hashlib
import sqlite3

import httpx
import pytest

import api.db
from api import skill_install as si


# ---------- classify / install_block ----------

BLOB = "https://github.com/davila7/claude-code-templates/blob/HEAD/cli-tool/components/skills/creative-design/game-development/2d-games/SKILL.md"
TREE = "https://github.com/openclaw/openclaw/tree/main/skills/1password"
ROOT = "https://github.com/xiongQvQ/-b2b-lead-hunter-skill"


def test_blob_to_skill_md_is_a_skill_file():
    i = si.classify(BLOB, "x")
    assert i["kind"] == "skill_file"
    assert i["raw_url"] == ("https://raw.githubusercontent.com/davila7/claude-code-templates/HEAD/"
                            "cli-tool/components/skills/creative-design/game-development/2d-games/SKILL.md")
    assert i["dir"] == "2d-games"


def test_tree_is_a_skill_dir_with_skill_md_appended():
    i = si.classify(TREE, "x")
    assert i["kind"] == "skill_dir"
    assert i["raw_url"] == "https://raw.githubusercontent.com/openclaw/openclaw/main/skills/1password/SKILL.md"
    assert i["dir"] == "1password"


def test_repo_root_and_dot_git_are_a_repo():
    for u in (ROOT, ROOT + ".git", ROOT + "/"):
        i = si.classify(u, "x")
        assert i["kind"] == "repo"
        assert i["repo_url"] == ROOT


def test_ambiguous_or_unknown_refs_fall_back_to_the_repo_instead_of_guessing():
    for u in ("https://github.com/o/r/blob/feature/x/SKILL.md",   # branch with a slash
              "https://github.com/o/r/blob/some-branch/SKILL.md",
              "https://github.com/o/r/tree/dev/skills/a"):
        i = si.classify(u, "x")
        assert i["kind"] == "repo" and i["repo_url"] == "https://github.com/o/r"
    for ref in ("HEAD", "main", "master", "v1.2.3", "1.0"):
        assert si.classify(f"https://github.com/o/r/blob/{ref}/a/SKILL.md", "x")["kind"] == "skill_file"


def test_blob_of_something_else_falls_back_to_the_repo():
    i = si.classify("https://github.com/o/r/blob/main/README.md", "x")
    assert i["kind"] == "repo"


@pytest.mark.parametrize("bad", [
    None, "", "not a url",
    "https://gitlab.com/o/r",
    "http://github.com/o/r",                      # plain http
    "https://github.com.evil.com/o/r",            # lookalike host
    "https://github.com/o/r/tree/main/../../etc",  # traversal
    "https://github.com/o/r/blob/main/a b/SKILL.md",  # space
    "https://github.com/o/r/blob/main/a;rm -rf ~/SKILL.md",  # shell metachar
    "https://github.com/o/r/blob/main/$(id)/SKILL.md",
    "https://github.com/o/r/blob/main/`id`/SKILL.md",
    "https://github.com/o/r'; echo pwned; '",
])
def test_hostile_or_odd_urls_never_become_install_commands_with_their_content(bad):
    i = si.classify(bad, "slug")
    block = si.install_block(i)
    cmd = block["command"] or ""
    for needle in (";", "$(", "`", "pwned", "rm -rf", " && echo"):
        # `&&` is ours (mkdir ... && curl); anything else must not appear
        if needle == " && echo":
            assert needle not in cmd
        else:
            assert needle not in cmd, (bad, cmd)
    assert "\n" not in cmd


def test_install_command_for_a_skill_file_is_exactly_mkdir_and_curl():
    b = si.install_block(si.classify(BLOB, "x"))
    assert b["command"] == (
        "mkdir -p ~/.claude/skills/2d-games && "
        "curl -fsSL https://raw.githubusercontent.com/davila7/claude-code-templates/HEAD/cli-tool/components/"
        "skills/creative-design/game-development/2d-games/SKILL.md -o ~/.claude/skills/2d-games/SKILL.md"
    )
    assert b["path"] == "~/.claude/skills/2d-games/SKILL.md"
    assert "not from BotMarket" in b["note"]


def test_install_command_for_a_repo_only_clones_and_says_to_review():
    b = si.install_block(si.classify(ROOT, "x"))
    assert b["command"] == "git clone --depth 1 https://github.com/xiongQvQ/-b2b-lead-hunter-skill.git"
    assert "whole repository" in b["note"]


def test_dir_name_is_always_a_safe_path_segment():
    for raw in ("..", "A/B", "Ünï", "-", ".claude"):
        d = si._dir_name(raw, "fallback")
        assert si._DIR_RE.match(d)
        assert "/" not in d and ".." not in d


def test_slug_validation():
    assert si.valid_slug("github-xiongqvq-b2b-lead-hunter-skill")
    for bad in ("", "../etc", "A B", "-x", "x" * 200, "a/b", "a%2fb"):
        assert not si.valid_slug(bad)


# ---------- fetch_preview ----------

RAW = "https://raw.githubusercontent.com/o/r/HEAD/SKILL.md"


def _factory(handler):
    return lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=False)


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _fresh_cache():
    si.clear_cache()
    yield
    si.clear_cache()


def test_preview_returns_content_hash_and_size():
    body = b"---\nname: x\n---\nhello"
    out = _run(si.fetch_preview(RAW, _factory(lambda r: httpx.Response(200, content=body))))
    assert out["found"] and not out["truncated"]
    assert out["content"] == body.decode() and out["bytes"] == len(body)
    assert out["sha256"] == hashlib.sha256(body).hexdigest()


def test_preview_is_capped_and_marked_truncated():
    out = _run(si.fetch_preview(RAW, _factory(lambda r: httpx.Response(200, content=b"a" * (si.MAX_PREVIEW_BYTES * 3)))))
    assert out["truncated"] is True and out["bytes"] == si.MAX_PREVIEW_BYTES


def test_preview_404_is_a_normal_answer_and_is_cached():
    calls = []

    def h(req):
        calls.append(1)
        return httpx.Response(404)

    assert _run(si.fetch_preview(RAW, _factory(h))) == {"found": False, "reason": "not_found"}
    _run(si.fetch_preview(RAW, _factory(h)))
    assert len(calls) == 1  # second call served from cache


def test_preview_does_not_follow_redirects():
    seen = []

    def h(req):
        seen.append(str(req.url))
        return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data/"})

    out = _run(si.fetch_preview(RAW, _factory(h)))
    assert out == {"found": False, "reason": "not_found"}
    assert seen == [RAW]  # the redirect target was never requested


@pytest.mark.parametrize("url", [
    "https://evil.example.com/SKILL.md",
    "http://raw.githubusercontent.com/o/r/HEAD/SKILL.md",          # http
    "https://raw.githubusercontent.com.evil.com/o/r/HEAD/SKILL.md",  # lookalike
    "http://172.16.0.10:8784/v1/skills/x",                       # private address
    None, "",
])
def test_preview_refuses_anything_but_the_raw_github_host(url):
    def boom(req):
        raise AssertionError("must not make a request")

    assert _run(si.fetch_preview(url, _factory(boom))) == {"found": False, "reason": "no_source"}


def test_preview_network_failure_is_reported_and_not_cached():
    n = []

    def h(req):
        n.append(1)
        raise httpx.ConnectError("down")

    assert _run(si.fetch_preview(RAW, _factory(h)))["reason"] == "unreachable"
    _run(si.fetch_preview(RAW, _factory(h)))
    assert len(n) == 2


# ---------- HTTP endpoints ----------


def _insert(slug, name, url, source="github"):
    con = sqlite3.connect(api.db.DB_PATH)
    con.execute("INSERT INTO skills(name, description, tags, url, source, stars, slug) VALUES (?,?,?,?,?,?,?)",
                (name, "desc", "a,b", url, source, 7, slug))
    con.commit()
    con.close()


def test_detail_endpoint_returns_metadata_and_install(client):
    _insert("2d-games", "2D games", BLOB, "davila7-templates")
    r = client.get("/v1/skill/2d-games")
    assert r.status_code == 200
    b = r.json()
    assert b["slug"] == "2d-games" and b["free"] is True and b["stars"] == 7
    assert b["install"]["kind"] == "skill_file"
    assert b["install"]["command"].startswith("mkdir -p ~/.claude/skills/2d-games && curl -fsSL ")
    assert "attribution" in b


def test_detail_for_a_repo_row(client):
    _insert("github-x-b2b", "b2b", ROOT)
    b = client.get("/v1/skill/github-x-b2b").json()
    assert b["install"]["kind"] == "repo" and b["install"]["command"].startswith("git clone --depth 1 ")


@pytest.mark.parametrize("slug", ["nope", "..%2Fetc", "A%20B", "x" * 150])
def test_detail_404_for_unknown_or_invalid_slugs(client, slug):
    assert client.get(f"/v1/skill/{slug}").status_code == 404
    assert client.get(f"/v1/skill/{slug}/preview").status_code == 404


def test_preview_endpoint_uses_the_guarded_fetcher(client, monkeypatch):
    _insert("2d-games", "2D games", BLOB)
    seen = {}

    async def fake(raw_url, client_factory=None):
        seen["raw"] = raw_url
        return {"found": True, "truncated": False, "bytes": 5, "sha256": "x", "content": "hello"}

    monkeypatch.setattr(si, "fetch_preview", fake)
    b = client.get("/v1/skill/2d-games/preview").json()
    assert b["found"] and b["content"] == "hello" and b["kind"] == "skill_file"
    assert seen["raw"].startswith("https://raw.githubusercontent.com/davila7/")


def test_list_endpoint_still_works_and_swagger_has_the_new_paths(client):
    assert client.get("/v1/skills").status_code == 200
    paths = client.get("/openapi.json").json()["paths"]
    assert "/v1/skill/{slug}" in paths and "/v1/skill/{slug}/preview" in paths
