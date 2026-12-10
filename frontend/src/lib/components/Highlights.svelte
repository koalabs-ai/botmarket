<!-- koa-design: 2026.11.14 -->
<script lang="ts">
	/* Three compact top-3 cards above the table.
	 *
	 * There is no stars or downloads HISTORY in the database, so there is no
	 * honest "Trending" and no honest "Most installed" — both need a change over
	 * time, or an install counter, that nobody records. These three are fields we
	 * hold. Naming them "trending" would be the whole lie.
	 *
	 * On a phone they are ONE horizontally swipeable strip, not three stacked
	 * cards: stacked, they pushed the first table row a screen and a half down,
	 * and the table is the product.
	 */
	import type { Mcp } from '$lib/api';
	import { ago, compact, installKind } from '$lib/market';

	let { starred = [] as Mcp[], updated = [] as Mcp[], installable = [] as Mcp[] } = $props();

	const cards = $derived([
		{
			title: 'Most starred',
			note: 'stars on the source repository',
			rows: starred,
			figure: (m: Mcp) => (m.stars === null || m.stars === undefined ? '' : `★ ${compact(m.stars)}`)
		},
		{
			title: 'Recently updated',
			note: 'newest push to the repository',
			rows: updated,
			// The push time, not forks: pushed_at is the field this card is RANKED
			// by, so it is the one figure that is certainly there.
			// Blank, not "no data": the card is ranked BY this field, so an absent
			// one is a row we should not be showing, and a figure cell reading
			// "no data" beside a name reads as if the name were the absence.
			figure: (m: Mcp) => (m.pushed_at ? ago(m.pushed_at) : '')
		},
		{
			title: 'Ready to install',
			note: 'has a one-line install command',
			rows: installable,
			figure: (m: Mcp) => installKind(m.install_kind ?? m.install?.kind) ?? ''
		}
	]);
</script>

<div class="cards" aria-label="Top three by what we measure">
	{#each cards as c (c.title)}
		<section class="bm-card card">
			<header>
				<h2>{c.title}</h2>
				<span>{c.note}</span>
			</header>
			{#if c.rows.length}
				<ol>
					{#each c.rows.slice(0, 3) as m, i (m.slug)}
						<li>
							<span class="rank">{i + 1}</span>
							<a href="/mcp/{encodeURIComponent(m.slug)}">{m.name}</a>
							<span class="fig">{c.figure(m)}</span>
						</li>
					{/each}
				</ol>
			{:else}
				<p class="empty">Not loaded yet. The table below is the full list.</p>
			{/if}
		</section>
	{/each}
</div>

<style>
	.cards {
		display: grid;
		grid-template-columns: repeat(3, minmax(0, 1fr));
		gap: 12px;
		margin: 0 0 16px;
	}
	.card {
		padding: 12px 12px;
		min-width: 0;
	}
	header {
		display: flex;
		align-items: baseline;
		justify-content: space-between;
		gap: 8px;
		margin-bottom: 4px;
	}
	h2 {
		margin: 0;
		font-size: 13px;
		font-weight: 550;
	}
	header span {
		font-size: 11.5px;
		color: var(--ks-faint);
		text-align: right;
	}
	ol {
		list-style: none;
		margin: 0;
		padding: 0;
	}
	/* Three rows of room from the first paint: the figures arriving must not
	   push the table down (cumulative layout shift). */
	ol,
	.empty {
		min-height: 96px;
	}
	li {
		display: grid;
		grid-template-columns: 16px minmax(0, 1fr) auto;
		align-items: center;
		gap: 8px;
		min-height: 32px;
		font-size: 13px;
		border-top: 1px solid var(--ks-border);
	}
	.rank {
		color: var(--ks-faint);
		font-size: 11.5px;
		font-variant-numeric: tabular-nums;
	}
	li a {
		display: block;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		min-width: 0;
	}
	.fig {
		color: var(--ks-dim);
		font-size: 11.5px;
		font-variant-numeric: tabular-nums;
		white-space: nowrap;
	}
	.empty {
		margin: 0;
		font-size: 12.5px;
		color: var(--ks-faint);
	}
	@media (max-width: 860px) {
		ol,
		.empty {
			min-height: 132px;
		}
	}

	/* ── Phones: one swipeable strip, so the first rows of the table are on the
	   first screen. The STRIP scrolls sideways, never the page (rule 32). */
	@media (max-width: 860px) {
		.cards {
			display: flex;
			gap: 8px;
			overflow-x: auto;
			scroll-snap-type: x mandatory;
			-webkit-overflow-scrolling: touch;
			scrollbar-width: none;
			/* The cards bleed to the gutter edge so the cut card reads as "swipe". */
			margin: 0 -16px 16px;
			padding: 0 16px 4px;
		}
		.cards::-webkit-scrollbar {
			display: none;
		}
		.card {
			flex: 0 0 min(78%, 300px);
			scroll-snap-align: start;
		}
		li {
			min-height: 44px;
		}
		/* The anchor fills its row: a 20 px link inside a 44 px row is not a
		   44 px target (rule 32). */
		li a {
			display: flex;
			align-items: center;
			min-height: 44px;
		}
	}
</style>
