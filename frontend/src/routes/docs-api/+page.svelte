<!-- koa-design: 2026.11.14 -->
<script lang="ts">
	import { onMount } from 'svelte';
	import { api, type OpenApiDoc } from '$lib/api';

	const METHOD_ORDER = ['get', 'post', 'put', 'patch', 'delete', 'head', 'options'];

	let doc = $state<OpenApiDoc | null>(null);
	let loading = $state(true);
	let failed = $state(false);

	type Row = { method: string; path: string; summary: string; tags: string[] };
	let rows = $derived<Row[]>(
		doc
			? Object.entries(doc.paths).flatMap(([path, ops]) =>
					METHOD_ORDER.filter((m) => m in ops).map((method) => ({
						method,
						path,
						summary: ops[method].summary ?? ops[method].description ?? '',
						tags: ops[method].tags ?? []
					}))
				)
			: []
	);

	onMount(async () => {
		try {
			doc = await api.openapiSchema();
		} catch {
			failed = true;
		} finally {
			loading = false;
		}
	});
</script>

<svelte:head>
	<title>API docs | BotMarket</title>
	<meta
		name="description"
		content="BotMarket REST API reference, generated from the live OpenAPI 3.1 schema at /openapi.json."
	/>
</svelte:head>

<header class="bm-hero">
	<h1 class="bm-hero-title">API docs</h1>
	<p class="bm-dim">
		Generated from the live schema at <a href="/openapi.json" class="bm-mono">/openapi.json</a>.
		Agents should prefer the MCP server; see <a href="/developers">/developers</a>.
	</p>
</header>

{#if loading}
	<!-- Static shell (what a non-JS client/crawler sees): a working link to the real schema, not
	     a dead end. The table below is a convenience for browsers that run JS; it is never the
	     only way to reach the data, since adapter-static cannot fetch the sidecar at build time. -->
	<p class="bm-dim">
		Loading the interactive table… If you are not running JavaScript, fetch the schema directly:
		<a href="/openapi.json" class="bm-mono">/openapi.json</a>.
	</p>
{:else if failed || !doc}
	<p class="bm-dim">
		Could not load <span class="bm-mono">/openapi.json</span> just now. Fetch it directly:
		<a href="/openapi.json" class="bm-mono">/openapi.json</a>.
	</p>
{:else}
	<p class="bm-dim">
		{doc.info.title} v{doc.info.version}, {rows.length} operations across
		{Object.keys(doc.paths).length} paths.
	</p>
	<!-- The operation list is wide by nature (a method, a path, tags and a
	     sentence). It scrolls INSIDE this box so the page never does (rule 32). -->
	<div class="wrap">
		<table>
			<thead>
				<tr>
					<th scope="col">Method</th>
					<th scope="col">Path</th>
					<th scope="col">Tags</th>
					<th scope="col">Summary</th>
				</tr>
			</thead>
			<tbody>
				{#each rows as row (row.method + row.path)}
					<tr>
						<td class="bm-mono">{row.method.toUpperCase()}</td>
						<td class="bm-mono path">{row.path}</td>
						<td class="bm-dim">{row.tags.join(', ')}</td>
						<td class="sum">{row.summary}</td>
					</tr>
				{/each}
			</tbody>
		</table>
	</div>
{/if}

<style>
	.wrap {
		border: 1px solid var(--ks-border);
		border-radius: var(--bm-radius-card);
		background: var(--ks-card);
		overflow-x: auto;
	}
	.path {
		white-space: nowrap;
	}
	.sum {
		min-width: 24ch;
	}
	table {
		width: 100%;
		border-collapse: collapse;
		font-size: 14px;
	}
	th,
	td {
		text-align: left;
		padding: 8px 8px;
		border-bottom: 1px solid var(--ks-border);
		vertical-align: top;
	}
</style>
