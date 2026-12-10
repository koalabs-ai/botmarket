<!-- koa-design: 2026.11.14 -->
<script lang="ts">
	import DetailStats from '$lib/components/DetailStats.svelte';
	import StateBox from '$lib/components/StateBox.svelte';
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

<svelte:head><title>{agent?.name ?? 'Agent'} | BotMarket</title></svelte:head>

{#if loading}
	<StateBox kind="loading" what="this agent" />
{:else if err || !agent}
	<StateBox kind="empty" what="agent with that name">
		<a href="/agents">Browse all agents</a>.
	</StateBox>
{:else}
	<header class="bm-hero">
		<p class="bm-crumb">
			<a href="/agents">Agents</a> /
		</p>
		<h1 class="bm-hero-title">{agent.name}</h1>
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
	</header>

	<DetailStats
		label="Figures we hold for this agent"
		stats={[
			{ label: 'Answers now', value: agent.health_ok ? 'yes' : 'no' },
			{ label: 'Latency', value: agent.health_latency_ms ?? null, note: 'last probe, ms' },
			{ label: 'Protocol', value: agent.protocol ?? null },
			{ label: 'Verified', value: agent.is_verified ? 'yes' : 'no' },
			{ label: 'Stars', value: agent.stars ?? null },
			{ label: 'Licence', value: agent.license ?? null }
		]}
	/>

	{#if agent.url}
		<div class="bm-row">
			<a class="bm-btn" href={agent.url} target="_blank" rel="noopener">Visit agent</a>
		</div>
	{/if}

	<Sources attribution={agent.attribution} />
{/if}
