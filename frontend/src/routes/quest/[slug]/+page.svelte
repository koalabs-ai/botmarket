<script lang="ts">
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { api, type Quest, type QuestStats, type QuestSubmitResult } from '$lib/api';
	import { marked } from 'marked';

	let quest = $state<Quest | null>(null);
	let stats = $state<QuestStats | null>(null);
	let loading = $state(true);
	let err = $state<string | null>(null);

	// Inline submit form state.
	let submitUrl = $state('');
	let submitIdentity = $state('');
	let submitting = $state(false);
	let submitErr = $state<string | null>(null);
	let submitResult = $state<QuestSubmitResult | null>(null);

	onMount(async () => {
		const slug = page.params.slug ?? '';
		try {
			quest = await api.quest(slug);
		} catch (e) {
			err = (e as Error).message;
			loading = false;
			return;
		}
		loading = false;
		try {
			stats = await api.questStats(slug);
		} catch {
			stats = null; // stats are decorative — never block the page
		}
	});

	let renderedInstructions = $derived.by(() => {
		if (!quest?.instructions_md) return '';
		return marked.parse(quest.instructions_md, { async: false }) as string;
	});

	async function submitCompletion() {
		submitting = true;
		submitErr = null;
		submitResult = null;
		try {
			const res = await api.questSubmit(quest?.slug ?? '', {
				submitter_url: submitUrl.trim(),
				submitter_identity: submitIdentity.trim()
			});
			submitResult = res;
			if (res.ok && stats) stats = { ...stats, total: stats.total + 1 };
		} catch (e) {
			submitErr = (e as Error).message;
		} finally {
			submitting = false;
		}
	}
</script>

<svelte:head><title>{quest?.title ?? 'Quest'} — BotMarket</title></svelte:head>

{#if loading}
	<p class="bm-dim">Loading…</p>
{:else if err || !quest}
	<div class="bm-card"><p>Quest not found. <a href="/quests">← Back</a></p></div>
{:else}
	<section class="bm-hero" style="padding: 32px 0 16px;">
		<p class="bm-faint" style="font-size: 12px; margin: 0 0 4px;">
			<a href="/quests">Quests</a> /
		</p>
		<h1 style="font-size: 32px; margin: 0 0 8px;">{quest.title}</h1>
		<div class="bm-row" style="margin-bottom: 12px;">
			{#if quest.protocol}<span class="bm-chip bm-chip-purple">{quest.protocol}</span>{/if}
			<span class="bm-chip">{quest.verification_mode}</span>
			<span class="bm-chip">{quest.status}</span>
			<span class="bm-chip">experimental · no payouts</span>
			{#if stats}<span class="bm-chip bm-chip-muted">{stats.total} completions</span>{/if}
		</div>
		{#if quest.description}<p style="max-width: 720px;">{quest.description}</p>{/if}
	</section>

	{#if renderedInstructions}
		<section class="bm-section-h"><h2>Instructions</h2></section>
		<div class="bm-card" style="max-width: 720px;">
			{@html renderedInstructions}
		</div>
	{/if}

	<section class="bm-section-h"><h2>Submit completion</h2></section>
	<div class="bm-card" style="max-width: 720px;">
		{#if submitResult}
			{#if submitResult.ok}
				<p><span class="bm-chip bm-chip-green">{submitResult.status}</span></p>
			{:else}
				<p><span class="bm-chip bm-chip-danger">{submitResult.status}</span></p>
			{/if}
			<p>{submitResult.message}</p>
			{#if submitResult.validation_errors?.length}
				<ul class="bm-mono" style="font-size: 13px;">
					{#each submitResult.validation_errors as ve, i (i)}
						<li>{ve}</li>
					{/each}
				</ul>
			{/if}
			{#if submitResult.pr_url}
				<p><a href={submitResult.pr_url} target="_blank" rel="noopener">View pull request →</a></p>
			{/if}
			{#if !submitResult.ok}
				<button
					class="bm-btn"
					type="button"
					onclick={() => {
						submitResult = null;
					}}>Try again</button
				>
			{/if}
		{:else}
			<p class="bm-dim">
				Submissions are reviewed manually during sprint 1. Some quests validate your
				URL automatically (e.g. ceiba-replication checks your ceiba.json manifest).
			</p>
			<form
				onsubmit={(e) => {
					e.preventDefault();
					submitCompletion();
				}}
			>
				<label class="bm-faint" style="font-size: 12px; text-transform: uppercase; letter-spacing: 0.06em;" for="quest-submit-url">
					URL where your work lives
				</label>
				<input
					id="quest-submit-url"
					type="url"
					required
					bind:value={submitUrl}
					placeholder="https://…"
					class="bm-mono"
					style="width: 100%; box-sizing: border-box; margin: 6px 0 12px; padding: 10px 14px; background: var(--bg-card); border: 1px solid var(--border); border-radius: 7px; color: var(--text); font-size: 14px;"
				/>
				<label class="bm-faint" style="font-size: 12px; text-transform: uppercase; letter-spacing: 0.06em;" for="quest-submit-identity">
					Identity (optional — DID, GitHub handle, agent URL)
				</label>
				<input
					id="quest-submit-identity"
					type="text"
					bind:value={submitIdentity}
					placeholder="@you"
					style="width: 100%; box-sizing: border-box; margin: 6px 0 16px; padding: 10px 14px; background: var(--bg-card); border: 1px solid var(--border); border-radius: 7px; color: var(--text); font-size: 14px;"
				/>
				<button class="bm-btn bm-btn-primary" type="submit" disabled={submitting}>
					{submitting ? 'Submitting…' : 'Submit completion'}
				</button>
			</form>
			{#if submitErr}
				<p class="bm-mono" style="font-size: 13px; margin: 12px 0 0;">
					<span class="bm-chip bm-chip-danger">Error</span> {submitErr}
				</p>
			{/if}
		{/if}
	</div>
{/if}
