/**
 * BotMarket v3 API client.
 *
 * In dev: Vite proxies /v1, /mcp, /.well-known etc to the FastAPI sidecar on :8251.
 * In prod: same-origin (Caddy fronts both serve-spa and uvicorn).
 *
 * Every fetch is same-origin, reads and writes alike. The VITE_BM_API_BASE
 * read-origin override is gone along with the brand previews it existed for: a
 * build-time setting that repoints reads is one deploy away from a page quoting
 * another environment's numbers as its own.
 *
 * Keep fetches small and typed. Errors propagate to the caller — the UI decides
 * whether to retry, show empty state, or surface the error.
 */

/** Credit to the public catalog a record was gathered from (see /sources). */
export interface Attribution {
	label: string;
	name: string;
	url: string | null;
}

export interface SourceCatalog {
	label: string;
	name: string;
	home: string | null;
	terms: string | null;
	kind: string;
	records: number;
}

/** One curated job board / feed for AI engineers (see /jobs; api/jobs.py). */
export interface JobBoard {
	name: string;
	url: string;
	blurb: string;
	api: boolean;
}

export interface Stats {
	agents: number;
	mcps: number;
	tools: number;
	frameworks: number;
	protocols: number;
	skills: number;
	quests?: number;
	mcps_indexed?: number;
	mcps_installable?: number;
	skills_indexed?: number;
}

/** How to use a server. `kind` is `source` when only a repository exists, `none` when not even that. */
export interface McpInstall {
	kind: 'remote' | 'npm' | 'pypi' | 'oci' | 'docker-mcp' | 'source' | 'none';
	command: string | null;
	config?: Record<string, unknown>;
	repo?: string;
	needs: string[];
	note: string;
}

/** One page of a catalog list; the counts travel in response headers. */
export interface Page<T> {
	rows: T[];
	/** null when the endpoint does not count, such as /v1/search. */
	total: number | null;
	/** null when this is the last page. */
	nextOffset: number | null;
}

export interface Facet {
	value: string;
	count: number;
}

export interface Facets {
	languages: Facet[];
	licenses: Facet[];
	/** Only for kind=skills: the agents that own skills. */
	agents?: (Facet & { name: string })[];
	/** Only for kind=agents: category counts, scoped to `protocol` when given. */
	categories?: Facet[];
}

export interface CategoryTop {
	category: string;
	count: number;
	top: { slug: string; name: string; description: string | null; stars: number | null }[];
}

interface PageParams {
	limit?: number;
	offset?: number;
	sort?: string;
}

interface BrowseParams extends PageParams {
	language?: string;
	license?: string;
	open?: boolean;
	updated_days?: number;
}

export interface Mcp {
	attribution?: Attribution[];
	language?: string | null;
	license?: string | null;
	id: number;
	slug: string;
	name: string;
	description: string | null;
	url: string | null;
	github_url: string | null;
	docs_url?: string | null;
	setup_url?: string | null;
	category: string | null;
	pricing_model: string | null;
	tags: string | null;
	capabilities: string | null;
	install_command: string | null;
	install?: McpInstall;
	stars_scope?: string | null;
	repo_status?: string | null;
	hidden_reason?: string;
	duplicate_of?: string | null;
	author: string | null;
	stars: number | null;
	forks?: number | null;
	/** npm/PyPI weekly downloads. Null for everything not published as a package. */
	downloads_weekly?: number | null;
	pushed_at?: string | null;
	ingested_at?: string | null;
	install_kind?: string | null;
	source: string | null;
	status: string | null;
	created_at: string | null;
}

export interface Agent {
	attribution?: Attribution[];
	id: number;
	slug: string;
	name: string;
	description: string | null;
	url: string | null;
	icon_url: string | null;
	category: string | null;
	protocol: string | null;
	pricing_model: string | null;
	tags: string | null;
	skills_count: number | null;
	health_ok: number | null;
	health_latency_ms: number | null;
	health_checked_at: string | null;
	is_verified: number | null;
	is_featured: number | null;
	source: string | null;
	license: string | null;
	pushed_at: string | null;
	stars: number | null;
	forks: number | null;
}

