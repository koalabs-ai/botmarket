<script lang="ts">
	/**
	 * SearchSuggest — global autocomplete (pattern: search-bar-suggest).
	 *
	 * Docked popover with grouped sections (MCPs / Agents / Protocols) fed by
	 * GET /v1/search/suggest (debounced ~200ms). Keyboard: arrows + enter + esc.
	 * Ctrl/Cmd+K focuses the nav instance. Enter with no selection goes to the
	 * full MCP search page. Esc closes; click-outside closes.
	 *
	 * Variants: 'nav' (header), 'hero' (home, larger), 'overlay' (mobile sheet).
	 */
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { Search } from '@lucide/svelte';
	import { api } from '$lib/api';

	interface Suggestion {
		label: string;
		href: string;
		type: string;
	}

	let {
		variant = 'nav',
		autofocus = false,
		globalShortcut = false,
		placeholder = 'Search MCPs, agents, protocols…',
		onClose = () => {}
	}: {
		variant?: 'nav' | 'hero' | 'overlay';
		autofocus?: boolean;
		globalShortcut?: boolean;
		placeholder?: string;
		onClose?: () => void;
	} = $props();

	const GROUPS: { type: string; label: string }[] = [
		{ type: 'mcp', label: 'MCPs' },
		{ type: 'skill', label: 'Skills' },
		{ type: 'agent', label: 'Agents' },
		{ type: 'protocol', label: 'Protocols' }
	];

	let q = $state('');
	let open = $state(false);
	let loading = $state(false);
	let fetched = $state(false); // a response for the current query arrived
	let items = $state<Suggestion[]>([]);
	let active = $state(-1);
	let rootEl = $state<HTMLDivElement | null>(null);
	let inputEl = $state<HTMLInputElement | null>(null);
	let seq = 0; // stale-response guard

	let sections = $derived(
		GROUPS.map((g) => ({ ...g, items: items.filter((i) => i.type === g.type) })).filter(
			(s) => s.items.length > 0
		)
	);

	$effect(() => {
		const query = q.trim();
		active = -1;
		if (!query) {
			items = [];
			loading = false;
			fetched = false;
			open = false;
			return;
		}
		open = true;
		loading = true;
		fetched = false;
		const t = setTimeout(async () => {
			const mySeq = ++seq;
			try {
				const res = await api.suggest(query);
				if (mySeq !== seq) return;
				items = res.suggestions;
			} catch {
				if (mySeq === seq) items = [];
			} finally {
				if (mySeq === seq) {
					loading = false;
					fetched = true;
				}
			}
		}, 200);
		return () => clearTimeout(t);
	});

	onMount(() => {
		if (autofocus) inputEl?.focus();
		const onDocClick = (e: MouseEvent) => {
			if (rootEl && !rootEl.contains(e.target as Node)) open = false;
		};
		document.addEventListener('click', onDocClick);
		const onGlobalKey = (e: KeyboardEvent) => {
			if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
				e.preventDefault();
				inputEl?.focus();
				inputEl?.select();
			}
		};
		if (globalShortcut) window.addEventListener('keydown', onGlobalKey);
		return () => {
			document.removeEventListener('click', onDocClick);
			if (globalShortcut) window.removeEventListener('keydown', onGlobalKey);
		};
	});

	function choose() {
		const picked = active >= 0 ? items[active] : null;
		const href = picked ? picked.href : `/mcps?q=${encodeURIComponent(q.trim())}`;
		open = false;
		items = [];
		q = '';
		active = -1;
		onClose();
		goto(href);
	}

	function onKeydown(e: KeyboardEvent) {
		if (e.key === 'ArrowDown') {
			e.preventDefault();
			if (items.length) {
				open = true;
				active = (active + 1) % items.length;
			}
		} else if (e.key === 'ArrowUp') {
			e.preventDefault();
			if (items.length) active = (active - 1 + items.length) % items.length;
		} else if (e.key === 'Enter') {
			e.preventDefault();
			choose();
		} else if (e.key === 'Escape') {
			e.stopPropagation();
			if (variant === 'overlay') {
				onClose();
			} else if (open) {
				open = false;
			} else {
				q = '';
				inputEl?.blur();
			}
		}
	}
</script>

