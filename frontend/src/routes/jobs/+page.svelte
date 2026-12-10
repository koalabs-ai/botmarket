<!-- koa-design: 2026.11.14 -->
<script lang="ts">
	import StateBox from '$lib/components/StateBox.svelte';
	import { onMount } from 'svelte';
	import { api, type JobBoard } from '$lib/api';

	let boards = $state<JobBoard[]>([]);
	let loading = $state(true);
	let failed = $state(false);

	onMount(async () => {
		try {
			boards = await api.jobs();
		} catch {
			failed = true;
		} finally {
			loading = false;
		}
	});
</script>

<svelte:head>
	<title>AI Jobs | BotMarket</title>
	<meta
		name="description"
		content="Curated job boards, feeds and ATS public APIs where AI engineering roles get published."
	/>
</svelte:head>

<header class="bm-hero">
	<h1 class="bm-hero-title">AI Jobs</h1>
	<p class="bm-dim" style="max-width: 720px;">
		A hand-curated list of where AI engineering jobs get published: job boards, boards with
		machine-readable feeds (RSS/JSON), and the public ATS APIs (Greenhouse, Ashby, Lever) that
		serve every company's open roles without a key. Listings themselves stay on the boards —
		BotMarket points to them, it does not re-gather them.
	</p>
</header>

<section class="bm-section-h">
	<h2>Boards &amp; feeds</h2>
	{#if !loading && !failed}
		<span class="bm-section-count">{boards.length} sources</span>
	{/if}
</section>

{#if loading}
	<StateBox kind="loading" what="job boards" />
{:else if failed}
	<div class="bm-card"><p>Could not load the job boards. Try again in a minute.</p></div>
{:else}
	<div class="bm-grid bm-grid-wide">
		{#each boards as b (b.url)}
			<div class="bm-card">
				<div class="bm-row" style="margin-bottom: 8px;">
					{#if b.api}
						<span class="bm-chip">API / feed</span>
					{/if}
				</div>
				<h3 style="margin: 0 0 6px; font-size: 16px;">
					<a href={b.url} target="_blank" rel="noopener">{b.name}</a>
				</h3>
				<p class="bm-dim" style="margin: 0; font-size: 13px;">{b.blurb}</p>
			</div>
		{/each}
	</div>
{/if}
