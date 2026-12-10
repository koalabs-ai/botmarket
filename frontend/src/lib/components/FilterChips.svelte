<script lang="ts">
	/**
	 * FilterChips — interactive chip set for single-select filters
	 * (pattern: chip-filter-set, mode="filter" collapsed to single value).
	 *
	 * Idle: surface bg + dim. Selected: a tinted accent fill + accent outline.
	 * An "All" chip clears the filter. Clicking the selected chip deselects it.
	 */
	interface ChipOption {
		value: string;
		label?: string;
	}

	let {
		options,
		selected = null,
		ariaLabel = 'Filters',
		onSelect = (_v: string | null) => {}
	}: {
		options: (string | ChipOption)[];
		selected?: string | null;
		ariaLabel?: string;
		onSelect?: (value: string | null) => void;
	} = $props();

	// Accept bare strings as shorthand for { value }.
	const norm = (o: string | ChipOption): ChipOption => (typeof o === 'string' ? { value: o } : o);
</script>

<div class="chips" role="group" aria-label={ariaLabel}>
	<button
		type="button"
		class="bm-chip chip"
		class:sel={selected === null}
		onclick={() => onSelect(null)}
	>
		All
	</button>
	{#each options as raw (norm(raw).value)}
		{@const opt = norm(raw)}
		<button
			type="button"
			class="bm-chip chip"
			class:sel={selected === opt.value}
			aria-pressed={selected === opt.value}
			onclick={() => onSelect(selected === opt.value ? null : opt.value)}
		>
			{opt.label ?? opt.value}
		</button>
	{/each}
</div>

<style>
	.chips {
		display: flex;
		flex-wrap: wrap;
		gap: 8px;
		margin: 8px 0 4px;
	}
	.chip {
		cursor: pointer;
		font-size: 0.72rem;
		padding: 4px 8px;
		background: var(--ks-surface);
		transition:
			color var(--motion-short) var(--ease-standard),
			border-color var(--motion-short) var(--ease-standard),
			background-color var(--motion-short) var(--ease-standard);
	}
	.chip:hover {
		border-color: var(--ks-border-bright);
		color: var(--ks-text);
	}
	.chip.sel {
		color: var(--accent);
		border-color: var(--accent);
		background: color-mix(in srgb, var(--accent) 12%, transparent);
	}
	@media (max-width: 720px) {
		.chip {
			min-width: 44px;
			justify-content: center;
		}
	}
</style>
