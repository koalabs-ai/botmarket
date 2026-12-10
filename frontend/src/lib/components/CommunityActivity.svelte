<!-- koa-design: 2026.11.17 -->
<script lang="ts">
	/* "Recently added by the community" + submissions per day.
	 *
	 * Honest by construction (GET /v1/community): a bar is the number of
	 * DIFFERENT URLs first submitted that day by senders that are not bulk
	 * spammers; a URL sent again is not counted again. The list under it shows
	 * only entries a reviewer approved: an unreviewed URL never appears here,
	 * so the section cannot be used to publish spam. */
	import { onMount } from 'svelte';
	import { api, type Community } from '$lib/api';
	import StateBox from '$lib/components/StateBox.svelte';

	let {
		days = 60,
		/** On the home page a failure hides the section instead of showing an error box. */
		quietOnError = false,
		/** Hide the "Submit yours" link on the submit page itself. */
		showSubmitLink = true
	} = $props();

	let data = $state<Community | null>(null);
	let failed = $state(false);

	async function load() {
		failed = false;
		data = null;
		try {
			data = await api.community(days);
		} catch {
			failed = true;
		}
	}

	onMount(load);

	const W = 6; // viewBox units per day; the SVG stretches to the column width
	const H = 64;
	const max = $derived(data ? Math.max(1, ...data.daily.map((d) => d.count)) : 1);
	const busiest = $derived(
		data?.daily.reduce((a, b) => (b.count > a.count ? b : a), data.daily[0] ?? { date: '', count: 0 })
	);
	const activeDays = $derived(data ? data.daily.filter((d) => d.count > 0).length : 0);
	const label = $derived(
		data
			? `${data.total} new submission${data.total === 1 ? '' : 's'} over the last ${data.days} days` +
					(busiest && busiest.count ? `; busiest day ${busiest.date} with ${busiest.count}` : '')
			: ''
	);
	const short = (iso: string) =>
		new Date(`${iso}T00:00:00Z`).toLocaleDateString('en-US', {
			month: 'short',
			day: 'numeric',
			timeZone: 'UTC'
		});
	const host = (u: string) => {
		try {
			return new URL(u).hostname.replace(/^www\./, '');
		} catch {
			return u;
		}
	};
	/** Cut at a word boundary so a card never ends mid-word. */
	const clip = (t: string, n = 160) => {
		if (t.length <= n) return t;
		const cut = t.slice(0, n);
		return cut.slice(0, Math.max(cut.lastIndexOf(' '), n - 20)).replace(/[\s,.;:—-]+$/, '') + '…';
	};
	const KIND: Record<string, string> = { agent: 'Agent', mcp: 'MCP server', service: 'x402 service' };
</script>

