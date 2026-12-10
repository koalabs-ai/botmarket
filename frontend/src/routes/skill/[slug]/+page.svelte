<!-- koa-design: 2026.11.14 -->
<script lang="ts">
	import { ago } from '$lib/market';
	import DetailStats from '$lib/components/DetailStats.svelte';
	import StateBox from '$lib/components/StateBox.svelte';
	import Sources from '$lib/components/Sources.svelte';
	import CopyCommand from '$lib/components/CopyCommand.svelte';
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { api, type SkillDetail, type SkillPreview } from '$lib/api';

	let skill = $state<SkillDetail | null>(null);
	let loading = $state(true);
	let err = $state<string | null>(null);

	// The preview is fetched from the author's repo only when asked for.
	let preview = $state<SkillPreview | null>(null);
	let previewLoading = $state(false);
	let previewErr = $state<string | null>(null);

	onMount(async () => {
		try {
			skill = await api.skill(page.params.slug ?? '');
		} catch (e) {
			err = (e as Error).message;
		} finally {
			loading = false;
		}
	});

	async function loadPreview(e: Event) {
		const open = (e.currentTarget as HTMLDetailsElement).open;
		if (!open || preview || previewLoading || !skill?.slug) return;
		previewLoading = true;
		previewErr = null;
		try {
			preview = await api.skillPreview(skill.slug);
		} catch (error) {
			previewErr = (error as Error).message;
		} finally {
			previewLoading = false;
		}
	}

	function parseTags(tags: string | null | undefined): string[] {
		if (!tags) return [];
		try {
			const parsed = JSON.parse(tags);
			if (Array.isArray(parsed)) return parsed.filter((t) => typeof t === 'string');
		} catch {
			/* not JSON: comma separated */
		}
		return tags.split(',').map((t) => t.trim()).filter(Boolean);
	}

	/** Only ever link out to http(s) URLs. */
	function safeHref(url: string | null | undefined): string | null {
		if (!url) return null;
		try {
			const u = new URL(url);
			return u.protocol === 'https:' || u.protocol === 'http:' ? u.toString() : null;
		} catch {
			return null;
		}
	}

	const origin = $derived(safeHref(skill?.install.origin_url ?? skill?.url));
	const description = $derived(
		(skill?.description ?? `Agent skill ${skill?.name ?? ''} listed on BotMarket.`).slice(0, 200)
	);
</script>

<!-- canonical, Open Graph and JSON-LD are injected server-side by serve-spa.py (api/spa_head.py),
     so crawlers without JS see them; only the title/description are kept in sync client-side. -->
<svelte:head>
	<title>{skill?.name ?? 'Skill'} | BotMarket</title>
	{#if skill}<meta name="description" content={description} />{/if}
</svelte:head>

{#if loading}
	<StateBox kind="loading" what="this skill" />
{:else if err || !skill}
	<StateBox kind="empty" what="skill with that name">
		<a href="/skills">Browse all skills</a>.
	</StateBox>
{:else}
	<header class="bm-hero">
		<p class="bm-crumb">
			<a href="/skills">Skills</a> /
		</p>
		<h1 class="bm-hero-title">{skill.name}</h1>
		<div class="bm-row" style="margin-bottom: 12px;">
			<span class="bm-chip bm-chip-purple">free</span>
			{#if skill.source}<span class="bm-chip">{skill.source}</span>{/if}
			{#if skill.stars}<span class="bm-chip">★ {skill.stars.toLocaleString('en-US')}{skill.stars_scope === 'repo-shared' ? ' (parent repository)' : ''}</span>{/if}
			{#each parseTags(skill.tags).slice(0, 4) as tag (tag)}
				<span class="bm-chip">{tag}</span>
			{/each}
		</div>
		{#if skill.description}
			<p style="max-width: 720px;">{skill.description}</p>
		{/if}
	</header>

	<DetailStats
		label="Figures we hold for this skill"
		stats={[
			{
				label: 'Stars',
				value: skill.stars ?? null,
				note: skill.stars_scope === 'repo-shared' ? 'of the parent repository' : null
			},
			{ label: 'Install', value: skill.install.kind ?? null },
			{ label: 'Catalog', value: skill.source ?? null },
			{ label: 'Agent', value: skill.agent_name ?? skill.agent_slug ?? null },
			{ label: 'Tags', value: parseTags(skill.tags).length || null },
			{ label: 'Added', value: skill.created_at ? ago(skill.created_at) : null }
		]}
	/>

	<section class="bm-section-h"><h2>Install</h2></section>
	{#if skill.install.command}
		<CopyCommand command={skill.install.command} />
		<p class="bm-dim" style="max-width: 720px; font-size: 13px;">{skill.install.note}</p>
		{#if skill.install.path}
			<p class="bm-faint" style="font-size: 12px;">
				Installs to <span class="bm-mono">{skill.install.path}</span>
			</p>
		{/if}
	{:else}
		<div class="bm-card"><p class="bm-dim">{skill.install.note}</p></div>
	{/if}
	<p class="bm-faint" style="font-size: 12px; max-width: 720px;">
		BotMarket lists this skill but does not host it or check its licence. Read the source and its
		licence before you use it.
	</p>

	<section class="bm-section-h"><h2>Preview</h2></section>
	<details class="bm-card preview" ontoggle={loadPreview}>
		<summary style="cursor: pointer; min-height: 44px; display: flex; align-items: center;">
			Show SKILL.md (read-only, from the author's repo)
		</summary>
		{#if previewLoading}
			<p class="bm-dim">Loading preview…</p>
		{:else if previewErr}
			<p class="bm-dim">Couldn't load the preview ({previewErr}).</p>
		{:else if preview && preview.found}
			<pre class="bm-curl preview-pre"><span class="bm-curl-body">{preview.content}</span></pre>
			<p class="bm-faint" style="font-size: 12px;">
				{preview.bytes} bytes{preview.truncated ? ', truncated to the first 32 KB' : ''} · sha256
				<span class="bm-mono">{preview.sha256?.slice(0, 12)}…</span>
			</p>
		{:else if preview}
			<p class="bm-dim">
				{#if skill.install.kind === 'repo'}
					No SKILL.md at the root of this repository. It may hold several skills: open it and pick one.
				{:else}
					The author's file isn't reachable right now ({preview.reason ?? 'not found'}).
				{/if}
			</p>
		{/if}
	</details>

	{#if origin || skill.agent_slug}
		<section class="bm-section-h"><h2>Links</h2></section>
		<div class="bm-row">
			{#if origin}<a class="bm-btn" href={origin} target="_blank" rel="noopener noreferrer">Source on GitHub</a>{/if}
			{#if skill.agent_slug}<a class="bm-btn" href="/agent/{skill.agent_slug}">{skill.agent_name ?? skill.agent_slug}</a>{/if}
		</div>
	{/if}

	<Sources attribution={skill.attribution} />
{/if}

<style>
	.preview-pre {
		white-space: pre-wrap;
		overflow-wrap: anywhere;
		max-height: 480px;
		overflow: auto;
		margin: 12px 0 8px;
	}
</style>
