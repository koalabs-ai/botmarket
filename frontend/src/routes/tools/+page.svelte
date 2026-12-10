<!-- koa-design: 2026.11.14 -->
<script lang="ts">
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { api, type Tool } from '$lib/api';
	import { categoryChips } from '$lib/categoryChips';
	import FilterChips from '$lib/components/FilterChips.svelte';
	import PageHead from '$lib/components/PageHead.svelte';
	import StateBox from '$lib/components/StateBox.svelte';
	import RankTable from '$lib/components/RankTable.svelte';
	import { sourceCell, type Col, type Row } from '$lib/table';
	import LoadMore from '$lib/components/LoadMore.svelte';
	import { createPager } from '$lib/pager.svelte';

	const PAGE_SIZE = 60;

	// URL state is read in onMount — searchParams is not accessible during prerender.
	let q = $state('');
	let category = $state<string | null>(null);

	// Category chips come from /v1/categories (single facet source across pages).
	let categories = $state<{ value: string; label: string }[]>([]);

	function syncUrl() {
		const url = new URL(window.location.href);
		if (q) url.searchParams.set('q', q);
		else url.searchParams.delete('q');
		if (category) url.searchParams.set('category', category);
		else url.searchParams.delete('category');
		history.replaceState({}, '', url.toString());
	}

	const pager = createPager<Tool>(
		(offset) =>
			api.toolsPage({
				q: q || undefined,
				category: category ?? undefined,
				limit: PAGE_SIZE,
				offset
			}),
		(t) => t.slug
	);

	const fmt = (n: number) => n.toLocaleString('en-US');

	function apply() {
		syncUrl();
		pager.reload();
	}

	onMount(async () => {
		q = page.url.searchParams.get('q') ?? '';
		category = page.url.searchParams.get('category');
		pager.reload();
		const facets = await api.categories();
		categories = categoryChips(facets, 'tools');
	});

	function runSearch(e: SubmitEvent) {
		e.preventDefault();
		apply();
	}

	function pickCategory(v: string | null) {
		category = v;
		apply();
	}

	const COLS: Col[] = [
		{ key: 'category', label: 'Category' },
		{ key: 'type', label: 'Type' },
		{ key: 'pricing', label: 'Pricing' },
		{
			key: 'source',
			label: 'Source',
			wide: true,
			title: 'The public catalog this record was gathered from'
		}
	];

	const table = $derived<Row[]>(
		pager.rows.map((t) => ({
			id: t.slug,
			href: t.url ?? '/tools',
			name: t.name,
			sub: t.description ? t.description.slice(0, 90) : null,
			meta: [t.category, t.type, t.pricing].filter((x): x is string => Boolean(x)),
			cells: {
				category: t.category ? { text: t.category, chip: true, tone: 'muted' } : null,
				type: t.type ? { text: t.type, chip: true } : null,
				pricing: t.pricing ? { text: t.pricing } : null,
				source: sourceCell(t.attribution)
			},
			badge: t.url ? { text: 'open', href: t.url, title: `Open ${t.name}` } : null
		}))
	);
</script>

<svelte:head><title>Tools | BotMarket</title></svelte:head>

<PageHead
	title="Tools"
	sub="AI tools and services gathered from public catalogs. Each row links straight to the tool and names the catalog it came from."
/>

<form onsubmit={runSearch} class="bm-row" style="margin-bottom: 6px;">
	<input
		type="search"
		bind:value={q}
		placeholder="Search tools…"
		class="list-search"
	/>
	<button class="bm-btn bm-btn-primary" type="submit">Search</button>
</form>

{#if categories.length > 1}
	<FilterChips options={categories} selected={category} onSelect={pickCategory} ariaLabel="Category" />
{/if}

{#if pager.loading}
	<StateBox kind="loading" what="tools" reserve={1400} />
{:else if pager.error}
	<StateBox kind="error" what="catalog" onRetry={pager.reload} />
{:else if pager.rows.length === 0}
	<StateBox kind="empty" what="tools" detail="Try a different query, or clear the filters above." />
{:else}
	<p class="bm-dim count">
		<span class="bm-num">{fmt(pager.total ?? pager.rows.length)}</span>
		tool{pager.total === 1 ? '' : 's'}
		{#if q}for <strong>{q}</strong>{/if}
	</p>
	<RankTable cols={COLS} rows={table} badgeLabel="Open" />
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
	.count {
		margin: 16px 0;
		font-size: 13.5px;
	}
	.list-search {
		flex: 1;
		min-width: 240px;
		padding: 8px 12px;
	}
</style>
