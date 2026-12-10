<!-- koa-design: 2026.11.14 -->
<script lang="ts">
	/* The shell every route wears: the mark, one row of sections, the search, the
	 * theme toggle, and a footer that credits the catalogs. Nothing here is
	 * decorative — the dot that used to sit beside the name is now the mark. */
	import { page } from '$app/state';
	import { onNavigate } from '$app/navigation';
	import { Moon, Sun, Server, Bot, Search, Sparkles, BookOpen, X } from '@lucide/svelte';
	import { onMount } from 'svelte';
	import SearchSuggest from '$lib/components/SearchSuggest.svelte';

	let theme = $state<'dark' | 'light'>('light');
	let mobileSearchOpen = $state(false);
	const year = new Date().getFullYear();

	interface KsThemeApi {
		get(): 'dark' | 'light';
		set(theme: 'dark' | 'light'): void;
		toggle(): 'dark' | 'light';
	}

	/** The browser chrome takes the page's own ground, read off the live token so
	 *  it follows the toggle instead of being written down twice. */
	function syncThemeColor() {
		const bg = getComputedStyle(document.documentElement).getPropertyValue('--ks-bg').trim();
		const meta = document.querySelector('meta[name="theme-color"]');
		if (meta && bg) meta.setAttribute('content', bg);
	}

	onMount(() => {
		// ceiba.to/badge.js fetches ceibas-live.json with no CORS header (console
		// error on every page); the static anchors in the footer below are the
		// crawlable, error-free part — drop the dynamic badge entirely.
		const ks = (window as unknown as { KsTheme?: KsThemeApi }).KsTheme;
		theme = ks
			? ks.get()
			: ((document.documentElement.getAttribute('data-theme') as 'dark' | 'light') ?? 'light');
		syncThemeColor();
		// Stay in sync with cross-frame/querystring theme changes.
		const onChanged = (ev: Event) => {
			theme = (ev as CustomEvent<{ theme: 'dark' | 'light' }>).detail.theme;
			syncThemeColor();
		};
		window.addEventListener('koa-theme-changed', onChanged);
		return () => window.removeEventListener('koa-theme-changed', onChanged);
	});

	/* A page change is a cross-fade, 230 ms end to end, and only where the
	 * platform supports it and the visitor has not asked for less motion
	 * (Floor 7; the keyframes themselves are disabled in botmarket.css). */
	onNavigate((navigation) => {
		if (!document.startViewTransition) return;
		if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
		return new Promise((resolve) => {
			document.startViewTransition(async () => {
				resolve();
				await navigation.complete;
			});
		});
	});

	function toggleTheme() {
		const ks = (window as unknown as { KsTheme?: KsThemeApi }).KsTheme;
		theme = ks ? ks.toggle() : theme === 'dark' ? 'light' : 'dark';
		syncThemeColor();
	}

	const navLinks = [
		{ href: '/mcps', label: 'MCPs' },
		{ href: '/skills', label: 'Skills' },
		{ href: '/tools', label: 'Tools' },
		{ href: '/agents', label: 'Agents' },
		{ href: '/protocols', label: 'Protocols' },
		{ href: '/rankings', label: 'Rankings' },
		{ href: '/docs-api', label: 'API' }
	];

	const tabs = [
		{ href: '/mcps', label: 'MCPs', icon: Server },
		{ href: '/skills', label: 'Skills', icon: Sparkles },
		{ href: '/mcps', label: 'Search', icon: Search, tabId: 'search' },
		{ href: '/agents', label: 'Agents', icon: Bot },
		{ href: '/docs-api', label: 'API', icon: BookOpen }
	];

	const footerLinks = [
		{ href: '/about', label: 'About' },
		{ href: '/sources', label: 'Sources' },
		{ href: '/stats', label: 'Stats' },
		{ href: '/rankings', label: 'Rankings' },
		{ href: '/frameworks', label: 'Frameworks' },
		{ href: '/tools', label: 'Tools' },
		{ href: '/protocols', label: 'Protocols' },
		{ href: '/quests', label: 'Quests' },
		{ href: '/payments', label: 'Payments' },
		{ href: '/jobs', label: 'AI jobs' },
		{ href: '/developers', label: 'Developers' },
		{ href: '/docs-api', label: 'API docs' },
		{ href: '/lab', label: 'Design system' },
		{ href: '/submit', label: 'Submit' },
		{ href: '/privacy', label: 'Privacy' },
		{ href: '/terms', label: 'Terms' }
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
				<!-- The mark: three ranked bars. Drawn from the tokens so it is the same
				     ink as the page in either theme. -->
				<svg
					class="bm-brand-mark"
					viewBox="0 0 32 32"
					aria-hidden="true"
					focusable="false"
					fill="none"
				>
					<rect
						x="2.5"
						y="2.5"
						width="27"
						height="27"
						rx="3.5"
						stroke="var(--ks-border-bright)"
						stroke-width="1.6"
					/>
					<rect x="8" y="19" width="4.5" height="6" rx="1" fill="var(--ks-text)" />
					<rect x="14.75" y="14" width="4.5" height="11" rx="1" fill="var(--ks-text)" />
					<rect x="21.5" y="7.5" width="4.5" height="17.5" rx="1" fill="var(--accent)" />
				</svg>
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
		<div class="bm-footer-links">
			{#each footerLinks as l (l.href)}
				<a href={l.href}>{l.label}</a>
			{/each}
			<a href="/.well-known/agent-card.json" class="bm-mono">agent-card</a>
			<a href="/.well-known/mcp/server-card.json" class="bm-mono">mcp-card</a>
			<a href="/llms.txt" class="bm-mono">llms.txt</a>
		</div>
		<p class="bm-faint foot-note">
			Data gathered from open public catalogs: mcp.so, the Official MCP Registry, GitHub, npm,
			Hugging Face, Docker and x402 Bazaar. Every record links to its source, and
			<a href="/sources">the full list of catalogs we read</a> says how each one is gathered.
		</p>
		<p class="bm-faint foot-note">
			BotMarket is a non-profit directory by KOA Labs. Free forever. {year}.
		</p>
		<p class="bm-faint foot-note">
			On the <a href="https://ceiba.to" rel="noopener">ceiba.to</a> network:
			<a href="https://ceiba.to/#botmarket" rel="noopener">botmarket in the registry</a>.
		</p>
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
				<span class="bm-dim overlay-label">Search BotMarket</span>
				<button
					class="bm-theme-toggle"
					onclick={() => (mobileSearchOpen = false)}
					aria-label="Close search"
				>
					<X size={16} />
				</button>
			</div>
			<SearchSuggest variant="overlay" autofocus onClose={() => (mobileSearchOpen = false)} />
		</div>
	{/if}
</div>

<style>
	/* Global search in the header — desktop only; mobile uses the tab-bar overlay. */
	.bm-nav-search {
		width: 220px;
	}
	@media (max-width: 1240px) {
		.bm-nav-search {
			display: none;
		}
	}
	/* Below 1000 px the section row would wrap the header; the tab bar covers it. */
	@media (max-width: 1000px) {
		:global(.bm-nav-links) {
			display: none;
		}
	}

	.foot-note {
		margin: 8px auto 0;
		max-width: 76ch;
	}
	.overlay-label {
		font-size: 13px;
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
