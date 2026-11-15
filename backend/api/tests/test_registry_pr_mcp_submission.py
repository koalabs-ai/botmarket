"""Tests for api.registry_pr.validate_mcp_submission's URL handling after
the 2026-10-08 open-sources cleanup: smithery.ai/glama.ai are no longer
pattern-matched (their SOURCES entries went open=False, see
api.sources.REMOVED_SOURCES), mcp.so took over as the trusted
browsable-listing pattern, and a submission to either closed host gets a
clear "removed" error instead of falling through to a generic JSON-fetch
failure.

No async test plugin is configured in this project (every other async
endpoint is tested through FastAPI's synchronous TestClient) — these run
the coroutine directly via asyncio.run() instead of adding one.
"""

from __future__ import annotations

import asyncio

import pytest

from api.registry_pr import validate_mcp_submission


def _run(coro):
    return asyncio.run(coro)


def test_mcpso_url_is_pattern_matched_without_a_fetch():
    preview, errors = _run(validate_mcp_submission("https://mcp.so/servers/firecrawl"))
    assert errors == []
    assert preview == {
        "name": "firecrawl", "slug": "firecrawl",
        "url": "https://mcp.so/servers/firecrawl", "source": "mcp.so",
    }


@pytest.mark.parametrize("url", [
    "https://smithery.ai/server/@acme/mcp-thing",
    "https://glama.ai/mcp/servers/acme/mcp-thing",
    "https://www.glama.ai/mcp/servers/acme/mcp-thing",
    "https://smithery.ai:443/server/@acme/mcp-thing",  # explicit port must not escape the blocklist
])
def test_removed_source_urls_get_a_clear_removed_error(url):
    preview, errors = _run(validate_mcp_submission(url))
    assert preview is None
    assert len(errors) == 1
    assert "no longer a BotMarket source" in errors[0]
    assert "2026-10-08" in errors[0]