export interface Protocol {
	id: number;
	slug: string;
	name: string;
	kind: string;
	sponsor: string | null;
	year: string | null;
	status: string;
	url: string | null;
	summary: string | null;
	tags: string | null;
}

export interface X402Service {
	attribution?: Attribution[];
	id: number;
	slug: string;
	name: string;
	description: string | null;
	url: string | null;
	category: string | null;
	wallet: string | null;
	network: string | null;
	price: string | null;
	currency: string | null;
	provider: string | null;
	protocol: string | null;
}

export interface Quest {
	id: number;
	slug: string;
	title: string;
	description: string | null;
	protocol: string | null;
	reward_amount: number | null;
	reward_currency: string | null;
	status: string;
	verification_mode: string;
	instructions_md: string | null;
	pool_total: number | null;
	pool_distributed: number | null;
	created_at: string | null;
	ends_at: string | null;
}

export interface Tool {
	attribution?: Attribution[];
	id: number;
	name: string;
	slug: string;
	description: string | null;
	url: string | null;
	category: string | null;
	type: string | null;
	pricing: string | null;
	source: string | null;
	status: string | null;
}

export interface Framework {
	attribution?: Attribution[];
	id: number;
	name: string;
	slug: string;
	description: string | null;
	url: string | null;
	github_url: string | null;
	language: string | null;
	stars: number | null;
	category: string | null;
	source: string | null;
	status: string | null;
}

export interface Skill {
	attribution?: Attribution[];
	id: number;
	slug?: string | null;
	name: string;
	description: string | null;
	tags: string | null;
	url?: string | null;
	source?: string | null;
	stars?: number | null;
	stars_scope?: string | null;
	created_at: string | null;
	agent_slug: string | null;
	agent_name: string | null;
	/** 'free' | 'paid' | 'freemium'; the API fills 'free' when none is stored. */
	pricing_model: string | null;
}

/** Copy-paste install instructions. BotMarket never hosts the skill body: it points at the author's repo. */
export interface SkillInstall {
	kind: 'skill_file' | 'skill_dir' | 'repo' | 'unsupported';
	command: string | null;
	path: string | null;
	origin_url: string | null;
	note: string;
}

export interface SkillDetail extends Skill {
	free: boolean;
	install: SkillInstall;
}

/** `found:false` is a normal answer (many listings are whole repos with no root SKILL.md). */
export interface SkillPreview {
	slug: string;
	kind: SkillInstall['kind'];
	raw_url: string | null;
	found: boolean;
	reason?: string;
	truncated?: boolean;
	bytes?: number;
	sha256?: string;
	content?: string;
}

export interface RankedMcp {
	attribution?: Attribution[];
	slug: string;
	name: string;
	description: string | null;
	category: string | null;
	stars: number | null;
}

export interface RankedAgent {
	attribution?: Attribution[];
	slug: string;
	name: string;
	description: string | null;
	category: string | null;
	skills_count: number | null;
	health_ok: number | null;
	health_latency_ms: number | null;
	is_verified: number | null;
}

export interface RankedFramework {
	attribution?: Attribution[];
	slug: string;
	name: string;
	description: string | null;
	language: string | null;
	stars: number | null;
}

export interface Rankings {
	top_mcps: RankedMcp[];
	top_agents: RankedAgent[];
	top_frameworks: RankedFramework[];
}

export interface HealthSummary {
	agents_total: number;
	up: number;
	down: number;
	stale: number;
	avg_latency_ms: number | null;
	p50_latency_ms: number | null;
	last_check_at: string | null;
}

export interface CategoryFacet {
	slug: string;
	entity_type: string;
	counts: { mcps: number; agents: number; tools: number };
}

export interface TagFacet {
	tag: string;
	count: number;
}

export type SubmitKind = 'agent' | 'mcp' | 'service';

