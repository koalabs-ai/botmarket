<!-- koa-design: 2026.11.14 -->
<script lang="ts">
	import { NONE } from '$lib/market';
	/* The ranked table. One component for every list on the site: rank, who it
	 * is, the figures we hold — right-aligned and tabular — on thin rules under a
	 * sticky head.
	 *
	 * Honesty rules baked in, not left to the caller:
	 *   - a cell of `null` prints an em dash, never 0: "no figure" and "zero" are
	 *     different facts and a table that prints 0 for both is lying quietly;
	 *   - a column whose figure is missing for EVERY row on the page hides
	 *     itself rather than printing a wall of dashes;
	 *   - there is no change % and no sparkline anywhere, because nothing in this
	 *     database records a history to compute one from.
	 *
	 * At 390 px the table becomes rows: rank, name + one meta line, and the one
	 * tap target on the right. Every cell names its grid track — auto-placement
	 * put the badge in an implicit 4th column past the row's right edge, which is
	 * what made documentElement.scrollWidth 438 on a 390 px screen.
	 */
	import type { Col, Row } from '$lib/table';

	let {
		cols = [] as Col[],
		rows = [] as Row[],
		startRank = 1,
		badgeLabel = 'Install',
		sort = null as string | null,
		defaultSort = 'popular',
		onSort = undefined as ((s: string) => void) | undefined,
		caption = undefined as string | undefined
	} = $props();

	/** A column earns its place only if at least one of these rows has the figure.
	 *  `rows` IS the page the caller is showing, so this is the page's test.
	 *  `== null` on purpose: it catches an undefined cell as well as a null one,
	 *  and an absent figure must never paint as an empty cell. */
	const shown = $derived(cols.filter((c) => rows.some((r) => r.cells[c.key]?.text != null)));
	const active = $derived(sort ?? defaultSort);
	const anyBadge = $derived(rows.some((r) => r.badge));

	function monogram(name: string): string {
		const words = name.replace(/[^\p{L}\p{N} ]/gu, ' ').trim().split(/\s+/);
		if (words.length >= 2) return (words[0][0] + words[1][0]).toUpperCase();
		return (words[0] ?? '?').slice(0, 2).toUpperCase();
	}
</script>

