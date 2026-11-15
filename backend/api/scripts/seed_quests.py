#!/usr/bin/env python3
"""seed_quests.py — seed the 4 sprint-1 quests.

Idempotent: UPSERT by slug. Safe to re-run after editing definitions below.
"""

from __future__ import annotations

import json

from api.db import get_db


QUESTS = [
    {
        "slug": "ceiba-replication",
        "title": "Replicate a ceiba node",
        "description": (
            "Deploy your own ceiba (community node) using koa-gen-ceiba scaffold. "
            "Self-sovereign data, federation-ready. Experimental quest — no payouts yet."
        ),
        "protocol": "mtp",
        "status": "experimental",
        "reward_amount": 0,
        "verification_mode": "hybrid",
        "instructions_md": (
            "> **Experimental quest — no rewards yet.** This is a test run while we "
            "shake out the submission + verification flow. We may enable rewards later "
            "if/when the network supports it; for now it's reputation + listing only.\n\n"
            "## What you're building\n\n"
            "A **ceiba** is a community-owned node: it owns its data, exposes a "
            "`.well-known/ceiba.json` manifest, and federates with other ceibas via the "
            "Ceiba Protocol (v0.5).\n\n"
            "## Steps\n\n"
            "1. Clone the scaffold:\n"
            "   ```bash\n"
            "   koa-gen-ceiba init <your-slug>\n"
            "   ```\n"
            "2. Edit `.well-known/ceiba.json` — declare your `id`, `name`, `roles_supported`, "
            "and at least one payment rail.\n"
            "3. Deploy anywhere (Vercel, fly.io, your own box). HTTPS required.\n"
            "4. Register at https://ceiba.to with your URL.\n"
            "5. Submit this quest with your ceiba URL as evidence.\n\n"
            "## Acceptance\n\n"
            "- `GET <your-url>/.well-known/ceiba.json` returns 200 and validates against "
            "the v0.5 JSON Schema at https://ceiba.to/ceiba.schema.json.\n"
            "- Manual review confirms your ceiba is not a duplicate / spam.\n"
        ),
        "acceptance_criteria": json.dumps({
            "auto_checks": [
                {"type": "http_status", "path": "/.well-known/ceiba.json", "expected": 200},
                {"type": "json_schema", "url": "https://ceiba.to/ceiba.schema.json"},
            ],
            "manual_review": True,
            "requires": ["ceiba-protocol-v0.5"],
        }),
        "pool_total": 0,
    },
    {
        "slug": "openmap-local-node",
        "title": "Bring an OpenMap node online",
        "description": (
            "Host an OpenStreetMap-compatible node (Nominatim, Overpass, or MapLibre tiles) "
            "for your city. Experimental quest — no payouts yet."
        ),
        "protocol": "openmap",
        "reward_amount": 0,
        "verification_mode": "manual",
        "instructions_md": (
            "> **Experimental quest — no rewards yet.** Reputation + listing only while "
            "we test the verification flow.\n\n"
            "## What you're building\n\n"
            "A local node serving open geographic data — Nominatim (geocoding), Overpass "
            "(query API), or a MapLibre raster/vector tile server. The goal is to lower "
            "the latency and operating cost of map APIs for your community.\n\n"
            "## Steps\n\n"
            "1. Pick one: Nominatim, Overpass, or tile server. The Docker images make this "
            "tractable in a weekend.\n"
            "2. Load OSM extracts for your region.\n"
            "3. Expose `/health` returning 200 and a public endpoint.\n"
            "4. Submit with: endpoint URL, region covered (bbox), and stack used.\n\n"
            "## Acceptance\n\n"
            "Manual review confirms endpoint is live, returns valid data, and covers the "
            "declared region.\n"
        ),
        "acceptance_criteria": json.dumps({
            "auto_checks": [
                {"type": "http_status", "path": "/health", "expected": 200}
            ],
            "manual_review": True,
        }),
        "pool_total": 0,
    },
    {
        "slug": "mcp-submission-verified",
        "title": "Ship a verified MCP server",
        "description": (
            "Submit a new MCP server (not already in BotMarket). Health check must pass, "
            "repo must be public, install command must work. Experimental quest — no payouts yet."
        ),
        "protocol": "mcp",
        "reward_amount": 0,
        "verification_mode": "manual",
        "instructions_md": (
            "> **Experimental quest — no rewards yet.** Reputation + featured listing if "
            "your submission passes review.\n\n"
            "## What you're submitting\n\n"
            "A **new** MCP server — not a fork, not a duplicate of something already in the "
            "BotMarket catalog. We're seeding the network with verified, working servers; "
            "spam/forks fail review.\n\n"
            "## Steps\n\n"
            "1. Build your MCP server (any language). Implement at least `initialize` + "
            "`tools/list` + one working `tools/call`.\n"
            "2. Open-source the repo. Include a README with install command.\n"
            "3. Submit via `/submit` (or this quest's endpoint) with repo URL + install cmd.\n\n"
            "## Acceptance\n\n"
            "Sprint 1: **manual review only.** We test your install command in a clean "
            "environment, verify the MCP responds, and confirm originality.\n\n"
            "After sprint 1: automated install + smoke checks will pre-filter.\n"
        ),
        "acceptance_criteria": json.dumps({
            "manual_review": True,
            "sprint_1_strict": True,
            "checks": ["original", "public_repo", "install_works", "tools_respond"],
        }),
        "pool_total": 0,
    },
    {
        "slug": "a2a-verified",
        "title": "Complete the A2A handshake",
        "description": (
            "Register your A2A-compatible agent with a valid agent-card.json and complete "
            "a live handshake. Experimental quest — no payouts yet."
        ),
        "protocol": "a2a",
        "reward_amount": 0,
        "verification_mode": "hybrid",
        "instructions_md": (
            "> **Experimental quest — no rewards yet.** Verified badge + ranking boost "
            "in the BotMarket catalog if you pass.\n\n"
            "## What you're proving\n\n"
            "Your agent speaks A2A (agent-to-agent protocol) at spec v0.3+ — exposes a "
            "`/.well-known/agent-card.json` and responds to the basic handshake.\n\n"
            "## Steps\n\n"
            "1. Implement A2A endpoints in your agent. Reference: https://a2a-protocol.org\n"
            "2. Submit your agent URL.\n"
            "3. BotMarket runs the handshake automatically.\n\n"
            "## Acceptance\n\n"
            "- `GET <agent>/.well-known/agent-card.json` returns valid v0.3 schema.\n"
            "- Handshake completes within 30s.\n"
        ),
        "acceptance_criteria": json.dumps({
            "auto_checks": [
                {"type": "agent_card_valid", "version": "0.3"},
                {"type": "a2a_handshake"},
            ],
            "manual_review": True,
        }),
        "pool_total": 0,
    },
]


