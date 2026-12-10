"""A slow or unreachable registry must not turn /v1/submit into a 500
(GlitchTip auto-ine#AUTO-INE-4D: ReadTimeout in _registry_post)."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from api import registry_pr


@pytest.mark.parametrize("exc", [httpx.ReadTimeout, httpx.ConnectError])
def test_append_entry_pr_network_error_returns_error(monkeypatch, exc):
    async def get_ok(client, path, repo=registry_pr.REGISTRY_REPO):
        return httpx.Response(404, text="not found")

    async def post_boom(client, path, payload, repo=registry_pr.REGISTRY_REPO):
        raise exc("timed out", request=httpx.Request("POST", "http://registry/x"))

    monkeypatch.setattr(registry_pr, "_registry_get", get_ok)
    monkeypatch.setattr(registry_pr, "_registry_post", post_boom)

    pr_url, err = asyncio.run(registry_pr._append_entry_pr(
        "your-org/repo", "x.json", "items", {"slug": "demo"},
        dedupe_field="slug", commit_message="m", pr_title="t", pr_body_lines=[],
    ))
    assert pr_url is None
    assert err and "registry unreachable" in err and exc.__name__ in err
