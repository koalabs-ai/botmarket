"""x402 Bazaar — Coinbase CDP discovery list of x402-paid resources.

    GET https://api.cdp.coinbase.com/platform/v2/x402/discovery/resources?limit=1000&offset=N
    {"items": [{"resource": "https://api.onesource.io/api/chain/erc20-balance",
                "description": ..., "type": "http",
                "accepts": [{"scheme": "exact", "network": "eip155:8453",
                             "amount": "3000", "asset": "0x8335...",
                             "payTo": "0x52E2...", "extra": {"name": "USD Coin"}}],
                "quality": {"l30DaysTotalCalls": 1050, ...}}],
     "pagination": {"limit": 1000, "offset": 0, "total": 15625}}

One row per paid endpoint. Price = the cheapest ``exact`` offer; USDC-like
assets (6 decimals) are shown in whole units. Entries with no http(s)
resource or no calls in 30 days are skipped (anyone can list on the bazaar;
real usage is the spam filter). Descriptions are third-party text.

Usage:
    python3 -m api.scripts.ingest.x402_bazaar --limit 10 --dry-run
"""

from __future__ import annotations

import sys
import time
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Iterator
from urllib.parse import urlparse

from api.db import get_db
from api.scripts.ingest import base

SOURCE_LABEL = "x402-bazaar"
BASE = "https://api.cdp.coinbase.com/platform/v2/x402/discovery/resources"
PAGE_SIZE = 1000
PAGE_DELAY_S = 1.0
STABLE_DECIMALS = 6  # USDC / EURC on every network the bazaar lists


def _price(accepts: list[dict[str, Any]]) -> tuple[str | None, str, str | None, str | None]:
    """(price, currency, network, wallet) of the cheapest offer."""
    best: tuple[int, dict[str, Any]] | None = None
    for a in accepts:
        raw = a.get("amount") or a.get("maxAmountRequired")
        try:
            amt = int(str(raw))
        except (TypeError, ValueError):
            continue
        if best is None or amt < best[0] or (amt == best[0] and a.get("scheme") == "exact"):
            best = (amt, a)
    if best is None:
        return None, "USDC", None, None
    amt, a = best
    name = str((a.get("extra") or {}).get("name") or "")
    currency = "EURC" if "EUR" in name.upper() else "USDC"
    try:
        price = str((Decimal(amt) / (Decimal(10) ** STABLE_DECIMALS)).normalize())
    except InvalidOperation:
        price = None
    return price, currency, a.get("network"), a.get("payTo") or a.get("recipient")


def map_resource(it: dict[str, Any]) -> dict[str, Any] | None:
    url = str(it.get("resource") or "").strip()
    if not url.lower().startswith(("https://", "http://")):
        return None
    calls = int((it.get("quality") or {}).get("l30DaysTotalCalls") or 0)
    if calls <= 0:
        return None
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    path = parsed.path.rstrip("/") or "/"
    desc = str(it.get("description") or "").strip() or None
    price, currency, network, wallet = _price(it.get("accepts") or [])
    return {
        "name": f"{host}{path}"[:200],
        "slug": f"x402-{base.slugify(host + path)}"[:120],
        "description": desc,
        "url": url,
        "category": base.categorize(path, desc),
        "wallet": wallet,
        "network": network or "eip155:8453",
        "price": price,
        "currency": currency,
        "provider": host,
        "protocol": "x402",
        "calls_30d": calls,
        "status": "active",
        "source": SOURCE_LABEL,
        "source_url": BASE,
    }


def scrape(
    limit: int = 0,
    verbose: bool = False,
    fetch: Callable[..., Any] = base.fetch_json,
    page_delay: float | None = None,
) -> Iterator[dict[str, Any]]:
    if page_delay is None:
        page_delay = PAGE_DELAY_S if fetch is base.fetch_json else 0.0
    offset = 0
    seen = 0
    while True:
        page = fetch(f"{BASE}?limit={PAGE_SIZE}&offset={offset}")
        items = page.get("items") or []
        total = (page.get("pagination") or {}).get("total") or 0
        if verbose:
            print(f"  [page] {len(items)} resources (offset={offset}, total={total})")
        for it in items:
            item = map_resource(it)
            if item is None:
                continue
            yield item
            seen += 1
            if limit and seen >= limit:
                return
        offset += len(items)
        if not items or offset >= total:
            return
        if page_delay:
            time.sleep(page_delay)


def main(argv: list[str] | None = None) -> int:
    db = get_db()
    try:
        base.ensure_columns(db, "x402_services", base.X402_EXTRA_COLUMNS)
        db.commit()
    finally:
        db.close()
    return base.run_scraper(scrape, SOURCE_LABEL, argv, table="x402_services")


if __name__ == "__main__":
    sys.exit(main())