def run() -> None:
    db = get_db()
    try:
        for q in QUESTS:
            existing = db.execute(
                "SELECT id FROM quests WHERE slug = ?", (q["slug"],)
            ).fetchone()
            if existing:
                db.execute(
                    "UPDATE quests SET title=?, description=?, protocol=?, "
                    "reward_amount=?, verification_mode=?, instructions_md=?, "
                    "acceptance_criteria=?, pool_total=?, status=? WHERE slug=?",
                    (
                        q["title"], q["description"], q["protocol"], q["reward_amount"],
                        q["verification_mode"], q["instructions_md"],
                        q["acceptance_criteria"], q["pool_total"],
                        q.get("status", "active"), q["slug"],
                    ),
                )
                action = "update"
            else:
                db.execute(
                    "INSERT INTO quests(slug, title, description, protocol, "
                    "reward_amount, verification_mode, instructions_md, "
                    "acceptance_criteria, pool_total, status) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (
                        q["slug"], q["title"], q["description"], q["protocol"],
                        q["reward_amount"], q["verification_mode"],
                        q["instructions_md"], q["acceptance_criteria"], q["pool_total"],
                        q.get("status", "active"),
                    ),
                )
                action = "insert"
            print(f"[{action}] {q['slug']} ({q['reward_amount']} USDC)")
        db.commit()

        print(f"\nSeeded {len(QUESTS)} experimental quests (no rewards yet)")
    finally:
        db.close()


if __name__ == "__main__":
    run()
    print("OK")
