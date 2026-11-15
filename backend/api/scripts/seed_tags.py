"""Seed use-case tags on mcp_servers and agents from keyword rules.

Taxonomy (closed list, ~20 lowercase tags) — each tag maps to plain lowercase
substring keywords matched over name + description + capabilities + category:

    transcription: transcri
    tts:           tts, text-to-speech, text to speech
    audio:         audio, podcast, music, speech
    image-generation: image generation, image-generation, text-to-image,
                   diffusion, dalle, stable-diffusion
    video-editing: video edit, ffmpeg
    pdf:           pdf
    scraping:      scrap, crawl
    search:        search
    database:      database, postgres, mysql, sqlite, mongo, redis, sql
    filesystem:    filesystem, file system
    git:           git, github, gitlab
    calendar:      calendar, ical
    email:         email, gmail, smtp, imap
    chat:          chat, slack, discord, telegram, whatsapp
    payments:      payment, stripe, paypal, checkout, usdc, x402
    crypto:        crypto, bitcoin, ethereum, blockchain, wallet
    monitoring:    monitor, observability, metrics, grafana, prometheus
    translation:   translat
    summarization: summar
    embeddings:    embedding
    automation:    automat, workflow, zapier
    weather:       weather
    maps:          maps, geocod, openstreetmap
    code-review:   code review, code-review
    browser:       browser, playwright, puppeteer

Storage format: comma-separated lowercase string (e.g. "database,search"),
same convention as protocols.tags. A row can carry several tags; order is
alphabetical (deterministic → idempotent re-runs).

Usage:
    python -m api.scripts.seed_tags            # dry-run (default, no writes)
    python -m api.scripts.seed_tags --apply    # writes to DB

Idempotent: classification is deterministic and tags are fully recomputed per
row, so re-running yields the same values.
"""
import argparse
import sqlite3
import sys
from collections import Counter
from pathlib import Path

DB_PATH = Path(__file__).resolve().parents[2] / "data" / "botmarket.db"

TAG_KEYWORDS: dict[str, list[str]] = {
    "transcription": ["transcri"],
    "tts": ["tts", "text-to-speech", "text to speech"],
    "audio": ["audio", "podcast", "music", "speech"],
    "image-generation": [
        "image generation", "image-generation", "text-to-image",
        "diffusion", "dalle", "stable-diffusion",
    ],
    "video-editing": ["video edit", "ffmpeg"],
    "pdf": ["pdf"],
    "scraping": ["scrap", "crawl"],
    "search": ["search"],
    "database": ["database", "postgres", "mysql", "sqlite", "mongo", "redis", "sql"],
    "filesystem": ["filesystem", "file system"],
    "git": ["git", "github", "gitlab"],
    "calendar": ["calendar", "ical"],
    "email": ["email", "gmail", "smtp", "imap"],
    "chat": ["chat", "slack", "discord", "telegram", "whatsapp"],
    "payments": ["payment", "stripe", "paypal", "checkout", "usdc", "x402"],
    "crypto": ["crypto", "bitcoin", "ethereum", "blockchain", "wallet"],
    "monitoring": ["monitor", "observability", "metrics", "grafana", "prometheus"],
    "translation": ["translat"],
    "summarization": ["summar"],
    "embeddings": ["embedding"],
    "automation": ["automat", "workflow", "zapier"],
    "weather": ["weather"],
    "maps": ["maps", "geocod", "openstreetmap"],
    "code-review": ["code review", "code-review"],
    "browser": ["browser", "playwright", "puppeteer"],
}


def classify_tags(
    name: str,
    description: str,
    capabilities: str | None,
    category: str | None,
) -> list[str]:
    """Return the sorted list of use-case tags matching this entity (may be [])."""
    text = " ".join(
        part for part in (name or "", description or "", capabilities or "", category or "") if part
    ).lower()
    if not text.strip():
        return []
    return sorted(
        tag for tag, kws in TAG_KEYWORDS.items() if any(kw in text for kw in kws)
    )


def collect(conn: sqlite3.Connection, table: str) -> list[tuple[int, str, str]]:
    """Return (id, slug, new_tags_csv) for every active row, recomputed."""
    extra = ", capabilities" if table == "mcp_servers" else ""
    rows = conn.execute(
        f"SELECT id, slug, name, description{extra}, category FROM {table}"
        " WHERE status = 'active'"
    ).fetchall()
    out = []
    for row in rows:
        rid, slug, name, desc = row[0], row[1], row[2], row[3]
        caps = row[4] if table == "mcp_servers" else None
        cat = row[5] if table == "mcp_servers" else row[4]
        out.append((rid, slug, ",".join(classify_tags(name, desc, caps, cat))))
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Write changes (default: dry-run)")
    parser.add_argument("--db", default=str(DB_PATH))
    args = parser.parse_args()

    conn = sqlite3.connect(args.db)
    dist: Counter[str] = Counter()
    changed = {"mcp_servers": 0, "agents": 0}
    sample: list[str] = []

    with conn:
        for table in ("mcp_servers", "agents"):
            rows = collect(conn, table)
            current = dict(
                conn.execute(f"SELECT id, COALESCE(tags, '') FROM {table}").fetchall()
            )
            updates = []
            for rid, slug, csv in rows:
                for tag in csv.split(",") if csv else []:
                    dist[tag] += 1
                if current.get(rid, "") != csv:
                    changed[table] += 1
                    updates.append((csv, rid))
                    if csv and len(sample) < 10:
                        sample.append(f"  [{table}] {slug} — {csv}")
            if args.apply and updates:
                conn.executemany(f"UPDATE {table} SET tags = ? WHERE id = ?", updates)

    mode = "APPLY" if args.apply else "DRY-RUN"
    print(f"{mode} — tags recomputed against {args.db}")
    print(f"Changed rows: mcp_servers={changed['mcp_servers']} agents={changed['agents']}")
    tagged = sum(dist.values())
    print(f"\nDistribution ({len(dist)} distinct tags, {tagged} assignments):")
    for tag, n in dist.most_common():
        print(f"  {tag}: {n}")
    if sample:
        print("\nSample changes (up to 10):")
        print("\n".join(sample))
    if not args.apply:
        print("\nDry-run only; pass --apply to write.")
    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
