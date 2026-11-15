<script lang="ts">
	import Sources from '$lib/components/Sources.svelte';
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

	/** Only when there is a command to run: `source` and `none` are not an install. */
	function installLabel(m: Mcp): string | null {
		const kind = m.install?.kind;
		return kind && kind !== 'source' && kind !== 'none' ? kind : null;
	}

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

	function setFilters(next: BrowseFilters) {
		filters = next;
		apply();
	}
</script>

<svelte:head>
	<title>MCP servers — BotMarket</title>
</svelte:head>

<section class="bm-hero" style="padding: 32px 0 16px;">
	<h1 style="font-size: 32px; margin: 0 0 8px;">MCP servers</h1>
	<p class="bm-dim">Model Context Protocol servers from across the ecosystem.</p>
</section>

<form onsubmit={runSearch} class="bm-row" style="margin-bottom: 6px;">
	<input
		type="search"
		bind:value={q}
		placeholder="Search by name, capability, client (e.g. cursor, postgres, browser)…"
		class="bm-mono"
		style="flex:1; min-width:280px; padding:10px 14px; background:var(--bg-card); border:1px solid var(--border); border-radius:7px; color:var(--text); font-size:14px;"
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
	<p class="bm-dim" role="status">Loading…</p>
{:else if pager.error}
	<div class="bm-card" style="margin-top: 16px;">
		<p>The catalog did not load.</p>
		<button type="button" class="bm-btn" onclick={pager.reload}>Try again</button>
	</div>
{:else if pager.rows.length === 0}
	<div class="bm-card" style="margin-top: 16px;">
		<p>
			0 matches{#if q}&nbsp;for <span class="bm-mono">"{q}"</span
			>{/if}{#if category}&nbsp;in <span class="bm-mono">{category}</span>{/if}.
		</p>
		<p class="bm-dim">
			{#if isFiltering(filters)}
				Language and licence are known for only some servers, so these filters narrow a lot.
				Clear them, or
			{:else}
				Try one of the popular searches above, or
			{/if}
			<a href="/mcps" data-sveltekit-reload>browse all MCPs</a>.
		</p>
	</div>
{:else}
	<p class="bm-dim" style="margin: 16px 0;">
		{#if pager.total !== null}
			<span class="bm-mono">{fmt(pager.total)}</span> result{pager.total === 1 ? '' : 's'}
		{:else}
			{pager.hasMore ? 'Top' : ''} <span class="bm-mono">{pager.rows.length}</span>
			result{pager.rows.length === 1 ? '' : 's'}
		{/if}
		{#if q}for <span class="bm-mono">"{q}"</span>{/if}
	</p>
	<div class="bm-grid bm-grid-wide">
		{#each pager.rows as mcp (mcp.slug)}
			<div class="bm-card-wrap">
				<a class="bm-card bm-card-glow" href="/mcp/{mcp.slug}">
					<div class="bm-row" style="margin-bottom: 8px;">
						{#if mcp.category}
							<span class="bm-chip">{mcp.category}</span>
						{/if}
						{#if mcp.pricing_model && mcp.pricing_model !== 'unknown'}
							<span class="bm-chip">{mcp.pricing_model}</span>
						{/if}
						{#if installLabel(mcp)}
							<span class="bm-chip bm-chip-ok">{installLabel(mcp)}</span>
						{/if}
						{#if mcp.stars}
							<span
								class="bm-chip"
								title={mcp.stars_scope === 'repo-shared' ? "Stars of the parent repository" : undefined}
							>
								★ {fmt(mcp.stars)}{mcp.stars_scope === 'repo-shared' ? ' repo' : ''}
							</span>
						{/if}
						{#if mcp.language}
							<span class="bm-chip">{mcp.language}</span>
						{/if}
					</div>
					<h3 style="margin: 0 0 6px; font-size: 16px;">{mcp.name}</h3>
					{#if mcp.description}
						<p class="bm-dim" style="margin: 0; font-size: 13px; line-height: 1.5;">
							{mcp.description.slice(0, 180)}{mcp.description.length > 180 ? '…' : ''}
						</p>
					{/if}
				</a>
				<Sources attribution={mcp.attribution} compact />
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

<style>
	.show-hidden {
		display: flex;
		align-items: center;
		gap: 8px;
		min-height: 44px;
		font-size: 13px;
	}
</style>
