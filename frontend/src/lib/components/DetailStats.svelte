<!-- koa-design: 2026.11.14 -->
<script lang="ts">
	import { NONE } from '$lib/market';
	/* The stats panel on a detail page: a figure, what it is, and — when we have
	 * it — when it was measured. Figures are tabular and right-aligned so two
	 * panels on two pages line up; a figure we do not hold prints an em dash and
	 * says so to a screen reader, never 0.
	 */
	import type { Stat } from '$lib/table';

	let { stats = [] as Stat[], label = 'Figures we hold' } = $props();

	const shown = $derived(stats.filter((s) => s.value !== undefined));
	const fmt = (v: string | number | null | undefined) =>
		v === null || v === undefined ? null : typeof v === 'number' ? v.toLocaleString('en-US') : v;
</script>

{#if shown.length}
	<dl class="panel" aria-label={label}>
		{#each shown as s (s.label)}
			<div class="cell" title={s.title}>
				<dt>{s.label}</dt>
				<dd>
					{#if fmt(s.value) === null}
						<span class="dash">{NONE}</span>
					{:else}
						{fmt(s.value)}
					{/if}
				</dd>
				{#if s.note}<p class="note">{s.note}</p>{/if}
			</div>
		{/each}
	</dl>
{/if}

<style>
	.panel {
		display: grid;
		grid-template-columns: repeat(auto-fit, minmax(min(140px, 100%), 1fr));
		gap: 4px;
		margin: 0 0 16px;
		padding: 0;
		background: var(--ks-border);
		border: 1px solid var(--ks-border);
		border-radius: var(--bm-radius-card);
		overflow: hidden;
	}
	.cell {
		background: var(--ks-card);
		padding: 12px 16px;
		min-width: 0;
	}
	dt {
		font-size: 11.5px;
		font-weight: 550;
		letter-spacing: 0;
		text-transform: none;
		color: var(--ks-faint);
	}
	dd {
		margin: 4px 0 0;
		font-family: var(--bm-font-display);
		font-size: 20px;
		font-weight: var(--bm-display-weight);
		letter-spacing: var(--bm-display-tracking);
		font-variant-numeric: tabular-nums;
		font-feature-settings: 'tnum' 1;
		overflow-wrap: anywhere;
	}
	.note {
		margin: 4px 0 0;
		font-size: 11.5px;
		color: var(--ks-faint);
	}
	.dash {
		color: var(--ks-faint);
	}
</style>
