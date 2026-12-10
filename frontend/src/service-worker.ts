/// <reference types="@sveltejs/kit" />
/* The app shell, kept offline-first; the data, never.
 *
 * Two rules, and the split matters for honesty as much as for speed:
 *   - the shell and the hashed build assets are immutable, so cache-first is
 *     safe and makes a repeat visit paint without the network;
 *   - anything under /v1 is a measurement with a timestamp on it, so it is
 *     network-first and a cached copy is only ever a fallback when offline.
 *     A stale figure served as if it were fresh would be the quietest lie the
 *     site could tell.
 *
 * Two things this file is careful about, both learned the hard way:
 *   - `cache.addAll()` is all-or-nothing: one 404 and the whole worker fails to
 *     install, leaving the site with no worker at all. Entries go in one at a
 *     time and a single failure is logged, not fatal.
 *   - the cache is keyed by the FULL request URL, built once in `assetUrl()`
 *     and used for both `put` and `match`. Passing a bare pathname works only
 *     because the platform resolves it against the worker's own URL; naming
 *     the key explicitly means a lookup cannot miss a key that is there.
 *
 * koa-design: 2026.11.14
 */
import { build, files, version } from '$service-worker';

const SHELL = `bm-shell-${version}`;
const DATA = 'bm-data';

/** Big images nobody needs offline: the social card and the 400/512 px marks
 *  are each served once, by a crawler or an installer, from the edge. */
const TOO_BIG = ['/og.png', '/logo-400.png', '/logo-400-dark.png', '/icon-512.png'];

// `build` is hashed by Vite; `files` is static/ (the stylesheets, the font, the
// small icons, the theme scripts). The font IS precached on purpose: it is the
// brand's only face and the first paint waits on nothing else.
const PRECACHE = [...build, ...files.filter((f) => !TOO_BIG.includes(f))];
const PRECACHE_SET = new Set(PRECACHE);

const sw = self as unknown as ServiceWorkerGlobalScope;

/** One key shape for `put` and for `match`, so a lookup cannot miss. */
function assetUrl(path: string): string {
	return new URL(path, sw.location.origin).href;
}

async function precache(): Promise<void> {
	const cache = await caches.open(SHELL);
	// One at a time: a single missing asset must not cost the whole worker.
	const results = await Promise.allSettled(
		PRECACHE.map(async (path) => {
			const url = assetUrl(path);
			const res = await fetch(url, { cache: 'reload' });
			if (!res.ok) throw new Error(`${res.status} ${path}`);
			await cache.put(url, res);
		})
	);
	const failed = results.filter((r) => r.status === 'rejected');
	if (failed.length) {
		// Not fatal: anything missing from the cache is fetched from the network
		// by the handler below, exactly as it would be with no worker at all.
		console.warn(`[sw] ${failed.length}/${PRECACHE.length} shell assets not cached`);
	}
}

sw.addEventListener('install', (event) => {
	event.waitUntil(precache().then(() => sw.skipWaiting()));
});

sw.addEventListener('activate', (event) => {
	event.waitUntil(
		caches
			.keys()
			.then((keys) =>
				Promise.all(keys.map((k) => (k === SHELL || k === DATA ? null : caches.delete(k))))
			)
			.then(() => sw.clients.claim())
	);
});

async function networkFirst(request: Request): Promise<Response> {
	const cache = await caches.open(DATA);
	try {
		const fresh = await fetch(request);
		if (fresh.ok) cache.put(request, fresh.clone());
		return fresh;
	} catch (err) {
		const cached = await cache.match(request);
		if (cached) return cached;
		throw err;
	}
}

async function cacheFirst(request: Request, path: string): Promise<Response> {
	const cache = await caches.open(SHELL);
	const url = assetUrl(path);
	const cached = await cache.match(url);
	if (cached) return cached;
	const fresh = await fetch(request);
	// Only a same-origin 200 is worth keeping; an opaque or error response is not.
	if (fresh.ok && fresh.type === 'basic') cache.put(url, fresh.clone());
	return fresh;
}

sw.addEventListener('fetch', (event) => {
	const { request } = event;
	if (request.method !== 'GET') return;
	const url = new URL(request.url);
	if (url.origin !== sw.location.origin) return;

	// Readings are never served stale as if fresh.
	if (url.pathname.startsWith('/v1')) {
		event.respondWith(networkFirst(request));
		return;
	}
	// The shell: the build's own hashed assets and the small files in static/.
	// A request carrying a query (botmarket.css?v=<hash>, brand/tokens.css?v=<hash>)
	// is a versioned URL: the cache below is keyed by path, so serving it from
	// there handed a returning visitor the PREVIOUS deploy's stylesheet under the
	// new page (unstyled nav after every deploy, until the new worker took over).
	// Those go to the network; the browser and CDN caches already key them by URL.
	if (url.search === '' && PRECACHE_SET.has(url.pathname)) {
		event.respondWith(cacheFirst(request, url.pathname));
	}
});
