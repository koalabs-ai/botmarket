/** Browse filters shared by /mcps, /agents and /skills: URL state and API params. */

export interface BrowseFilters {
	language: string | null;
	license: string | null;
	open: boolean;
	updatedDays: number | null;
	sort: string | null;
}

export const NO_FILTERS: BrowseFilters = {
	language: null,
	license: null,
	open: false,
	updatedDays: null,
	sort: null
};

/** `sorts` is what this page offers: a hand-edited ?sort= must not become an API error. */
export function readFilters(sp: URLSearchParams, sorts: { value: string }[]): BrowseFilters {
	const days = Number(sp.get('updated_days'));
	const sort = sp.get('sort');
	return {
		language: sp.get('language'),
		license: sp.get('license'),
		open: sp.get('open') === 'true',
		updatedDays: Number.isInteger(days) && days > 0 ? days : null,
		sort: sorts.some((s) => s.value === sort) ? sort : null
	};
}

export function writeFilters(sp: URLSearchParams, f: BrowseFilters): void {
	const set = (key: string, value: string | null) => {
		if (value) sp.set(key, value);
		else sp.delete(key);
	};
	set('language', f.language);
	set('license', f.license);
	set('open', f.open ? 'true' : null);
	set('updated_days', f.updatedDays ? String(f.updatedDays) : null);
	set('sort', f.sort);
}

/** True when a filter (not just the sort) narrows the list. */
export function isFiltering(f: BrowseFilters): boolean {
	return Boolean(f.language || f.license || f.open || f.updatedDays);
}

export function filterParams(f: BrowseFilters) {
	return {
		language: f.language ?? undefined,
		license: f.license ?? undefined,
		open: f.open || undefined,
		updated_days: f.updatedDays ?? undefined,
		sort: f.sort ?? undefined
	};
}
