<!-- koa-design: 2026.11.14 -->
<script lang="ts">
	import { NONE } from '$lib/market';
	/* Traffic, in the same table language as every other figure on the site.
	 * Nothing here is modelled or projected: these are counted requests for the
	 * days the counter has rows for, and the page says how many days that is. */
	import { onMount } from 'svelte';
	import PageHead from '$lib/components/PageHead.svelte';
	import DetailStats from '$lib/components/DetailStats.svelte';
	import StateBox from '$lib/components/StateBox.svelte';

	interface Traffic {
		enabled: boolean;
		days: number;
		total: number;
		totals: Record<string, number>;
		by_day: Array<Record<string, number | string>>;
	}

	let data = $state<Traffic | null>(null);
	let failed = $state(false);

	const DAY_COLS = ['total', 'human', 'bot', 'koa', 'api', 'mcp'];
	const num = (v: unknown) => (typeof v === 'number' ? v.toLocaleString('en-US') : NONE);

	async function load() {
		failed = false;
		data = null;
		try {
			const res = await fetch('/v1/stats/traffic?days=30');
			if (!res.ok) throw new Error(String(res.status));
			data = (await res.json()) as Traffic;
		} catch {
			failed = true;
		}
	}

	onMount(load);
</script>

<svelte:head>
	<title>Traffic | BotMarket</title>
	<meta
		name="description"
		content="Public traffic aggregates for BotMarket: requests counted per day, split by human, bot, API and MCP."
	/>
</svelte:head>

<PageHead
	title="Traffic"
	sub="Requests counted on botmarket.bot, split by who made them. Counted, not sampled or modelled: a day with no row is absent rather than zero."
/>

{#if failed}
	<StateBox kind="error" what="traffic figures" onRetry={load} />
{:else if !data}
	<StateBox kind="loading" what="traffic figures" />
{:else if !data.enabled}
	<StateBox
		kind="empty"
		what="traffic figures"
		detail="The traffic counter is not switched on for this deployment, so there is nothing to show yet."
	/>
{:else}
	<DetailStats
		label="Traffic totals"
		stats={[
			{ label: 'Requests', value: data.total, note: `last ${data.days} days` },
			{ label: 'Days counted', value: data.by_day.length },
			...Object.entries(data.totals).map(([k, v]) => ({ label: k, value: v }))
		]}
	/>

	{#if data.by_day.length}
		<section class="bm-section-h">
			<h2>By day</h2>
			<span class="bm-section-count">newest first, as the counter recorded it</span>
		</section>
		<div class="wrap">
			<table class="t">
				<thead>
					<tr>
						<th scope="col">Day</th>
						{#each DAY_COLS as c (c)}<th class="n" scope="col">{c}</th>{/each}
					</tr>
				</thead>
				<tbody>
					{#each data.by_day as day (day.day)}
						<tr>
							<th class="d" scope="row">{day.day}</th>
							{#each DAY_COLS as c (c)}<td class="n">{num(day[c])}</td>{/each}
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
	{/if}
{/if}

<style>
	.wrap {
		border: 1px solid var(--ks-border);
		border-radius: var(--bm-radius-card);
		background: var(--ks-card);
		overflow-x: auto;
	}
	.t {
		width: 100%;
		border-collapse: collapse;
		font-size: 13.5px;
	}
	.t th,
	.t td {
		padding: 8px 12px;
		text-align: left;
		border-bottom: 1px solid var(--ks-border);
		white-space: nowrap;
	}
	.t tbody tr:last-child th,
	.t tbody tr:last-child td {
		border-bottom: none;
	}
	thead th {
		font-size: 11.5px;
		font-weight: 550;
		letter-spacing: 0;
		text-transform: none;
		color: var(--ks-dim);
	}
	.d {
		font-weight: 550;
		font-variant-numeric: tabular-nums;
	}
	/* A figure and the head above it share one edge. */
	.n,
	th.n {
		text-align: right;
		font-variant-numeric: tabular-nums;
		font-feature-settings: 'tnum' 1;
	}
	.t tbody tr:hover {
		background: var(--ks-card-hover);
	}
</style>
