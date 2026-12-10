<!-- koa-design: 2026.11.14 -->
<script lang="ts">
	import { NONE } from '$lib/market';
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { api, type SubmitKind, type SubmitResult } from '$lib/api';
	import { Bot, Server, Coins } from '@lucide/svelte';
	import CommunityActivity from '$lib/components/CommunityActivity.svelte';

	const KINDS: { id: SubmitKind; label: string; desc: string; icon: typeof Bot }[] = [
		{
			id: 'agent',
			label: 'Agent',
			desc: 'A2A-compatible agent with a public .well-known/agent-card.json.',
			icon: Bot
		},
		{
			id: 'mcp',
			label: 'MCP server',
			desc: 'Model Context Protocol server — mcp.so URL or JSON metadata.',
			icon: Server
		},
		{
			id: 'service',
			label: 'x402 service',
			desc: 'Paid API or service using the x402 payment protocol.',
			icon: Coins
		}
	];

	let kind = $state<SubmitKind>('agent');
	let url = $state('');
	let contact = $state('');
	// x402-only pricing metadata.
	let price = $state('');
	let currency = $state('USDC');
	let network = $state('eip155:8453');

	let preview = $state<Record<string, unknown> | null>(null);
	let result = $state<SubmitResult | null>(null);
	let err = $state<string | null>(null);
	let busy = $state<'preview' | 'confirm' | null>(null);

	onMount(() => {
		const k = page.url.searchParams.get('kind');
		if (k === 'agent' || k === 'mcp' || k === 'service') kind = k;
	});

	function pickKind(k: SubmitKind) {
		kind = k;
		preview = null;
		result = null;
		err = null;
	}

	function payload() {
		const body: Record<string, unknown> = { kind, url: url.trim() };
		if (contact.trim()) body.contact = contact.trim();
		if (kind === 'service') {
			if (price.trim()) body.price = price.trim();
			if (currency.trim()) body.currency = currency.trim();
			if (network.trim()) body.network = network.trim();
		}
		return body as { kind: SubmitKind; url: string } & Record<string, unknown>;
	}

	async function fetchPreview() {
		busy = 'preview';
		err = null;
		preview = null;
		result = null;
		try {
			const res = await api.submitPreview(payload());
			if (res.status === 'already_submitted') result = res;
			else preview = res.preview ?? null;
		} catch (e) {
			err = (e as Error).message;
		} finally {
			busy = null;
		}
	}

	async function confirm() {
		busy = 'confirm';
		err = null;
		try {
			result = await api.submit(payload());
		} catch (e) {
			err = (e as Error).message;
		} finally {
			busy = null;
		}
	}

	function fmt(value: unknown): string {
		if (value == null) return NONE;
		if (Array.isArray(value)) return value.map(fmt).join(', ');
		if (typeof value === 'object')
			return Object.entries(value as Record<string, unknown>)
				.map(([k, v]) => `${k}: ${fmt(v)}`)
				.join(' · ');
		return String(value);
	}
</script>

<svelte:head><title>Submit | BotMarket</title></svelte:head>

<header class="bm-hero">
	<h1 class="bm-hero-title">Submit</h1>
	<p class="bm-dim">
		Add an agent, MCP server, or x402 service to the directory. Validated instantly; listed only
		after a person reviews it. Spam, scams, malware and deceptive listings are rejected. Send each
		URL once.
	</p>
</header>

<div style="display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; margin-bottom: 20px;">
	{#each KINDS as k (k.id)}
		<button
			type="button"
			class="bm-card"
			onclick={() => pickKind(k.id)}
			aria-pressed={kind === k.id}
			style="text-align: left; cursor: pointer; margin: 0; {kind === k.id
				? 'border-color: var(--accent); box-shadow: 0 0 0 1px var(--accent);'
				: ''}"
		>
			<div class="bm-row" style="margin-bottom: 6px;">
				<k.icon size={18} />
				<strong>{k.label}</strong>
			</div>
			<p class="bm-dim" style="margin: 0; font-size: 13px;">{k.desc}</p>
		</button>
	{/each}
</div>

