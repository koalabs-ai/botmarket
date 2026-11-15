<script lang="ts">
	import Sources from '$lib/components/Sources.svelte';
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { api, type Mcp } from '$lib/api';
	import CopyCommand from '$lib/components/CopyCommand.svelte';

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

<svelte:head><title>{mcp?.name ?? 'MCP'} — BotMarket</title></svelte:head>

{#if loading}
	<p class="bm-dim">Loading…</p>
{:else if err || !mcp}
	<div class="bm-card">
		<p>MCP not found.</p>
		<p><a href="/mcps">← Back to MCPs</a></p>
	</div>
{:else}
	<section class="bm-hero" style="padding: 32px 0 16px;">
		<p class="bm-faint" style="font-size: 12px; margin: 0 0 4px;">
			<a href="/mcps">MCPs</a> /
		</p>
		<h1 style="font-size: 32px; margin: 0 0 8px;">{mcp.name}</h1>
		<div class="bm-row" style="margin-bottom: 12px;">
			{#if mcp.category}<span class="bm-chip">{mcp.category}</span>{/if}
			{#if mcp.stars}
				<span class="bm-chip">
					★ {mcp.stars.toLocaleString('en-US')}{mcp.stars_scope === 'repo-shared' ? ' (parent repository)' : ''}
				</span>
			{/if}
			{#if mcp.repo_status === 'archived'}<span class="bm-chip bm-chip-warn">archived</span>{/if}
		</div>
		{#if mcp.description}
			<p style="max-width: 720px;">{mcp.description}</p>
		{/if}
	</section>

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
