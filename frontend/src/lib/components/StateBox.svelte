<!-- koa-design: 2026.11.14 -->
<script lang="ts">
	import type { Snippet } from 'svelte';
	/* The four things a list can be other than a list: loading, failed, empty, or
	 * holding something the visitor filtered away. One box, one voice, on every
	 * route — so "nothing here" never looks like a broken page.
	 *
	 * `status` role on loading and error so a screen reader is told, not left
	 * waiting on a silent region.
	 */
	let {
		kind = 'loading' as 'loading' | 'error' | 'empty',
		/** What did not load / what there is none of. One noun. */
		what = 'results',
		/** The sentence under the heading. Optional — the default fits most lists. */
		detail = undefined as string | undefined,
		onRetry = undefined as (() => void) | undefined,
		/** Reserve the room the data will take, so its arrival shifts nothing. */
		reserve = 0,
		children = undefined as Snippet | undefined
	} = $props();

	const heads = $derived<Record<string, string>>({
		loading: `Loading ${what}…`,
		error: `The ${what} did not load.`,
		empty: `No ${what} match that.`
	});
</script>

{#if kind === 'loading'}
	<div class="reserve" style:min-height={reserve ? `${reserve}px` : undefined}>
		<p class="loading bm-dim" role="status">{heads.loading}</p>
	</div>
{:else}
	<div class="box bm-card" role={kind === 'error' ? 'status' : undefined}>
		<p class="head">{heads[kind]}</p>
		{#if detail}<p class="bm-dim detail">{detail}</p>{/if}
		{#if children}<div class="bm-dim detail">{@render children()}</div>{/if}
		{#if kind === 'error' && onRetry}
			<button type="button" class="bm-btn" onclick={onRetry}>Try again</button>
		{/if}
	</div>
{/if}

<style>
	.loading {
		margin: 16px 0;
		font-size: 14px;
	}
	.reserve {
		/* No shimmer, no fake rows: just the space the real rows will occupy. */
		box-sizing: border-box;
	}
	.box {
		margin: 16px 0;
		max-width: 68ch;
	}
	.head {
		margin: 0;
		font-weight: 550;
	}
	.detail {
		margin: 8px 0 0;
		font-size: 14px;
	}
	.box :global(.bm-btn) {
		margin-top: 12px;
	}
</style>
