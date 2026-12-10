/** Formatting for the market language: tabular figures, honest blanks.
 *
 * NONE is what a cell prints when we have not got the number. It is a word and
 * not a dash on purpose: 0 forks is a fact, "no forks figure recorded" is an
 * absence, a table that prints 0 for both is lying in the quietest possible
 * way, and a bare dash only says so to a reader who already knows the
 * convention.
 *
 * koa-design: 2026.11.14
 */

/** 210,565 — grouped, never abbreviated: the exact figure is the product. */
/** What a cell prints when the figure is not recorded. */
export const NONE = 'no data';

export function num(n: number | null | undefined): string {
	return n === null || n === undefined ? NONE : n.toLocaleString('en-US');
}

/** 12.4k for a tight column where the magnitude is what is being compared. */
export function compact(n: number | null | undefined): string {
	if (n === null || n === undefined) return NONE;
	if (n < 1000) return String(n);
	if (n < 1_000_000) return `${(n / 1000).toFixed(n < 10_000 ? 1 : 0)}k`;
	return `${(n / 1_000_000).toFixed(1)}M`;
}

/** "3d ago" — relative, with the ISO date kept for the title attribute. */
export function ago(iso: string | null | undefined): string {
	if (!iso) return NONE;
	const then = Date.parse(iso.includes('T') || iso.includes(' ') ? iso.replace(' ', 'T') : iso);
	if (Number.isNaN(then)) return NONE;
	const mins = Math.round((Date.now() - then) / 60000);
	if (mins < 60) return `${Math.max(mins, 0)}m ago`;
	const hours = Math.round(mins / 60);
	if (hours < 24) return `${hours}h ago`;
	const days = Math.round(hours / 24);
	if (days < 31) return `${days}d ago`;
	const months = Math.round(days / 30.4);
	if (months < 24) return `${months}mo ago`;
	return `${Math.round(months / 12)}y ago`;
}

/** 15 Oct 2026 — for a date we are naming, not ranking by. */
export function day(iso: string | null | undefined): string {
	if (!iso) return NONE;
	const d = new Date(iso.includes('T') ? iso : `${iso}T00:00:00Z`);
	return Number.isNaN(d.getTime())
		? NONE
		: d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });
}

/** The install kind, only when there is actually a command to run. */
export function installKind(kind: string | null | undefined): string | null {
	return kind && kind !== 'source' && kind !== 'none' ? kind : null;
}

/** Two letters off the name: a mark for the row, with no network request. */
export function monogram(name: string): string {
	const words = name.replace(/[^\p{L}\p{N} ]/gu, ' ').trim().split(/\s+/);
	if (words.length >= 2) return (words[0][0] + words[1][0]).toUpperCase();
	return (words[0] ?? '?').slice(0, 2).toUpperCase();
}
