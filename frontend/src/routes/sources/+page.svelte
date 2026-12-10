<!-- koa-design: 2026.11.14 -->
<script lang="ts">
	import StateBox from '$lib/components/StateBox.svelte';
	import { onMount } from 'svelte';
	import { api, type SourceCatalog } from '$lib/api';

	const KIND_LABEL: Record<string, string> = {
		mcp: 'MCP servers',
		agents: 'Agents',
		skills: 'Skills',
		x402: 'Paid APIs (x402)',
		tools: 'Tools & APIs',
		frameworks: 'Frameworks',
		any: 'Mixed'
	};

	let sources = $state<SourceCatalog[]>([]);
	let loading = $state(true);
	let failed = $state(false);
	let total = $derived(sources.reduce((n, s) => n + s.records, 0));

	onMount(async () => {
		try {
			sources = await api.sources();
		} catch {
			failed = true;
		} finally {
			loading = false;
		}
	});
</script>

<svelte:head>
	<title>Sources | BotMarket</title>
	<meta
		name="description"
		content="The public catalogs BotMarket gathers from. Every record credits and links back to its source."
	/>
</svelte:head>

<header class="bm-hero">
	<h1 class="bm-hero-title">Sources</h1>
	<p class="bm-dim" style="max-width: 720px;">
		BotMarket does not own the data it shows. It is a non-profit directory by
		<a href="https://koalabs.ai">KOA Labs</a> that gathers what public catalogs already publish,
		so anyone can compare AI agents, MCP servers, skills and paid APIs in one place.
	</p>
</header>

<div class="bm-stack-3" style="max-width: 720px;">
	<p>
		Credit belongs to the people and projects who built these catalogs, and to the authors of every
		record. That is why each record on BotMarket shows where it came from and links back to it:
		to the record's own page on that catalog when there is one. When a record appears in several
		catalogs, all of them are credited.
	</p>
	<p>
		The goal is transparency: one more place where the public can see what exists, who publishes
		it and where to check the original. We follow each catalog's terms. If you run one of these
		catalogs, or you own a record and want it corrected or removed, reach out through
		<a href="https://koalabs.ai">koalabs.ai</a> or send a fix via <a href="/submit">Submit</a>.
	</p>
</div>

<section class="bm-section-h">
	<h2>Catalogs</h2>
	{#if !loading && !failed}
		<span class="bm-section-count">{sources.length} sources · {total.toLocaleString()} credits</span>
	{/if}
</section>

{#if loading}
	<StateBox kind="loading" what="sources" />
{:else if failed}
	<div class="bm-card"><p>Could not load the list of sources. Try again in a minute.</p></div>
{:else}
	<div class="bm-grid bm-grid-wide">
		{#each sources as src (src.label)}
			<div class="bm-card">
				<div class="bm-row" style="margin-bottom: 8px;">
					<span class="bm-chip">{KIND_LABEL[src.kind] ?? src.kind}</span>
					<span class="bm-chip bm-mono">{src.records.toLocaleString()} records</span>
				</div>
				<h3 style="margin: 0 0 6px; font-size: 16px;">
					{#if src.home}
						<a href={src.home} target="_blank" rel="noopener">{src.name}</a>
					{:else}
						{src.name}
					{/if}
				</h3>
				{#if src.terms}
					<p class="bm-dim" style="margin: 0; font-size: 13px;">
						Used under its <a href={src.terms} target="_blank" rel="noopener">terms</a>.
					</p>
				{/if}
			</div>
		{/each}
	</div>
{/if}
