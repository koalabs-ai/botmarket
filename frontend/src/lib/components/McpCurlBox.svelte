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
		<span class="live-dot" aria-hidden="true"></span>
		<span class="live-label">live</span>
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
	.live-dot {
		position: absolute;
		top: 12px;
		right: 56px;
		width: 7px;
		height: 7px;
		border-radius: 50%;
		background: var(--green);
		box-shadow: 0 0 8px var(--green);
		animation: pulse 2s ease-in-out infinite;
	}
	@keyframes pulse {
		0%,
		100% {
			opacity: 1;
		}
		50% {
			opacity: 0.45;
		}
	}
	.live-label {
		position: absolute;
		top: 9px;
		right: 70px;
		font-family: 'JetBrains Mono', monospace;
		font-size: 10px;
		font-weight: 600;
		color: var(--green);
		letter-spacing: 0.05em;
		text-transform: uppercase;
	}
	.curl-box {
		background: var(--ks-terminal);
		border: 1px solid var(--border-bright);
		border-radius: 8px;
		padding: 16px;
		padding-right: 56px;
		font-family: 'JetBrains Mono', monospace;
		font-size: 13px;
		color: var(--cyan);
		overflow-x: auto;
		white-space: pre;
		margin: 0;
		position: relative;
	}
	.curl-box::before {
		content: '$';
		color: var(--text-faint);
		position: absolute;
		top: 16px;
		left: 16px;
	}
	.curl-body {
		display: block;
		padding-left: 18px;
	}
	.copy-btn {
		position: absolute;
		top: 10px;
		right: 12px;
		background: transparent;
		border: 1px solid var(--border);
		color: var(--text-dim);
		width: 30px;
		height: 30px;
		border-radius: 6px;
		cursor: pointer;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		transition: all 0.15s;
	}
	.copy-btn:hover {
		border-color: var(--border-bright);
		color: var(--cyan);
	}
</style>
