/**
 * Shared derivation of FilterChips options from /v1/categories facets.
 *
 * Every listing page (/mcps, /agents, /tools) renders the same source:
 * facets come pre-sorted by total count DESC from the backend; we keep the
 * per-kind ordering, drop kinds with zero rows, and cap the visible chips.
 * Categories past the cap stay reachable via the search box.
 */
import type { CategoryFacet } from './api';

export type FacetKind = 'mcps' | 'agents' | 'tools';

/** Max visible category chips; the rest are reachable via search. */
export const MAX_CATEGORY_CHIPS = 10;

export function categoryChips(
	facets: CategoryFacet[],
	kind: FacetKind
): { value: string; label: string }[] {
	return facets
		.filter((f) => f.counts[kind] > 0)
		.sort((a, b) => b.counts[kind] - a.counts[kind])
		.slice(0, MAX_CATEGORY_CHIPS)
		.map((f) => ({ value: f.slug, label: `${f.slug} (${f.counts[kind]})` }));
}
