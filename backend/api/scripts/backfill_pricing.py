"""Backfill the pricing_model facet (T-4.1) heuristically.

Rules (pure functions, no DB):

    classify_mcp_pricing(github_url, install_command, url):
      - github_url present -> 'free'   (open-source repo)
      - else install_command present -> 'free'  (locally installable)
      - else url present -> 'freemium' (hosted API/SaaS without repo;
        revisión manual muestra que casi todos son hosted APIs)
      - else -> 'unknown'

    classify_agent_pricing(url):
      - url on a self-hostable repo host (github/gitlab/huggingface) -> 'free'
      - any other http(s) url -> 'freemium' (hosted service)
      - no url -> 'unknown'   (conservador: mejor unknown que inventar)

'paid' real is NEVER inferred heuristically — only x402 services carry real
prices and that table is NOT touched by this script. `tools.pricing`
(existing TEXT column, 28 empty rows) is populated in the same pass with the
agent-style URL heuristic for consistency (values free/freemium/unknown).

Usage:
    python -m api.scripts.backfill_pricing            # dry-run (default)
    python -m api.scripts.backfill_pricing --apply    # writes to DB

Idempotent: only rows whose computed value differs are updated, and the
classification is deterministic, so re-running yields the same counts.
Requires the pricing_model columns to exist (startup migration
`_ensure_pricing_facets` in api/main.py adds them).
"""
import argparse
import sqlite3
import sys
from collections import Counter
from pathlib import Path

DB_PATH = Path(__file__).resolve().parents[2] / "data" / "botmarket.db"

# Repo hosts imply self-hostable/open-source.
SELF_HOSTABLE_HOSTS = ("github.com", "gitlab.com", "huggingface.co", "codeberg.org")


def classify_mcp_pricing(
    github_url: str | None, install_command: str | None, url: str | None
) -> str:
    """Return 'free' | 'freemium' | 'unknown' for an MCP server row."""
    if (github_url or "").strip():
        return "free"
    if (install_command or "").strip():
        return "free"
    if (url or "").strip():
        return "freemium"
    return "unknown"


def classify_agent_pricing(url: str | None) -> str:
    """Return 'free' | 'freemium' | 'unknown' for an agent (or tool) row."""
    u = (url or "").strip().lower()
    if not u:
        return "unknown"
    if any(host in u for host in SELF_HOSTABLE_HOSTS):
        return "free"
    if u.startswith("http"):
        return "freemium"
    return "unknown"


def _collect_mcp_updates(conn: sqlite3.Connection) -> list[tuple[int, str, str, str | None]]:
    rows = conn.execute(
        "SELECT id, slug, github_url, install_command, url, pricing_model "
        "FROM mcp_servers WHERE status = 'active'"
    ).fetchall()
    out = []
    for mid, slug, gh, ic, url, current in rows:
        new = classify_mcp_pricing(gh, ic, url)
        if new != current:
            out.append((mid, slug, new, current))
    return out


def _collect_agent_updates(conn: sqlite3.Connection) -> list[tuple[int, str, str, str | None]]:
    rows = conn.execute(
        "SELECT id, slug, url, pricing_model FROM agents WHERE status = 'active'"
    ).fetchall()
    out = []
    for aid, slug, url, current in rows:
        new = classify_agent_pricing(url)
        if new != current:
            out.append((aid, slug, new, current))
    return out


def _collect_tool_updates(conn: sqlite3.Connection) -> list[tuple[int, str, str, str | None]]:
    rows = conn.execute(
        "SELECT id, slug, url, pricing FROM tools WHERE status = 'active'"
    ).fetchall()
    out = []
    for tid, slug, url, current in rows:
        new = classify_agent_pricing(url)
        if new != current:
            out.append((tid, slug, new, current))
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Write changes (default: dry-run)")
    parser.add_argument("--db", default=str(DB_PATH))
    args = parser.parse_args()

    conn = sqlite3.connect(args.db)
    mcp_updates = _collect_mcp_updates(conn)
    agent_updates = _collect_agent_updates(conn)
    tool_updates = _collect_tool_updates(conn)

    print(f"{'APPLY' if args.apply else 'DRY-RUN'} — against {args.db}")
    for label, updates in (
        ("mcp_servers", mcp_updates),
        ("agents", agent_updates),
        ("tools", tool_updates),
    ):
        dist = Counter(new for _, _, new, _ in updates)
        total = ", ".join(f"{k}={v}" for k, v in sorted(dist.items()))
        print(f"  {label}: {len(updates)} updates ({total})")

    print("\nSample (up to 10 across tables):")
    for label, updates in (
        ("mcp_servers", mcp_updates),
        ("agents", agent_updates),
        ("tools", tool_updates),
    ):
        for _, slug, new, current in updates[:10]:
            print(f"  [{label}] {slug}: {current} -> {new}")

    if args.apply:
        with conn:
            conn.executemany(
                "UPDATE mcp_servers SET pricing_model = ? WHERE id = ?",
                [(new, mid) for mid, _, new, _ in mcp_updates],
            )
            conn.executemany(
                "UPDATE agents SET pricing_model = ? WHERE id = ?",
                [(new, aid) for aid, _, new, _ in agent_updates],
            )
            conn.executemany(
                "UPDATE tools SET pricing = ? WHERE id = ?",
                [(new, tid) for tid, _, new, _ in tool_updates],
            )
        print(
            f"\nApplied {len(mcp_updates) + len(agent_updates) + len(tool_updates)} updates."
        )
    else:
        print("\nDry-run only; pass --apply to write.")

    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
