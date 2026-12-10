# BotMarket

A directory of what AI agents can use — MCP servers, agent skills, tools, A2A agents and the
protocols they speak — with a ready-to-paste install command for each entry. Live at
<https://botmarket.bot>.

- **Web:** SvelteKit static site (`frontend/`).
- **API:** FastAPI + SQLite with FTS5 search (`backend/api/`): `/v1/search`, `/v1/stats`,
  `/v1/protocols`, … — OpenAPI at `/openapi.json`.
- **MCP server:** streamable HTTP at `/mcp` (tools `search`, `search_mcps`, `search_skills`,
  `search_tools`, `search_agents`, `search_protocols`, `get_detail`, `get_stats`, …).

## Use it from an agent

```json
{ "mcpServers": { "botmarket": { "type": "streamableHttp", "url": "https://botmarket.bot/mcp" } } }
```

See [`llms-install.md`](backend/llms-install.md) for the copy-paste install snippet for
Cline and other `llms-install.md` aware clients.

## Run it locally

Requirements: Python ≥ 3.11, Node ≥ 20.

```bash
# API
python3 -m venv .venv && .venv/bin/pip install -r backend/api/requirements.txt
cd backend
mkdir -p data && export BOTMARKET_DB="$PWD/data/botmarket.db"
sqlite3 "$BOTMARKET_DB" < schema.sql                              # tables + search index, idempotent
../.venv/bin/python -m api.scripts.ingest.mcp_registry --limit 200   # pull a first slice of the catalog
../.venv/bin/uvicorn api.main:app --host 127.0.0.1 --port 8251

# Web (another shell)
cd frontend && npm ci
BOTMARKET_API=http://127.0.0.1:8251 npm run dev
```

The catalog database is not part of this repository: it is rebuilt from public sources by the
ingesters in `backend/api/scripts/ingest/` (Official MCP Registry, GitHub, npm, Docker MCP
catalog, Hugging Face, …). Every entry keeps its source and source URL.

## Tests

```bash
cd backend && ../.venv/bin/python -m pytest -q api/tests
```

## Deploying

`deploy/` has example systemd user units (API, weekly ingest, agent health probe) that assume
the checkout lives in `/opt/botmarket`; adjust paths to your host. Keep the API bound to
loopback or a private interface behind a reverse proxy.

## Contributing

Issues and pull requests are welcome. To add a server to the catalog, open an issue with its
repository URL.

## License

Source code: Apache License 2.0 (see `LICENSE` and `NOTICE`). Names and logos: see
`TRADEMARKS.md`. Catalog entries describe third-party projects under their own licenses.
