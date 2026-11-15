<script lang="ts">
	import Sources from '$lib/components/Sources.svelte';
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
</script>

<svelte:head><title>Skills — BotMarket</title></svelte:head>

<section class="bm-hero" style="padding: 32px 0 16px;">
	<h1 style="font-size: 32px; margin: 0 0 8px;">Skills</h1>
	<p class="bm-dim">
		Agent skills (SKILL.md) gathered from public catalogs and the agents listed here. Open one for
		its install command; BotMarket never hosts the skill itself.
	</p>
</section>

<form onsubmit={runSearch} class="bm-row" style="margin-bottom: 6px;">
	<input
		type="search"
		bind:value={q}
		placeholder="Search skills by name, description or tag…"
		class="bm-mono"
		style="flex:1; min-width:280px; padding:10px 14px; background:var(--ks-card); border:1px solid var(--ks-border); border-radius:7px; color:var(--ks-text); font-size:14px;"
	/>
	<button class="bm-btn bm-btn-primary" type="submit">Search</button>
</form>

{#if agentOptions.length > 1}
	<FilterChips options={agentOptions} selected={agent} onSelect={pickAgent} ariaLabel="Agent" />
{/if}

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
		<p class="bm-dim">Try a different query or clear the agent filter.</p>
	</div>
{:else}
	<p class="bm-dim" style="margin: 16px 0;">
		<span class="bm-mono">{fmt(pager.total ?? pager.rows.length)}</span> skill{pager.total === 1 ? '' : 's'}
		{#if q}for <span class="bm-mono">"{q}"</span>{/if}
	</p>
	<div class="bm-grid">
		{#each pager.rows as skill (skill.id)}
			<div class="bm-card">
				<div class="bm-row" style="margin-bottom: 8px;">
					{#if skill.agent_slug}
						<a class="bm-chip bm-chip-purple" href="/agent/{skill.agent_slug}">
							{skill.agent_name ?? skill.agent_slug}
						</a>
					{/if}
					{#each parseTags(skill.tags).slice(0, 3) as tag (tag)}
						<span class="bm-chip">{tag}</span>
					{/each}
					{#if skill.stars}
						<span class="bm-chip" title={skill.stars_scope === 'repo-shared' ? 'Stars of the parent repository' : undefined}>
							★ {fmt(skill.stars)}{skill.stars_scope === 'repo-shared' ? ' repo' : ''}
						</span>
					{/if}
				</div>
				<h3 style="margin: 0 0 6px; font-size: 16px; overflow-wrap: anywhere;">
					{#if skill.slug}
						<a href="/skill/{encodeURIComponent(skill.slug)}">{skill.name}</a>
					{:else}
						{skill.name}
					{/if}
				</h3>
				{#if skill.description}
					<p class="bm-dim" style="margin: 0; font-size: 13px; line-height: 1.5;">
						{skill.description.slice(0, 180)}{skill.description.length > 180 ? '…' : ''}
					</p>
				{/if}
				<Sources attribution={skill.attribution} compact />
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
