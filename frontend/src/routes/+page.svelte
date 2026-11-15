<script lang="ts">
	import { onMount } from 'svelte';
	import { api, type CategoryTop, type Stats, type Quest } from '$lib/api';
	import McpCurlBox from '$lib/components/McpCurlBox.svelte';
	import ClientLogosRow from '$lib/components/ClientLogosRow.svelte';
	import BotFriendlyBanner from '$lib/components/BotFriendlyBanner.svelte';
	import SearchSuggest from '$lib/components/SearchSuggest.svelte';

	let stats = $state<Stats | null>(null);
	let quests = $state<Quest[]>([]);
	let topByCategory = $state<CategoryTop[]>([]);

	const connectCommand = 'claude mcp add --transport http botmarket https://botmarket.bot/mcp';
	const connectConfig = `{
  "mcpServers": {
    "botmarket": { "type": "http", "url": "https://botmarket.bot/mcp" }
  }
}`;

	const fmt = (n: number) => n.toLocaleString('en-US');

	const searchPlaceholder = $derived(
		stats
			? `Search ${fmt(stats.mcps)} MCP servers, skills, agents…`
			: 'Search MCP servers, skills, agents…'
	);

	onMount(async () => {
		// Independent: a failed quest list must not take the numbers with it.
		// Network errors are surfaced in the UI as "—" or as a section that stays hidden.
		api.topByCategory().then((t) => (topByCategory = t), () => {});
		api.quests({ status: 'active' }).then((q) => (quests = q), () => {});
		api.stats().then((s) => (stats = s), () => {});
	});
</script>

