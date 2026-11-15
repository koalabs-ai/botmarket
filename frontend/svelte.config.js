import adapter from '@sveltejs/adapter-static';

/** @type {import('@sveltejs/kit').Config} */
const config = {
	compilerOptions: {
		runes: ({ filename }) => (filename.split(/[/\\]/).includes('node_modules') ? undefined : true)
	},
	kit: {
		adapter: adapter({
			fallback: '200.html',
			pages: 'build',
			assets: 'build',
			strict: false
		}),
		paths: {
			base: process.env.BASE_PATH ?? ''
		},
		alias: {
			'$koa-base': '../../../../07_tools/koa-base/patterns'
		},
		prerender: {
			// API-side paths are served by the FastAPI sidecar at runtime.
			// The static prerenderer cannot reach them, so let them slide.
			handleHttpError: ({ path, message }) => {
				const apiPaths = [
					'/v1/',
					'/mcp',
					'/.well-known/',
					'/llms.txt',
					'/llms-full.txt',
					'/openapi.json',
					'/sitemap.xml',
					'/robots.txt',
					'/opensearch.xml',
					'/health',
					'/ceiba.json'
				];
				if (apiPaths.some((p) => path === p || path.startsWith(p))) return;
				throw new Error(message);
			},
			handleMissingId: 'warn'
		}
	}
};

export default config;
