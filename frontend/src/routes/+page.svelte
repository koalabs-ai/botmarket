<!-- koa-design: 2026.11.14 -->
<script lang="ts">
	import { onMount } from 'svelte';
	import { api, type Mcp, type Quest } from '$lib/api';
	import { installKind } from '$lib/market';
	import McpCurlBox from '$lib/components/McpCurlBox.svelte';
	import BotFriendlyBanner from '$lib/components/BotFriendlyBanner.svelte';
	import SearchSuggest from '$lib/components/SearchSuggest.svelte';
	import StatsStrip from '$lib/components/StatsStrip.svelte';
	import Highlights from '$lib/components/Highlights.svelte';
	import MarketTable from '$lib/components/MarketTable.svelte';
	import PageHead from '$lib/components/PageHead.svelte';
	import StateBox from '$lib/components/StateBox.svelte';
	import CommunityActivity from '$lib/components/CommunityActivity.svelte';

	const TOP = 50;

	let starred = $state<Mcp[]>([]);
	let updated = $state<Mcp[]>([]);
	let categories = $state<{ value: string; label: string }[]>([]);
	let quests = $state<Quest[]>([]);
	let failed = $state(false);

	// "Ready to install" is read off the list we already have: the most starred
	// servers that ship a command. No second request, and no claim about installs
	// — nobody counts those, so there is no "most installed".
	const installable = $derived(
		starred.filter((m) => installKind(m.install_kind ?? m.install?.kind)).slice(0, 3)
	);

	const connectCommand = 'claude mcp add --transport http botmarket https://botmarket.bot/mcp';

	onMount(() => {
		api.mcpsPage({ sort: 'popular', limit: TOP }).then((p) => (starred = p.rows), () => (failed = true));
		api.mcpsPage({ sort: 'recent', limit: 3 }).then((p) => (updated = p.rows), () => {});
		api.quests({ status: 'active' }).then((q) => (quests = q), () => {});
		// Only categories that actually hold MCP servers, biggest first — a pill
		// that leads to an empty list is worse than no pill.
		api.categories().then(
			(c) =>
				(categories = c
					.filter((x) => x.counts.mcps > 0)
					.sort((a, b) => b.counts.mcps - a.counts.mcps)
					.slice(0, 10)
					.map((x) => ({ value: x.slug, label: x.slug }))),
			() => {}
		);
	});
</script>

<svelte:head><title>MCP server rankings | BotMarket</title></svelte:head>

<StatsStrip />

<PageHead
	title="Top MCP servers by stars"
	sub="Every server, skill and callable agent we can verify, with the command that installs it and a link to where each figure came from. Free, no signup."
>
	<SearchSuggest variant="hero" placeholder="Search MCP servers, skills, agents…" />
</PageHead>

<Highlights {starred} {updated} {installable} />

{#if categories.length}
	<nav class="pills" aria-label="Categories">
		<a class="pill pill-on" href="/mcps">All</a>
		{#each categories as c (c.value)}
			<a class="pill" href="/mcps?category={encodeURIComponent(c.value)}">{c.label}</a>
		{/each}
	</nav>
{/if}

{#if failed}
	<StateBox kind="error" what="rankings">
		<a href="/mcps">Open the full list of MCP servers</a>.
	</StateBox>
{:else if !starred.length}
	<StateBox kind="loading" what="rankings" reserve={1400} />
{:else}
	<MarketTable rows={starred} startRank={1} />
	<p class="more"><a href="/mcps">See all MCP servers</a></p>
{/if}

<CommunityActivity quietOnError />

<BotFriendlyBanner />

<section class="bm-section-h">
	<h2>Use it from your agent</h2>
	<span class="bm-section-count">BotMarket is an MCP server · no token</span>
</section>
<McpCurlBox command={connectCommand} />

{#if quests.length}
	<section class="bm-section-h">
		<h2>Open quests</h2>
		<span class="bm-section-count">experimental, no payouts yet</span>
	</section>
	<div class="bm-grid bm-grid-wide">
		{#each quests.slice(0, 4) as q (q.slug)}
			<a class="bm-card bm-card-glow" href="/quest/{q.slug}">
				<h3 style="margin: 0 0 6px; font-size: 15px;">{q.title}</h3>
				{#if q.description}<p class="bm-dim" style="margin: 0; font-size: 13px;">{q.description}</p>{/if}
			</a>
		{/each}
	</div>
{/if}

<style>
	.pills {
		display: flex;
		gap: 8px;
		overflow-x: auto;
		scrollbar-width: none;
		padding-bottom: 4px;
		margin: 0 0 12px;
	}
	.pills::-webkit-scrollbar {
		display: none;
	}
	.pill {
		flex: none;
		display: inline-flex;
		align-items: center;
		min-height: 32px;
		padding: 0 12px;
		border: 1px solid var(--ks-border);
		border-radius: var(--bm-radius-pill, 4px);
		font-size: 12.5px;
		color: var(--ks-dim);
		text-decoration: none;
		white-space: nowrap;
	}
	.pill:hover {
		border-color: var(--ks-border-bright);
		color: var(--ks-text);
	}
	.pill-on {
		color: var(--accent-ink);
		background: var(--accent);
		border-color: var(--accent);
	}
	.more {
		margin: 12px 0 28px;
		font-size: 13px;
	}
	@media (max-width: 720px) {
		.more a {
			display: inline-flex;
			align-items: center;
			min-height: 44px;
		}
		.pill {
			min-height: 44px;
			min-width: 44px;
			justify-content: center;
		}
	}
</style>
