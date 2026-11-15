<script lang="ts">
	import Sources from '$lib/components/Sources.svelte';
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { api, type Framework } from '$lib/api';
	import FilterChips from '$lib/components/FilterChips.svelte';

	let frameworks = $state<Framework[]>([]);
	let loading = $state(true);
	// URL state is read in onMount — searchParams is not accessible during prerender.
	let q = $state('');
	let language = $state<string | null>(null);

	// Language chips are derived from the unfiltered catalog (stable across filters).
	let languages = $state<string[]>([]);

	function syncUrl() {
		const url = new URL(window.location.href);
		if (q) url.searchParams.set('q', q);
		else url.searchParams.delete('q');
		if (language) url.searchParams.set('language', language);
		else url.searchParams.delete('language');
		history.replaceState({}, '', url.toString());
	}

	async function fetchResults() {
		loading = true;
		try {
			frameworks = await api.frameworks({
				q: q || undefined,
				language: language ?? undefined,
				limit: 200
			});
		} finally {
			loading = false;
		}
	}

	onMount(async () => {
		q = page.url.searchParams.get('q') ?? '';
		language = page.url.searchParams.get('language');
		await fetchResults();
		const all = await api.frameworks({ limit: 200 });
		languages = [...new Set(all.map((f) => f.language).filter((l): l is string => !!l))].sort();
	});

	async function runSearch(e: SubmitEvent) {
		e.preventDefault();
		syncUrl();
		await fetchResults();
	}

	async function pickLanguage(v: string | null) {
		language = v;
		syncUrl();
		await fetchResults();
	}
</script>

<svelte:head><title>Frameworks — BotMarket</title></svelte:head>

<section class="bm-hero" style="padding: 32px 0 16px;">
	<h1 style="font-size: 32px; margin: 0 0 8px;">Frameworks</h1>
	<p class="bm-dim">Agent frameworks — LangChain, CrewAI, AutoGen and friends.</p>
</section>

<form onsubmit={runSearch} class="bm-row" style="margin-bottom: 6px;">
	<input
		type="search"
		bind:value={q}
		placeholder="Search frameworks…"
		class="bm-mono"
		style="flex:1; min-width:280px; padding:10px 14px; background:var(--ks-card); border:1px solid var(--ks-border); border-radius:7px; color:var(--ks-text); font-size:14px;"
	/>
	<button class="bm-btn bm-btn-primary" type="submit">Search</button>
</form>

{#if languages.length > 1}
	<FilterChips options={languages} selected={language} onSelect={pickLanguage} ariaLabel="Language" />
{/if}

{#if loading}
	<p class="bm-dim">Loading…</p>
{:else if frameworks.length === 0}
	<div class="bm-card" style="margin-top: 16px;">
		<p>
			0 matches{#if q}&nbsp;for <span class="bm-mono">"{q}"</span>{/if}.
		</p>
		<p class="bm-dim">Try a different query or clear the filters above.</p>
	</div>
{:else}
	<p class="bm-dim" style="margin: 16px 0;">
		<span class="bm-mono">{frameworks.length}</span> framework{frameworks.length === 1 ? '' : 's'}
		{#if q}for <span class="bm-mono">"{q}"</span>{/if}
	</p>
	<div class="bm-grid bm-grid-wide">
		{#each frameworks as fw (fw.slug)}
			<div class="bm-card">
				<div class="bm-row" style="margin-bottom: 8px;">
					{#if fw.language}<span class="bm-chip bm-chip-purple">{fw.language}</span>{/if}
					{#if fw.stars}<span class="bm-chip">★ {fw.stars.toLocaleString('en-US')}</span>{/if}
				</div>
				<h3 style="margin: 0 0 6px; font-size: 16px;">
					{#if fw.url}
						<a href={fw.url} target="_blank" rel="noopener">{fw.name}</a>
					{:else}
						{fw.name}
					{/if}
				</h3>
				{#if fw.description}
					<p class="bm-dim" style="margin: 0; font-size: 13px; line-height: 1.5;">
						{fw.description.slice(0, 180)}{fw.description.length > 180 ? '…' : ''}
					</p>
				{/if}
				<Sources attribution={fw.attribution} compact />
			</div>
		{/each}
	</div>
{/if}
