<!-- koa-design: 2026.11.14 -->
<script lang="ts">
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { api, type Facets, type Skill } from '$lib/api';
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
	import FilterChips from '$lib/components/FilterChips.svelte';
	import PageHead from '$lib/components/PageHead.svelte';
	import StateBox from '$lib/components/StateBox.svelte';
	import RankTable from '$lib/components/RankTable.svelte';
	import type { Col, Row } from '$lib/table';
	import { ago, num } from '$lib/market';
	import { sourceCell } from '$lib/table';

	const PAGE_SIZE = 60;
	const SORTS = [
		{ value: 'popular', label: 'Most popular' },
		{ value: 'recent', label: 'Recently updated' },
		{ value: 'name', label: 'Name' }
	];

	// URL state is read in onMount — searchParams is not accessible during prerender.
	let q = $state('');
	let agent = $state<string | null>(null);
	let filters = $state<BrowseFilters>({ ...NO_FILTERS });
	let facets = $state<Facets | null>(null);

	// Agent chips: only the agents that own skills, from /v1/facets. Most skills come from
	// public catalogs and have no agent, so a chip per listed agent would mostly show nothing.
	let agentOptions = $state<{ value: string; label: string }[]>([]);

	function parseTags(tags: string | null): string[] {
		if (!tags) return [];
		try {
			const parsed = JSON.parse(tags);
			return Array.isArray(parsed) ? parsed.filter((t) => typeof t === 'string') : [];
		} catch {
			return [];
		}
	}

	function syncUrl() {
		const url = new URL(window.location.href);
		if (q) url.searchParams.set('q', q);
		else url.searchParams.delete('q');
		if (agent) url.searchParams.set('agent', agent);
		else url.searchParams.delete('agent');
		writeFilters(url.searchParams, filters);
		history.replaceState({}, '', url.toString());
	}

	const pager = createPager<Skill>(
		(offset) =>
			api.skillsPage({
				q: q || undefined,
				agent: agent ?? undefined,
				...filterParams(filters),
				// With a query, leave the order to relevance.
				sort: filters.sort ?? (q ? undefined : 'popular'),
				limit: PAGE_SIZE,
				offset
			}),
		(s) => s.id
	);

	const fmt = (n: number) => n.toLocaleString('en-US');

	function apply() {
		syncUrl();
		pager.reload();
	}

	onMount(() => {
		q = page.url.searchParams.get('q') ?? '';
		agent = page.url.searchParams.get('agent');
		filters = readFilters(page.url.searchParams, SORTS);
		pager.reload();
		api.facets('skills').then((f) => {
			facets = f;
			agentOptions = (f.agents ?? []).map((a) => ({
				value: a.value,
				label: `${a.name} (${fmt(a.count)})`
			}));
		});
	});

	function runSearch(e: SubmitEvent) {
		e.preventDefault();
		apply();
	}

	function pickAgent(v: string | null) {
		agent = v;
		apply();
	}

	function setFilters(next: BrowseFilters) {
		filters = next;
		apply();
	}

	/** Only these two: they are the only orders the skills endpoint can return. */
	const COLS: Col[] = [
		{ key: 'tags', label: 'Tags' },
		{ key: 'pricing', label: 'Price' },
		{ key: 'agent', label: 'Agent' },
		{ key: 'stars', label: 'Stars', align: 'num', sort: 'popular' },
		{ key: 'added', label: 'Added', align: 'num', sort: 'recent' },
		{ key: 'source', label: 'Source', wide: true, title: 'The public catalog this record was gathered from' }
	];

	const table = $derived<Row[]>(
		pager.rows.map((sk) => {
			const tags = parseTags(sk.tags);
			return {
				id: String(sk.id),
				href: sk.slug ? `/skill/${encodeURIComponent(sk.slug)}` : (sk.url ?? '#'),
				name: sk.name,
				sub: sk.description ? sk.description.slice(0, 90) : null,
				meta: [
					...(sk.pricing_model && sk.pricing_model !== 'unknown'
						? [sk.pricing_model === 'free' ? 'Free' : sk.pricing_model === 'freemium' ? 'Freemium' : 'Paid']
						: []),
					...(sk.stars ? [`★ ${num(sk.stars)}`] : []),
					ago(sk.created_at)
				],
				cells: {
					tags: tags.length ? { text: tags[0], chip: true, tone: 'muted' } : null,
					pricing: {
						text: sk.pricing_model === 'paid' ? 'Paid' : sk.pricing_model === 'freemium' ? 'Freemium' : 'Free',
						chip: true,
						tone: sk.pricing_model === 'paid' || sk.pricing_model === 'freemium' ? 'accent' : 'ok'
					},
					agent: sk.agent_slug
						? {
								text: sk.agent_name ?? sk.agent_slug,
								chip: true,
								href: `/agent/${sk.agent_slug}`
							}
						: null,
					stars: {
						text: sk.stars === null || sk.stars === undefined ? null : num(sk.stars),
						note: sk.stars_scope === 'repo-shared' ? 'repo' : undefined,
						title:
							sk.stars_scope === 'repo-shared'
								? 'Stars of the parent repository, not of this skill alone'
								: undefined
					},
					added: { text: ago(sk.created_at), title: sk.created_at ?? 'no date recorded' },
					source: sourceCell(sk.attribution)
				},
				badge: sk.slug ? { text: 'open', href: `/skill/${encodeURIComponent(sk.slug)}` } : null
			};
		})
	);

	function sortBy(value: string) {
		filters = { ...filters, sort: value };
		apply();
	}
</script>

<svelte:head><title>Skills | BotMarket</title></svelte:head>

<PageHead
	title="Skills"
	sub="Agent skills (SKILL.md) gathered from public catalogs and from the agents listed here. Open one for its install command. BotMarket never hosts the skill itself."
/>

<form onsubmit={runSearch} class="bm-row" style="margin-bottom: 6px;">
	<input
		type="search"
		bind:value={q}
		placeholder="Search skills by name, description or tag…"
		class="list-search"
	/>
	<button class="bm-btn bm-btn-primary" type="submit">Search</button>
</form>

{#if agentOptions.length > 1}
	<FilterChips options={agentOptions} selected={agent} onSelect={pickAgent} ariaLabel="Agent" />
{/if}

<BrowseControls {filters} {facets} sorts={SORTS} onChange={setFilters} />

{#if pager.loading}
	<StateBox kind="loading" what="skills" reserve={1400} />
{:else if pager.error}
	<StateBox kind="error" what="catalog" onRetry={pager.reload} />
{:else if pager.rows.length === 0}
	<StateBox
		kind="empty"
		what="skills"
		detail="Try a different query, or clear the agent filter above."
	/>
{:else}
	<p class="bm-dim count">
		<span class="bm-num">{fmt(pager.total ?? pager.rows.length)}</span>
		skill{pager.total === 1 ? '' : 's'}
		{#if q}for <strong>{q}</strong>{/if}
	</p>
	<RankTable
		cols={COLS}
		rows={table}
		sort={filters.sort}
		defaultSort="popular"
		onSort={sortBy}
		badgeLabel="Detail"
	/>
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
