"""Hugging Face Spaces tagged ``mcp-server`` (Gradio apps that expose MCP).

    GET https://huggingface.co/api/spaces?filter=mcp-server&sort=likes&direction=-1&limit=1000&full=true

Most tagged Spaces are demos, so the gate keeps only Spaces with at least
MIN_LIKES likes. Sorted by likes, one page of 1000 covers everything above
the gate. Every Gradio MCP Space serves its endpoint at
``https://<subdomain>.hf.space/gradio_api/mcp/sse``.

Mapping: slug = ``hf-<author>-<name>``; url = the Space page; stars = likes.

Usage:
    python3 -m api.scripts.ingest.hf_spaces --limit 10 --dry-run
"""

from __future__ import annotations

import sys
from typing import Any, Callable, Iterator

from api.scripts.ingest import base

SOURCE_LABEL = "huggingface"
BASE = (
    "https://huggingface.co/api/spaces?filter=mcp-server&sort=likes"
    "&direction=-1&limit=1000&full=true"
)
MIN_LIKES = 5


def map_space(sp: dict[str, Any]) -> dict[str, Any] | None:
    if sp.get("private") or (sp.get("likes") or 0) < MIN_LIKES:
        return None
    sid = str(sp.get("id") or "").strip()
    if "/" not in sid:
        return None
    card = sp.get("cardData") or {}
    title = str(card.get("title") or sid.split("/", 1)[1]).strip()
    desc = str(card.get("short_description") or "").strip() or None
    sub = str(sp.get("subdomain") or "").strip()
    return {
        "name": title,
        "slug": f"hf-{base.slugify(sid)}",
        "description": desc,
        "url": f"https://huggingface.co/spaces/{sid}",
        "github_url": None,
        "category": base.categorize(title, desc),
        "author": sid.split("/", 1)[0],
        "install_command": (
            f"https://{sub}.hf.space/gradio_api/mcp/sse" if sub else None
        ),
        "stars": int(sp.get("likes") or 0),
        "source": SOURCE_LABEL,
        "source_url": BASE,
    }


def scrape(
    limit: int = 0,
    verbose: bool = False,
    fetch: Callable[..., Any] = base.fetch_json,
) -> Iterator[dict[str, Any]]:
    spaces = fetch(BASE) or []
    if verbose:
        print(f"  [page] {len(spaces)} spaces")
    seen = 0
    for sp in spaces:
        item = map_space(sp)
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