<section class="bm-section-h">
	<h2>Recently added by the community</h2>
	{#if data}
		<span class="bm-section-count">{data.total} new in {data.days} days</span>
	{/if}
</section>

{#if failed}
	{#if !quietOnError}
		<StateBox kind="error" what="community activity" onRetry={load} />
	{/if}
{:else if !data}
	<StateBox kind="loading" what="community activity" reserve={180} />
{:else}
	<figure class="chart bm-card">
		<figcaption class="cap">
			<span>Submissions per day</span>
			<span class="bm-dim">
				{activeDays} active day{activeDays === 1 ? '' : 's'} · peak {busiest?.count ?? 0} a day
			</span>
		</figcaption>
		<svg
			viewBox="0 0 {data.daily.length * W} {H}"
			preserveAspectRatio="none"
			role="img"
			aria-label={label}
			class="bars"
		>
			<title>{label}</title>
			{#each data.daily as d, i (d.date)}
				{#if d.count > 0}
					{@const h = Math.max((d.count / max) * (H - 2), 3)}
					<rect x={i * W + 1} y={H - h} width={W - 2} height={h} class="bar">
						<title>{d.date}: {d.count} new</title>
					</rect>
				{:else}
					<rect x={i * W + 1} y={H - 1} width={W - 2} height="1" class="zero">
						<title>{d.date}: none</title>
					</rect>
				{/if}
			{/each}
		</svg>
		<div class="axis bm-dim">
			<span>{short(data.daily[0].date)}</span>
			<span>{short(data.daily[data.daily.length - 1].date)}</span>
		</div>
		<p class="note bm-dim">
			Each bar counts different URLs first submitted that day. Repeats of a URL already sent,
			bulk senders and rejected submissions are not counted.
		</p>
	</figure>

	{#if data.recent.length}
		<ul class="recent">
			{#each data.recent as e (e.url)}
				<li class="bm-card item">
					<div class="top">
						<span class="bm-chip">{KIND[e.kind] ?? e.kind}</span>
						<span class="bm-dim when">approved {short(e.approved_at.slice(0, 10))}</span>
					</div>
					<h3 class="name">
						<a href={e.url} rel="ugc nofollow noopener" target="_blank">{e.name}</a>
					</h3>
					{#if e.description}<p class="bm-dim desc">{clip(e.description)}</p>{/if}
					<p class="bm-mono host">{host(e.url)}</p>
				</li>
			{/each}
		</ul>
	{:else}
		<div class="bm-card empty">
			<p class="head">Nothing from the community has been approved yet.</p>
			<p class="bm-dim">
				Every submission is reviewed by a person before it is listed; spam, scams and deceptive
				listings are rejected.
				{#if showSubmitLink}<a href="/submit">Submit yours</a>.{/if}
			</p>
		</div>
	{/if}
	{#if data.recent.length && showSubmitLink}
		<p class="more"><a href="/submit">Submit an agent, MCP server or x402 service</a></p>
	{/if}
{/if}

<style>
	.chart {
		margin: 0 0 16px;
		padding: 14px 16px 12px;
	}
	.cap {
		display: flex;
		flex-wrap: wrap;
		justify-content: space-between;
		gap: 4px 12px;
		font-size: 13px;
		margin-bottom: 10px;
	}
	.cap span:first-child {
		font-weight: 550;
	}
	.bars {
		display: block;
		width: 100%;
		height: 72px;
	}
	.bar {
		fill: var(--accent);
	}
	.zero {
		fill: var(--ks-border-bright);
	}
	.axis {
		display: flex;
		justify-content: space-between;
		font-size: 12px;
		margin-top: 6px;
		font-variant-numeric: tabular-nums;
	}
	.note {
		font-size: 12.5px;
		margin: 10px 0 0;
		max-width: 68ch;
	}
	.recent {
		list-style: none;
		padding: 0;
		margin: 0 0 12px;
		display: grid;
		grid-template-columns: 1fr;
		gap: 12px;
	}
	@media (min-width: 640px) {
		.recent {
			grid-template-columns: repeat(2, minmax(0, 1fr));
		}
	}
	@media (min-width: 1280px) {
		.recent {
			grid-template-columns: repeat(3, minmax(0, 1fr));
		}
	}
	.item {
		margin: 0;
		min-width: 0;
	}
	.top {
		display: flex;
		justify-content: space-between;
		align-items: center;
		gap: 8px;
		margin-bottom: 8px;
	}
	.when {
		font-size: 12px;
	}
	.name {
		margin: 0 0 6px;
		font-size: 15px;
		overflow-wrap: anywhere;
	}
	.desc {
		margin: 0 0 6px;
		font-size: 13px;
	}
	.host {
		margin: 0;
		font-size: 12px;
		color: var(--ks-faint);
		overflow-wrap: anywhere;
	}
	.empty .head {
		margin: 0 0 6px;
		font-weight: 550;
	}
	.empty p:last-child {
		margin: 0;
	}
	.more {
		margin: 4px 0 28px;
		font-size: 13px;
	}
	@media (max-width: 720px) {
		.more a,
		.empty a {
			display: inline-flex;
			align-items: center;
			min-height: 44px;
		}
		.name a {
			display: inline-block;
			padding: 10px 0;
		}
	}
</style>
