<!-- koa-design: 2026.11.14 -->
<script lang="ts">
	import StateBox from '$lib/components/StateBox.svelte';
	import Sources from '$lib/components/Sources.svelte';
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { api, type X402Service } from '$lib/api';
	import FilterChips from '$lib/components/FilterChips.svelte';

	const CATEGORIES = [
		'ai-ml',
		'cloud',
		'code',
		'commerce',
		'communication',
		'crypto-web3',
		'data',
		'devtools',
		'finance',
		'media',
		'search',
		'writing'
	];

	let services = $state<X402Service[]>([]);
	let loading = $state(true);
	// URL state is read in onMount — searchParams is not accessible during prerender.
	let q = $state('');
	let category = $state<string | null>(null);

	function syncUrl() {
		const url = new URL(window.location.href);
		if (q) url.searchParams.set('q', q);
		else url.searchParams.delete('q');
		if (category) url.searchParams.set('category', category);
		else url.searchParams.delete('category');
		history.replaceState({}, '', url.toString());
	}

	async function fetchResults() {
		loading = true;
		try {
			services = await api.services({
				q: q || undefined,
				category: category ?? undefined,
				limit: 200
			});
		} finally {
			loading = false;
		}
	}

	onMount(() => {
		q = page.url.searchParams.get('q') ?? '';
		category = page.url.searchParams.get('category');
		fetchResults();
	});

	async function runSearch(e: SubmitEvent) {
		e.preventDefault();
		syncUrl();
		await fetchResults();
	}

	async function pickCategory(v: string | null) {
		category = v;
		syncUrl();
		await fetchResults();
	}
</script>

<svelte:head><title>Payments | BotMarket</title></svelte:head>

<header class="bm-hero">
	<h1 class="bm-hero-title">Payments</h1>
	<p class="bm-dim">
		x402, MTP (Machine Tree Protocol), MRP and L402: services that accept agent-native payments.
	</p>
</header>

<form onsubmit={runSearch} class="bm-row" style="margin-bottom: 6px;">
	<input
		type="search"
		bind:value={q}
		placeholder="Search payment services…"
		class="list-search"
	/>
	<button class="bm-btn bm-btn-primary" type="submit">Search</button>
</form>

<FilterChips options={CATEGORIES} selected={category} onSelect={pickCategory} ariaLabel="Category" />

{#if loading}
	<StateBox kind="loading" what="x402 services" />
{:else if services.length === 0}
	<StateBox kind="empty" what="x402 services" detail="Try a different query, or clear the filters above." />
{:else}
	<p class="bm-dim" style="margin: 16px 0;">
		<span class="bm-mono">{services.length}</span> service{services.length === 1 ? '' : 's'}
		{#if q}for <span class="bm-mono">"{q}"</span>{/if}
	</p>
	<div class="bm-grid bm-grid-wide">
		{#each services as svc (svc.slug)}
			<div class="bm-card-wrap">
				<a class="bm-card bm-card-glow" href="/service/{svc.slug}">
					<div class="bm-row" style="margin-bottom: 8px;">
						{#if svc.protocol}<span class="bm-chip bm-chip-purple">{svc.protocol}</span>{/if}
						{#if svc.price}<span class="bm-chip bm-chip-accent">{svc.price} {svc.currency ?? 'USDC'}</span>{/if}
						{#if svc.network}<span class="bm-chip bm-mono">{svc.network}</span>{/if}
					</div>
					<h3 style="margin: 0 0 6px; font-size: 16px;">{svc.name}</h3>
					{#if svc.description}
						<p class="bm-dim" style="margin: 0; font-size: 13px;">{svc.description}</p>
					{/if}
				</a>
				<Sources attribution={svc.attribution} compact />
			</div>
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
