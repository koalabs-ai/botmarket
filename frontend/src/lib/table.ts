/** The shape of the shared ranked table and the shared detail stats panel.
 *
 * Types live here, not in the components: a Svelte instance script cannot
 * export a type, and both the table and every page that fills it need these.
 *
 * koa-design: 2026.11.14
 */

export type Align = 'num' | 'text';

export interface Col {
	/** Key into a row's `cells`. */
	key: string;
	label: string;
	/** Numeric columns are right-aligned with tabular figures, heads included. */
	align?: Align;
	/** Hidden below 1100 px — a figure worth having, not worth a scrollbar. */
	wide?: boolean;
	/** Passed to the API's sort when the head is pressed. */
	sort?: string;
	title?: string;
}

export interface Cell {
	/** What is printed. `null` is an absence and prints an em dash, never 0. */
	text: string | null;
	title?: string;
	/** A chip renders as a label chip; an href renders as a link. */
	chip?: boolean;
	href?: string;
	/** A small qualifier printed after the figure, e.g. "repo". */
	note?: string;
	tone?: 'ok' | 'warn' | 'danger' | 'accent' | 'muted';
}

export interface Row {
	id: string;
	href: string;
	name: string;
	/** The author, owner or agent — the second line of the name cell. */
	sub?: string | null;
	cells: Record<string, Cell | null>;
	/** The figures that ride under the name at 390 px. One entry per fact: the
	 *  table draws a hairline between them, never a middle dot (Floor 10). */
	meta?: string[];
	/** The right-hand tap target: the install kind, the status, the action. */
	badge?: { text: string; href?: string; title?: string; ready?: boolean } | null;
}

/** attribution[0] as a table cell: the catalog a record was gathered from. */
export function sourceCell(
	attribution: { name: string; url: string | null }[] | undefined
): Cell | null {
	const first = attribution?.[0];
	if (!first) return null;
	return {
		text: first.name,
		href: first.url ?? undefined,
		title: attribution.length > 1 ? `also in ${attribution.length - 1} more catalog(s)` : undefined
	};
}

export interface Stat {
	label: string;
	/** `null` prints an em dash; `undefined` drops the cell entirely. */
	value: string | number | null | undefined;
	/** A qualifier under the figure: "of the parent repo", "last 7 days". */
	note?: string | null;
	title?: string;
}
