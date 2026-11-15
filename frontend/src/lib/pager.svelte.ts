/**
 * Paged list state for the catalog pages: first page, "load more", stale-response guard.
 *
 * A filter change while a request is in flight must not let the older response win, and
 * rows can shift between pages when the catalog changes, so appended rows are de-duplicated
 * (a repeated key would also crash a keyed {#each}).
 */
import type { Page } from './api';

export function createPager<T>(
	fetchPage: (offset: number) => Promise<Page<T>>,
	keyOf: (row: T) => string | number
) {
	let rows = $state<T[]>([]);
	let total = $state<number | null>(null);
	let nextOffset = $state<number | null>(null);
	let loading = $state(true);
	let loadingMore = $state(false);
	let error = $state(false);
	let moreError = $state(false);
	let generation = 0;

	async function reload() {
		const mine = ++generation;
		loading = true;
		loadingMore = false;
		error = false;
		moreError = false;
		try {
			const page = await fetchPage(0);
			if (mine !== generation) return;
			rows = page.rows;
			total = page.total;
			nextOffset = page.nextOffset;
		} catch {
			if (mine !== generation) return;
			rows = [];
			total = null;
			nextOffset = null;
			error = true;
		} finally {
			if (mine === generation) loading = false;
		}
	}

	async function more() {
		if (nextOffset === null || loadingMore) return;
		const mine = generation;
		loadingMore = true;
		moreError = false;
		try {
			const page = await fetchPage(nextOffset);
			if (mine !== generation) return;
			const seen = new Set(rows.map(keyOf));
			rows = [...rows, ...page.rows.filter((r) => !seen.has(keyOf(r)))];
			total = page.total;
			nextOffset = page.nextOffset;
		} catch {
			// Keep what is on screen; the button stays so the visitor can retry.
			if (mine === generation) moreError = true;
		} finally {
			if (mine === generation) loadingMore = false;
		}
	}

	return {
		get rows() {
			return rows;
		},
		get total() {
			return total;
		},
		get hasMore() {
			return nextOffset !== null;
		},
		get loading() {
			return loading;
		},
		get loadingMore() {
			return loadingMore;
		},
		get error() {
			return error;
		},
		get moreError() {
			return moreError;
		},
		reload,
		more
	};
}
