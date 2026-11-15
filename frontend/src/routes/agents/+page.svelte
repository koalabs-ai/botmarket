<script lang="ts">
	import Sources from '$lib/components/Sources.svelte';
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { api, type Agent, type Facets } from '$lib/api';
	import {
		NO_FILTERS,
		filterParams,
		readFilters,
		writeFilters,
		type BrowseFilters
	} from '$lib/browse';
	import { createPager } from '$lib/pager.svelte';
	import BrowseControls from '$lib/components/BrowseControls.svelte';
	import LoadMore from '$lib/components/LoadMore.svelte';
	import { categoryChips } from '$lib/categoryChips';
	import FilterChips from '$lib/components/FilterChips.svelte';

	const HEALTH_OPTIONS = [
		{ value: 'up', label: 'Up' },
		{ value: 'down', label: 'Down' }
	];
	const PAGE_SIZE = 60;
	const SORTS = [
		{ value: 'featured', label: 'Featured first' },
		{ value: 'recent', label: 'Recently updated' },
		{ value: 'name', label: 'Name' }
	];

	// URL state is read in onMount — searchParams is not accessible during prerender.
	let q = $state('');
	let category = $state<string | null>(null);
	let health = $state<string | null>(null);
	let filters = $state<BrowseFilters>({ ...NO_FILTERS });
	let facets = $state<Facets | null>(null);
	// Category chips come from /v1/categories (single facet source across pages).
	let categories = $state<{ value: string; label: string }[]>([]);

	const pager = createPager<Agent>(
		(offset) =>
			api.agentsPage({
				q: q || undefined,
				category: category ?? undefined,
				health: health ?? undefined,
				...filterParams(filters),
				limit: PAGE_SIZE,
				offset
			}),
		(a) => a.slug
	);

	const fmt = (n: number) => n.toLocaleString('en-US');

	function syncUrl() {
		const url = new URL(window.location.href);
		if (q) url.searchParams.set('q', q);
		else url.searchParams.delete('q');
		if (category) url.searchParams.set('category', category);
		else url.searchParams.delete('category');
		if (health) url.searchParams.set('health', health);
		else url.searchParams.delete('health');
		writeFilters(url.searchParams, filters);
		history.replaceState({}, '', url.toString());
	}

	function apply() {
		syncUrl();
		pager.reload();
	}

	onMount(() => {
		q = page.url.searchParams.get('q') ?? '';
		category = page.url.searchParams.get('category');
		health = page.url.searchParams.get('health');
		filters = readFilters(page.url.searchParams, SORTS);
		pager.reload();
		api.categories().then((f) => {
			categories = categoryChips(f, 'agents');
		});
		api.facets('agents').then((f) => {
			facets = f;
		});
	});

	function runSearch(e: SubmitEvent) {
		e.preventDefault();
		apply();
	}

	function pickCategory(v: string | null) {
		category = v;
		apply();
	}

	function pickHealth(v: string | null) {
		health = v;
		apply();
	}

	function setFilters(next: BrowseFilters) {
		filters = next;
		apply();
	}
</script>

<svelte:head><title>Agents — BotMarket</title></svelte:head>

<section class="bm-hero" style="padding: 32px 0 16px;">
	<h1 style="font-size: 32px; margin: 0 0 8px;">Agents</h1>
	<p class="bm-dim">A2A-compatible AI agents, self-describing via agent-card.json.</p>
</section>

<form onsubmit={runSearch} class="bm-row" style="margin-bottom: 6px;">
	<input
		type="search"
		bind:value={q}
		placeholder="Search agents by name or capability…"
		class="bm-mono"
		style="flex:1; min-width:280px; padding:10px 14px; background:var(--ks-card); border:1px solid var(--ks-border); border-radius:7px; color:var(--ks-text); font-size:14px;"
	/>
	<button class="bm-btn bm-btn-primary" type="submit">Search</button>
</form>

<FilterChips options={categories} selected={category} onSelect={pickCategory} ariaLabel="Category" />
<FilterChips options={HEALTH_OPTIONS} selected={health} onSelect={pickHealth} ariaLabel="Health" />
<BrowseControls {filters} {facets} sorts={SORTS} onChange={setFilters} />

{#if pager.loading}
	<p class="bm-dim" role="status">Loading…</p>
{:else if pager.error}
	<div class="bm-card" style="margin-top: 16px;">
		<p>The catalog did not load.</p>
		<button type="button" class="bm-btn" onclick={pager.reload}>Try again</button>
	</div>
{:else if pager.rows.length === 0}
	<div class="bm-card" style="margin-top: 16px;">
		<p>
			0 matches{#if q}&nbsp;for <span class="bm-mono">"{q}"</span>{/if}.
		</p>
		<p class="bm-dim">Try a different query or clear the filters above.</p>
	</div>
{:else}
	<p class="bm-dim" style="margin: 16px 0;">
		<span class="bm-mono">{fmt(pager.total ?? pager.rows.length)}</span> agent{pager.total === 1 ? '' : 's'}
		{#if q}for <span class="bm-mono">"{q}"</span>{/if}
	</p>
	<div class="bm-grid bm-grid-wide">
		{#each pager.rows as agent (agent.slug)}
			<div class="bm-card-wrap">
				<a class="bm-card bm-card-glow" href="/agent/{agent.slug}">
					<div class="bm-row" style="margin-bottom: 8px;">
						{#if agent.category}<span class="bm-chip">{agent.category}</span>{/if}
						{#if agent.pricing_model && agent.pricing_model !== 'unknown'}<span class="bm-chip">{agent.pricing_model}</span>{/if}
						{#if agent.protocol}<span class="bm-chip bm-chip-purple">{agent.protocol}</span>{/if}
						{#if agent.is_verified}<span class="bm-chip bm-chip-ok">verified</span>{/if}
						<span class="bm-health {agent.health_ok ? 'bm-health-ok' : 'bm-health-down'}"></span>
					</div>
					<h3 style="margin: 0 0 6px; font-size: 16px;">{agent.name}</h3>
					{#if agent.description}
						<p class="bm-dim" style="margin: 0; font-size: 13px;">
							{agent.description.slice(0, 180)}{agent.description.length > 180 ? '…' : ''}
						</p>
					{/if}
				</a>
				<Sources attribution={agent.attribution} compact />
			</div>
		{/each}
	</div>
	<LoadMore
		shown={pager.rows.length}
		total={pager.total}
		hasMore={pager.hasMore}
		loading={pager.loadingMore}
		failed={pager.moreError}
		onMore={pager.more}
	/>
{/if}
