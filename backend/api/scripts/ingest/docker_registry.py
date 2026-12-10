"""Docker MCP Catalog via the docker/mcp-registry GitHub repo (Apache-2.0).

Replaces the Docker Hub ``mcp/`` namespace listing, which returns 403 for
page >= 2 without login since ~sep-2026. One GitHub API call lists the tree;
each ``servers/<name>/server.yaml`` comes from raw.githubusercontent.com (no
API rate limit):

    name: github-official
    image: ghcr.io/github/github-mcp-server
    meta: {category: devops, tags: [github, devops]}
    about: {title: GitHub Official, description: ..., icon: https://...}
    source: {project: https://github.com/github/github-mcp-server}

Mapping: slug = ``docker-mcp-<name>`` (same slug docker_mcp.py used, so the
245 Docker Hub rows merge instead of duplicating); url = the Docker Hub page;
github_url = source.project; install_command = ``docker mcp server enable``.

Usage:
    python3 -m api.scripts.ingest.docker_registry --limit 10 --dry-run
"""

from __future__ import annotations

import sys
from typing import Any, Callable, Iterator

import httpx
import yaml

from api.scripts.ingest import base

SOURCE_LABEL = "docker-mcp-registry"
TREE_URL = "https://api.github.com/repos/docker/mcp-registry/git/trees/main?recursive=1"
RAW_BASE = "https://raw.githubusercontent.com/docker/mcp-registry/main/"


def fetch_text(url: str) -> str:
    with httpx.Client(timeout=15, follow_redirects=True) as client:
        resp = client.get(url, headers={"User-Agent": base.UA})
        resp.raise_for_status()
        return resp.text


def map_server(doc: dict[str, Any]) -> dict[str, Any] | None:
    name = str(doc.get("name") or "").strip()
    if not name:
        return None
    about = doc.get("about") or {}
    meta = doc.get("meta") or {}
    src = doc.get("source") or {}
    remote = doc.get("remote") or {}
    title = str(about.get("title") or name).strip()
    desc = str(about.get("description") or "").strip() or None
    project = str(src.get("project") or "").strip()
    tags = [str(t).lower() for t in (meta.get("tags") or []) if t]
    category = str(meta.get("category") or "").strip().lower() or base.categorize(title, desc)

    is_remote = str(doc.get("type") or "").strip().lower() == "remote"
    remote_url = str(remote.get("url") or "").strip()
    transport = str(remote.get("transport_type") or "").strip().lower()
    if is_remote:
        if not remote_url:
            return None
        if transport == "streamable-http":
            install_kind = "remote-http"
        elif transport == "sse":
            install_kind = "remote-sse"
        else:
            # Unknown or missing transport: skip rather than misclassify.
            return None
        install_command = remote_url
    else:
        install_kind = "docker-mcp"
        install_command = f"docker mcp server enable {name}"

    return {
        "name": title,
        "slug": f"docker-mcp-{base.slugify(name)}",
        "description": desc,
        "url": f"https://hub.docker.com/mcp/server/{name}",
        "github_url": project if project.startswith("https://github.com/") else None,
        "category": category,
        "author": "docker",
        "install_kind": install_kind,
        "install_command": install_command,
        "tags": ",".join(tags) or None,
        "stars": 0,
        "source": SOURCE_LABEL,
        "source_url": TREE_URL,
    }


def scrape(
    limit: int = 0,
    verbose: bool = False,
    fetch: Callable[..., Any] = base.fetch_json,
    fetch_raw: Callable[[str], str] = fetch_text,
) -> Iterator[dict[str, Any]]:
    tree = fetch(TREE_URL).get("tree") or []
    paths = sorted(
        t["path"] for t in tree
        if t.get("path", "").startswith("servers/") and t["path"].endswith("/server.yaml")
    )
    if verbose:
        print(f"  [tree] {len(paths)} server.yaml")
    seen = 0
    for path in paths:
        try:
            doc = yaml.safe_load(fetch_raw(RAW_BASE + path))
        except Exception as exc:  # one broken yaml never aborts the source
            print(f"  [warn] {path}: {exc}", file=sys.stderr)
            continue
        item = map_server(doc) if isinstance(doc, dict) else None
        if item is None:
            continue
        yield item
        seen += 1
        if limit and seen >= limit:
            return


def main(argv: list[str] | None = None) -> int:
    return base.run_scraper(scrape, SOURCE_LABEL, argv, table="mcp_servers")


if __name__ == "__main__":
    sys.exit(main())
