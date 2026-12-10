<script lang="ts">
	/**
	 * Compatible clients row — resolves "what is this for? where do I use it?"
	 * for first-time visitors. Each entry is a known MCP-compliant client.
	 * Links to the connect section of the docs, whose config works in all of them.
	 */
	const CLIENTS = [
		{ slug: 'cursor', name: 'Cursor' },
		{ slug: 'claude-desktop', name: 'Claude Desktop' },
		{ slug: 'cline', name: 'Cline' },
		{ slug: 'continue', name: 'Continue' },
		{ slug: 'windsurf', name: 'Windsurf' },
		{ slug: 'zed', name: 'Zed' },
		{ slug: 'vscode', name: 'VS Code' },
		{ slug: 'librechat', name: 'LibreChat' },
		{ slug: 'openwebui', name: 'OpenWebUI' }
	];
</script>

<div class="row" aria-label="Compatible MCP clients">
	<span class="label">Works with</span>
	{#each CLIENTS as client (client.slug)}
		<a class="chip" href="/developers#connect" title="Connect {client.name}">
			{client.name}
		</a>
	{/each}
</div>

<style>
	.row {
		display: flex;
		align-items: center;
		gap: 8px;
		flex-wrap: wrap;
		padding: 16px 16px;
		background: var(--bg-elev);
		border: 1px solid var(--border);
		border-radius: 8px;
		margin: 16px 0;
	}
	.label {
		font-size: 11px;
		font-weight: 550;
		color: var(--text-faint);
		margin-right: 4px;
	}
	.chip {
		font-size: 13px;
		padding: 4px 8px;
		border-radius: 6px;
		background: var(--bg-card);
		border: 1px solid var(--border);
		color: var(--text-dim);
		text-decoration: none;
		transition: border-color var(--motion-short) var(--ease-standard), color var(--motion-short) var(--ease-standard);
		white-space: nowrap;
	}
	.chip:hover {
		color: var(--text);
		border-color: var(--cyan);
		background: var(--cyan-glow);
	}
</style>
