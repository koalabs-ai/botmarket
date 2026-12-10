<!-- koa-design: 2026.11.14 -->
<script lang="ts">
	import { NONE } from '$lib/market';
	/* The brand system, read out of the same file the stylesheet is compiled from.
	 *
	 * frontend/brand/market.json is the single source: build-brand.py turns it
	 * into static/brand/tokens.css AND copies it to src/lib/brand.json, which is
	 * what this page imports. So this page cannot drift from the site — if a
	 * swatch here is wrong, the stylesheet is wrong too.
	 */
	import brand from '$lib/brand.json';
	import PageHead from '$lib/components/PageHead.svelte';
	import DetailStats from '$lib/components/DetailStats.svelte';
	import RankTable from '$lib/components/RankTable.svelte';
	import StateBox from '$lib/components/StateBox.svelte';
	import CopyCommand from '$lib/components/CopyCommand.svelte';
	import type { Col, Row } from '$lib/table';

	type Theme = 'light' | 'dark';
	const THEMES: Theme[] = ['light', 'dark'];

	/* Token name → the CSS custom property the stylesheet defines it as. Kept in
	 * the same order as TOKEN_MAP in build-brand.py. */
	const VARS: [keyof typeof brand.tokens.light, string, string][] = [
		['bg', '--ks-bg', 'the page'],
		['surface', '--ks-surface', 'a raised field, an input'],
		['card', '--ks-card', 'a card, a table'],
		['card_hover', '--ks-card-hover', 'a row under the pointer'],
		['border', '--ks-border', 'a divider keyline'],
		['border_bright', '--ks-border-bright', 'a control boundary'],
		['text', '--ks-text', 'body text, a figure'],
		['dim', '--ks-dim', 'secondary prose'],
		['faint', '--ks-faint', 'meta, a column head'],
		['accent', '--accent', 'the one action colour'],
		['accent_ink', '--accent-ink', "the action's label"],
		['accent2', '--accent-2', 'a label chip'],
		['link', '--bm-link', 'a link'],
		['link_hover', '--bm-link-hover', 'a link under the pointer'],
		['ok', '--ks-ok', 'it answers'],
		['warn', '--ks-warn', 'it answers slowly'],
		['crit', '--ks-crit', 'it does not answer'],
		['terminal', '--ks-terminal', 'a command block'],
		['terminal_text', '--bm-terminal-text', 'text in a command block']
	];

	const SCALE = [
		{ px: 27, use: 'page title (h1, clamped 21–27)' },
		{ px: 20, use: 'a figure in the stats panel' },
		{ px: 18, use: 'section heading (h2)' },
		{ px: 15, use: 'body' },
		{ px: 14.5, use: 'the sentence under a title' },
		{ px: 13.5, use: 'a table row' },
		{ px: 11.5, use: 'a chip, a column head, meta: the floor for functional text' }
	];

	const DEMO_COLS: Col[] = [
		{ key: 'cat', label: 'Category' },
		{ key: 'stars', label: 'Stars', align: 'num', sort: 'popular' },
		{ key: 'pushed', label: 'Last push', align: 'num', sort: 'recent' }
	];
	const DEMO_ROWS: Row[] = [
		{
			id: 'a',
			href: '/lab',
			name: 'A server with a figure',
			sub: 'an owner',
			meta: ['★ 12,431', '3d ago'],
			cells: {
				cat: { text: 'Devtools', chip: true },
				stars: { text: '12,431' },
				pushed: { text: '3d ago' }
			},
			badge: { text: 'npm', ready: true }
		},
		{
			id: 'b',
			href: '/lab',
			name: 'A server with no figure recorded',
			sub: 'another owner',
			meta: [`★ ${NONE}`, NONE],
			cells: { cat: null, stars: { text: null }, pushed: { text: null } },
			badge: { text: 'source' }
		}
	];
</script>

<svelte:head>
	<title>Design system | BotMarket</title>
	<meta
		name="description"
		content="BotMarket's brand system: the tokens, the type scale and the shared components, generated from the one brand file the stylesheet is compiled from."
	/>
</svelte:head>

<PageHead
	title="Design system"
	sub="Every colour, face and component on BotMarket, read out of frontend/brand/market.json, the same file scripts/build-brand.py compiles into the stylesheet. Change it there and this page changes with the site."
/>

<DetailStats
	label="The brand in figures"
	stats={[
		{ label: 'Brand', value: brand.name },
		{ label: 'Default theme', value: brand.default_theme },
		{ label: 'Tokens per theme', value: VARS.length },
		{ label: 'Faces', value: 'Fira Sans + Fira Code', note: 'self-hosted' },
		{ label: 'Card radius', value: brand.shape.radius_card },
		{ label: 'Background grid', value: brand.shape.grid }
	]}
/>

<section class="bm-section-h"><h2>Voice</h2></section>
<div class="bm-card prose">
	<p class="idea">{brand.idea}</p>
	<p class="bm-dim"><strong>Voice.</strong> {brand.voice}</p>
	<p class="bm-dim seed"><strong>Where it came from.</strong> {brand.seed}</p>
</div>

<section class="bm-section-h">
	<h2>Tokens</h2>
	<span class="bm-section-count">
		both themes, measured for WCAG 2.2 contrast by scripts/build-brand.py
	</span>
