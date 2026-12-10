<!-- koa-design: 2026.11.14 -->
<script lang="ts">
	import DetailStats from '$lib/components/DetailStats.svelte';
	import StateBox from '$lib/components/StateBox.svelte';
	import Sources from '$lib/components/Sources.svelte';
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { api, type Mcp } from '$lib/api';
	import CopyCommand from '$lib/components/CopyCommand.svelte';
	import { ago, day, installKind, monogram, num } from '$lib/market';

	let mcp = $state<Mcp | null>(null);
	let loading = $state(true);
	let err = $state<string | null>(null);
	const configText = $derived(mcp?.install?.config ? JSON.stringify(mcp.install.config, null, 2) : null);

	onMount(async () => {
		try {
			mcp = await api.mcp(page.params.slug ?? '');
		} catch (e) {
			err = (e as Error).message;
		} finally {
			loading = false;
		}
	});
</script>

<svelte:head><title>{mcp?.name ?? 'MCP'} | BotMarket</title></svelte:head>

{#if loading}
	<StateBox kind="loading" what="this MCP server" />
{:else if err || !mcp}
	<StateBox kind="empty" what="MCP server with that name">
		It may have been merged into another listing. <a href="/mcps">Browse all MCP servers</a>.
	</StateBox>
{:else}
	<section class="head">
		<p class="bm-crumb"><a href="/mcps">MCP servers</a> /</p>
		<div class="head-row">
			<span class="mark" aria-hidden="true">{monogram(mcp.name)}</span>
			<div class="head-text">
				<h1>{mcp.name}</h1>
				<p class="by">
					{#if mcp.author}{mcp.author}{/if}
					{#if mcp.category}
						<a class="bm-chip bm-chip-accent" href="/mcps?category={encodeURIComponent(mcp.category)}">{mcp.category}</a>
					{/if}
					{#if installKind(mcp.install_kind ?? mcp.install?.kind)}
						<span class="bm-chip bm-chip-ok">{installKind(mcp.install_kind ?? mcp.install?.kind)}</span>
					{/if}
					{#if mcp.language}<span class="bm-chip">{mcp.language}</span>{/if}
					{#if mcp.repo_status === 'archived'}<span class="bm-chip bm-chip-warn">archived</span>{/if}
				</p>
			</div>
		</div>
		{#if mcp.install?.command}
			<div class="head-cmd"><CopyCommand command={mcp.install.command} label="Copy install command" /></div>
		{/if}
	</section>

	<!-- Every figure here is a stored field. There is no history table, so there
	     is no change-over-time row and no sparkline (see the brand doc). -->
	<DetailStats
		label="Figures we hold for this server"
		stats={[
			{
				label: 'Stars',
				value: mcp.stars,
				note: mcp.stars_scope === 'repo-shared' ? 'of the parent repository' : null,
				title: mcp.stars_scope === 'repo-shared' ? 'Stars of the parent repository, not of this server alone' : undefined
			},
			{ label: 'Forks', value: mcp.forks },
			{ label: 'Downloads', value: mcp.downloads_weekly, note: 'last 7 days' },
			{ label: 'Last push', value: ago(mcp.pushed_at), title: mcp.pushed_at ?? 'no push date recorded' },
			{ label: 'Licence', value: mcp.license ?? null },
			{ label: 'Language', value: mcp.language ?? null },
			{ label: 'First indexed', value: day(mcp.ingested_at ?? mcp.created_at) },
			{ label: 'Catalogs', value: mcp.attribution?.length ?? null }
		]}
	/>

	{#if mcp.description}
		<section class="about">
			<h2>About</h2>
			<p>{mcp.description}</p>
		</section>
	{/if}

	{#if mcp.duplicate_of}
		<div class="bm-card" style="margin-bottom: 16px;">
			This listing is a duplicate. <a href="/mcp/{mcp.duplicate_of}" data-sveltekit-reload>See the main listing</a>.
		</div>
	{/if}

	{#if mcp.install}
		<section class="bm-section-h"><h2>Install</h2></section>
		{#if mcp.install.command}
			<CopyCommand command={mcp.install.command} />
		{/if}
		{#if configText}
			<p class="bm-dim">Or in your MCP client's config:</p>
			<CopyCommand command={configText} label="Copy config" />
		{/if}
		{#if mcp.install.needs.length}
			<p>You will need to supply: <span class="bm-mono">{mcp.install.needs.join(', ')}</span></p>
		{/if}
		<p class="bm-dim" style="font-size: 13px;">{mcp.install.note}</p>
	{/if}

	{#if mcp.url || mcp.github_url || mcp.docs_url || mcp.setup_url}
		<section class="bm-section-h"><h2>Links</h2></section>
		<div class="bm-row">
			{#if mcp.url}<a class="bm-btn" href={mcp.url} target="_blank" rel="noopener">Website</a>{/if}
			{#if mcp.github_url}<a class="bm-btn" href={mcp.github_url} target="_blank" rel="noopener">GitHub</a>{/if}
			{#if mcp.docs_url}<a class="bm-btn" href={mcp.docs_url} target="_blank" rel="noopener">API docs</a>{/if}
			{#if mcp.setup_url}<a class="bm-btn" href={mcp.setup_url} target="_blank" rel="noopener">MCP setup</a>{/if}
		</div>
	{/if}

	<Sources attribution={mcp.attribution} />
{/if}

<style>
	.head {
		margin: 24px 0 16px;
	}
	.head-row {
		display: flex;
		align-items: center;
		gap: 12px;
	}
	.mark {
		flex: none;
		width: 42px;
		height: 42px;
		border-radius: 8px;
		border: 1px solid var(--ks-border);
		background: var(--ks-surface);
		display: grid;
		place-items: center;
		font-size: 15px;
		font-weight: 550;
		color: var(--ks-dim);
	}
	.head-text {
		min-width: 0;
	}
	.head-text h1 {
		margin: 0;
		font-size: 25px;
		line-height: 1.2;
		overflow-wrap: anywhere;
	}
	.by {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 8px;
		margin: 4px 0 0;
		font-size: 13px;
		color: var(--ks-dim);
	}
	.head-cmd {
		margin-top: 16px;
		max-width: 680px;
	}
	.about {
		margin: 0 0 24px;
	}
	.about h2 {
		font-size: 14px;
		margin: 0 0 8px;
	}
	.about p {
		margin: 0;
		max-width: 70ch;
		color: var(--ks-dim);
	}
	@media (max-width: 720px) {
		.head-text h1 {
			font-size: 21px;
		}
	}
</style>
