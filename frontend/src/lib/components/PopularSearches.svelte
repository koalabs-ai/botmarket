<script lang="ts">
	/**
	 * Curated popular searches — anchors for the first click. Without these
	 * the empty search bar is a dead end. With them, every visitor has
	 * something to click in 1 second.
	 */
	const POPULAR = [
		'filesystem',
		'github',
		'postgres',
		'browser',
		'cursor',
		'vector search',
		'screenshot',
		'calendar',
		'crypto',
		'kubernetes',
		'figma'
	];
	let { onPick = (_q: string) => {} }: { onPick?: (q: string) => void } = $props();
</script>

<div class="popular" aria-label="Popular searches">
	<span class="label">Popular:</span>
	{#each POPULAR as term (term)}
		<button class="term" onclick={() => onPick(term)} type="button">{term}</button>
	{/each}
</div>

<style>
	.popular {
		display: flex;
		align-items: center;
		gap: 6px;
		flex-wrap: wrap;
		margin: 12px 0 4px;
	}
	.label {
		font-size: 11px;
		text-transform: uppercase;
		letter-spacing: 0.06em;
		color: var(--text-faint);
		margin-right: 4px;
	}
	.term {
		font-family: 'JetBrains Mono', monospace;
		font-size: 12px;
		padding: 3px 9px;
		border-radius: 999px;
		background: transparent;
		border: 1px solid var(--border);
		color: var(--text-dim);
		cursor: pointer;
		transition: all 0.15s;
	}
	.term:hover {
		color: var(--cyan);
		border-color: var(--cyan);
		background: var(--cyan-glow);
	}
</style>