<div class="suggest suggest-{variant}" bind:this={rootEl}>
	<div class="suggest-box">
		<Search size={variant === 'hero' ? 18 : 14} aria-hidden="true" />
		<input
			bind:this={inputEl}
			bind:value={q}
			onkeydown={onKeydown}
			onfocus={() => {
				if (q.trim()) open = true;
			}}
			type="search"
			{placeholder}
			class="bm-mono"
			role="combobox"
			aria-expanded={open}
			aria-controls="suggest-popover"
			aria-activedescendant={active >= 0 ? `sug-opt-${active}` : undefined}
			autocomplete="off"
			spellcheck="false"
		/>
		{#if variant === 'nav' && !q}
			<kbd class="suggest-kbd bm-mono">Ctrl K</kbd>
		{/if}
	</div>

	{#if open && q.trim()}
		<div class="suggest-popover" id="suggest-popover" role="listbox" aria-label="Suggestions">
			{#if loading}
				<p class="suggest-note">Searching…</p>
			{:else if sections.length === 0 && fetched}
				<p class="suggest-note">
					No matches for <span class="bm-mono">"{q.trim()}"</span>. Press Enter for the full search.
				</p>
			{:else}
				{#each sections as section (section.type)}
					<div role="group" aria-label={section.label}>
						<p class="suggest-section">{section.label}</p>
						{#each section.items as item (item.href)}
							{@const idx = items.indexOf(item)}
							<a
								href={item.href}
								id="sug-opt-{idx}"
								role="option"
								aria-selected={active === idx}
								data-active={active === idx}
								class="suggest-item"
								onclick={(e) => {
									e.preventDefault();
									active = idx;
									choose();
								}}
								onmouseenter={() => (active = idx)}
							>
								{item.label}
							</a>
						{/each}
					</div>
				{/each}
			{/if}
			<p class="suggest-hint">
				<span><kbd class="suggest-kbd">↑↓</kbd> navigate</span>
				<span><kbd class="suggest-kbd">↵</kbd> select</span>
				<span><kbd class="suggest-kbd">esc</kbd> close</span>
			</p>
		</div>
	{/if}
</div>

<style>
	.suggest {
		position: relative;
		width: 100%;
	}
	.suggest-box {
		display: flex;
		align-items: center;
		gap: 8px;
		padding: 0 12px;
		background: var(--ks-surface);
		border: 1px solid var(--ks-border-bright);
		border-radius: var(--bm-radius-input);
		color: var(--ks-faint);
		transition:
			border-color var(--motion-short) var(--ease-standard),
			box-shadow var(--motion-short) var(--ease-standard);
	}
	.suggest-box:focus-within {
		border-color: var(--accent);
		box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 24%, transparent);
	}
	.suggest-box input {
		flex: 1;
		min-width: 0;
		padding: 8px 0;
		background: transparent;
		border: none;
		outline: none;
		color: var(--ks-text);
		font-size: 13px;
	}
	.suggest-box input::placeholder {
		color: var(--ks-faint);
	}
	.suggest-hero .suggest-box {
		padding: 0 16px;
		border-radius: var(--bm-radius-card);
	}
	.suggest-hero .suggest-box input {
		padding: 16px 0;
		font-size: 16px;
	}
	.suggest-overlay .suggest-box input {
		padding: 12px 0;
		font-size: 16px;
	}
	.suggest-kbd {
		font-size: 11.5px;
		padding: 4px 8px;
		border: 1px solid var(--ks-border-bright);
		border-radius: var(--bm-radius-pill);
		color: var(--ks-faint);
		white-space: nowrap;
	}
	.suggest-popover {
		position: absolute;
		top: calc(100% + 6px);
		left: 0;
		right: 0;
		z-index: 70;
		max-height: 60vh;
		overflow-y: auto;
		background: var(--ks-card);
		border: 1px solid var(--ks-border-bright);
		border-radius: var(--bm-radius-card);
		box-shadow: none;
		padding: 8px;
		animation: suggest-in var(--motion-short) var(--ease-emphasized);
	}
	@keyframes suggest-in {
		from {
			opacity: 0;
			transform: translateY(-4px);
		}
		to {
			opacity: 1;
			transform: translateY(0);
		}
	}
	.suggest-section {
		margin: 8px 8px 4px;
		font-family: var(--bm-font-mono);
		font-size: 11.5px;
		font-weight: 550;
		color: var(--ks-faint);
	}
	.suggest-item {
		display: block;
		padding: 8px 8px;
		border-radius: 6px;
		font-size: 14px;
		color: var(--ks-text);
		border: 1px solid transparent;
	}
	.suggest-item:hover {
		color: var(--ks-text);
	}
	.suggest-item[data-active='true'] {
		background: color-mix(in srgb, var(--accent) 12%, transparent);
		border-color: var(--accent);
	}
	.suggest-note {
		margin: 0;
		padding: 8px;
		font-size: 13px;
		color: var(--ks-dim);
	}
	.suggest-hint {
		display: flex;
		flex-wrap: wrap;
		gap: 4px 16px;
		margin: 4px 0 0;
		padding: 8px 8px 4px;
		border-top: 1px solid var(--ks-border);
		font-size: 11.5px;
		color: var(--ks-faint);
	}
</style>
