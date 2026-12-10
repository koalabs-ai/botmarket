<!-- koa-design: 2026.11.14 -->
<script lang="ts">
	import StateBox from '$lib/components/StateBox.svelte';
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { api, type Protocol } from '$lib/api';
	import FilterChips from '$lib/components/FilterChips.svelte';

	const KIND_LABEL: Record<string, string> = {
		payments: 'Payments',
		agents: 'Agents',
		context: 'Context',
		discovery: 'Discovery',
		identity: 'Identity'
	};
	const KIND_OPTIONS = Object.entries(KIND_LABEL).map(([value, label]) => ({ value, label }));

	let protocols = $state<Protocol[]>([]);
	let loading = $state(true);
	// URL state is read in onMount — searchParams is not accessible during prerender.
	let q = $state('');
	let kind = $state<string | null>(null);

	function syncUrl() {
		const url = new URL(window.location.href);
		if (q) url.searchParams.set('q', q);
		else url.searchParams.delete('q');
		if (kind) url.searchParams.set('kind', kind);
		else url.searchParams.delete('kind');
		history.replaceState({}, '', url.toString());
	}

	async function fetchResults() {
		loading = true;
		try {
			protocols = await api.protocols({ q: q || undefined, kind: kind ?? undefined });
		} finally {
			loading = false;
		}
	}

	onMount(() => {
		q = page.url.searchParams.get('q') ?? '';
		kind = page.url.searchParams.get('kind');
		fetchResults();
	});

	async function runSearch(e: SubmitEvent) {
		e.preventDefault();
		syncUrl();
		await fetchResults();
	}

	async function pickKind(v: string | null) {
		kind = v;
		syncUrl();
		await fetchResults();
	}
</script>

<svelte:head><title>Protocols | BotMarket</title></svelte:head>

<header class="bm-hero">
	<h1 class="bm-hero-title">Protocols</h1>
	<p class="bm-dim">
		The connective tissue: MCP, A2A, x402, MTP (Tree), MRP, L402, AP2, and more.
	</p>
</header>

<form onsubmit={runSearch} class="bm-row" style="margin-bottom: 6px;">
	<input
		type="search"
		bind:value={q}
		placeholder="Search protocols (e.g. x402, payments, identity)…"
		class="list-search"
	/>
	<button class="bm-btn bm-btn-primary" type="submit">Search</button>
</form>

<FilterChips options={KIND_OPTIONS} selected={kind} onSelect={pickKind} ariaLabel="Kind" />

{#if loading}
	<StateBox kind="loading" what="protocols" />
{:else if protocols.length === 0}
	<StateBox kind="empty" what="protocols" detail="Try a different query, or clear the filters above." />
{:else}
	<div class="bm-grid bm-grid-wide" style="margin-top: 16px;">
		{#each protocols as p (p.slug)}
			<a class="bm-card bm-card-glow" href="/protocol/{p.slug}">
				<div class="bm-row" style="margin-bottom: 8px;">
					<span class="bm-chip bm-chip-accent">{KIND_LABEL[p.kind] ?? p.kind}</span>
					{#if p.status === 'active'}
						<span class="bm-chip bm-chip-ok">active</span>
					{:else}
						<span class="bm-chip">{p.status}</span>
					{/if}
					{#if p.year}<span class="bm-chip bm-mono">{p.year}</span>{/if}
				</div>
				<h3 style="margin: 0 0 4px; font-size: 17px;">{p.name}</h3>
				{#if p.sponsor}<div class="bm-faint" style="font-size:12px; margin-bottom:6px;">{p.sponsor}</div>{/if}
				{#if p.summary}
					<p class="bm-dim" style="margin: 0; font-size: 13px;">
						{p.summary.slice(0, 200)}{p.summary.length > 200 ? '…' : ''}
					</p>
				{/if}
			</a>
		{/each}
	</div>
{/if}

<style>
	.list-search {
		flex: 1;
		min-width: 240px;
		padding: 8px 12px;
	}
</style>
