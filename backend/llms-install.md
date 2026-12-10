# BotMarket MCP install

BotMarket is itself an MCP server. Add it to any MCP client that reads
`llms-install.md` (Cline, Claude Code, etc.):

```json
{"mcpServers":{"botmarket":{"type":"streamableHttp","url":"https://botmarket.bot/mcp"}}}
```

This connects to BotMarket's streamable HTTP endpoint at `https://botmarket.bot/mcp`.
No authentication is required. Tools exposed include `search`, `search_mcps`,
`search_skills`, `search_tools`, `search_agents`, `search_protocols`, `get_detail`,
`get_stats`, and others.
