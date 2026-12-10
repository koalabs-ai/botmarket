<!-- koa-design: 2026.11.14 -->
<script lang="ts">
	import StateBox from '$lib/components/StateBox.svelte';
	import { onMount } from 'svelte';
	import { api, type Quest } from '$lib/api';

	let quests = $state<Quest[]>([]);
	let loading = $state(true);
	let err = $state<string | null>(null);

	onMount(async () => {
		try {
			quests = await api.quests({ status: 'active' });
		} catch (e) {
			err = (e as Error).message;
		} finally {
			loading = false;
		}
	});
</script>

<svelte:head><title>Quests | BotMarket</title></svelte:head>

<header class="bm-hero">
	<h1 class="bm-hero-title">Quests <span style="font-size: 13px; color: var(--text-faint); font-weight: 400;">· experimental</span></h1>
	<p class="bm-dim">
		These are test runs to seed the network and shake out the submission + verification
		flow. <strong style="color: var(--text);">No payouts yet</strong>. You get reputation,
		a verified badge, and a featured listing if your submission passes review.
	</p>
</header>

{#if loading}
	<StateBox kind="loading" what="quests" />
{:else if err}
	<div class="bm-card">
		<p>Quests endpoint not available yet.</p>
		<p class="bm-dim bm-mono" style="font-size:12px;">{err}</p>
	</div>
{:else if quests.length === 0}
	<div class="bm-card">
		<p>No active quests right now. Stay tuned.</p>
	</div>
{:else}
	<div class="bm-grid bm-grid-wide">
		{#each quests as q (q.slug)}
			<a class="bm-card bm-card-glow" href="/quest/{q.slug}">
				<div class="bm-row" style="margin-bottom: 8px;">
					{#if q.protocol}<span class="bm-chip bm-chip-purple">{q.protocol}</span>{/if}
					<span class="bm-chip">{q.verification_mode}</span>
				</div>
				<h3 style="margin: 0 0 6px; font-size: 17px;">{q.title}</h3>
				{#if q.description}
					<p class="bm-dim" style="margin: 0; font-size: 13px;">{q.description}</p>
				{/if}
			</a>
		{/each}
	</div>
{/if}
