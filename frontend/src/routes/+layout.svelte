<script lang="ts">
	import { page } from '$app/state';
	import { Moon, Sun, Server, Bot, Search, Sparkles, BookOpen, X } from '@lucide/svelte';
	import { onMount } from 'svelte';
	import SearchSuggest from '$lib/components/SearchSuggest.svelte';

	let theme = $state<'dark' | 'light'>('dark');
	let mobileSearchOpen = $state(false);
	const year = new Date().getFullYear();

	interface KsThemeApi {
		get(): 'dark' | 'light';
		set(theme: 'dark' | 'light'): void;
		toggle(): 'dark' | 'light';
	}

	let ceibaSlot: HTMLElement | undefined = $state();

	onMount(() => {
		// ceiba.to badge: the static anchors in the footer are the crawlable part.
		if (ceibaSlot && !ceibaSlot.querySelector('script')) {
			const s = document.createElement('script');
			s.src = 'https://ceiba.to/badge.js';
			s.defer = true;
			s.dataset.ceiba = 'botmarket';
			s.dataset.lang = 'en';
			ceibaSlot.appendChild(s);
		}
		const ks = (window as unknown as { KsTheme?: KsThemeApi }).KsTheme;
		theme = ks ? ks.get() : (document.documentElement.getAttribute('data-theme') as 'dark' | 'light') || 'dark';
		// Stay in sync with cross-frame/querystring theme changes.
		const onChanged = (ev: Event) => {
			theme = (ev as CustomEvent<{ theme: 'dark' | 'light' }>).detail.theme;
		};
		window.addEventListener('koa-theme-changed', onChanged);
		return () => window.removeEventListener('koa-theme-changed', onChanged);
	});

	function toggleTheme() {
		const ks = (window as unknown as { KsTheme?: KsThemeApi }).KsTheme;
		theme = ks ? ks.toggle() : theme === 'dark' ? 'light' : 'dark';
	}

	const navLinks = [
		{ href: '/mcps', label: 'MCPs' },
		{ href: '/skills', label: 'Skills' },
		{ href: '/tools', label: 'Tools' },
		{ href: '/agents', label: 'Agents' },
		{ href: '/protocols', label: 'Protocols' },
		{ href: '/developers', label: 'Docs' }
	];

	const tabs = [
		{ href: '/mcps', label: 'MCPs', icon: Server },
		{ href: '/skills', label: 'Skills', icon: Sparkles },
		{ href: '/mcps', label: 'Search', icon: Search, tabId: 'search' },
		{ href: '/agents', label: 'Agents', icon: Bot },
		{ href: '/developers', label: 'Docs', icon: BookOpen }
	];

	function isActive(href: string, tabId?: string): boolean {
		if (tabId === 'search') return false; // placeholder anchor — never "active"
		return page.url.pathname.startsWith(href);
	}

	let { children } = $props();
</script>

<div class="bm-shell">
	<nav class="bm-nav">
		<div class="bm-nav-inner">
			<a class="bm-brand" href="/">
				<span class="bm-brand-dot" aria-hidden="true"></span>
				BotMarket
			</a>
			<div class="bm-nav-links">
				{#each navLinks as link (link.href)}
					<a
						href={link.href}
						aria-current={page.url.pathname.startsWith(link.href) ? 'page' : undefined}
					>
						{link.label}
					</a>
				{/each}
			</div>
			<div class="bm-nav-search">
				<SearchSuggest variant="nav" globalShortcut />
			</div>
			<div class="bm-nav-spacer"></div>
			<a class="bm-btn bm-btn-primary bm-nav-cta" href="/submit">Submit</a>
			<button
				class="bm-theme-toggle"
				onclick={toggleTheme}
				aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
			>
				{#if theme === 'dark'}
					<Sun size={16} />
				{:else}
					<Moon size={16} />
				{/if}
			</button>
		</div>
	</nav>

	<main class="bm-main">
		{@render children()}
	</main>

	<footer class="bm-footer">
		<div>
			<a href="/about">About</a>
			&nbsp;·&nbsp;
			<a href="/sources">Sources</a>
			&nbsp;·&nbsp;
			<a href="/jobs">AI Jobs</a>
			&nbsp;·&nbsp;
			<a href="/tools">Tools</a>
			&nbsp;·&nbsp;
			<a href="/frameworks">Frameworks</a>
			&nbsp;·&nbsp;
			<a href="/rankings">Rankings</a>
			&nbsp;·&nbsp;
			<a href="/quests">Quests</a>
			&nbsp;·&nbsp;
			<a href="/payments">Payments</a>
			&nbsp;·&nbsp;
			<a href="/submit">Submit</a>
			&nbsp;·&nbsp;
			<a href="/.well-known/agent-card.json" class="bm-mono">agent-card</a>
			&nbsp;·&nbsp;
			<a href="/.well-known/mcp/server-card.json" class="bm-mono">mcp-card</a>
			&nbsp;·&nbsp;
			<a href="/llms.txt" class="bm-mono">llms.txt</a>
		</div>
		<div style="margin-top: 8px;" class="bm-faint">
			Data gathered from open public catalogs — mcp.so, the Official MCP Registry, GitHub, npm,
			Hugging Face, Docker, x402 Bazaar and <a href="/sources">more</a>. Each record links to its
			source.
		</div>
		<div style="margin-top: 4px;" class="bm-faint">
			BotMarket · a non-profit directory by KOA Labs · {year} · free forever
		</div>
		<div style="margin-top: 4px;" class="bm-faint ceiba-network" bind:this={ceibaSlot}>
			Network <a href="https://ceiba.to" rel="noopener">ceiba.to</a> ·
			<a href="https://ceiba.to/#botmarket" rel="noopener">botmarket in the registry</a>
		</div>
	</footer>

	<nav class="bm-tabbar" aria-label="Primary navigation">
		{#each tabs as tab (tab.label)}
			{@const Icon = tab.icon}
			{#if tab.tabId === 'search'}
				<button type="button" onclick={() => (mobileSearchOpen = true)}>
					<Icon size={20} />
					<span>{tab.label}</span>
				</button>
			{:else}
				<a href={tab.href} aria-current={isActive(tab.href, tab.tabId) ? 'page' : undefined}>
					<Icon size={20} />
					<span>{tab.label}</span>
				</a>
			{/if}
		{/each}
	</nav>

	{#if mobileSearchOpen}
		<div class="bm-search-overlay" role="dialog" aria-modal="true" aria-label="Search">
			<div class="bm-search-overlay-head">
				<span class="bm-dim" style="font-size: 13px;">Search BotMarket</span>
				<button
					class="bm-theme-toggle"
					onclick={() => (mobileSearchOpen = false)}
					aria-label="Close search"
				>
					<X size={16} />
				</button>
			</div>
			<SearchSuggest
				variant="overlay"
				autofocus
				onClose={() => (mobileSearchOpen = false)}
			/>
		</div>
	{/if}
</div>

<style>
	/* Global search in the header — desktop only; mobile uses the tab-bar overlay. */
	.bm-nav-search {
		width: 240px;
	}
	@media (max-width: 1150px) {
		.bm-nav-search {
			display: none;
		}
	}

	/* Mobile search sheet — sits above the tab bar (z-index 50). */
	.bm-search-overlay {
		position: fixed;
		inset: 0;
		z-index: 60;
		background: var(--ks-bg);
		padding: 16px;
		display: flex;
		flex-direction: column;
		gap: 12px;
	}
	.bm-search-overlay-head {
		display: flex;
		align-items: center;
		justify-content: space-between;
	}
</style>
