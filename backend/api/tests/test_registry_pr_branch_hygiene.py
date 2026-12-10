"""One open submission per node; a failed submission leaves no branch behind
(ceibas-registry had 358 leftover submit/* branches, 215 of one node)."""

from __future__ import annotations

import asyncio

import httpx

from api import registry_pr


def _run():
    return asyncio.run(registry_pr._append_entry_pr(
        "your-org/repo", "x.json", "items", {"slug": "demo"},
        dedupe_field="slug", commit_message="m", pr_title="t", pr_body_lines=[],
    ))


def test_reuses_open_pr_for_same_slug(monkeypatch):
    posts = []

    async def get(client, path, repo=registry_pr.REGISTRY_REPO):
        if path.startswith("/pulls"):
            return httpx.Response(200, json=[
                {"head": {"ref": "submit/demo-1700000000"}, "html_url": "http://pr/1"}])
        return httpx.Response(404, text="nf")

    async def post(client, path, payload, repo=registry_pr.REGISTRY_REPO):
        posts.append(path)
        return httpx.Response(201, json={})

    monkeypatch.setattr(registry_pr, "_registry_get", get)
    monkeypatch.setattr(registry_pr, "_registry_post", post)
    assert _run() == ("http://pr/1", None)
    assert posts == []


def test_failed_pr_deletes_branch(monkeypatch):
    deleted = []

    async def get(client, path, repo=registry_pr.REGISTRY_REPO):
        return httpx.Response(404, text="nf")

    async def post(client, path, payload, repo=registry_pr.REGISTRY_REPO):
        if path == "/pulls":
            return httpx.Response(500, text="boom")
        return httpx.Response(201, json={})

    async def put(client, path, payload, repo=registry_pr.REGISTRY_REPO):
        return httpx.Response(201, json={})

    async def delete_branch(client, repo, branch):
        deleted.append(branch)

    monkeypatch.setattr(registry_pr, "_registry_get", get)
    monkeypatch.setattr(registry_pr, "_registry_post", post)
    monkeypatch.setattr(registry_pr, "_registry_put", put)
    monkeypatch.setattr(registry_pr, "_delete_branch", delete_branch)
    pr, err = _run()
    assert pr is None and "PR create failed" in err
    assert len(deleted) == 1 and deleted[0].startswith("submit/demo-")
