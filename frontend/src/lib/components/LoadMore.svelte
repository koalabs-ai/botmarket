<script lang="ts">
	/** "Load more" button with progress; nothing renders once the list is complete. */
	let {
		shown,
		total,
		hasMore,
		loading,
		failed,
		onMore
	}: {
		shown: number;
		total: number | null;
		hasMore: boolean;
		loading: boolean;
		failed: boolean;
		onMore: () => void;
	} = $props();

	const fmt = (n: number) => n.toLocaleString('en-US');
</script>

{#if hasMore}
	<div class="more">
		<button type="button" class="bm-btn" disabled={loading} onclick={onMore}>
			{loading ? 'Loading…' : failed ? 'Could not load more. Try again' : 'Load more'}
		</button>
		{#if total !== null}
			<span class="bm-dim bm-mono" role="status">{fmt(shown)} of {fmt(total)}</span>
		{/if}
	</div>
{/if}

<style>
	.more {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 12px;
		margin: 20px 0;
	}
	button {
		min-height: 44px;
		padding: 10px 18px;
	}
</style>
