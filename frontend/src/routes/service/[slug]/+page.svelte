<script lang="ts">
	import Sources from '$lib/components/Sources.svelte';
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { api, type X402Service } from '$lib/api';

	let svc = $state<X402Service | null>(null);
	let loading = $state(true);
	let err = $state<string | null>(null);

	onMount(async () => {
		try {
			svc = await api.service(page.params.slug ?? '');
		} catch (e) {
			err = (e as Error).message;
		} finally {
			loading = false;
		}
	});
</script>

<svelte:head><title>{svc?.name ?? 'Service'} — BotMarket</title></svelte:head>

{#if loading}
	<p class="bm-dim">Loading…</p>
{:else if err || !svc}
	<div class="bm-card"><p>Service not found. <a href="/payments">← Back</a></p></div>
{:else}
	<section class="bm-hero" style="padding: 32px 0 16px;">
		<p class="bm-faint" style="font-size: 12px; margin: 0 0 4px;">
			<a href="/payments">Payments</a> /
		</p>
		<h1 style="font-size: 32px; margin: 0 0 8px;">{svc.name}</h1>
		<div class="bm-row" style="margin-bottom: 12px;">
			{#if svc.protocol}<span class="bm-chip bm-chip-purple">{svc.protocol}</span>{/if}
			{#if svc.price}<span class="bm-chip bm-chip-cyan">{svc.price} {svc.currency ?? 'USDC'}</span>{/if}
			{#if svc.network}<span class="bm-chip bm-mono">{svc.network}</span>{/if}
		</div>
		{#if svc.description}<p style="max-width: 720px;">{svc.description}</p>{/if}
	</section>
	{#if svc.url}
		<div class="bm-row"><a class="bm-btn" href={svc.url} target="_blank" rel="noopener">Open service</a></div>
	{/if}

	<Sources attribution={svc.attribution} />
{/if}
