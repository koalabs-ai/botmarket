<!-- koa-design: 2026.11.14 -->
<script lang="ts">
	/* The one line at the very top of every page: what the directory holds right
	 * now, in tabular figures. Each number is a field we store, not a projection.
	 * "updated this week" is pushed_at within 7 days — NOT "new this week", which
	 * we cannot tell apart from "ingested this week" for a backfilled row. */
	import { onMount } from 'svelte';
	import { api, type Stats } from '$lib/api';
	import { num } from '$lib/market';

	let stats = $state<Stats | null>(null);
	let agentsUp = $state<number | null>(null);
	let updatedWeek = $state<number | null>(null);
	let sources = $state<number | null>(null);

	onMount(() => {
		// Four independent reads: one failing must not blank the other three.
		api.stats().then((s) => (stats = s), () => {});
		api.agentsPage({ health: 'up', limit: 1 }).then((p) => (agentsUp = p.total), () => {});
		api.mcpsPage({ updated_days: 7, limit: 1 }).then((p) => (updatedWeek = p.total), () => {});
		api.sources().then((s) => (sources = s.length), () => {});
	});
</script>

<div class="strip" aria-label="Directory totals">
	<span><a href="/mcps">MCP servers</a> <b>{num(stats?.mcps)}</b></span>
	<span>with install command <b>{num(stats?.mcps_installable)}</b></span>
	<span><a href="/agents">agents up now</a> <b>{num(agentsUp)}</b></span>
	<span><a href="/skills">skills</a> <b>{num(stats?.skills)}</b></span>
	<span>updated this week <b>{num(updatedWeek)}</b></span>
	<span><a href="/sources">sources</a> <b>{num(sources)}</b></span>
</div>

<style>
	/* Dense by design: small type, one line, horizontal scroll INSIDE the strip
	   only — the page itself never scrolls sideways (rule 32). */
	.strip {
		display: flex;
		gap: 20px;
		align-items: center;
		font-size: 12px;
		color: var(--ks-dim);
		border-bottom: 1px solid var(--ks-border);
		padding: 8px 0;
		margin: 0 0 16px;
		overflow-x: auto;
		scrollbar-width: none;
		white-space: nowrap;
	}
	.strip::-webkit-scrollbar {
		display: none;
	}
	.strip span {
		flex: none;
	}
	.strip b {
		color: var(--ks-text);
		font-weight: 550;
		font-variant-numeric: tabular-nums;
		font-feature-settings: 'tnum' 1;
	}
	.strip a {
		color: inherit;
		text-decoration: none;
	}
	.strip a:hover {
		color: var(--bm-link);
		text-decoration: underline;
	}
	/* Each entry is its own tap target on a phone, so the strip grows rather than
	   offering 16 px links (rule 32). */
	@media (max-width: 720px) {
		.strip {
			gap: 16px;
			padding: 0;
		}
		.strip span {
			display: inline-flex;
			align-items: center;
			min-height: 44px;
		}
		.strip a {
			display: inline-flex;
			align-items: center;
			justify-content: center;
			min-height: 44px;
			min-width: 44px;
		}
	}
</style>
