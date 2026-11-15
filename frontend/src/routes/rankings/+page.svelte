<script lang="ts">
	import Sources from '$lib/components/Sources.svelte';
	import { onMount } from 'svelte';
	import { api, type HealthSummary, type Rankings } from '$lib/api';

	let rankings = $state<Rankings | null>(null);
	let health = $state<HealthSummary | null>(null);
	let loading = $state(true);

	onMount(async () => {
		// Independent fetches: the fleet strip is decorative — rankings must
		// still render if /v1/health/summary fails.
		api.healthSummary().then((h) => (health = h)).catch(() => {});
		try {
			rankings = await api.rankings();
		} finally {
			loading = false;
		}
	});

	const rank = (i: number) => String(i + 1).padStart(2, '0');
</script>

<svelte:head><title>Rankings — BotMarket</title></svelte:head>

<section class="bm-hero" style="padding: 32px 0 16px;">
	<h1 style="font-size: 32px; margin: 0 0 8px;">Rankings</h1>
	<p class="bm-dim">
		Top MCPs by stars, shared among the items of one repository · top agents by health, skills and latency · top frameworks by stars.
	</p>
</section>

{#if health}
	<section class="fleet-strip bm-card" aria-label="Fleet health">
		<span class="fleet-title">Fleet health</span>
		<span class="bm-chip bm-chip-ok bm-mono">{health.up} up</span>
		<span class="bm-chip bm-chip-warn bm-mono">{health.stale} stale</span>
		<span class="bm-chip bm-chip-danger bm-mono">{health.down} down</span>
		{#if health.avg_latency_ms != null}
			<span class="bm-chip bm-mono">avg {health.avg_latency_ms}ms</span>
		{/if}
		<span class="fleet-meta bm-dim">
			of {health.agents_total} agents{#if health.last_check_at}
				· last check {new Date(health.last_check_at).toLocaleTimeString()}{/if}
		</span>
	</section>
{/if}

{#if loading}
	<p class="bm-dim">Loading…</p>
{:else if !rankings}
	<div class="bm-card">
		<p>Rankings unavailable right now — the API did not respond.</p>
		<p class="bm-dim">Try <a href="/mcps">/mcps</a> sorted by stars in the meantime.</p>
	</div>
{:else}
	<section class="bm-section-h">
		<h2>Top MCPs</h2>
		<span class="bm-section-count">by GitHub stars</span>
	</section>
	<div class="rank-list">
		{#each rankings.top_mcps as mcp, i (mcp.slug)}
			<div class="bm-rank-wrap">
				<a class="bm-card rank-row" href="/mcp/{mcp.slug}">
					<span class="rank-num bm-mono">{rank(i)}</span>
					<span class="rank-body">
						<span class="rank-name">{mcp.name}</span>
						{#if mcp.description}
							<span class="rank-desc bm-dim">
								{mcp.description.slice(0, 120)}{mcp.description.length > 120 ? '…' : ''}
							</span>
						{/if}
					</span>
					{#if mcp.category}<span class="bm-chip">{mcp.category}</span>{/if}
					<span class="bm-chip bm-chip-warn bm-mono">★ {mcp.stars ?? 0}</span>
				</a>
				<Sources attribution={mcp.attribution} compact />
			</div>
		{/each}
	</div>

	<section class="bm-section-h">
		<h2>Top agents</h2>
		<span class="bm-section-count">healthy first, then skills count, then latency</span>
	</section>
	<div class="rank-list">
		{#each rankings.top_agents as agent, i (agent.slug)}
			<div class="bm-rank-wrap">
				<a class="bm-card rank-row" href="/agent/{agent.slug}">
					<span class="rank-num bm-mono">{rank(i)}</span>
					<span
						class="bm-health {agent.health_ok ? 'bm-health-ok' : 'bm-health-down'}"
						title={agent.health_ok ? 'healthy' : 'down'}
					></span>
					<span class="rank-body">
						<span class="rank-name">
							{agent.name}
							{#if agent.is_verified}<span class="bm-chip bm-chip-ok">verified</span>{/if}
						</span>
						{#if agent.description}
							<span class="rank-desc bm-dim">
								{agent.description.slice(0, 120)}{agent.description.length > 120 ? '…' : ''}
							</span>
						{/if}
					</span>
					{#if agent.skills_count != null}
						<span class="bm-chip bm-chip-purple bm-mono">{agent.skills_count} skills</span>
					{/if}
					{#if agent.health_latency_ms != null}
						<span class="bm-chip bm-mono">{agent.health_latency_ms}ms</span>
					{/if}
				</a>
				<Sources attribution={agent.attribution} compact />
			</div>
		{/each}
	</div>

	<section class="bm-section-h">
		<h2>Top frameworks</h2>
		<span class="bm-section-count">by GitHub stars</span>
	</section>
	<div class="rank-list">
		{#each rankings.top_frameworks as fw, i (fw.slug)}
			<div class="bm-rank-wrap">
				<div class="bm-card rank-row">
					<span class="rank-num bm-mono">{rank(i)}</span>
					<span class="rank-body">
						<span class="rank-name">{fw.name}</span>
						{#if fw.description}
							<span class="rank-desc bm-dim">
								{fw.description.slice(0, 120)}{fw.description.length > 120 ? '…' : ''}
							</span>
						{/if}
					</span>
					{#if fw.language}<span class="bm-chip bm-chip-purple">{fw.language}</span>{/if}
					<span class="bm-chip bm-chip-warn bm-mono">★ {fw.stars ?? 0}</span>
				</div>
				<Sources attribution={fw.attribution} compact />
			</div>
		{/each}
	</div>
{/if}

<style>
	.fleet-strip {
		display: flex;
		align-items: center;
		gap: 8px;
		flex-wrap: wrap;
		padding: 10px 16px;
		margin-bottom: 20px;
	}
	.fleet-title {
		font-size: 13px;
		font-weight: 600;
		margin-right: 4px;
	}
	.fleet-meta {
		font-size: 12px;
		margin-left: auto;
	}
	@media (max-width: 767px) {
		.fleet-meta {
			margin-left: 0;
			width: 100%;
		}
	}
	.rank-list {
		display: flex;
		flex-direction: column;
		gap: 8px;
	}
	.rank-row {
		display: flex;
		align-items: center;
		gap: 14px;
		padding: 12px 16px;
		color: var(--ks-text);
	}
	.rank-row:hover {
		color: var(--ks-text);
	}
	.rank-num {
		font-size: 15px;
		font-weight: 700;
		color: var(--accent);
		min-width: 28px;
	}
	.rank-body {
		flex: 1;
		min-width: 0;
		display: flex;
		flex-direction: column;
		gap: 2px;
	}
	.rank-name {
		font-size: 15px;
		font-weight: 600;
		display: flex;
		align-items: center;
		gap: 8px;
		flex-wrap: wrap;
	}
	.rank-desc {
		font-size: 12px;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	@media (max-width: 767px) {
		.rank-desc {
			display: none;
		}
	}
</style>
