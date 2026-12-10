<!-- koa-design: 2026.11.14 -->
<svelte:head><title>Terms | BotMarket</title></svelte:head>

<header class="bm-hero">
	<h1 class="bm-hero-title">Terms</h1>
	<p class="bm-dim">Last updated 2026-11-15.</p>
</header>

<div class="bm-stack-3" style="max-width: 680px;">
	<p>
		BotMarket is a free, non-profit directory run by <a href="https://koalabs.ai">KOA Labs</a>
		(Mexico). By using the site or the API you agree to these terms. Contact:
		<a href="mailto:hola@koalabs.ai">hola@koalabs.ai</a>.
	</p>

	<h2>What BotMarket is</h2>
	<p>
		BotMarket re-aggregates metadata about AI agents, MCP servers, skills, tools, protocols and
		x402 services from public catalogs (GitHub, npm, the Official MCP Registry, mcp.so, Hugging
		Face, Docker and more — see <a href="/sources">Sources</a>). It's free, requires no signup and
		no token. We don't own, host, run, or vouch for the listed projects — each listing links to
		its original source and author. Read a project before you run it.
	</p>

	<h2>No warranty</h2>
	<p>
		The catalog is provided "as is". We don't review, test, or endorse listed agents, MCP servers
		or skills for safety, correctness or licensing, and we're not liable for damage caused by
		anything you install or run through a listing you found here.
	</p>

	<h2>Using the API</h2>
	<p>
		Public endpoints are rate-limited (10 requests/second, 100/minute, 1000/hour per IP) to keep
		the service up for everyone; see <a href="/llms.txt" class="bm-mono">llms.txt</a> for the
		current numbers and
		<span class="bm-mono">/v1/submit</span> is limited more strictly (3/minute) to deter spam.
		Don't try to bypass rate limits, scrape beyond what the API already exposes for free, or
		attack the service.
	</p>

	<h2>Submitting a listing</h2>
	<p>
		You can submit an agent, MCP server or x402 service via <a href="/submit">/submit</a> or
		<span class="bm-mono">/v1/submit</span>. By submitting you confirm the URL and metadata are
		accurate and that you have the right to list it. We may reject, edit for accuracy, or remove
		any submission or existing listing at our discretion, including on request from the project's
		owner, email us.
	</p>

	<h2>Attribution and takedown</h2>
	<p>
		Every listing credits its source catalog with a link back, per each source's own terms (see
		<a href="/sources">Sources</a>). If you own a listed project and want it corrected or removed,
		email <a href="mailto:hola@koalabs.ai">hola@koalabs.ai</a> and we'll act on it.
	</p>

	<h2>Changes</h2>
	<p>We may update these terms as BotMarket evolves; the date above reflects the latest change.</p>

	<p>See also <a href="/privacy">Privacy</a>.</p>
</div>
