<!-- koa-design: 2026.11.14 -->
<script lang="ts">
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { api, type Facets, type Mcp } from '$lib/api';
	import {
		NO_FILTERS,
		filterParams,
		isFiltering,
		readFilters,
		writeFilters,
		type BrowseFilters
	} from '$lib/browse';
	import { createPager } from '$lib/pager.svelte';
	import BrowseControls from '$lib/components/BrowseControls.svelte';
	import LoadMore from '$lib/components/LoadMore.svelte';
	import { categoryChips } from '$lib/categoryChips';
	import FilterChips from '$lib/components/FilterChips.svelte';
	import PopularSearches from '$lib/components/PopularSearches.svelte';
	import StatsStrip from '$lib/components/StatsStrip.svelte';
	import MarketTable from '$lib/components/MarketTable.svelte';
	import PageHead from '$lib/components/PageHead.svelte';
	import StateBox from '$lib/components/StateBox.svelte';

	const PAGE_SIZE = 60;
	const SORTS = [
		{ value: 'popular', label: 'Most popular' },
		{ value: 'recent', label: 'Recently updated' },
		{ value: 'name', label: 'Name' }
	];

	let q = $state('');
	let category = $state<string | null>(null);
	let tag = $state<string | null>(null);
	let filters = $state<BrowseFilters>({ ...NO_FILTERS });
	let facets = $state<Facets | null>(null);
	let includeHidden = $state(false);
	// Category chips come from /v1/categories (single facet source across pages).
	let categories = $state<{ value: string; label: string }[]>([]);
	// Top-8 use-case tag chips come from /v1/tags?kind=mcps.
	let tags = $state<{ value: string; label: string }[]>([]);

	// A bare query ranks by relevance, and so does the filtered list when no sort is picked.
	const relevanceOnly = () => Boolean(q) && !category && !tag && !isFiltering(filters) && !includeHidden;
	const sorts = $derived(
		relevanceOnly() ? [{ value: '', label: 'Best match' }, ...SORTS] : SORTS
	);

	const pager = createPager<Mcp>((offset) => {
		if (relevanceOnly() && !filters.sort) {
			return api.searchMcpsPage(q, PAGE_SIZE, offset);
		}
		return api.mcpsPage({
			q: q || undefined,
			category: category ?? undefined,
			tag: tag ?? undefined,
			...filterParams(filters),
			include_hidden: includeHidden || undefined,
			limit: PAGE_SIZE,
			offset
		});
	}, (m) => m.slug);

	const fmt = (n: number) => n.toLocaleString('en-US');

	$effect(() => {
		q = page.url.searchParams.get('q') ?? '';
	});

	function syncUrl() {
		const url = new URL(window.location.href);
		if (q) url.searchParams.set('q', q);
		else url.searchParams.delete('q');
		if (category) url.searchParams.set('category', category);
		else url.searchParams.delete('category');
		if (tag) url.searchParams.set('tag', tag);
		else url.searchParams.delete('tag');
		writeFilters(url.searchParams, filters);
		if (includeHidden) url.searchParams.set('include_hidden', 'true');
		else url.searchParams.delete('include_hidden');
		history.replaceState({}, '', url.toString());
	}

	function apply() {
		syncUrl();
		pager.reload();
	}

	onMount(() => {
		q = page.url.searchParams.get('q') ?? '';
		category = page.url.searchParams.get('category');
		tag = page.url.searchParams.get('tag');
		filters = readFilters(page.url.searchParams, SORTS);
		includeHidden = page.url.searchParams.get('include_hidden') === 'true';
		pager.reload();
		api.categories().then((f) => {
			categories = categoryChips(f, 'mcps');
		});
		api.tags('mcps').then((f) => {
			tags = f.map((t) => ({ value: t.tag, label: t.tag }));
		});
		api.facets('mcps').then((f) => {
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

	function pickTag(v: string | null) {
		tag = v;
		apply();
	}

	function pickPopular(term: string) {
		q = term;
		apply();
	}

	/** A sortable column head is the same action as the sort select. */
	function sortBy(value: string) {
		filters = { ...filters, sort: value };
		apply();
	}

	function setFilters(next: BrowseFilters) {
		filters = next;
		apply();
	}
</script>

<svelte:head>
	<title>MCP servers | BotMarket</title>
</svelte:head>

<StatsStrip />

<PageHead
	title="MCP servers"
	sub="Model Context Protocol servers from across the ecosystem, ranked by what we can measure. Open one for the command that installs it and the catalog it came from."
/>

<form onsubmit={runSearch} class="bm-row search">
	<input
		type="search"
		bind:value={q}
		placeholder="Search by name, capability, client (e.g. cursor, postgres, browser)…"
	/>
	<button class="bm-btn bm-btn-primary" type="submit">Search</button>
</form>

<PopularSearches onPick={pickPopular} />

<FilterChips options={categories} selected={category} onSelect={pickCategory} ariaLabel="Category" />
<FilterChips options={tags} selected={tag} onSelect={pickTag} ariaLabel="Use case" />
<BrowseControls {filters} {facets} {sorts} onChange={setFilters} />
<label class="bm-dim show-hidden">
	<input type="checkbox" bind:checked={includeHidden} onchange={apply} />
	Also show duplicates and listings with no link to the project
</label>

{#if pager.loading}
	<StateBox kind="loading" what="MCP servers" reserve={1400} />
{:else if pager.error}
	<StateBox kind="error" what="catalog" onRetry={pager.reload} />
{:else if pager.rows.length === 0}
	<StateBox kind="empty" what="MCP servers">
		{#if isFiltering(filters)}
			Language and licence are known for only some servers, so those filters narrow a lot. Clear
			them, or
		{:else}
			Try one of the popular searches above, or
		{/if}
		<a href="/mcps" data-sveltekit-reload>browse all MCP servers</a>.
	</StateBox>
{:else}
	<p class="bm-dim count">
		{#if pager.total !== null}
			<span class="bm-num">{fmt(pager.total)}</span> result{pager.total === 1 ? '' : 's'}
		{:else}
			{pager.hasMore ? 'Top' : ''} <span class="bm-num">{pager.rows.length}</span>
			result{pager.rows.length === 1 ? '' : 's'}
		{/if}
		{#if q}for <strong>{q}</strong>{/if}
	</p>
	<MarketTable rows={pager.rows} startRank={1} sort={filters.sort} onSort={sortBy} />
	<LoadMore
		shown={pager.rows.length}
		total={pager.total}
		hasMore={pager.hasMore}
		loading={pager.loadingMore}
		failed={pager.moreError}
		onMore={pager.more}
	/>
{/if}

<style>
	.search {
		margin-bottom: 8px;
	}
	.search input {
		flex: 1;
		min-width: 240px;
		padding: 8px 12px;
	}
	.count {
		margin: 16px 0;
		font-size: 13.5px;
	}
	.show-hidden {
		display: flex;
		align-items: center;
		gap: 8px;
		min-height: 44px;
		font-size: 13px;
	}
</style>
