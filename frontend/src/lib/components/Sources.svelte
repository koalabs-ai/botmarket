<script lang="ts">
	// Visible credit to the public catalogs each record was gathered from.
	// BotMarket is a non-profit directory: every record links back to its source.
	import type { Attribution } from '$lib/api';

	let { attribution = [], compact = false }: { attribution?: Attribution[]; compact?: boolean } =
		$props();
</script>

{#if attribution.length}
	{#if compact}
		<span class="bm-src">
			via
			{#each attribution as src, i (src.label)}
				{#if src.url}<a href={src.url} target="_blank" rel="noopener">{src.name}</a>{:else}{src.name}{/if}{i <
				attribution.length - 1
					? ', '
					: ''}
			{/each}
		</span>
	{:else}
		<section class="bm-section-h"><h2>Sources</h2></section>
		<p class="bm-dim" style="margin: 0 0 8px; font-size: 13px;">
			This record was gathered from these public catalogs. All credit goes to them. BotMarket is a
			non-profit directory that brings them together. <a href="/sources">How we gather data</a>.
		</p>
		<div class="bm-row">
			{#each attribution as src (src.label)}
				{#if src.url}
					<a
						class="bm-btn src-btn"
						href={src.url}
						target="_blank"
						rel="noopener"
						title="View this record on {src.name}"
					>
						View on {src.name.split(' (')[0]}
					</a>
				{:else}
					<span class="bm-chip">{src.name}</span>
				{/if}
			{/each}
		</div>
	{/if}
{/if}

<style>
	.src-btn {
		white-space: nowrap;
	}
</style>
