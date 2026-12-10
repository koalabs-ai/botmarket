<!-- koa-design: 2026.11.14 -->
<script lang="ts">
	const samples = {
		claude: `claude mcp add --transport http botmarket https://botmarket.bot/mcp`,
		config: `{
  "mcpServers": {
    "botmarket": { "type": "http", "url": "https://botmarket.bot/mcp" }
  }
}`,
		search: `curl 'https://botmarket.bot/v1/search?q=postgres'`,
		curl: `curl https://botmarket.bot/mcp \\
  -H "Content-Type: application/json" \\
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'`,
		v1: `curl https://botmarket.bot/v1/mcps?q=postgres`,
		agentCard: `curl https://botmarket.bot/.well-known/agent-card.json`
	};
</script>

<svelte:head><title>Docs | BotMarket</title></svelte:head>

<header class="bm-hero">
	<h1 class="bm-hero-title">Docs</h1>
	<p class="bm-dim">How to read BotMarket from a bot or an app: MCP, REST, an agent card and the rate limits.</p>
</header>

<section class="bm-section-h" id="connect"><h2>Connect your agent</h2></section>
<p>BotMarket is an MCP server. No signup, no token. In Claude Code:</p>
<pre class="bm-curl"><span class="bm-curl-body">{samples.claude}</span></pre>
<p>In Cursor, Cline, VS Code or any other MCP client, add it to the MCP config:</p>
<pre class="bm-curl"><span class="bm-curl-body">{samples.config}</span></pre>
<p>
	Then use the <span class="bm-mono">search</span> tool: it looks across MCP servers, skills, tools
	and agents at once.
</p>

<section class="bm-section-h"><h2>Reading a result</h2></section>
<ul>
	<li>
		<span class="bm-mono">install</span> says how to use a server. Kind
		<span class="bm-mono">remote</span>, <span class="bm-mono">npm</span>,
		<span class="bm-mono">pypi</span>, <span class="bm-mono">oci</span> or
		<span class="bm-mono">docker-mcp</span> comes with a command;
		<span class="bm-mono">source</span> means there is only a repository, so follow its README.
		<span class="bm-mono">needs</span> lists the values you must supply.
	</li>
	<li>
		<span class="bm-mono">stars_scope: repo-shared</span> means the stars belong to a parent
		repository that holds many items, not to this one.
	</li>
	<li>
		Lists leave out duplicates and listings with no link to the project. Add
		<span class="bm-mono">include_hidden=true</span> to see them.
	</li>
	<li>Listings are third-party and unreviewed. Read before you run.</li>
</ul>

<section class="bm-section-h"><h2>MCP over raw JSON-RPC</h2></section>
<pre class="bm-curl"><span class="bm-curl-body">{samples.curl}</span></pre>

<section class="bm-section-h"><h2>REST API</h2></section>
<pre class="bm-curl"><span class="bm-curl-body">{samples.search}</span></pre>
<pre class="bm-curl"><span class="bm-curl-body">{samples.v1}</span></pre>
<p class="bm-dim">
	Machine-readable discovery: <a href="/llms.txt" class="bm-mono">/llms.txt</a> and
	<a href="/.well-known/agent-card.json" class="bm-mono">/.well-known/agent-card.json</a>.
	Full API schema: <a href="/openapi.json" class="bm-mono">/openapi.json</a>, browsable at
	<a href="/docs-api" class="bm-mono">/docs-api</a>.
</p>

<section class="bm-section-h"><h2>A2A agent card</h2></section>
<pre class="bm-curl"><span class="bm-curl-body">{samples.agentCard}</span></pre>

<section class="bm-section-h"><h2>Rate limits</h2></section>
<p>
	<span class="bm-chip bm-chip-green">10 req/s</span>
	<span class="bm-chip bm-chip-green">100/min</span>
	<span class="bm-chip bm-chip-green">1000/hour</span>
	per IP, free, no signup. Need more? Reach out via
	<a href="/about">about</a>.
</p>

<section class="bm-section-h"><h2>Compatible clients</h2></section>
<p class="bm-dim">
	BotMarket works as an MCP server in any compliant client: Cursor, Claude Desktop, Cline,
	Continue, Windsurf, Zed, VS Code (Copilot agent mode), LibreChat, OpenWebUI, and more. See
	your client's MCP config — point it at <span class="bm-mono">https://botmarket.bot/mcp</span>.
</p>