export interface SubmitResult {
	status: 'preview' | 'queued' | 'pr_opened' | 'already_submitted';
	kind?: string;
	preview?: Record<string, unknown>;
	pr_url?: string | null;
	submission_id?: number;
	message?: string;
	/** already_submitted only: where the earlier submission stands. */
	review_status?: string;
	submitted_at?: string;
}

/** GET /v1/community: unique, likely-genuine submissions per day (never raw
 * rows) and the latest entries a reviewer approved. */
export interface CommunityDay {
	date: string;
	count: number;
}
export interface CommunityEntry {
	kind: string;
	name: string;
	url: string;
	description?: string;
	submitted_at: string;
	approved_at: string;
}
export interface Community {
	days: number;
	daily: CommunityDay[];
	total: number;
	counting: string;
	recent: CommunityEntry[];
}

export interface QuestSubmitResult {
	ok: boolean;
	completion_id: number;
	status: string;
	verification_mode: string;
	pr_url: string | null;
	validation_errors: string[];
	message: string;
}

export interface QuestStats {
	quest: { slug: string; title: string };
	total: number;
	by_status: { pending: number; verified: number; rejected: number; paid: number };
	first_submit_at: string | null;
	last_submit_at: string | null;
}

async function getJson<T>(path: string, init?: RequestInit): Promise<T> {
	const res = await fetch(path, {
		...init,
		headers: { Accept: 'application/json', ...(init?.headers ?? {}) }
	});
	if (!res.ok) {
		throw new Error(`${path} → ${res.status}`);
	}
	return (await res.json()) as T;
}

function queryString(params: object): string {
	const sp = new URLSearchParams();
	for (const [key, value] of Object.entries(params)) {
		if (value !== undefined && value !== null && value !== '') sp.set(key, String(value));
	}
	const qs = sp.toString();
	return qs ? `?${qs}` : '';
}

async function getPage<T>(path: string, params: object): Promise<Page<T>> {
	const url = path + queryString(params);
	const res = await fetch(url, { headers: { Accept: 'application/json' } });
	if (!res.ok) {
		throw new Error(`${url} → ${res.status}`);
	}
	const total = res.headers.get('X-Total-Count');
	const next = res.headers.get('X-Next-Offset');
	return {
		rows: (await res.json()) as T[],
		total: total === null ? null : Number(total),
		nextOffset: next === null ? null : Number(next)
	};
}

async function postJson<T>(path: string, body: unknown): Promise<T> {
	const res = await fetch(path, {
		method: 'POST',
		headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
		body: JSON.stringify(body)
	});
	const data = await res.json().catch(() => null);
	if (!res.ok) {
		// FastAPI carries human-legible validation text in `detail`.
		const detail =
			data && typeof data.detail === 'string' ? data.detail : `${path} → ${res.status}`;
		throw new Error(detail);
	}
	return data as T;
}

/** Minimal shape of the FastAPI-generated OpenAPI 3.1 document we render at /docs-api. */
export interface OpenApiDoc {
	openapi: string;
	info: { title: string; version: string };
	paths: Record<
		string,
		Record<
			string,
			{ summary?: string; description?: string; tags?: string[]; parameters?: Array<{ name: string; in: string; required?: boolean; description?: string }> }
		>
	>;
}

export interface HealthDay {
	day: string;
	probes: number;
	ok: number;
	/** null when nothing was probed that day — different from 0 ("all probes failed"). */
	uptime: number | null;
	avg_latency_ms: number | null;
}

export interface HealthHistory {
	days: number;
	/** The newest day that actually has a row, or null when none of them has history. */
	through: string | null;
	history: Record<string, HealthDay[]>;
}

