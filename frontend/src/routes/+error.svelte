<!-- koa-design: 2026.11.14 -->
<script lang="ts">
	/* 404 and every other error, in the same sheet as the rest of the site.
	 * An error page's job is to get someone back to the data, so it offers the
	 * four lists and the search, not an apology. */
	import { page } from '$app/state';
	import PageHead from '$lib/components/PageHead.svelte';
	import SearchSuggest from '$lib/components/SearchSuggest.svelte';

	const is404 = $derived(page.status === 404);
	const title = $derived(is404 ? 'That page is not here' : `Something went wrong (${page.status})`);
	const sub = $derived(
		is404
			? 'The link may be old, or the record may have been merged into another one. Search for it, or start from one of the lists.'
			: (page.error?.message ??
					'The page could not be rendered. The lists below are served separately and should still work.')
	);

	const lists = [
		{ href: '/mcps', label: 'MCP servers' },
		{ href: '/skills', label: 'Skills' },
		{ href: '/tools', label: 'Tools' },
		{ href: '/agents', label: 'Agents' },
		{ href: '/protocols', label: 'Protocols' },
		{ href: '/sources', label: 'Sources' }
	];
</script>

<svelte:head><title>{title} | BotMarket</title></svelte:head>

<PageHead {title} {sub}>
	<SearchSuggest variant="hero" placeholder="Search MCP servers, skills, agents…" />
</PageHead>

<nav class="lists" aria-label="Where to go instead">
	{#each lists as l (l.href)}
		<a class="bm-card tile" href={l.href}>{l.label}</a>
	{/each}
</nav>

<style>
	.lists {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(min(180px, 100%), 1fr));
		gap: 8px;
		margin-top: 20px;
	}
	.tile {
		display: flex;
		align-items: center;
		min-height: 56px;
		font-weight: 550;
		color: var(--ks-text);
	}
	.tile:hover {
		color: var(--bm-link);
		text-decoration: none;
	}
</style>
