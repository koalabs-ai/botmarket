<script lang="ts">
	import { Copy, Check } from '@lucide/svelte';

	let { command, label = 'Copy command' }: { command: string; label?: string } = $props();
	let copied = $state(false);
	let failed = $state(false);

	async function copy() {
		failed = false;
		try {
			await navigator.clipboard.writeText(command);
			copied = true;
			setTimeout(() => (copied = false), 1800);
		} catch {
			// Clipboard blocked (insecure context / permissions): the text stays selectable below.
			failed = true;
		}
	}
</script>

<div class="copy-wrap">
	<pre class="bm-curl copy-pre"><span class="bm-curl-body">{command}</span></pre>
	<button class="bm-btn copy-btn" type="button" onclick={copy} aria-label={label}>
		{#if copied}<Check size={14} /> Copied{:else}<Copy size={14} /> Copy{/if}
	</button>
	<span class="bm-faint copy-status" aria-live="polite">
		{#if failed}Couldn't copy automatically. Select the command above.{/if}
	</span>
</div>

<style>
	.copy-pre {
		white-space: pre-wrap;
		overflow-wrap: anywhere;
		margin: 0 0 8px;
	}
	.copy-btn {
		min-height: 44px;
		min-width: 44px;
	}
	.copy-status {
		margin-left: 10px;
		font-size: 12px;
	}
</style>
