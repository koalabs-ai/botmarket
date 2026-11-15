<script lang="ts">
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { api, type Protocol } from '$lib/api';
	let proto = $state<Protocol | null>(null);
	let loading = $state(true);
	let err = $state<string | null>(null);
	onMount(async () => {
		try {
			proto = await api.protocol(page.params.slug ?? '');
		} catch (e) {
			err = (e as Error).message;
		} finally {
			loading = false;
		}
	});
</script>

<svelte:head><title>{proto?.name ?? 'Protocol'} — BotMarket</title></svelte:head>

{#if loading}
	<p class="bm-dim">Loading…</p>
{:else if err || !proto}
	<div class="bm-card"><p>Protocol not found. <a href="/protocols">← Back</a></p></div>
{:else}
	<section class="bm-hero" style="padding: 32px 0 16px;">
		<p class="bm-faint" style="font-size: 12px; margin: 0 0 4px;">
			<a href="/protocols">Protocols</a> /
		</p>
		<h1 style="font-size: 32px; margin: 0 0 8px;">{proto.name}</h1>
		<div class="bm-row" style="margin-bottom: 12px;">
			<span class="bm-chip bm-chip-cyan">{proto.kind}</span>
			<span class="bm-chip bm-chip-green">{proto.status}</span>
			{#if proto.year}<span class="bm-chip bm-mono">{proto.year}</span>{/if}
			{#if proto.sponsor}<span class="bm-chip">{proto.sponsor}</span>{/if}
		</div>
		{#if proto.summary}<p style="max-width: 720px;">{proto.summary}</p>{/if}
	</section>

	{#if proto.url}
		<div class="bm-row">
			<a class="bm-btn" href={proto.url} target="_blank" rel="noopener">Spec / Site</a>
		</div>
	{/if}
{/if}
