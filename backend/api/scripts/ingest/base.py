#!/usr/bin/env python3
"""base.py — shared framework for BotMarket v3 catalog scrapers.

Every scraper in ``api.scripts.ingest`` is a thin module that maps one
external source into item dicts; this module provides the shared pieces:

- ``fetch_json(url, ...)`` — httpx GET with retries + backoff, returns JSON.
- ``upsert_item(conn, table, item)`` — provenance-aware upsert following the
  package contract (see ``api.scripts.ingest.__init__``): lookup by
  ``canonical_key`` (fallback slug), insert sets ``source``/``source_url``/
  ``sources=[label]``/``canonical_key``/``ingested_at``; update appends the
  label to ``sources``, takes ``stars=MAX``, fills EMPTY fields only (except
  that the origin source refreshes ``name``/``description``/``url``), and
  NEVER overwrites the original ``source`` label.
- ``categorize(name, description)`` — keyword rules ported from the v2
  scraper (``botmarket-v2/scripts/iterate_v2_2.py``), ~35 categories,
  first match wins, fallback ``general``.
- ``run_scraper(scraper_fn, source_label, args)`` — shared CLI:
  ``--dry-run`` / ``--limit N`` / ``--verbose``; per-item try/except so one
  bad item never aborts the run; prints one summary line
  ``source=X fetched=N inserted=N updated=N skipped=N errors=N``;
  exit 0 unless total failure (the fetch itself blew up).

Item dict keys are column names of the target table. Required: ``name``,
``slug``, ``source``, ``source_url``. Optional (used when the column exists):
``description``, ``url``, ``github_url``, ``category``, ``stars``, ``author``,
``type``, plus any other table column — unknown keys are ignored.

Usage (from a scraper module)::

    from api.scripts.ingest import base

    def scrape(limit=0):
        ...yield item dicts...

    def main(argv=None):
        return base.run_scraper(scrape, "my-source", argv)
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
import time
from datetime import datetime, timezone
from typing import Any, Callable, Iterable

import httpx

# Allow running as a script (python3 path/to/base.py) or as a module
# (python3 -m api.scripts.ingest.<scraper>). The latter is preferred because
# it picks up the package's relative DB path.
try:
    from api.db import get_db
    from api.scripts.ingest.dedupe import canonical_key
except ImportError:  # pragma: no cover
    from pathlib import Path

    HERE = Path(__file__).resolve()
    sys.path.insert(0, str(HERE.parents[3]))
    from api.db import get_db  # type: ignore
    from api.scripts.ingest.dedupe import canonical_key  # type: ignore

UA = "BotMarket-Bot/3.0 (+https://botmarket.bot)"

# ---------------------------------------------------------------------------
# categorize() — keyword rules ported from botmarket-v2 iterate_v2_2.py.
# Ordered by specificity (first match wins). Each rule:
# (category_slug, list of regex patterns matched against name+description).
# ---------------------------------------------------------------------------
RULES: list[tuple[str, list[str]]] = [
    ("crypto-web3", [
        r"\b(blockchain|web3|crypto|defi|nft|wallet|usdc|usdt|ethereum|solana|bitcoin|coinbase|binance|metamask|x402|onchain|on-chain|erc-?20|erc-?721|chain abstraction|smart contract|cosmos sdk|polkadot|aptos|sui blockchain|stablecoin|micropayment|dao tooling)\b",
    ]),
    ("vector-search", [
        r"\b(vector (db|database|store|search)|embedding|pinecone|qdrant|weaviate|milvus|chroma|pgvector|semantic search|rag retrieval)\b",
    ]),
    ("version-control", [
        r"\b(git\b|github|gitlab|bitbucket|forgejo|gitea|pull request|repository|commit history)\b",
    ]),
    ("browser-automation", [
        r"\b(playwright|puppeteer|selenium|browserbase|browser automation|headless browser|browser agent|chromium control)\b",
    ]),
    ("web-scraping", [
        r"\b(scraping|crawl|firecrawl|apify|bright ?data|web extraction|scraper|web data extraction|html to markdown)\b",
    ]),
    ("notes-knowledge", [
        r"\b(notion|obsidian|roam|logseq|evernote|onenote|knowledge base|second brain|note-taking|wiki)\b",
    ]),
    ("project-mgmt", [
        r"\b(jira|linear|asana|trello|clickup|monday\.com|basecamp|todoist|project management|sprint|backlog|kanban)\b",
    ]),
    ("crm-sales", [
        r"\b(salesforce|hubspot|pipedrive|kommo|zoho|crm\b|pipeline|leads?\b|sales pipeline)\b",
    ]),
    ("customer-support", [
        r"\b(zendesk|intercom|freshdesk|chatwoot|helpdesk|customer support|ticketing|live chat|helpscout)\b",
    ]),
    ("ecommerce", [
        r"\b(shopify|woocommerce|magento|bigcommerce|prestashop|amazon seller|ebay|etsy|product catalog|storefront|cart\b|checkout)\b",
    ]),
    ("marketing", [
        r"\b(mailchimp|sendgrid|mailgun|brevo|campaign|newsletter|marketing automation|growth hack|seo audit|ads campaign|google ads|meta ads|facebook ads|ad copy|advertis|conversational ads|monetize chatbot|adgentek)\b",
    ]),
    ("analytics", [
        r"\b(mixpanel|amplitude|posthog|plausible|google analytics|heap analytics|segment\b|product analytics|business intelligence|metabase|looker|tableau|power bi)\b",
    ]),
    ("social-media", [
        r"\b(twitter|x\.com|linkedin|reddit|instagram|facebook|tiktok|mastodon|bluesky|threads|youtube comments|discord server|telegram channel)\b",
    ]),
    ("communication", [
        r"\b(slack|discord|telegram|whatsapp|sms|twilio|email|gmail|outlook|imap|smtp|signal|wechat|teams|zoom|meet)\b",
    ]),
    ("design", [
        r"\b(figma|canva|sketch|adobe xd|design system|illustrator|photoshop)\b",
    ]),
    ("travel-location", [
        r"\b(google maps|mapbox|openstreetmap|airbnb|booking\.com|expedia|flight search|hotel search|geocoding|geolocation|navigation|travel)\b",
    ]),
    ("news", [
        r"\b(rss|news feed|hacker news|reuters|bbc|cnn|nyt|breaking news|weather forecast|noaa|openweathermap|government data|civic data)\b",
    ]),
    ("entertainment", [
        r"\b(spotify|apple music|youtube music|gaming|game server|minecraft|steam api|twitch|sports score|nba|nfl|fifa)\b",
    ]),
    ("legal", [
        r"\b(legal research|contract analysis|compliance|gdpr|hipaa\b|case law|court records|law firm|legaltech)\b",
    ]),
    ("health", [
        r"\b(healthcare|medical|fitness|workout|nutrition|patient|clinical|diagnosis|telehealth|wearable|fhir|epic ehr)\b",
    ]),
    ("iot", [
        r"\b(home assistant|smart home|iot|mqtt|zigbee|matter protocol|hue lights|sensor data|hardware control)\b",
    ]),
    ("education", [
        r"\b(coursera|udemy|khan academy|tutoring|lesson plan|courseware|lms\b|moodle|canvas lms|education|math solver|homework|study guide|flashcards|quizlet|duolingo|language learning)\b",
    ]),
    ("science-research", [
        r"\b(arxiv|pubmed|scholar|scientific|research paper|biotech|chemistry|physics|astronomy|nasa api)\b",
    ]),
    ("finance", [
        r"\b(stripe|paypal|square payment|payment processing|invoice|accounting|quickbooks|xero|plaid|bank|banking|loan|trading|brokerage|stock market|forex|expense tracker|expense report|tax prep|investment data|market intelligence|portfolio management|hedge fund|venture capital|fintech)\b",
    ]),
    ("monitoring", [
        r"\b(sentry|datadog|new relic|grafana|prometheus|observability|uptime|status page|pagerduty|opsgenie|alerting|log aggreg|elk stack|opensearch logs|opentelemetry|otel\b|incident response|investigate incidents|tracing)\b",
    ]),
    ("security", [
        r"\b(authentication|oauth|sso\b|password manager|1password|bitwarden|vault\b|secret manager|cve\b|vulnerability scan|pentest|firewall|waf\b|jwt token|bloodhound|active directory exploit|red team|blue team|nmap|burp suite|kali linux)\b",
    ]),
    ("database", [
        r"\b(postgres|postgresql|mysql|sqlite|mongodb|redis|cassandra|dynamodb|sql query|nosql|database migration|orm\b|prisma|sqlalchemy|sequelize|firestore|supabase|snowflake|bigquery|clickhouse|duckdb|neon\b)\b",
    ]),
    ("cloud", [
        r"\b(aws\b|amazon web services|gcp\b|google cloud|azure\b|cloudflare|digitalocean|heroku|fly\.io|render\.com|vercel|netlify|kubernetes|k8s|docker|terraform|ansible|s3 bucket|ec2|lambda|cloud run|cloud functions)\b",
    ]),
    ("devtools", [
        r"\b(cli\b|terminal|shell|bash|fish shell|zsh|developer tool|debugging|linter|formatter|code review|sandbox|sandboxes|api testing|postman|insomnia|file system|filesystem|reverse engineering|protocol buffer|grpc|graphql|swagger|openapi|mock server|api tester|chrome devtools|chromium devtools|build tool|task runner|monorepo)\b",
    ]),
    ("ai-ml", [
        r"\b(openai|anthropic|claude|gpt-|llama|huggingface|hugging face|fine-?tune|model training|inference|llm gateway|agent runtime|model context protocol meta|gemini|mistral|cohere|perplexity api|jina ai|rag pipeline|prompt engineering|model serving|llmops|aiops)\b",
    ]),
    ("media", [
        r"\b(text-to-speech|tts\b|elevenlabs|whisper|speech-to-text|stt\b|image generation|midjourney|stable diffusion|dall-?e|flux\b|video generation|replicate|runway|audio|podcast|transcription|voice clone|video editing|video enhancement|image segmentation|upscaling|svg icons?|sam3|video upscale|photo retouch)\b",
    ]),
    ("data", [
        r"\b(etl\b|elt\b|data pipeline|data warehouse|airflow|dbt\b|fivetran|airbyte|csv\b|parquet|spark|hadoop|kafka stream|data lake|lakehouse)\b",
    ]),
    ("search", [
        r"\b(exa search|tavily|perplexity|brave search|duckduckgo|google search|elasticsearch|opensearch|algolia|meilisearch|typesense|search engine|web search api)\b",
    ]),
    ("writing", [
        r"\b(grammarly|proofreading|content writing|copywriting|blog post|markdown editor|grammar check|spell check|grammar|tone of voice|tone\b|translation engine|translate text|summariz|summarize|content generation|article writing|paraphrase)\b",
    ]),
    ("productivity", [
        r"\b(calendar|cal\.com|google calendar|todo list|task manager|automation workflow|zapier|n8n|make\.com|reminder|pomodoro|google drive|dropbox|onedrive|workflow)\b",
    ]),
    ("code", [
        r"\b(code generation|code completion|copilot|cursor ai|coding agent|programming assistant|refactoring|code review|ide integration|vs ?code|jetbrains|neovim plugin)\b",
    ]),
]


def categorize(name: str | None, description: str | None) -> str:
    """Classify an item into the v3 taxonomy via keyword rules."""
    text = f"{name or ''} {description or ''}".lower()
    for slug, patterns in RULES:
        for p in patterns:
            if re.search(p, text, re.IGNORECASE):
                return slug
    return "general"


def slugify(text: str) -> str:
    """Lowercase kebab-case slug from arbitrary text."""
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s or "item"


def utc_now() -> str:
    """UTC timestamp as ISO-8601 with Z suffix (string-comparable)."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