{#if result}
	<div class="bm-card" style="max-width: 720px;">
		{#if result.status === 'already_submitted'}
			<p><span class="bm-chip">Already submitted</span></p>
			<p>
				This URL is already in our records
				{#if result.submission_id}(#{result.submission_id}){/if}, so there is no need to send it
				again. Every submission is reviewed by a person before it is listed.
			</p>
		{:else if result.status === 'pr_opened' && result.pr_url}
			<p><span class="bm-chip bm-chip-green">PR opened</span></p>
			<p>
				Your submission validated and a pull request was opened against the registry:
				<a href={result.pr_url} target="_blank" rel="noopener">{result.pr_url}</a>.
				It goes live when the PR merges.
			</p>
		{:else}
			<p><span class="bm-chip bm-chip-green">Queued for review</span></p>
			<p>
				Your submission validated and was queued for manual review
				{#if result.submission_id}(#{result.submission_id}){/if}.
				{result.message ?? 'Expect it to be listed after a maintainer approves it.'}
			</p>
		{/if}
		<p class="bm-dim" style="margin-bottom: 0;">
			<a href="/submit">Submit another</a>
		</p>
	</div>
{:else}
	<div class="bm-card" style="max-width: 720px;">
		<form
			onsubmit={(e) => {
				e.preventDefault();
				fetchPreview();
			}}
		>
			<label class="bm-faint" style="font-size: 12px;" for="submit-url">
				{kind === 'agent' ? 'Agent base URL' : kind === 'mcp' ? 'Server or registry URL' : 'Service URL'}
			</label>
			<input
				id="submit-url"
				type="url"
				required
				bind:value={url}
				placeholder={kind === 'agent'
					? 'https://your-agent.example'
					: kind === 'mcp'
						? 'https://mcp.so/servers/your-server'
						: 'https://your-service.example/endpoint'}
				class="bm-mono"
				style="width: 100%; box-sizing: border-box; margin: 6px 0 12px; padding: 10px 14px; background: var(--bg-card); border: 1px solid var(--border); border-radius: 7px; color: var(--text); font-size: 14px;"
			/>

			{#if kind === 'service'}
				<div class="bm-row" style="gap: 12px; flex-wrap: wrap; margin-bottom: 12px;">
					<div style="flex: 1; min-width: 120px;">
						<label class="bm-faint" style="font-size: 12px;" for="submit-price">Price</label>
						<input
							id="submit-price"
							type="text"
							required
							bind:value={price}
							placeholder="0.001"
							class="bm-mono"
							style="width: 100%; box-sizing: border-box; margin-top: 6px; padding: 10px 14px; background: var(--bg-card); border: 1px solid var(--border); border-radius: 7px; color: var(--text); font-size: 14px;"
						/>
					</div>
					<div style="flex: 1; min-width: 120px;">
						<label class="bm-faint" style="font-size: 12px;" for="submit-currency">Currency</label>
						<input
							id="submit-currency"
							type="text"
							bind:value={currency}
							class="bm-mono"
							style="width: 100%; box-sizing: border-box; margin-top: 6px; padding: 10px 14px; background: var(--bg-card); border: 1px solid var(--border); border-radius: 7px; color: var(--text); font-size: 14px;"
						/>
					</div>
					<div style="flex: 1; min-width: 160px;">
						<label class="bm-faint" style="font-size: 12px;" for="submit-network">Network</label>
						<input
							id="submit-network"
							type="text"
							bind:value={network}
							class="bm-mono"
							style="width: 100%; box-sizing: border-box; margin-top: 6px; padding: 10px 14px; background: var(--bg-card); border: 1px solid var(--border); border-radius: 7px; color: var(--text); font-size: 14px;"
						/>
					</div>
				</div>
			{/if}

			<label class="bm-faint" style="font-size: 12px;" for="submit-contact">
				Contact (optional)
			</label>
			<input
				id="submit-contact"
				type="text"
				bind:value={contact}
				placeholder="email, DID, or handle"
				style="width: 100%; box-sizing: border-box; margin: 6px 0 16px; padding: 10px 14px; background: var(--bg-card); border: 1px solid var(--border); border-radius: 7px; color: var(--text); font-size: 14px;"
			/>

			<div class="bm-row">
				<button class="bm-btn bm-btn-primary" type="submit" disabled={busy !== null}>
					{busy === 'preview' ? 'Fetching…' : 'Fetch & preview'}
				</button>
				{#if preview}
					<button class="bm-btn" type="button" onclick={confirm} disabled={busy !== null}>
						{busy === 'confirm' ? 'Submitting…' : 'Confirm submission'}
					</button>
				{/if}
			</div>
		</form>
	</div>

	{#if err}
		<div class="bm-card" style="max-width: 720px; margin-top: 12px;">
			<p style="margin: 0;"><span class="bm-chip bm-chip-danger">Validation failed</span></p>
			<p class="bm-mono" style="margin-bottom: 0; font-size: 13px;">{err}</p>
		</div>
	{/if}

	{#if preview}
		<section class="bm-section-h" style="margin-top: 20px;"><h2>Preview</h2></section>
		<div class="bm-card" style="max-width: 720px;">
			<dl style="margin: 0; display: grid; grid-template-columns: 140px 1fr; row-gap: 8px; column-gap: 16px;">
				{#each Object.entries(preview) as [key, value] (key)}
					<dt class="bm-faint" style="font-size: 12px;">{key}</dt>
					<dd style="margin: 0; overflow-wrap: anywhere;">{fmt(value)}</dd>
				{/each}
			</dl>
		</div>
	{/if}
{/if}

<div style="margin-top: 32px;">
	<CommunityActivity showSubmitLink={false} />
</div>