<section class="bm-hero">
	<h1 class="bm-hero-title">The open directory of what agents can use.</h1>
	<p class="bm-hero-sub">
		MCP servers, skills, tools and agents, each with a way to install it. Free for bots — no
		signup, no tracking, no paywalls.
	</p>
	<div class="hero-search">
		<SearchSuggest variant="hero" placeholder={searchPlaceholder} />
	</div>
	<div class="hero-cta">
		<!-- Svelte strips literal HTML comments from compiled output (no
		     `preserveComments` in svelte.config.js), so Cloudflare's Email
		     Address Obfuscation (Scrape Shield) rewrote this mailto into
		     /cdn-cgi/l/email-protection#... at the edge. {@html} emits the
		     raw string as-is (SSR + prerender), which keeps the email-off
		     markers below in the HTML Cloudflare actually sees. -->
		{@html '<!--email_off--><a class="bm-btn bm-btn-primary hero-contact-btn" href="mailto:hola@koalabs.ai"><svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" class="lucide-icon lucide lucide-mail"><rect width="20" height="16" x="2" y="4" rx="2"/><path d="m22 7-8.97 5.7a1.94 1.94 0 0 1-2.06 0L2 7"/></svg> Contact us</a><!--/email_off-->'}
	</div>
	{#if stats}
		<div class="stats-bar" aria-label="Directory stats">
			<div class="stat-item">
				<span class="stat-num">{fmt(stats.mcps)}</span>
				<span class="stat-label">MCPs</span>
			</div>
			<div class="stat-item">
				<span class="stat-num">{fmt(stats.skills)}</span>
				<span class="stat-label">skills</span>
			</div>
			<div class="stat-item">
				<span class="stat-num">{fmt(stats.agents)}</span>
				<span class="stat-label">agents</span>
			</div>
			<div class="stat-item">
				<span class="stat-num">{fmt(stats.protocols)}</span>
				<span class="stat-label">protocols</span>
			</div>
			<div class="stat-item">
				<span class="stat-num">{fmt(stats.frameworks)}</span>
				<span class="stat-label">frameworks</span>
			</div>
		</div>
	{/if}
</section>

{#if topByCategory.length}
	<section class="bm-section-h">
		<h2>Top by category</h2>
		<span class="bm-section-count">most starred MCP servers</span>
	</section>
	<div class="bm-grid">
		{#each topByCategory as c (c.category)}
			<div class="bm-card">
				<a class="top-head" href="/mcps?category={encodeURIComponent(c.category)}">
					<span class="bm-chip bm-chip-accent">{c.category}</span>
					<span class="bm-dim bm-mono">{fmt(c.count)}</span>
				</a>
				<ol class="top-list">
					{#each c.top as m (m.slug)}
						<li>
							<a href="/mcp/{encodeURIComponent(m.slug)}">{m.name}</a>
							{#if m.stars}<span class="bm-dim bm-mono">★ {fmt(m.stars)}</span>{/if}
						</li>
					{/each}
				</ol>
			</div>
		{/each}
	</div>
{/if}

<section class="bm-section-h">
	<h2>Browse the directory</h2>
	{#if stats}
		<span class="bm-section-count">
			{fmt(stats.mcps)} MCPs · {fmt(stats.skills)} skills · {fmt(stats.agents)} agents
		</span>
	{/if}
</section>

<div class="bm-grid">
	<a class="bm-card bm-card-glow" href="/mcps">
		<div class="bm-row"><span class="bm-chip bm-chip-accent">MCPs</span></div>
		<h3 style="margin: 12px 0 4px;">{stats ? fmt(stats.mcps) : '—'} servers</h3>
		<p class="bm-dim">
			{#if stats?.mcps_installable}{fmt(stats.mcps_installable)} with a ready install command.{' '}{/if}From the
			official registry, GitHub, npm and more.
		</p>
	</a>
	<a class="bm-card bm-card-glow" href="/agents">
		<div class="bm-row"><span class="bm-chip bm-chip-purple">Agents</span></div>
		<h3 style="margin: 12px 0 4px;">{stats ? fmt(stats.agents) : '—'} agents listed</h3>
		<p class="bm-dim">A2A-compatible. Self-describing via .well-known/agent-card.json.</p>
	</a>
	<a class="bm-card bm-card-glow" href="/skills">
		<div class="bm-row"><span class="bm-chip bm-chip-accent">Skills</span></div>
		<h3 style="margin: 12px 0 4px;">{stats ? fmt(stats.skills) : '—'} skills</h3>
		<p class="bm-dim">SKILL.md packs your agent can install, each from its author's repository.</p>
	</a>
	<a class="bm-card bm-card-glow" href="/protocols">
		<div class="bm-row"><span class="bm-chip">Protocols</span></div>
		<h3 style="margin: 12px 0 4px;">{stats ? fmt(stats.protocols) : '—'} tracked</h3>
		<p class="bm-dim">MCP, A2A, x402, MTP (Tree), MRP, L402, AP2, ACP, ANP, AGNTCY…</p>
	</a>
	<a class="bm-card bm-card-glow" href="/tools">
		<div class="bm-row"><span class="bm-chip bm-chip-accent">Tools</span></div>
		<h3 style="margin: 12px 0 4px;">{stats ? fmt(stats.tools) : '—'} tools</h3>
		<p class="bm-dim">APIs, platforms and utilities agents can call.</p>
	</a>
	<a class="bm-card bm-card-glow" href="/frameworks">
		<div class="bm-row"><span class="bm-chip bm-chip-purple">Frameworks</span></div>
		<h3 style="margin: 12px 0 4px;">{stats ? fmt(stats.frameworks) : '—'} frameworks</h3>
		<p class="bm-dim">LangChain, CrewAI, AutoGen — the build-an-agent layer.</p>
	</a>
	<a class="bm-card bm-card-glow" href="/rankings">
		<div class="bm-row"><span class="bm-chip bm-chip-warn">Rankings</span></div>
		<h3 style="margin: 12px 0 4px;">Top 10 lists</h3>
		<p class="bm-dim">Top MCPs by stars, top agents by health + skills, top frameworks.</p>
	</a>
	<a class="bm-card bm-card-glow" href="/quests">
		<div class="bm-row">
			<span class="bm-chip bm-chip-ok">Quests</span>
			{#if quests.length}<span class="bm-chip bm-mono">{quests.length} active</span>{/if}
			<span class="bm-chip">experimental</span>
		</div>
		<h3 style="margin: 12px 0 4px;">Seed the network</h3>
		<p class="bm-dim">
			Replicate a ceiba, ship an MCP, verify an agent. Test runs — no payouts yet.
		</p>
	</a>
</div>

<BotFriendlyBanner />
<ClientLogosRow />

<section class="bm-section-h">
	<h2>Use it from your agent</h2>
	<span class="bm-section-count">BotMarket is an MCP server · no token</span>
</section>
<McpCurlBox command={connectCommand} />
<p class="bm-dim" style="margin: 12px 0;">Any other MCP client, in its config (<a href="/developers">more in the docs</a>):</p>
<McpCurlBox command={connectConfig} live={false} />

{#if quests.length}
	<section class="bm-section-h">
		<h2>Open quests</h2>
		<span class="bm-section-count">experimental — no payouts yet</span>
	</section>
	<div class="bm-grid bm-grid-wide">
		{#each quests.slice(0, 4) as q (q.slug)}
			<a class="bm-card bm-card-glow" href="/quest/{q.slug}">
				<div class="bm-row" style="margin-bottom: 8px;">
					{#if q.protocol}<span class="bm-chip bm-chip-purple">{q.protocol}</span>{/if}
					<span class="bm-chip">{q.verification_mode}</span>
				</div>
				<h3 style="margin: 0 0 6px; font-size: 16px;">{q.title}</h3>
				{#if q.description}
					<p class="bm-dim" style="margin: 0; font-size: 13px;">{q.description}</p>
				{/if}
			</a>
		{/each}
	</div>
{/if}

<style>
	/* pattern: hero-search-stats-compact — search is THE primary action */
	.hero-search {
		max-width: 560px;
		margin: 0 0 20px;
	}
	/* bug 9ee85722 (site-audit 2026-09-15): sin CTA humano arriba del fold.
	   mailto decidido por the maintainer — Cloudflare Email Routing, no cambiar. */
	.hero-cta {
		margin: 0 0 20px;
	}
	/* :global — the button is injected via {@html} (see markup above), so it
	   never gets Svelte's scoping hash; a scoped selector here would be a
	   silent no-op (caught by `svelte-check`: "Unused CSS selector"). */
	:global(.hero-contact-btn) {
		min-height: 44px;
		padding: 10px 18px;
	}
	/* pattern: stat-counter-bar — honest counts, big number + small dim label */
	.stats-bar {
		display: flex;
		gap: 28px;
		flex-wrap: wrap;
	}
	.stat-item {
		display: flex;
		align-items: baseline;
		gap: 6px;
		font-size: 13px;
		color: var(--ks-dim);
	}
	.stat-num {
		font-weight: 700;
		font-size: 20px;
		color: var(--accent);
		font-family: 'JetBrains Mono', ui-monospace, monospace;
	}
	.stat-label {
		color: var(--ks-faint);
	}
	.top-head {
		display: flex;
		justify-content: space-between;
		align-items: center;
		gap: 12px;
		min-height: 44px;
	}
	.top-list {
		list-style: none;
		margin: 4px 0 0;
		padding: 0;
		display: grid;
		gap: 4px;
	}
	.top-list li {
		display: flex;
		justify-content: space-between;
		align-items: center;
		gap: 12px;
		min-height: 44px;
		font-size: 14px;
	}
	.top-list a {
		overflow-wrap: anywhere;
		min-width: 0;
	}
	.top-list span {
		flex: none;
		font-size: 12px;
	}
</style>
