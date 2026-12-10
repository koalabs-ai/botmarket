<script lang="ts">
	import { Copy, Check } from '@lucide/svelte';

	let { command = '', live = true }: { command?: string; live?: boolean } = $props();
	let copied = $state(false);

	async function copyToClipboard() {
		try {
			await navigator.clipboard.writeText(command);
			copied = true;
			setTimeout(() => (copied = false), 1500);
		} catch (e) {
			/* clipboard unavailable */
		}
	}
</script>

<div class="curl-wrap">
	{#if live}
		<p class="live-label">live endpoint, no token</p>
	{/if}
	<pre class="curl-box"><span class="curl-body">{command}</span></pre>
	<button class="copy-btn" onclick={copyToClipboard} aria-label="Copy command">
		{#if copied}
			<Check size={14} />
		{:else}
			<Copy size={14} />
		{/if}
	</button>
</div>

<style>
	.curl-wrap {
		position: relative;
	}
	.live-label {
		margin: 0 0 8px;
		font-size: 11.5px;
		font-weight: 550;
		color: var(--ks-ok);
	}
	.curl-box {
		background: var(--ks-terminal);
		border: 1px solid var(--ks-border-bright);
		border-radius: var(--bm-radius-card);
		padding: 16px;
		padding-right: 56px;
		font-family: var(--bm-font-mono);
		font-size: 13px;
		color: var(--bm-terminal-text);
		overflow-x: auto;
		white-space: pre;
		margin: 0;
		position: relative;
	}
	.curl-box::before {
		content: '$';
		color: color-mix(in srgb, var(--bm-terminal-text) 55%, transparent);
		position: absolute;
		top: 16px;
		left: 16px;
	}
	.curl-body {
		display: block;
		padding-left: 16px;
	}
	.copy-btn {
		position: absolute;
		top: 10px;
		right: 12px;
		background: transparent;
		border: 1px solid var(--ks-border-bright);
		color: var(--bm-terminal-text);
		width: 30px;
		height: 30px;
		border-radius: var(--bm-radius-input);
		cursor: pointer;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		transition: border-color var(--motion-short) var(--ease-standard), color var(--motion-short) var(--ease-standard);
	}
	@media (max-width: 720px) {
		.copy-btn {
			width: 44px;
			height: 44px;
		}
		.curl-box {
			padding-right: 60px;
		}
	}
	.copy-btn:hover {
		border-color: var(--border-bright);
		color: var(--bm-terminal-text);
	}
</style>
