<!-- koa-design: 2026.11.14 -->
<script lang="ts">
	/* MCP servers in the shared ranked table.
	 *
	 * This file is only the mapping from an Mcp to a table row — the chrome, the
	 * alignment, the mobile fold and the hide-an-empty-column rule all live in
	 * RankTable, which every list on the site uses.
	 *
	 * Honesty: there is no stars/downloads history in the database, so there is
	 * no 24h/7d change column and no sparkline for an MCP server. The columns
	 * here are fields we store.
	 */
	import type { Mcp } from '$lib/api';
	import { ago, compact, installKind, num } from '$lib/market';
	import { sourceCell, type Col, type Row } from '$lib/table';
	import RankTable from './RankTable.svelte';

	let {
		rows = [] as Mcp[],
		startRank = 1,
		sort = null as string | null,
		onSort = undefined as ((s: string) => void) | undefined,
		caption = undefined as string | undefined
	} = $props();

	const COLS: Col[] = [
		{ key: 'category', label: 'Category' },
		{ key: 'stars', label: 'Stars', align: 'num', sort: 'popular' },
		{ key: 'forks', label: 'Forks', align: 'num', wide: true },
		{
			key: 'downloads',
			label: 'Downloads/wk',
			align: 'num',
			wide: true,
			title: 'npm or PyPI downloads, last 7 days'
		},
		{ key: 'pushed', label: 'Last push', align: 'num', sort: 'recent' },
		{ key: 'source', label: 'Source', wide: true, title: 'The public catalog this record was gathered from' }
	];

	const table = $derived<Row[]>(
		rows.map((m) => {
			const kind = installKind(m.install_kind ?? m.install?.kind);
			return {
				id: m.slug,
				href: `/mcp/${encodeURIComponent(m.slug)}`,
				name: m.name,
				sub: m.author ?? null,
				// Only the figures we hold: the mobile summary drops an absent fact
				// rather than printing "no data" three times in a 390 px row.
				meta: [
					...(m.stars === null || m.stars === undefined ? [] : [`★ ${compact(m.stars)}`]),
					...(m.forks === null || m.forks === undefined ? [] : [`⑂ ${compact(m.forks)}`]),
					...(m.pushed_at ? [ago(m.pushed_at)] : [])
				],
				cells: {
					category: m.category
						? { text: m.category, chip: true, href: `/mcps?category=${encodeURIComponent(m.category)}` }
						: null,
					stars: {
						text: num(m.stars),
						note: m.stars_scope === 'repo-shared' ? 'repo' : undefined,
						title:
							m.stars_scope === 'repo-shared'
								? 'Stars of the parent repository, not of this server alone'
								: undefined
					},
					forks: m.forks === null || m.forks === undefined ? null : { text: num(m.forks) },
					downloads:
						m.downloads_weekly === null || m.downloads_weekly === undefined
							? null
							: { text: num(m.downloads_weekly) },
					pushed: { text: ago(m.pushed_at), title: m.pushed_at ?? 'no push date recorded' },
					source: sourceCell(m.attribution)
				},
				badge: {
					text: kind ?? 'source',
					ready: Boolean(kind),
					title: m.install?.command ?? 'No published package — build it from source'
				}
			};
		})
	);
</script>

<RankTable cols={COLS} rows={table} {startRank} {sort} {onSort} {caption} badgeLabel="Install" />
