"""Re-tag MCPs from 'media'/'general'/'ai-ml' into audio/video/image categories.

Rules (pure function `classify_media`, no DB): lowercase keyword match over
name + description + capabilities. All keywords are plain substrings, except
`stream`, which uses a word-boundary regex (bare "stream"/"streams" only)
to avoid false positives like "streamlined" or "event streaming" data pipelines.

    audio: transcri*, tts, speech, podcast, music
    video: video, ffmpeg, youtube, stream(s)
    image: image, photo, svg, diffusion, dalle, stable-diffusion

Precedence: the category with the most keyword hits wins; on a tie the more
specific category wins: video > audio > image (a "video transcription" MCP is
primarily about video). If nothing matches, returns None and the row is left
untouched (conservative: ante la duda, no tocar).

Usage:
    python -m api.scripts.retag_media            # dry-run (default, no writes)
    python -m api.scripts.retag_media --apply    # writes to DB

Idempotent: rows already in audio/video/image are skipped, and classification
is deterministic, so re-running yields the same counts.
"""
import argparse
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path

DB_PATH = Path(__file__).resolve().parents[2] / "data" / "botmarket.db"

KEYWORDS = {
    "audio": ["transcri", "tts", "speech", "podcast", "music"],
    # `stream` only matches bare "stream"/"streams": substring matching also hit
    # "streamlined setup" and "streaming" alone is ambiguous (Kafka "event
    # streaming" is not video) — ante la duda, no tocar (12/14 stream-only hits
    # were FPs in the 2026-08-11 audit).
    "video": ["video", "ffmpeg", "youtube", r"\bstreams?\b"],
    "image": ["image", "photo", "svg", "diffusion", "dalle", "stable-diffusion"],
}

# Tie-break order: more specific media type wins.
TIE_BREAK = ["video", "audio", "image"]

# Categories eligible for re-tagging (scope of the task).
SOURCE_CATEGORIES = ("media", "general", "ai-ml")

NEW_CATEGORIES = ("audio", "video", "image")


def classify_media(name: str, description: str, capabilities: str | None) -> str | None:
    """Return 'audio' | 'video' | 'image' for clear media MCPs, else None."""
    text = " ".join(part for part in (name or "", description or "", capabilities or "") if part)
    text = text.lower()
    if not text.strip():
        return None
    hits = {cat: sum(1 for kw in kws if re.search(kw, text)) for cat, kws in KEYWORDS.items()}
    best = max(hits.values())
    if best == 0:
        return None
    winners = [cat for cat, n in hits.items() if n == best]
    if len(winners) == 1:
        return winners[0]
    for cat in TIE_BREAK:
        if cat in winners:
            return cat
    return None  # pragma: no cover


def ensure_categories(conn: sqlite3.Connection) -> None:
    for slug in NEW_CATEGORIES:
        conn.execute(
            "INSERT OR IGNORE INTO categories (name, slug, icon, description, entity_type)"
            " VALUES (?, ?, ?, ?, 'all')",
            (slug.capitalize(), slug, None, f"{slug.capitalize()} MCPs"),
        )


def collect_retags(conn: sqlite3.Connection) -> list[tuple[int, str, str, str, str]]:
    """Return rows of (id, slug, name, old_category, new_category)."""
    rows = conn.execute(
        "SELECT id, slug, name, description, capabilities, category FROM mcp_servers"
        f" WHERE status = 'active' AND category IN ({','.join('?' * len(SOURCE_CATEGORIES))})",
        SOURCE_CATEGORIES,
    ).fetchall()
    retags = []
    for mid, slug, name, desc, caps, cat in rows:
        new_cat = classify_media(name, desc, caps)
        if new_cat and new_cat != cat:
            retags.append((mid, slug, name, cat, new_cat))
    return retags


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Write changes (default: dry-run)")
    parser.add_argument("--db", default=str(DB_PATH))
    args = parser.parse_args()

    conn = sqlite3.connect(args.db)
    retags = collect_retags(conn)

    moves = Counter((old, new) for _, _, _, old, new in retags)
    print(f"{'APPLY' if args.apply else 'DRY-RUN'} — {len(retags)} re-tags against {args.db}")
    for (old, new), n in sorted(moves.items()):
        print(f"  {old} -> {new}: {n}")

    print("\nSample (up to 10):")
    for _, slug, name, old, new in retags[:10]:
        print(f"  [{old} -> {new}] {slug} — {name}")

    if args.apply:
        with conn:
            ensure_categories(conn)
            conn.executemany(
                "UPDATE mcp_servers SET category = ? WHERE id = ?",
                [(new, mid) for mid, _, _, _, new in retags],
            )
        print(f"\nApplied {len(retags)} updates.")
    else:
        print("\nDry-run only; pass --apply to write.")

    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
