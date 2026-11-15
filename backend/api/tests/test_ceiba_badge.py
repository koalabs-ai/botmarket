"""The ceiba.to badge and a crawlable registry link sit in the layout footer (plan to-frontier-ceiba T4)."""
from pathlib import Path

L = Path(__file__).resolve().parents[3] / "frontend" / "src" / "routes" / "+layout.svelte"


def test_badge_in_layout():
    s = L.read_text()
    assert 'href="https://ceiba.to/#botmarket"' in s
    assert "https://ceiba.to/badge.js" in s and "dataset.ceiba = 'botmarket'" in s
