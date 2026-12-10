<!-- koa-design: 2026.11.14 -->
<script lang="ts">
	import StateBox from '$lib/components/StateBox.svelte';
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
	import { MAX_CATEGORY_CHIPS } from '$lib/categoryChips';
	import FilterChips from '$lib/components/FilterChips.svelte';
	import CopyCommand from '$lib/components/CopyCommand.svelte';
	import StatsStrip from '$lib/components/StatsStrip.svelte';
	import Sparkline from '$lib/components/Sparkline.svelte';
	import { NONE, ago, compact, monogram, num } from '$lib/market';
	import type { HealthDay } from '$lib/api';

	const HEALTH_OPTIONS = [
		{ value: 'up', label: 'Up' },
		{ value: 'down', label: 'Down' }
	];
	const PAGE_SIZE = 60;
	const CALL_SORTS = [
		{ value: 'featured', label: 'Up first' },
		{ value: 'recent', label: 'Recently updated' },
		{ value: 'name', label: 'Name' }
	];
	const PROJECT_SORTS = [
		{ value: 'recent', label: 'Recently updated' },
		{ value: 'name', label: 'Name' }
	];
	type View = 'call' | 'projects';
	const VIEWS: { value: View; label: string; hint: string }[] = [
		{
			value: 'call',
			label: 'Agents you can call',
			hint: 'A2A agents with a live endpoint — self-describing via agent-card.json.'
		},
		{
			value: 'projects',
			label: 'Agent projects you can run',
			hint: 'Repos and frameworks to install or clone — not a callable endpoint.'
		}
	];

	// URL state is read in onMount — searchParams is not accessible during prerender.
	let view = $state<View>('call');
	let q = $state('');
	let category = $state<string | null>(null);
	let health = $state<string | null>(null);
	let filters = $state<BrowseFilters>({ ...NO_FILTERS });
	let facets = $state<Facets | null>(null);
	// Category chips come from /v1/facets?kind=agents&protocol=<view>.
	let categories = $state<{ value: string; label: string }[]>([]);

	const sorts = $derived(view === 'call' ? CALL_SORTS : PROJECT_SORTS);
	const protocol = $derived<'a2a' | 'web'>(view === 'call' ? 'a2a' : 'web');

	const pager = createPager<Agent>(
		(offset) =>
			api.agentsPage({
				q: q || undefined,
				category: category ?? undefined,
				health: view === 'call' ? health ?? undefined : undefined,
				protocol,
				...filterParams(filters),
				// The backend's "featured" default sorts by health_ok, which is
				// meaningless for protocol='web' project rows — pick a sane
				// per-view default when the user hasn't chosen a sort.
				sort: filters.sort ?? (view === 'call' ? 'featured' : 'recent'),
				limit: PAGE_SIZE,
				offset
			}),
		(a) => a.slug
	);

	const fmt = (n: number) => n.toLocaleString('en-US');

	// Recorded daily uptime for the agents on screen. agent_health_daily is a
	// roll-up of real probes; the newest day it holds is NOT necessarily today,
	// so the column header names the range that came back instead of saying
	// "last 7 days" and hoping.
	// NOT `history`: that shadows window.history, and syncUrl() below calls
	// replaceState on it.
	let uptimeDays = $state<Record<string, HealthDay[]>>({});
	let through = $state<string | null>(null);

	/* The list reloads on every filter and view change, so two history requests
	 * can be in flight at once. Without a token, a slow reply from the previous
	 * filter can land last and paint one set of agents' uptime onto another's
	 * rows — a wrong figure, not a cosmetic one. Only the newest request writes. */
	let historyRequest = 0;

	function loadHistory() {
		const ticket = ++historyRequest;
		const slugs = pager.rows.map((a) => a.slug).slice(0, 80);
		if (!slugs.length || view !== 'call') {
			uptimeDays = {};
			through = null;
			return;
		}
		api.agentsHealthHistory(slugs, 7).then(
			(h) => {
				if (ticket !== historyRequest) return;
				uptimeDays = h.history;
				through = h.through;
			},
			() => {
				if (ticket !== historyRequest) return;
				// No history is a blank column, never an invented one.
				uptimeDays = {};
				through = null;
			}
		);
	}

	/** Uptime across the days we recorded for this agent — null when none. */
	function uptime(slug: string): number | null {
		const days = uptimeDays[slug] ?? [];
		const probes = days.reduce((n, d) => n + d.probes, 0);
		if (!probes) return null;
		return days.reduce((n, d) => n + d.ok, 0) / probes;
	}

	// The list reloads on every filter change; the history follows it.
	$effect(() => {
		void pager.rows.length;
		void view;
		loadHistory();
	});

	function syncUrl() {
		const url = new URL(window.location.href);
		if (view !== 'call') url.searchParams.set('view', view);
		else url.searchParams.delete('view');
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
		view = page.url.searchParams.get('view') === 'projects' ? 'projects' : 'call';
		q = page.url.searchParams.get('q') ?? '';
		category = page.url.searchParams.get('category');
		health = page.url.searchParams.get('health');
		filters = readFilters(page.url.searchParams, sorts);
		pager.reload();
		loadFacets();
	});

	// Chips, languages and licences are counted for the current view only, so
	// the numbers on the chips add up to what the list shows.
	function loadFacets() {
		const forView = view;
		api
			.facets('agents', protocol)
			.then((f) => {
				if (forView !== view) return;
				facets = f;
				categories = (f.categories ?? []).slice(0, MAX_CATEGORY_CHIPS).map((c) => ({
					value: c.value,
					label: `${c.value} (${c.count.toLocaleString('en-US')})`
				}));
			})
			.catch(() => {
				// No counts is better than the other view's counts: the list
				// itself still loads, and search covers every category.
				if (forView !== view) return;
				facets = null;
				categories = [];
			});
	}

	function pickView(v: View) {
		if (v === view) return;
		view = v;
		health = null;
		category = null;
		filters = { ...NO_FILTERS };
		apply();
		loadFacets();
	}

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

	// Only a repo on a git host can be cloned; a project row may link to a
	// homepage or a social profile instead, and then there is no command.
	const GIT_REPO = /^https:\/\/(github\.com|gitlab\.com|codeberg\.org|bitbucket\.org)\/[^/\s]+\/[^/\s#?]+\/?$/;
	function cloneCommand(agent: Agent): string | null {
		const url = (agent.url ?? '').trim();
		return GIT_REPO.test(url) ? `git clone ${url.replace(/\/$/, '')}` : null;
	}
</script>

<svelte:head><title>Agents | BotMarket</title></svelte:head>

<StatsStrip />

<section class="head">
	<h1>Agents you can call</h1>
	<p class="bm-dim">Two different things live under "agents": ones you can call right now, and code you'd install or run yourself.</p>
</section>

<div class="bm-row" style="margin-bottom: 16px; gap: 8px;" role="tablist" aria-label="Agents view">
	{#each VIEWS as v (v.value)}
		<button
			type="button"
			role="tab"
			aria-selected={view === v.value}
			class="bm-btn {view === v.value ? 'bm-btn-primary' : ''}"
			onclick={() => pickView(v.value)}
		>
			{v.label}
		</button>
	{/each}
</div>
<p class="bm-dim" style="margin: 0 0 16px; font-size: 13px;">
	{VIEWS.find((v) => v.value === view)?.hint}
</p>

<form onsubmit={runSearch} class="bm-row" style="margin-bottom: 6px;">
	<input
		type="search"
		bind:value={q}
		placeholder={view === 'call'
			? 'Search agents by name or capability…'
			: 'Search agent projects by name…'}
		class="list-search"
	/>
	<button class="bm-btn bm-btn-primary" type="submit">Search</button>
</form>

<FilterChips options={categories} selected={category} onSelect={pickCategory} ariaLabel="Category" />
{#if view === 'call'}
	<FilterChips options={HEALTH_OPTIONS} selected={health} onSelect={pickHealth} ariaLabel="Health" />
{/if}
<BrowseControls {filters} {facets} {sorts} onChange={setFilters} />

{#if pager.loading}
	<StateBox kind="loading" what="agents" />
{:else if pager.error}
	<StateBox kind="error" what="agents" onRetry={pager.reload} />
{:else if pager.rows.length === 0}
	<StateBox kind="empty" what="agents" detail="Try a different query, or clear the health and category filters above." />
{:else}
	<p class="bm-dim" style="margin: 16px 0;">
		<span class="bm-mono">{fmt(pager.total ?? pager.rows.length)}</span>
		{view === 'call' ? 'agent' : 'project'}{pager.total === 1 ? '' : 's'}
		{#if q}for <span class="bm-mono">"{q}"</span>{/if}
	</p>
	{#if view === 'call'}
		<div class="wrap">
			<table class="mkt">
				<thead>
					<tr>
						<th class="c-rank" scope="col">#</th>
						<th scope="col">Agent</th>
						<th class="c-cat" scope="col">Category</th>
						<th class="c-num" scope="col">Skills</th>
						<th class="c-num" scope="col">Uptime</th>
						<th class="c-spark" scope="col">
							{through ? `Recorded days to ${through}` : 'Recorded days'}
						</th>
						<th class="c-num" scope="col">Last probe</th>
					</tr>
				</thead>
				<tbody>
					{#each pager.rows as agent, i (agent.slug)}
						{@const up = uptime(agent.slug)}
						<tr>
							<td class="c-rank num">{i + 1}</td>
							<td class="c-name">
								<a class="who" href="/agent/{agent.slug}">
									<span
										class="dot {agent.health_ok ? 'dot-up' : 'dot-down'}"
										title={agent.health_ok ? 'answered the last probe' : 'did not answer the last probe'}
									></span>
									<span class="mono-mark" aria-hidden="true">{monogram(agent.name)}</span>
									<span class="who-text">
										<span class="who-name">{agent.name}</span>
										<span class="who-author">
											{agent.health_ok ? 'answers' : 'no answer'}{#if agent.health_latency_ms}
												<span class="piece">{compact(agent.health_latency_ms)} ms</span>{/if}
										</span>
									</span>
								</a>
								<span class="mob-figs" aria-hidden="true">
									<span>{agent.health_ok ? 'answers' : 'no answer'}</span>
									<span>{up === null ? 'no history' : `${(up * 100).toFixed(1)}% uptime`}</span>
									<span>{ago(agent.health_checked_at)}</span>
								</span>
							</td>
							<td class="c-cat">
								{#if agent.category}<span class="bm-chip bm-chip-accent">{agent.category}</span>{:else}<span class="dash">{NONE}</span>{/if}
							</td>
							<td class="c-num num">{num(agent.skills_count)}</td>
							<td class="c-num num" title={up === null ? 'no probe history recorded' : undefined}>
								{up === null ? NONE : `${(up * 100).toFixed(1)}%`}
							</td>
							<td class="c-spark"><Sparkline days={uptimeDays[agent.slug] ?? []} /></td>
							<td class="c-num num" title={agent.health_checked_at ?? undefined}>{ago(agent.health_checked_at)}</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{:else}
		<div class="bm-grid bm-grid-wide">
		{#each pager.rows as agent (agent.slug)}
			<div class="bm-card-wrap">
				<a class="bm-card bm-card-glow" href="/agent/{agent.slug}">
					<div class="bm-row" style="margin-bottom: 8px;">
						{#if agent.category}<span class="bm-chip">{agent.category}</span>{/if}
						{#if agent.pricing_model && agent.pricing_model !== 'unknown'}<span class="bm-chip">{agent.pricing_model}</span>{/if}
						{#if agent.license}<span class="bm-chip">{agent.license}</span>{/if}
						{#if agent.stars}<span class="bm-chip">★ {fmt(agent.stars)}</span>{/if}
					</div>
					<h3 style="margin: 0 0 6px; font-size: 16px;">{agent.name}</h3>
					{#if agent.description}
						<p class="bm-dim" style="margin: 0; font-size: 13px;">
							{agent.description.slice(0, 180)}{agent.description.length > 180 ? '…' : ''}
						</p>
					{/if}
				</a>
				{#if view === 'projects'}
					{@const clone = cloneCommand(agent)}
					{#if clone}
						<div style="margin-top: 8px;">
							<CopyCommand command={clone} label="Copy clone command" />
						</div>
					{/if}
				{/if}
				<Sources attribution={agent.attribution} compact />
			</div>
		{/each}
	</div>
	{/if}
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
	/* Each fact in its own element with a hairline between: never a dot-joined
	   meta string (Floor 10). */
	.piece {
		padding-left: 8px;
		margin-left: 8px;
		border-left: 1px solid var(--ks-border);
	}
	.mob-figs > span + span {
		padding-left: 8px;
		margin-left: 8px;
		border-left: 1px solid var(--ks-border);
	}

	.head {
		margin: 0 0 16px;
	}
	.head h1 {
		margin: 0 0 4px;
		font-size: 24px;
	}
	/* Same table language as the MCP rankings — see MarketTable.svelte. */
	.wrap {
		border: 1px solid var(--ks-border);
		border-radius: var(--bm-radius-card, 8px);
		background: var(--ks-card);
	}
	.mkt {
		width: 100%;
		border-collapse: collapse;
		font-size: 13.5px;
	}
	.mkt th,
	.mkt td {
		padding: 8px 12px;
		text-align: left;
		border-bottom: 1px solid var(--ks-border);
	}
	.mkt tbody tr:last-child td {
		border-bottom: none;
	}
	thead th {
		position: sticky;
		top: 56px;
		z-index: 2;
		background: var(--ks-card);
		font-size: 11.5px;
		font-weight: 550;
		color: var(--ks-dim);
		white-space: nowrap;
	}
	tbody tr:hover {
		background: var(--ks-card-hover);
	}
	.num {
		text-align: right;
		font-variant-numeric: tabular-nums;
		font-feature-settings: 'tnum' 1;
		white-space: nowrap;
	}
	.c-rank {
		width: 48px;
		text-align: right;
		color: var(--ks-dim);
	}
	.c-num,
	.c-spark {
		text-align: right;
	}
	.c-spark {
		width: 74px;
	}
	.dash {
		color: var(--ks-faint);
	}
	.who {
		display: flex;
		align-items: center;
		gap: 8px;
		text-decoration: none;
		color: inherit;
		min-height: 26px;
		min-width: 0;
	}
	.who:hover .who-name {
		color: var(--bm-link);
		text-decoration: underline;
	}
	/* Green/red only ever means "does it answer". */
	.dot {
		flex: none;
		width: 8px;
		height: 8px;
		border-radius: 50%;
	}
	.dot-up {
		background: var(--ks-ok);
	}
	.dot-down {
		background: var(--ks-crit);
	}
	.mono-mark {
		flex: none;
		width: 24px;
		height: 24px;
		border-radius: 5px;
		border: 1px solid var(--ks-border);
		display: grid;
		place-items: center;
		font-size: 11px;
		font-weight: 550;
		color: var(--ks-dim);
		background: var(--ks-surface);
	}
	.who-text {
		min-width: 0;
	}
	.who-name {
		display: block;
		font-weight: 550;
		overflow-wrap: anywhere;
	}
	.who-author {
		display: block;
		font-size: 11.5px;
		color: var(--ks-faint);
	}
	.mob-figs {
		display: none;
	}
	@media (max-width: 720px) {
		.mkt,
		.mkt tbody,
		.mkt tr,
		.mkt td {
			display: block;
		}
		.mkt thead {
			display: none;
		}
		.mkt tr {
			display: grid;
			grid-template-columns: 34px minmax(0, 1fr) auto;
			align-items: center;
			gap: 8px;
			padding: 8px 8px;
			border-bottom: 1px solid var(--ks-border);
			min-height: 56px;
		}
		.mkt td {
			border-bottom: none;
			padding: 0;
			min-width: 0;
		}
		.mkt td.c-cat,
		.mkt td.c-num,
		.mkt td.c-spark {
			display: none;
		}
		.mkt td.c-rank {
			grid-column: 1;
		}
		.mkt td.c-name {
			grid-column: 2;
		}
		.c-spark {
			grid-column: 3;
		}
		.c-spark {
			justify-self: end;
			grid-column: 3;
		}
		.who {
			min-height: 44px;
		}
		.mob-figs {
			display: block;
			overflow: hidden;
			text-overflow: ellipsis;
			white-space: nowrap;
			font-size: 11.5px;
			color: var(--ks-dim);
			font-variant-numeric: tabular-nums;
			margin-top: 4px;
		}
	}
	.list-search {
		flex: 1;
		min-width: 240px;
		padding: 8px 12px;
	}
</style>