</section>
{#each THEMES as t (t)}
	<h3 class="theme-h">{t}</h3>
	<div class="swatches" data-theme={t}>
		{#each VARS as [key, cssVar, use] (key)}
			<div class="swatch">
				<div class="chip-colour" style="background: {brand.tokens[t][key]}"></div>
				<div class="swatch-text">
					<code>{cssVar}</code>
					<span class="bm-faint">{use}</span>
					<span class="bm-faint val">{brand.tokens[t][key]}</span>
				</div>
			</div>
		{/each}
	</div>
{/each}

<section class="bm-section-h">
	<h2>Type</h2>
	<span class="bm-section-count">
		{brand.fonts.display.family} for display and body; Fira Code for mono
	</span>
</section>
<div class="bm-card">
	{#each SCALE as s (s.px)}
		<div class="type-row">
			<span class="type-sample" style="font-size: {s.px}px">Install what an agent can use</span>
			<span class="bm-faint type-meta">{s.px} px · {s.use}</span>
		</div>
	{/each}
	<div class="type-row">
		<span class="type-sample bm-mono" style="font-size: 13px">npx -y @modelcontextprotocol/server</span
		>
		<span class="bm-faint type-meta">13 px mono · the one place mono is the material</span>
	</div>
</div>

<section class="bm-section-h">
	<h2>Chips</h2>
	<span class="bm-section-count">
		the body face, a step smaller, sentence case, untracked (Floor 9)
	</span>
</section>
<div class="bm-card bm-row">
	<span class="bm-chip">Neutral</span>
	<span class="bm-chip bm-chip-accent">Devtools</span>
	<span class="bm-chip bm-chip-ok">Answers</span>
	<span class="bm-chip bm-chip-warn">Slow</span>
	<span class="bm-chip bm-chip-danger">No answer</span>
	<span class="bm-chip bm-chip-muted">Unverified</span>
</div>

<section class="bm-section-h">
	<h2>Actions</h2>
	<span class="bm-section-count">one flat fill, never a gradient (Floor 11)</span>
</section>
<div class="bm-card bm-row">
	<button class="bm-btn bm-btn-primary" type="button">Submit a server</button>
	<button class="bm-btn" type="button">Secondary</button>
	<span class="bm-health bm-health-ok" aria-hidden="true"></span>
	<span class="bm-dim health-label">a health dot next to its figure</span>
</div>

<section class="bm-section-h">
	<h2>The ranked table</h2>
	<span class="bm-section-count">
		figures right-aligned and tabular; a figure we do not hold is an em dash, never 0
	</span>
</section>
<RankTable cols={DEMO_COLS} rows={DEMO_ROWS} badgeLabel="Install" caption="Two rows, one of them with nothing recorded." />

<section class="bm-section-h">
	<h2>Command block</h2>
	<span class="bm-section-count">its own ground, its own text colour</span>
</section>
<CopyCommand command="claude mcp add --transport http botmarket https://botmarket.bot/mcp" />

<section class="bm-section-h">
	<h2>Loading, empty and failed</h2>
	<span class="bm-section-count">one box, one voice, on every route</span>
</section>
<StateBox kind="loading" what="MCP servers" />
<StateBox kind="empty" what="MCP servers" detail="Clear a filter, or browse the whole list." />
<StateBox kind="error" what="catalog" detail="The request did not come back." />

<style>
	.prose p {
		margin: 0 0 8px;
		max-width: 76ch;
		font-size: 14px;
	}
	.prose p:last-child {
		margin-bottom: 0;
	}
	.idea {
		font-size: 15px;
	}
	.seed {
		font-size: 13px;
	}
	.theme-h {
		margin: 16px 0 8px;
		font-size: 14px;
		color: var(--ks-dim);
		font-weight: 550;
	}
	.swatches {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(min(260px, 100%), 1fr));
		gap: 4px;
		background: var(--ks-border);
		border: 1px solid var(--ks-border);
		border-radius: var(--bm-radius-card);
		overflow: hidden;
		/* Each block renders in its own theme so both palettes are honest side by
		   side, whichever theme the visitor is in. */
		background-color: var(--ks-border);
		color: var(--ks-text);
	}
	.swatch {
		display: flex;
		align-items: center;
		gap: 8px;
		padding: 8px 12px;
		background: var(--ks-card);
		min-width: 0;
	}
	.chip-colour {
		flex: none;
		width: 30px;
		height: 30px;
		border-radius: 5px;
		border: 1px solid var(--ks-border-bright);
	}
	.swatch-text {
		display: grid;
		min-width: 0;
	}
	.swatch-text code {
		font-size: 12px;
		overflow-wrap: anywhere;
	}
	.swatch-text span {
		font-size: 11.5px;
	}
	.val {
		overflow-wrap: anywhere;
	}
	.type-row {
		display: flex;
		align-items: baseline;
		justify-content: space-between;
		gap: 16px;
		flex-wrap: wrap;
		padding: 8px 0;
		border-bottom: 1px solid var(--ks-border);
	}
	.type-row:last-child {
		border-bottom: none;
	}
	.type-sample {
		font-family: var(--bm-font-display);
		letter-spacing: var(--bm-display-tracking);
		min-width: 0;
		overflow-wrap: break-word;
	}
	.type-meta {
		font-size: 11.5px;
		white-space: nowrap;
	}
	.health-label {
		font-size: 13px;
	}
</style>
