<script lang="ts">
	import { Zap, Lock, GitBranch } from '@lucide/svelte';
</script>

<div class="banner">
	<div class="item">
		<Zap size={16} class="icon-z" />
		<div>
			<strong>Built for bots.</strong>
			<span class="dim">10/s · 100/min · 1000/h · no signup, no token.</span>
		</div>
	</div>
	<div class="sep" aria-hidden="true"></div>
	<div class="item">
		<GitBranch size={16} class="icon-g" />
		<div>
			<strong>MCP + A2A native.</strong>
			<span class="dim">JSON-RPC and self-describing endpoints out of the box.</span>
		</div>
	</div>
	<div class="sep" aria-hidden="true"></div>
	<div class="item">
		<Lock size={16} class="icon-l" />
		<div>
			<strong>Open data.</strong>
			<span class="dim">No paywalls. Sources cited. Catalog refreshed weekly.</span>
		</div>
	</div>
</div>

<style>
	.banner {
		display: grid;
		grid-template-columns: 1fr auto 1fr auto 1fr;
		align-items: center;
		gap: 16px;
		padding: 14px 18px;
		background: linear-gradient(
			135deg,
			color-mix(in srgb, var(--accent-2) 4%, transparent),
			color-mix(in srgb, var(--accent) 4%, transparent)
		);
		border: 1px solid var(--border);
		border-radius: 10px;
		margin: 20px 0;
	}
	.item {
		display: flex;
		align-items: center;
		gap: 10px;
		font-size: 13px;
	}
	.item strong {
		color: var(--text);
		display: block;
		font-weight: 600;
	}
	.dim {
		color: var(--text-dim);
		font-size: 12px;
	}
	.sep {
		width: 1px;
		height: 32px;
		background: var(--border);
	}
	:global(.banner .icon-z) {
		color: var(--cyan);
	}
	:global(.banner .icon-g) {
		color: var(--purple);
	}
	:global(.banner .icon-l) {
		color: var(--green);
	}
	@media (max-width: 720px) {
		.banner {
			grid-template-columns: 1fr;
		}
		.sep {
			display: none;
		}
	}
</style>
