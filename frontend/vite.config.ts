import { sveltekit } from '@sveltejs/kit/vite';
import { defineConfig } from 'vite';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';

// static/botmarket.css and static/brand/tokens.css have no hash in their names,
// and the CDN and browsers keep them for 4 h (max-age=14400): a CSS fix would not
// reach anyone who visited in that window. app.html links them as
// <file>?v=%sveltekit.env.PUBLIC_*_V%, so every content change gets a new URL
// (#1718). Works for `npm run build` and for `vite build`.
function hash(rel: string): string {
	return createHash('sha256')
		.update(readFileSync(new URL(rel, import.meta.url)))
		.digest('hex')
		.slice(0, 10);
}
process.env.PUBLIC_CSS_V ??= hash('./static/botmarket.css');
process.env.PUBLIC_TOKENS_V ??= hash('./static/brand/tokens.css');

// FastAPI sidecar (botmarket-v3 backend). Dev: localhost. Prod: same-origin (Caddy fronts both).
const API_TARGET = process.env.BOTMARKET_API ?? 'http://127.0.0.1:8251';

export default defineConfig({
	plugins: [sveltekit()],
	server: {
		host: '0.0.0.0',
		port: 5174,
		proxy: {
			'/v1': { target: API_TARGET, changeOrigin: true },
			// The MCP backend only serves POST /mcp(/) and GET /mcp/info — /mcp/<slug>
			// detail pages are SvelteKit routes, so don't let the prefix proxy eat them.
			'/mcp': {
				target: API_TARGET,
				changeOrigin: true,
				bypass(req) {
					const url = req.url ?? '';
					if (url === '/mcp' || url === '/mcp/' || url === '/mcp/info') return undefined;
					return url;
				}
			},
			'/.well-known': { target: API_TARGET, changeOrigin: true },
			'/llms.txt': { target: API_TARGET, changeOrigin: true },
			'/llms-full.txt': { target: API_TARGET, changeOrigin: true },
			'/health': { target: API_TARGET, changeOrigin: true },
			'/openapi.json': { target: API_TARGET, changeOrigin: true },
			'/sitemap.xml': { target: API_TARGET, changeOrigin: true },
			'/robots.txt': { target: API_TARGET, changeOrigin: true },
			'/opensearch.xml': { target: API_TARGET, changeOrigin: true },
			'/ceiba.json': { target: API_TARGET, changeOrigin: true }
		}
	}
});