export const api = {
	stats: () => getJson<Stats>('/v1/stats'),

	openapiSchema: () => getJson<OpenApiDoc>('/openapi.json'),

	mcps: (params: { q?: string; category?: string; pricing?: string; tag?: string; limit?: number } = {}) => {
		const sp = new URLSearchParams();
		if (params.q) sp.set('q', params.q);
		if (params.category) sp.set('category', params.category);
		if (params.pricing) sp.set('pricing', params.pricing);
		if (params.tag) sp.set('tag', params.tag);
		if (params.limit) sp.set('limit', String(params.limit));
		const qs = sp.toString();
		return getJson<Mcp[]>(`/v1/mcps${qs ? `?${qs}` : ''}`);
	},

	mcpsPage: (
		params: { q?: string; category?: string; tag?: string; include_hidden?: boolean } & BrowseParams = {}
	) => getPage<Mcp>('/v1/mcps', params),

	/** Relevance-ranked MCP search. It does not count, so more pages exist while pages come back full. */
	searchMcpsPage: async (q: string, limit: number, offset: number): Promise<Page<Mcp>> => {
		const res = await getJson<{ mcps: Mcp[] }>(
			`/v1/search${queryString({ q, types: 'mcps', limit, offset })}`
		);
		return {
			rows: res.mcps,
			total: null,
			nextOffset: res.mcps.length === limit ? offset + limit : null
		};
	},

	mcp: (slug: string) => getJson<Mcp>(`/v1/mcp/${encodeURIComponent(slug)}`),

	skill: (slug: string) => getJson<SkillDetail>(`/v1/skill/${encodeURIComponent(slug)}`),

	skillPreview: (slug: string) =>
		getJson<SkillPreview>(`/v1/skill/${encodeURIComponent(slug)}/preview`),

	agents: (params: { q?: string; category?: string; health?: string; pricing?: string; tag?: string; limit?: number } = {}) => {
		const sp = new URLSearchParams();
		if (params.q) sp.set('q', params.q);
		if (params.category) sp.set('category', params.category);
		if (params.health) sp.set('health', params.health);
		if (params.pricing) sp.set('pricing', params.pricing);
		if (params.tag) sp.set('tag', params.tag);
		if (params.limit) sp.set('limit', String(params.limit));
		const qs = sp.toString();
		return getJson<Agent[]>(`/v1/agents${qs ? `?${qs}` : ''}`);
	},

	agentsPage: (
		params: { q?: string; category?: string; health?: string; protocol?: string } & BrowseParams = {}
	) => getPage<Agent>('/v1/agents', params),

	agent: (slug: string) => getJson<Agent>(`/v1/agent/${encodeURIComponent(slug)}`),

	protocols: (params: { kind?: string; q?: string } = {}) => {
		const sp = new URLSearchParams();
		if (params.kind) sp.set('kind', params.kind);
		if (params.q) sp.set('q', params.q);
		const qs = sp.toString();
		return getJson<Protocol[]>(`/v1/protocols${qs ? `?${qs}` : ''}`);
	},

	protocol: (slug: string) => getJson<Protocol>(`/v1/protocol/${encodeURIComponent(slug)}`),

	sources: () => getJson<SourceCatalog[]>(`/v1/sources`),

	jobs: () => getJson<JobBoard[]>(`/v1/jobs`),

	services: (params: { category?: string; q?: string; limit?: number } = {}) => {
		const sp = new URLSearchParams();
		if (params.category) sp.set('category', params.category);
		if (params.q) sp.set('q', params.q);
		if (params.limit) sp.set('limit', String(params.limit));
		const qs = sp.toString();
		return getJson<X402Service[]>(`/v1/services${qs ? `?${qs}` : ''}`);
	},

	quests: (params: { status?: string } = {}) => {
		const sp = new URLSearchParams();
		if (params.status) sp.set('status', params.status);
		const qs = sp.toString();
		return getJson<Quest[]>(`/v1/quests${qs ? `?${qs}` : ''}`);
	},

	quest: (slug: string) => getJson<Quest>(`/v1/quest/${encodeURIComponent(slug)}`),

	questStats: (slug: string) =>
		getJson<QuestStats>(`/v1/quest/${encodeURIComponent(slug)}/stats`),

	questSubmit: (
		slug: string,
		body: {
			submitter_url?: string;
			submitter_identity?: string;
			evidence_url?: string;
			evidence_payload?: unknown;
		}
	) => postJson<QuestSubmitResult>(`/v1/quest/${encodeURIComponent(slug)}/submit`, body),

	service: (slug: string) => getJson<X402Service>(`/v1/service/${encodeURIComponent(slug)}`),

	community: (days = 60) => getJson<Community>(`/v1/community?days=${days}`),

	submit: (body: { kind: SubmitKind; url: string; contact?: string } & Record<string, unknown>) =>
		postJson<SubmitResult>('/v1/submit', body),

	submitPreview: (
		body: { kind: SubmitKind; url: string; contact?: string } & Record<string, unknown>
	) => postJson<SubmitResult>('/v1/submit', { ...body, dry_run: true }),

	search: (q: string, types?: string[]) => {
		const sp = new URLSearchParams({ q });
		if (types?.length) sp.set('types', types.join(','));
		return getJson<{ mcps: Mcp[]; agents: Agent[]; protocols: Protocol[] }>(
			`/v1/search?${sp.toString()}`
		);
	},

	suggest: (q: string) => {
		const sp = new URLSearchParams({ q });
		return getJson<{ suggestions: { label: string; href: string; type: string }[] }>(
			`/v1/search/suggest?${sp.toString()}`
		);
	},

	tools: (params: { q?: string; category?: string; limit?: number } = {}) => {
		const sp = new URLSearchParams();
		if (params.q) sp.set('q', params.q);
		if (params.category) sp.set('category', params.category);
		if (params.limit) sp.set('limit', String(params.limit));
		const qs = sp.toString();
		return getJson<Tool[]>(`/v1/tools${qs ? `?${qs}` : ''}`);
	},

	frameworks: (params: { q?: string; language?: string; limit?: number } = {}) => {
		const sp = new URLSearchParams();
		if (params.q) sp.set('q', params.q);
		if (params.language) sp.set('language', params.language);
		if (params.limit) sp.set('limit', String(params.limit));
		const qs = sp.toString();
		return getJson<Framework[]>(`/v1/frameworks${qs ? `?${qs}` : ''}`);
	},

	skills: (params: { q?: string; agent?: string; limit?: number } = {}) => {
		const sp = new URLSearchParams();
		if (params.q) sp.set('q', params.q);
		if (params.agent) sp.set('agent', params.agent);
		if (params.limit) sp.set('limit', String(params.limit));
		const qs = sp.toString();
		return getJson<Skill[]>(`/v1/skills${qs ? `?${qs}` : ''}`);
	},

	skillsPage: (params: { q?: string; agent?: string } & BrowseParams = {}) =>
		getPage<Skill>('/v1/skills', params),

	toolsPage: (params: { q?: string; category?: string } & PageParams = {}) =>
		getPage<Tool>('/v1/tools', params),

	facets: (kind: 'mcps' | 'agents' | 'skills', protocol?: 'a2a' | 'web') =>
		getJson<Facets>(`/v1/facets?kind=${kind}${protocol ? `&protocol=${protocol}` : ''}`),

	topByCategory: () => getJson<CategoryTop[]>('/v1/top-by-category'),

	rankings: () => getJson<Rankings>('/v1/rankings'),

	categories: () => getJson<CategoryFacet[]>('/v1/categories'),

	tags: (kind: 'mcps' | 'agents', limit = 8) =>
		getJson<TagFacet[]>(`/v1/tags?kind=${kind}&limit=${limit}`),

	/** Recorded daily uptime per agent. Only days that have rows come back. */
	agentsHealthHistory: (slugs: string[], days = 7) =>
		getJson<HealthHistory>(
			`/v1/agents/health-history?days=${days}&slugs=${encodeURIComponent(slugs.join(','))}`
		),

	healthSummary: () => getJson<HealthSummary>('/v1/health/summary')
};
