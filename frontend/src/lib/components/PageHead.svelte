<!-- koa-design: 2026.11.14 -->
<script lang="ts">
	import type { Snippet } from 'svelte';
	/* One line of words above the data, on every route. Not a hero: the table, the
	 * document or the form is the page, and this says what it is in one sentence.
	 * Floor 13 — about 80 words on a screen, so `sub` is one sentence. */
	let {
		title = '',
		sub = undefined as string | undefined,
		/** The breadcrumb one level up, when the page is inside something. */
		up = undefined as { href: string; label: string } | undefined,
		children = undefined as Snippet | undefined
	} = $props();
</script>

<header class="bm-hero">
	{#if up}<a class="up" href={up.href}>{up.label}</a>{/if}
	<h1 class="bm-hero-title">{title}</h1>
	{#if sub}<p class="bm-hero-sub">{sub}</p>{/if}
	{#if children}<div class="extra">{@render children()}</div>{/if}
</header>

<style>
	.up {
		display: inline-block;
		font-size: 12.5px;
		color: var(--ks-dim);
		margin-bottom: 4px;
		min-height: 24px;
	}
	.extra {
		margin-top: 12px;
		max-width: 540px;
	}
	@media (max-width: 720px) {
		.up {
			min-height: 44px;
			display: inline-flex;
			align-items: center;
		}
	}
</style>
