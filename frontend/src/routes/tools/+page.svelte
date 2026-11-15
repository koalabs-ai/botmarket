<script lang="ts">
	import Sources from '$lib/components/Sources.svelte';
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { api, type Tool } from '$lib/api';
	import { categoryChips } from '$lib/categoryChips';
	import FilterChips from '$lib/components/FilterChips.svelte';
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
</script>

<svelte:head><title>Tools — BotMarket</title></svelte:head>

<section class="bm-hero" style="padding: 32px 0 16px;">
	<h1 style="font-size: 32px; margin: 0 0 8px;">Tools</h1>
	<p class="bm-dim">APIs, platforms and utilities agents can call — the toolbox layer.</p>
</section>

<form onsubmit={runSearch} class="bm-row" style="margin-bottom: 6px;">
	<input
		type="search"
		bind:value={q}
		placeholder="Search tools…"
		class="bm-mono"
		style="flex:1; min-width:280px; padding:10px 14px; background:var(--ks-card); border:1px solid var(--ks-border); border-radius:7px; color:var(--ks-text); font-size:14px;"
	/>
	<button class="bm-btn bm-btn-primary" type="submit">Search</button>
</form>

{#if categories.length > 1}
	<FilterChips options={categories} selected={category} onSelect={pickCategory} ariaLabel="Category" />
{/if}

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
		<span class="bm-mono">{fmt(pager.total ?? pager.rows.length)}</span> tool{pager.total === 1 ? '' : 's'}
		{#if q}for <span class="bm-mono">"{q}"</span>{/if}
	</p>
	<div class="bm-grid bm-grid-wide">
		{#each pager.rows as tool (tool.slug)}
			<div class="bm-card">
				<div class="bm-row" style="margin-bottom: 8px;">
					{#if tool.category}<span class="bm-chip">{tool.category}</span>{/if}
					{#if tool.type}<span class="bm-chip bm-chip-accent">{tool.type}</span>{/if}
					{#if tool.pricing}<span class="bm-chip bm-mono">{tool.pricing}</span>{/if}
				</div>
				<h3 style="margin: 0 0 6px; font-size: 16px;">
					{#if tool.url}
						<a href={tool.url} target="_blank" rel="noopener">{tool.name}</a>
					{:else}
						{tool.name}
					{/if}
				</h3>
				{#if tool.description}
					<p class="bm-dim" style="margin: 0; font-size: 13px; line-height: 1.5;">
						{tool.description.slice(0, 180)}{tool.description.length > 180 ? '…' : ''}
					</p>
				{/if}
				<Sources attribution={tool.attribution} compact />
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
