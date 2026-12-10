<!-- koa-design: 2026.11.14 -->
<script lang="ts">
	import { NONE } from '$lib/market';
	/* Uptime over the days we actually recorded. One bar per recorded day, oldest
	 * on the left. A day with no probes is drawn as a gap, not as a zero — the
	 * chart must not be able to imply an outage we never measured. */
	import type { HealthDay } from '$lib/api';

	let { days = [] as HealthDay[], width = 62, height = 18 } = $props();

	// The endpoint answers newest-first; a chart reads oldest-first.
	const series = $derived([...days].reverse());
	const label = $derived(
		series.length
			? `uptime over ${series.length} recorded day${series.length === 1 ? '' : 's'}, ` +
					`${series[0].day} to ${series[series.length - 1].day}`
			: 'no recorded uptime history'
	);
</script>

{#if series.length}
	<svg
		class="spark"
		viewBox="0 0 {width} {height}"
		{width}
		{height}
		role="img"
		aria-label={label}
	>
		<title>{label}</title>
		{#each series as d, i (d.day)}
			{@const w = width / series.length}
			{@const x = i * w}
			{#if d.uptime === null}
				<rect {x} y={height - 1} width={Math.max(w - 1, 1)} height="1" class="gap" />
			{:else}
				{@const h = Math.max(d.uptime * height, 1)}
				<rect
					{x}
					y={height - h}
					width={Math.max(w - 1, 1)}
					height={h}
					class={d.uptime >= 0.99 ? 'up' : d.uptime >= 0.5 ? 'part' : 'down'}
				/>
			{/if}
		{/each}
	</svg>
{:else}
	<span class="none" title="no probe history recorded for this agent">{NONE}</span>
{/if}

<style>
	.spark {
		display: block;
	}
	/* Green and red here are the only decorative-looking colour on the page, and
	   they are not decoration: they are the state itself (up / degraded / down). */
	.up {
		fill: var(--ks-ok);
	}
	.part {
		fill: var(--ks-warn);
	}
	.down {
		fill: var(--ks-crit);
	}
	.gap {
		fill: var(--ks-border-bright);
	}
	.none {
		color: var(--ks-faint);
		font-size: 12px;
	}
</style>
