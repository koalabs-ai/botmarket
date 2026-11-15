<script lang="ts">
	/**
	 * Sort and filter bar for the catalog lists. Language and licence options come from
	 * /v1/facets, so it only offers values that exist; the counts show how much of the
	 * catalog each one covers, since many rows have neither.
	 */
	import type { Facets } from '$lib/api';
	import { isFiltering, type BrowseFilters } from '$lib/browse';

	const UPDATED = [
		{ value: 30, label: 'Last 30 days' },
		{ value: 90, label: 'Last 90 days' },
		{ value: 365, label: 'Last year' }
	];

	let {
		filters,
		facets,
		sorts,
		onChange
	}: {
		filters: BrowseFilters;
		facets: Facets | null;
		sorts: { value: string; label: string }[];
		onChange: (next: BrowseFilters) => void;
	} = $props();

	const fmt = (n: number) => n.toLocaleString('en-US');
	const update = (patch: Partial<BrowseFilters>) => onChange({ ...filters, ...patch });
	const selectValue = (e: Event) => (e.currentTarget as HTMLSelectElement).value;
</script>

<div class="browse" role="group" aria-label="Sort and filter">
	<label>
		<span>Sort</span>
		<select value={filters.sort || sorts[0].value} onchange={(e) => update({ sort: selectValue(e) })}>
			{#each sorts as s (s.value)}
				<option value={s.value}>{s.label}</option>
			{/each}
		</select>
	</label>
	<label>
		<span>Updated</span>
		<select
			value={filters.updatedDays ? String(filters.updatedDays) : ''}
			onchange={(e) => update({ updatedDays: Number(selectValue(e)) || null })}
		>
			<option value="">Any time</option>
			{#each UPDATED as u (u.value)}
				<option value={String(u.value)}>{u.label}</option>
			{/each}
		</select>
	</label>
	{#if facets?.languages.length}
		<label>
			<span>Language</span>
			<select
				value={filters.language ?? ''}
				onchange={(e) => update({ language: selectValue(e) || null })}
			>
				<option value="">Any</option>
				{#each facets.languages as f (f.value)}
					<option value={f.value}>{f.value} ({fmt(f.count)})</option>
				{/each}
			</select>
		</label>
	{/if}
	{#if facets?.licenses.length}
		<label>
			<span>Licence</span>
			<select
				value={filters.license ?? ''}
				onchange={(e) => update({ license: selectValue(e) || null })}
			>
				<option value="">Any</option>
				{#each facets.licenses as f (f.value)}
					<option value={f.value}>{f.value} ({fmt(f.count)})</option>
				{/each}
			</select>
		</label>
	{/if}
	<label class="check">
		<input
			type="checkbox"
			checked={filters.open}
			onchange={(e) => update({ open: (e.currentTarget as HTMLInputElement).checked })}
		/>
		<span>Declares a licence</span>
	</label>
	{#if isFiltering(filters)}
		<button
			type="button"
			class="bm-btn clear"
			onclick={() =>
				update({ language: null, license: null, open: false, updatedDays: null })}
		>
			Clear filters
		</button>
	{/if}
</div>

<style>
	.browse {
		display: grid;
		grid-template-columns: 1fr 1fr;
		gap: 10px;
		margin: 12px 0;
		align-items: end;
	}
	label {
		display: flex;
		flex-direction: column;
		gap: 4px;
		min-width: 0;
		font-size: 12px;
		color: var(--ks-dim);
	}
	select {
		width: 100%;
		min-height: 44px;
		padding: 8px 10px;
		background: var(--ks-card);
		color: var(--ks-text);
		border: 1px solid var(--ks-border);
		border-radius: 7px;
		/* Below 16px iOS zooms the page when a select takes focus. */
		font-size: 16px;
	}
	.check {
		flex-direction: row;
		align-items: center;
		gap: 8px;
		min-height: 44px;
		font-size: 14px;
		color: var(--ks-text);
	}
	.check input {
		width: 20px;
		height: 20px;
		flex: none;
	}
	.clear {
		min-height: 44px;
	}
	select:focus-visible,
	.check input:focus-visible {
		outline: 2px solid var(--accent);
		outline-offset: 2px;
	}
	@media (min-width: 768px) {
		.browse {
			display: flex;
			flex-wrap: wrap;
		}
		label:not(.check) {
			width: 170px;
		}
		select {
			font-size: 14px;
		}
	}
</style>