# ---------------------------------------------------------------------------
# fetch_json
# ---------------------------------------------------------------------------

def _retry_after_seconds(value: str | None) -> float | None:
    """Seconds to wait from a Retry-After header: delta-seconds, or an
    HTTP-date (RFC 7231 §7.1.3). None if missing or unparseable."""
    if not value:
        return None
    value = value.strip()
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        from email.utils import parsedate_to_datetime
        dt = parsedate_to_datetime(value)
        if dt is None:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return max(0.0, (dt - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError):
        return None


def fetch_json(
    url: str,
    *,
    retries: int = 2,
    timeout: float = 15,
    headers: dict[str, str] | None = None,
    max_429_retries: int = 5,
    max_retry_after: float = 60.0,
    sleep: Callable[[float], None] = time.sleep,
) -> Any:
    """GET `url` and return parsed JSON. `retries` extra attempts with
    exponential backoff (0.5s, 1s, 2s...) on network/5xx errors. A 429
    response gets its own bounded budget (`max_429_retries`, separate from
    `retries`): it waits for the server's Retry-After header — capped at
    `max_retry_after`s, or an exponential fallback when the header is
    missing — instead of giving up or burning a network-error attempt.
    Raises on total failure."""
    hdrs = {"User-Agent": UA, "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    last_exc: Exception | None = None
    retries_429 = 0
    for attempt in range(1 + retries):
        try:
            with httpx.Client(
                timeout=httpx.Timeout(timeout), follow_redirects=True
            ) as client:
                while True:
                    resp = client.get(url, headers=hdrs)
                    if resp.status_code != 429 or retries_429 >= max_429_retries:
                        break
                    retries_429 += 1
                    delay = _retry_after_seconds(resp.headers.get("Retry-After"))
                    if delay is None:
                        delay = 0.5 * (2 ** retries_429)
                    sleep(min(delay, max_retry_after))
                resp.raise_for_status()
                return resp.json()
        except Exception as exc:  # httpx errors, JSON decode errors
            last_exc = exc
            if attempt < retries:
                sleep(0.5 * (2 ** attempt))
    raise RuntimeError(
        f"fetch_json failed after {1 + retries} attempts "
        f"(+{retries_429} 429 waits): {url}: {last_exc}"
    )


# ---------------------------------------------------------------------------
# upsert_item
# ---------------------------------------------------------------------------

# Item keys handled specially by the upsert logic — everything else in the
# item dict is a plain column value (insert) / fill-if-empty (update).
_PROVENANCE_KEYS = {"source", "source_url", "sources", "canonical_key", "ingested_at"}
_IDENTITY_KEYS = {"id", "slug"}
_NEVER_FILL = _PROVENANCE_KEYS | _IDENTITY_KEYS | {"stars"}
# Fields the ORIGIN source (the row's ``source`` label) may overwrite on a
# re-run. Fill-only froze every listing at its first ingest: an author who
# shipped v2 kept the v1 description forever (PaKi Curator, 2026-10-08).
# Secondary sources still only fill empties.
_OWNER_REFRESH = {"name", "description", "url"}

# Popularity/openness columns (2026-10-08 open-sources rebuild) that only a
# PRIMARY source may be trusted to keep current: github_repos.py and
# npm_mcp.py read these straight from GitHub/npm, not from a third-party
# listing that mirrors (and sometimes mangles — e.g. mcp.so repeating one
# parent repo's star count across every unrelated sub-tool) someone else's
# numbers. A primary-source update OVERWRITES these unconditionally; any
# other source only fills them when empty. ``stars`` keeps its own
# MAX-of-both-sides rule above, independent of this set.
FRESHNESS_FIELDS = {"license", "language", "forks", "downloads_weekly", "pushed_at", "is_open"}
PRIMARY_SOURCES = {"github", "npm"}

# ADD COLUMN spec for FRESHNESS_FIELDS (+ "stars", missing on `agents` —
# map_repo() always fills it, but upsert_item() silently drops any item key
# that isn't an actual column, so it never landed there) — pass to
# ``ensure_columns`` for each catalog table that should carry
# popularity/openness data (mcp_servers, agents, tools, skills, frameworks).
# Idempotent, like every other ensure_columns call.
CATALOG_FRESHNESS_COLUMNS = {
    "license": "TEXT", "language": "TEXT", "forks": "INTEGER",
    "downloads_weekly": "INTEGER", "pushed_at": "TEXT", "is_open": "INTEGER",
    "stars": "INTEGER DEFAULT 0",
}


def _col_names(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


# Provenance columns x402_services lacked until the Coinbase bazaar source
# (2026-09-18). Shared with the API startup migration.
X402_EXTRA_COLUMNS = {
    "source": "TEXT", "source_url": "TEXT", "sources": "TEXT",
    "ingested_at": "TEXT", "calls_30d": "INTEGER",
}


def ensure_columns(conn: sqlite3.Connection, table: str, columns: dict[str, str]) -> None:
    """Idempotent ADD COLUMN for every missing column."""
    cols = _col_names(conn, table)
    for name, sqltype in columns.items():
        if name not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {sqltype}")


_URL_FIELDS = ("url", "github_url", "icon_url", "provider_url", "homepage")


def _clean_urls(item: dict[str, Any]) -> None:
    """Third-party catalogs feed hrefs on the site: only http(s) survives."""
    for f in _URL_FIELDS:
        v = item.get(f)
        if v and not str(v).lower().startswith(("https://", "http://")):
            item[f] = None


def _parse_sources(raw: Any) -> list[str]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [str(s) for s in parsed if s]
    except (ValueError, TypeError):
        pass
    return []


def upsert_item(conn: sqlite3.Connection, table: str, item: dict[str, Any]) -> str:
    """Insert or merge one item. Returns "inserted" | "updated" | "skipped".

    Lookup order: ``canonical_key`` (computed from url/github_url when the
    column exists), then ``slug``. On update the label is appended to
    ``sources``, ``stars`` becomes MAX(existing, new), empty fields are
    filled (the origin source also refreshes name/description/url),
    FRESHNESS_FIELDS (license/language/forks/downloads_weekly/pushed_at/
    is_open) are overwritten unconditionally when the update's source is a
    PRIMARY_SOURCES label (github/npm) and fill-if-empty otherwise, and
    ``source``/``source_url`` are never overwritten. "skipped" means the row
    already existed and nothing changed.
    """
    label = item.get("source")
    if not label:
        raise ValueError("item is missing required 'source' label")
    if not item.get("slug"):
        raise ValueError("item is missing required 'slug'")
    if not item.get("name"):
        raise ValueError("item is missing required 'name'")
    _clean_urls(item)

    cols = _col_names(conn, table)
    has_key = "canonical_key" in cols
    key = canonical_key(item.get("url"), item.get("github_url")) if has_key else None

    row = None
    if key:
        row = conn.execute(
            f"SELECT * FROM {table} WHERE canonical_key = ?", (key,)
        ).fetchone()
    if row is None:
        row = conn.execute(
            f"SELECT * FROM {table} WHERE slug = ?", (item["slug"],)
        ).fetchone()

    data_cols = [c for c in cols if c in item and c not in _PROVENANCE_KEYS]

    if row is None:
        ins: dict[str, Any] = {c: item[c] for c in data_cols}
        if "source" in cols:
            ins["source"] = label
        if "source_url" in cols:
            ins["source_url"] = item.get("source_url")
        if "sources" in cols:
            ins["sources"] = json.dumps([label])
        if has_key:
            ins["canonical_key"] = key
        if "ingested_at" in cols:
            ins["ingested_at"] = utc_now()
        try:
            conn.execute(
                f"INSERT INTO {table}({','.join(ins)}) VALUES({','.join('?' * len(ins))})",
                tuple(ins.values()),
            )
        except sqlite3.IntegrityError:
            # Slug taken by a different canonical row: disambiguate and retry.
            ins["slug"] = f"{item['slug']}-{label}"
            conn.execute(
                f"INSERT INTO {table}({','.join(ins)}) VALUES({','.join('?' * len(ins))})",
                tuple(ins.values()),
            )
        return "inserted"

    # Update path: merge only.
    sets: list[str] = []
    params: list[Any] = []

    if "sources" in cols:
        sources = _parse_sources(row["sources"])
        if row["source"] and row["source"] not in sources:
            sources.append(row["source"])
        if label not in sources:
            sources.append(label)
            sets.append("sources = ?")
            params.append(json.dumps(sources))

    if "stars" in cols and "stars" in item:
        new_stars = item.get("stars") or 0
        old_stars = row["stars"] or 0
        if new_stars > old_stars:
            sets.append("stars = ?")
            params.append(new_stars)

    is_owner = "source" in cols and row["source"] == label
    is_primary = label in PRIMARY_SOURCES
    for c in data_cols:
        if c in _NEVER_FILL:
            continue
        val = item.get(c)
        if val in (None, ""):
            continue
        existing = row[c]
        if c in FRESHNESS_FIELDS:
            # Primary source (github/npm): always refresh. Anyone else:
            # fill-if-empty only — never let a secondary listing clobber a
            # number GitHub/npm already established.
            if is_primary or existing is None or existing == "":
                sets.append(f"{c} = ?")
                params.append(val)
            continue
        if existing is None or existing == "" or (
            is_owner and c in _OWNER_REFRESH and existing != val
        ):
            sets.append(f"{c} = ?")
            params.append(val)

    if has_key and key and not row["canonical_key"]:
        sets.append("canonical_key = ?")
        params.append(key)

    if not sets:
        return "skipped"
    params.append(row["id"])
    conn.execute(f"UPDATE {table} SET {', '.join(sets)} WHERE id = ?", tuple(params))
    return "updated"


# ---------------------------------------------------------------------------
# ingest + run_scraper CLI
# ---------------------------------------------------------------------------

def ingest_items(
    conn: sqlite3.Connection,
    table: str,
    items: Iterable[dict[str, Any]],
    source_label: str,
    *,
    verbose: bool = False,
) -> dict[str, int]:
    """Upsert every item; one bad item never aborts the run."""
    counts = {"fetched": 0, "inserted": 0, "updated": 0, "skipped": 0, "errors": 0}
    for item in items:
        counts["fetched"] += 1
        try:
            result = upsert_item(conn, table, item)
            counts[result] += 1
            if verbose:
                print(f"  [{result:8}] {item.get('slug')}")
        except Exception as exc:  # noqa: BLE001 — per-item isolation
            counts["errors"] += 1
            print(f"  [error   ] {item.get('slug', '?')}: {exc}", file=sys.stderr)
    return counts


def summary_line(source_label: str, counts: dict[str, int]) -> str:
    return (
        f"source={source_label} fetched={counts['fetched']} "
        f"inserted={counts['inserted']} updated={counts['updated']} "
        f"skipped={counts['skipped']} errors={counts['errors']}"
    )


def run_scraper(
    scraper_fn: Callable[..., Iterable[dict[str, Any]]],
    source_label: str,
    args: list[str] | None = None,
    *,
    table: str = "mcp_servers",
) -> int:
    """Shared scraper CLI. `scraper_fn(limit=..., verbose=...)` yields item
    dicts. Exit 0 unless total failure (fetch/DB blow-up)."""
    parser = argparse.ArgumentParser(
        prog=f"python3 -m api.scripts.ingest (source={source_label})",
        description=f"Ingest catalog items from source '{source_label}' into {table}.",
    )
    parser.add_argument("--dry-run", action="store_true",
                        help="fetch + upsert but roll back (nothing written)")
    parser.add_argument("--limit", type=int, default=0,
                        help="process at most N items (0 = all)")
    parser.add_argument("--verbose", action="store_true", help="per-item output")
    ns = parser.parse_args(args)

    try:
        db = get_db()
        db.execute("SELECT 1")
    except Exception as exc:
        print(f"error: DB unreachable: {exc}", file=sys.stderr)
        return 2

    try:
        try:
            items = list(scraper_fn(limit=ns.limit, verbose=ns.verbose))
        except Exception as exc:  # total failure: the source itself failed
            print(f"error: fetch failed for source={source_label}: {exc}",
                  file=sys.stderr)
            return 1

        counts = ingest_items(db, table, items, source_label, verbose=ns.verbose)
        line = summary_line(source_label, counts)
        if ns.dry_run:
            db.rollback()
            print(f"{line} (dry-run, nothing written)")
        else:
            db.commit()
            print(line)
        return 0
    except Exception as exc:  # noqa: BLE001 — CLI boundary
        db.rollback()
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        db.close()
