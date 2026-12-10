"""A crawlable ceiba.to registry link sits in the layout footer (plan to-frontier-ceiba T4).

The dynamic badge.js script is gone (item ac03a6c7): it fetched ceibas-live.json
with no CORS header, logging a console error on every page load.
"""
from pathlib import Path

L = Path(__file__).resolve().parents[3] / "frontend" / "src" / "routes" / "+layout.svelte"


def test_badge_in_layout():
    s = L.read_text()
    assert 'href="https://ceiba.to/#botmarket"' in s
    assert "https://ceiba.to/badge.js" not in s
