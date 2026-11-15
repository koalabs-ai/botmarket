#!/usr/bin/env python3
"""seed_client_compat.py — derive `compatible_clients` for MCP rows.

Scans name+description for known client mentions and writes a JSON array to
mcp_servers.compatible_clients. Idempotent — overwrites column each run.
"""

from __future__ import annotations

import json
import re

from api.db import get_db


# (display_name, regex_pattern_case_insensitive)
CLIENTS = [
    ("cursor", r"\bcursor( ide)?\b"),
    ("claude-desktop", r"claude desktop|anthropic"),
    ("cline", r"\bcline\b"),
    ("continue", r"\bcontinue( dev| ide)?\b"),
    ("windsurf", r"\bwindsurf\b"),
    ("zed", r"\bzed( editor)?\b"),
    ("vscode", r"\bvs ?code|visual studio code|copilot agent\b"),
    ("librechat", r"\blibrechat\b"),
    ("openwebui", r"open[- ]?webui"),
    ("openai", r"openai|chat\s?gpt"),
    ("smithery", r"\bsmithery\b"),
]


def run() -> None:
    db = get_db()
    try:
        # Verify column.
        cols = [c[1] for c in db.execute("PRAGMA table_info(mcp_servers)")]
        if "compatible_clients" not in cols:
            raise SystemExit(
                "mcp_servers.compatible_clients missing — run migrate_v3_fts first"
            )

        rows = db.execute(
            "SELECT id, name, description FROM mcp_servers WHERE status='active'"
        ).fetchall()

        updated = 0
        for row in rows:
            text = f"{row['name'] or ''}  {row['description'] or ''}"
            clients = [
                name for name, pat in CLIENTS if re.search(pat, text, re.IGNORECASE)
            ]
            payload = json.dumps(clients) if clients else None
            db.execute(
                "UPDATE mcp_servers SET compatible_clients = ? WHERE id = ?",
                (payload, row["id"]),
            )
            if clients:
                updated += 1

        db.commit()
        print(f"Tagged {updated} MCPs with compatible_clients.")

        # Stats per client.
        for client_name, _ in CLIENTS:
            cnt = db.execute(
                "SELECT COUNT(*) FROM mcp_servers "
                "WHERE compatible_clients LIKE ? AND status='active'",
                (f'%"{client_name}"%',),
            ).fetchone()[0]
            print(f"  {client_name}: {cnt}")
    finally:
        db.close()


if __name__ == "__main__":
    run()
