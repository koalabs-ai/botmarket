"""Tests for api.registry_pr.validate_mcp_submission's GitHub-repo-URL and
npm-package handling, added when Smithery/Glama were dropped as BotMarket
sources (15-nov): a submitter now points at a GitHub repo or an npm
package instead. Both paths fetch real metadata (GitHub API / npm registry)
and map it through the *same* mapping functions the github_repos / npm_mcp
catalog ingesters use (api.scripts.ingest.github_repos.map_repo,
api.scripts.ingest.npm_mcp.map_package) — no duplicated mapping logic.

Network is never touched: PublicOnlyTransport is monkeypatched to an
httpx.MockTransport fixture handler (same pattern as test_health_probe.py).

No async test plugin is configured in this project — run coroutines
directly via asyncio.run(), like test_registry_pr_mcp_submission.py does.
"""

from __future__ import annotations

import asyncio

import httpx
import pytest

from api import registry_pr
from api.registry_pr import validate_mcp_submission


def _run(coro):
    return asyncio.run(coro)


def _mock_transport(monkeypatch, handler):
    monkeypatch.setattr(registry_pr, "PublicOnlyTransport",
                         lambda: httpx.MockTransport(handler))


GITHUB_REPO_JSON = {
    "full_name": "acme/mcp-thing", "name": "mcp-thing",
    "html_url": "https://github.com/acme/mcp-thing",
    "description": "An MCP server for Acme.",
    "owner": {"login": "acme"}, "stargazers_count": 42, "forks_count": 7,
    "license": {"spdx_id": "MIT"}, "language": "TypeScript",
    "topics": ["mcp-server", "acme"], "pushed_at": "2026-09-01T00:00:00Z",
    "fork": False, "archived": False,
}


@pytest.mark.parametrize("url", [
    "https://github.com/acme/mcp-thing",
    "https://github.com/acme/mcp-thing.git",
    "https://github.com/acme/mcp-thing/",
    "https://www.github.com/acme/mcp-thing/tree/main",
])
def test_github_repo_url_is_fetched_and_mapped(monkeypatch, url):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/repos/acme/mcp-thing"
        return httpx.Response(200, json=GITHUB_REPO_JSON)

    _mock_transport(monkeypatch, handler)
    preview, errors = _run(validate_mcp_submission(url))
    assert errors == []
    assert preview is not None
    assert preview["name"] == "mcp-thing"
    assert preview["slug"] == "github-acme-mcp-thing"
    assert preview["url"] == preview["github_url"] == "https://github.com/acme/mcp-thing"
    assert preview["author"] == "acme"
    assert preview["stars"] == 42
    assert preview["license"] == "MIT"
    assert preview["source"] == "github"


def test_github_repo_sends_github_token_when_set(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "ghp-example123")
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json=GITHUB_REPO_JSON)

    _mock_transport(monkeypatch, handler)
    _run(validate_mcp_submission("https://github.com/acme/mcp-thing"))
    assert seen["auth"] == "Bearer ghp-example123"


def test_github_repo_404_is_a_clear_error(monkeypatch):
    _mock_transport(monkeypatch, lambda r: httpx.Response(404))
    preview, errors = _run(validate_mcp_submission("https://github.com/acme/missing"))
    assert preview is None
    assert "not found" in errors[0]


def test_github_repo_fork_is_rejected(monkeypatch):
    _mock_transport(monkeypatch, lambda r: httpx.Response(200, json={**GITHUB_REPO_JSON, "fork": True}))
    preview, errors = _run(validate_mcp_submission("https://github.com/acme/mcp-thing"))
    assert preview is None
    assert "forked or archived" in errors[0]


NPM_PACKAGE_DOC = {
    "name": "@acme/mcp-thing",
    "description": "An MCP server for Acme.",
    "dist-tags": {"latest": "1.2.0"},
    "versions": {
        "1.2.0": {
            "name": "@acme/mcp-thing", "version": "1.2.0",
            "description": "An MCP server for Acme.",
            "repository": {"type": "git", "url": "git+https://github.com/acme/mcp-thing.git"},
            "author": {"name": "Acme Inc"},
            "license": "MIT",
        },
    },
    "time": {"1.2.0": "2026-09-01T00:00:00.000Z", "modified": "2026-09-01T00:00:00.000Z"},
}


@pytest.mark.parametrize("url", [
    "@acme/mcp-thing",
    "https://www.npmjs.com/package/@acme/mcp-thing",
    "https://www.npmjs.com/package/@acme/mcp-thing/v/1.2.0",
])
def test_npm_package_is_fetched_and_mapped(monkeypatch, url):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/@acme/mcp-thing"
        return httpx.Response(200, json=NPM_PACKAGE_DOC)

    _mock_transport(monkeypatch, handler)
    preview, errors = _run(validate_mcp_submission(url))
    assert errors == []
    assert preview is not None
    assert preview["name"] == "@acme/mcp-thing"
    assert preview["slug"] == "npm-acme-mcp-thing"
    assert preview["github_url"] == "https://github.com/acme/mcp-thing"
    assert preview["install_command"] == "npx @acme/mcp-thing@1.2.0"
    assert preview["license"] == "MIT"
    assert preview["source"] == "npm"


def test_npm_bare_unscoped_name_is_accepted(monkeypatch):
    doc = {**NPM_PACKAGE_DOC, "name": "mcp-thing",
           "versions": {"1.2.0": {**NPM_PACKAGE_DOC["versions"]["1.2.0"], "name": "mcp-thing"}}}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/mcp-thing"
        return httpx.Response(200, json=doc)

    _mock_transport(monkeypatch, handler)
    preview, errors = _run(validate_mcp_submission("mcp-thing"))
    assert errors == []
    assert preview is not None
    assert preview["name"] == "mcp-thing"


def test_npm_package_404_is_a_clear_error(monkeypatch):
    _mock_transport(monkeypatch, lambda r: httpx.Response(404))
    preview, errors = _run(validate_mcp_submission("@acme/does-not-exist"))
    assert preview is None
    assert "not found" in errors[0]


@pytest.mark.parametrize("url", [
    "https://smithery.ai/server/@acme/mcp-thing",
    "https://glama.ai/mcp/servers/acme/mcp-thing",
])
def test_removed_sources_still_rejected_alongside_new_sources(url):
    preview, errors = _run(validate_mcp_submission(url))
    assert preview is None
    assert "no longer a BotMarket source" in errors[0]
    assert "github.com" in errors[0] and "npmjs.com" in errors[0]