<div class="wrap">
	<table class="mkt">
		{#if caption}<caption class="cap">{caption}</caption>{/if}
		<thead>
			<tr>
				<th class="c-rank" scope="col" title="Rank on this list">#</th>
				<th class="c-name" scope="col">Name</th>
				{#each shown as c (c.key)}
					<th
						class="c-cell {c.align === 'num' ? 'c-num' : ''} {c.wide ? 'c-wide' : ''}"
						scope="col"
						title={c.title}
					>
						{#if c.sort && onSort}
							{@const on = active === c.sort}
							<button type="button" onclick={() => onSort?.(c.sort as string)} aria-pressed={on}>
								{c.label}{on ? ' ↓' : ''}
							</button>
						{:else}{c.label}{/if}
					</th>
				{/each}
				{#if anyBadge}<th class="c-badge" scope="col">{badgeLabel}</th>{/if}
			</tr>
		</thead>
		<tbody>
			{#each rows as r, i (r.id)}
				<tr>
					<td class="c-rank num">{startRank + i}</td>
					<td class="c-name">
						<a class="who" href={r.href}>
							<span class="mono-mark" aria-hidden="true">{monogram(r.name)}</span>
							<span class="who-text">
								<span class="who-name">{r.name}</span>
								{#if r.sub}<span class="who-sub">{r.sub}</span>{/if}
							</span>
						</a>
						{#if r.meta?.length}
							<span class="mob-figs" aria-hidden="true">
								{#each r.meta as m (m)}<span>{m}</span>{/each}
							</span>
						{/if}
					</td>
					{#each shown as c (c.key)}
						{@const cell = r.cells[c.key]}
						<td
							class="c-cell {c.align === 'num' ? 'c-num num' : ''} {c.wide ? 'c-wide' : ''}"
							title={cell?.title}
						>
							{#if cell?.text == null}
								<span class="dash">{NONE}</span>
							{:else if cell.chip}
								{#if cell.href}
									<a class="bm-chip bm-chip-{cell.tone ?? 'accent'}" href={cell.href}>{cell.text}</a>
								{:else}
									<span class="bm-chip bm-chip-{cell.tone ?? 'accent'}">{cell.text}</span>
								{/if}
							{:else if cell.href}
								<a href={cell.href}>{cell.text}</a>
							{:else}
								{cell.text}{#if cell.note}<span class="note">{cell.note}</span>{/if}
							{/if}
						</td>
					{/each}
					{#if anyBadge}
						<td class="c-badge">
							{#if r.badge}
								<a
									class="badge {r.badge.ready ? 'badge-ready' : ''}"
									href={r.badge.href ?? r.href}
									title={r.badge.title}
								>
									{r.badge.text}
								</a>
							{/if}
						</td>
					{/if}
				</tr>
			{/each}
		</tbody>
	</table>
</div>

<style>
	/* Density over air, but the Floor still binds: 44 px targets on mobile,
	   visible focus, AA contrast on every figure. */
	.wrap {
		border: 1px solid var(--ks-border);
		border-radius: var(--bm-radius-card);
		background: var(--ks-card);
		/* Belt and braces: if a figure ever refuses to shrink, the TABLE scrolls,
		   never the page (rule 32). */
		overflow-x: auto;
	}
	.mkt {
		width: 100%;
		border-collapse: collapse;
		font-size: 13.5px;
		table-layout: auto;
	}
	.cap {
		caption-side: top;
		text-align: left;
		padding: 8px 12px 0;
		font-size: 12px;
		color: var(--ks-faint);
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
	/* Sticky resolves against the nearest scroll container. While .wrap scrolls
	   (overflow-x: auto), that container is .wrap itself, so `top: 60px` pushed
	   the head 60 px down over row 1. Below 1100 px the head sticks to the top of
	   .wrap (top: 0, i.e. it stays put); from 1100 px .wrap clips instead of
	   scrolling, so the head sticks under the site header as the page scrolls. */
	thead th {
		position: sticky;
		top: 0;
		z-index: 2;
		background: var(--ks-card);
		font-family: var(--bm-font-body);
		font-size: 11.5px;
		font-weight: 550;
		letter-spacing: 0;
		text-transform: none;
		color: var(--ks-dim);
		white-space: nowrap;
	}
	/* A sortable head is a control, so it sits in the 32 px band (gate 39b); the
	   cell's own padding comes down to keep the head row dense. */
	thead th button {
		all: unset;
		cursor: pointer;
		color: inherit;
		font: inherit;
		display: inline-flex;
		align-items: center;
		min-height: 32px;
	}
	thead th {
		padding-top: 4px;
		padding-bottom: 4px;
	}
	thead th button:hover {
		color: var(--bm-link);
	}
	thead th button:focus-visible {
		outline: 2px solid var(--accent);
		outline-offset: 2px;
	}
	tbody tr:hover {
		background: var(--ks-card-hover);
	}
	/* A figure is right-aligned and tabular, and so is the head above it — a
	   left-aligned numeric head over right-aligned digits reads as two columns. */
	.num,
	th.c-num,
	td.c-num {
		text-align: right;
		font-variant-numeric: tabular-nums;
		font-feature-settings: 'tnum' 1;
		white-space: nowrap;
	}
	.c-rank,
	th.c-rank {
		width: 48px;
		text-align: right;
		font-variant-numeric: tabular-nums;
		color: var(--ks-dim);
	}
	.c-badge {
		width: 1%;
		white-space: nowrap;
	}
	.note {
		color: var(--ks-faint);
		font-size: 11px;
		margin-left: 4px;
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
		/* Without this the flex row keeps its min-content width and the column
		   refuses to shrink, which is what pushed 390 px out to 438. */
		min-width: 0;
	}
	.who:hover .who-name {
		color: var(--bm-link);
		text-decoration: underline;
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
		letter-spacing: 0;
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
	.who-sub {
		display: block;
		font-size: 11.5px;
		color: var(--ks-faint);
		overflow-wrap: anywhere;
	}
	/* One tap target, one word. */
	.badge {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		min-width: 62px;
		min-height: 28px;
		padding: 0 8px;
		border: 1px solid var(--ks-border);
		border-radius: var(--bm-radius-pill);
		font-size: 11.5px;
		color: var(--ks-dim);
		text-decoration: none;
		white-space: nowrap;
	}
	.badge:hover {
		border-color: var(--ks-border-bright);
		color: var(--ks-text);
		text-decoration: none;
	}
	.badge-ready {
		color: var(--ks-ok);
		border-color: color-mix(in srgb, var(--ks-ok) 45%, transparent);
	}
	.mob-figs {
		display: none;
	}
	.mob-figs > span + span {
		padding-left: 8px;
		margin-left: 8px;
		border-left: 1px solid var(--ks-border);
	}

	@media (max-width: 1100px) {
		.mkt th.c-wide,
		.mkt td.c-wide {
			display: none;
		}
	}

	@media (min-width: 1100px) {
		.wrap {
			/* clip, not auto: no scroll container, so the sticky head can follow
			   the page; nothing is wider than the table at this width anyway. */
			overflow: clip;
		}
		thead th {
			top: 60px;
		}
	}

	/* ── 720 px and below: the table becomes rows. No horizontal page scroll, and
	   the figures that matter ride under the name instead of off the screen. */
	@media (max-width: 720px) {
		.wrap {
			/* Nothing overflows any more, and an auto-scroll box here would trap the
			   vertical swipe on a phone. */
			overflow-x: visible;
		}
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
			grid-template-columns: 30px minmax(0, 1fr) auto;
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
		/* Every figure column folds into .mob-figs; nothing is left to auto-place.
		   `.mkt td` above is (0,1,1), so these name the element too or they lose. */
		.mkt td.c-cell {
			display: none;
		}
		.mkt td.c-rank {
			grid-column: 1;
		}
		.mkt td.c-name {
			grid-column: 2;
		}
		.mkt td.c-badge {
			grid-column: 3;
			justify-self: end;
			width: auto;
			min-width: 0;
		}
		.mob-figs {
			display: flex;
			align-items: center;
			overflow: hidden;
			text-overflow: ellipsis;
			white-space: nowrap;
			font-size: 11.5px;
			color: var(--ks-dim);
			font-variant-numeric: tabular-nums;
			margin-top: 4px;
		}
		/* Floor 4 — a tap target is 44 px, even in a dense table. */
		.badge {
			min-height: 44px;
			min-width: 52px;
		}
		.who {
			min-height: 44px;
		}
	}
</style>
