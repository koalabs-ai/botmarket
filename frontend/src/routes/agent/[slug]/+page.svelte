<script lang="ts">
	import Sources from '$lib/components/Sources.svelte';
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { api, type Agent } from '$lib/api';
	let agent = $state<Agent | null>(null);
	let loading = $state(true);
	let err = $state<string | null>(null);
	onMount(async () => {
		try {
			agent = await api.agent(page.params.slug ?? '');
		} catch (e) {
			err = (e as Error).message;
		} finally {
			loading = false;
		}
	});
</script>

<svelte:head><title>{agent?.name ?? 'Agent'} — BotMarket</title></svelte:head>

{#if loading}
	<p class="bm-dim">Loading…</p>
{:else if err || !agent}
	<div class="bm-card"><p>Agent not found. <a href="/agents">← Back</a></p></div>
{:else}
	<section class="bm-hero" style="padding: 32px 0 16px;">
		<p class="bm-faint" style="font-size: 12px; margin: 0 0 4px;">
			<a href="/agents">Agents</a> /
		</p>
		<h1 style="font-size: 32px; margin: 0 0 8px;">{agent.name}</h1>
		<div class="bm-row" style="margin-bottom: 12px;">
			{#if agent.category}<span class="bm-chip">{agent.category}</span>{/if}
			{#if agent.protocol}<span class="bm-chip bm-chip-purple">{agent.protocol}</span>{/if}
			{#if agent.is_verified}<span class="bm-chip bm-chip-green">verified</span>{/if}
			<span class="bm-health {agent.health_ok ? 'bm-health-ok' : 'bm-health-down'}"></span>
			<span class="bm-faint" style="font-size:12px;">
				{agent.health_ok ? 'healthy' : 'down'}
				{#if agent.health_latency_ms}· {agent.health_latency_ms}ms{/if}
			</span>
		</div>
		{#if agent.description}<p style="max-width: 720px;">{agent.description}</p>{/if}
	</section>

	{#if agent.url}
		<div class="bm-row">
			<a class="bm-btn" href={agent.url} target="_blank" rel="noopener">Visit agent</a>
		</div>
	{/if}

	<Sources attribution={agent.attribution} />
{/if}
