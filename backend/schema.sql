-- BotMarket catalog schema (structure only, no rows).
-- Dumped from the production database; apply with: sqlite3 "$BOTMARKET_DB" < backend/schema.sql

CREATE TABLE IF NOT EXISTS agents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            slug TEXT UNIQUE NOT NULL,
            description TEXT,
            url TEXT,
            icon_url TEXT,
            category TEXT DEFAULT 'general',
            protocol TEXT DEFAULT 'a2a',
            version TEXT,
            provider_name TEXT,
            provider_url TEXT,
            agent_card TEXT,
            skills_count INTEGER DEFAULT 0,
            health_ok INTEGER DEFAULT 0,
            health_latency_ms INTEGER,
            health_checked_at TEXT,
            uptime_pct REAL DEFAULT 0,
            is_featured INTEGER DEFAULT 0,
            is_verified INTEGER DEFAULT 0,
            status TEXT DEFAULT 'active',
            source TEXT,
            registered_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now'))
        , consecutive_failures INTEGER DEFAULT 0, source_url TEXT, sources TEXT, canonical_key TEXT, ingested_at TEXT, pricing_model TEXT, tags TEXT, license TEXT, language TEXT, forks INTEGER, downloads_weekly INTEGER, pushed_at TEXT, is_open INTEGER);

CREATE TABLE IF NOT EXISTS mcp_servers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            slug TEXT UNIQUE NOT NULL,
            description TEXT,
            url TEXT,
            github_url TEXT,
            category TEXT DEFAULT 'general',
            capabilities TEXT,
            install_command TEXT,
            author TEXT,
            stars INTEGER DEFAULT 0,
            source TEXT,
            status TEXT DEFAULT 'active',
            created_at TEXT DEFAULT (datetime('now'))
        , compatible_clients TEXT, source_url TEXT, sources TEXT, canonical_key TEXT, ingested_at TEXT, pricing_model TEXT, tags TEXT, license TEXT, language TEXT, forks INTEGER, downloads_weekly INTEGER, pushed_at TEXT, is_open INTEGER, docs_url TEXT, setup_url TEXT, listed INTEGER DEFAULT 1, hidden_reason TEXT, duplicate_of TEXT, rank_stars INTEGER, stars_scope TEXT, name_key TEXT, raw_name TEXT, install_kind TEXT, install_needs TEXT, repo_status TEXT, repo_checked_at TEXT);

CREATE TABLE IF NOT EXISTS tools (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            slug TEXT UNIQUE NOT NULL,
            description TEXT,
            url TEXT,
            category TEXT DEFAULT 'general',
            type TEXT DEFAULT 'api',
            pricing TEXT,
            source TEXT,
            status TEXT DEFAULT 'active',
            created_at TEXT DEFAULT (datetime('now'))
        , source_url TEXT, sources TEXT, canonical_key TEXT, ingested_at TEXT);

CREATE TABLE IF NOT EXISTS frameworks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            slug TEXT UNIQUE NOT NULL,
            description TEXT,
            url TEXT,
            github_url TEXT,
            language TEXT,
            stars INTEGER DEFAULT 0,
            category TEXT DEFAULT 'framework',
            source TEXT,
            status TEXT DEFAULT 'active',
            created_at TEXT DEFAULT (datetime('now'))
        , source_url TEXT, sources TEXT, canonical_key TEXT, ingested_at TEXT);

CREATE TABLE IF NOT EXISTS skills (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            agent_id INTEGER REFERENCES agents(id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            description TEXT,
            tags TEXT,
            created_at TEXT DEFAULT (datetime('now'))
        , slug TEXT, url TEXT, source TEXT, source_url TEXT, stars INTEGER, canonical_key TEXT, license TEXT, language TEXT, forks INTEGER, downloads_weekly INTEGER, pushed_at TEXT, is_open INTEGER, listed INTEGER DEFAULT 1, hidden_reason TEXT, duplicate_of TEXT, rank_stars INTEGER, stars_scope TEXT, name_key TEXT, repo_status TEXT, repo_checked_at TEXT);

CREATE TABLE IF NOT EXISTS categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            slug TEXT UNIQUE NOT NULL,
            icon TEXT,
            description TEXT,
            entity_type TEXT DEFAULT 'all'
        );

CREATE TABLE IF NOT EXISTS registries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            url TEXT,
            type TEXT,
            description TEXT,
            listings_count INTEGER DEFAULT 0,
            can_submit INTEGER DEFAULT 0,
            can_scrape INTEGER DEFAULT 0,
            last_scraped TEXT,
            status TEXT DEFAULT 'active'
        );

CREATE TABLE IF NOT EXISTS x402_services (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    slug TEXT UNIQUE NOT NULL,
    description TEXT,
    url TEXT,
    category TEXT DEFAULT 'general',
    wallet TEXT,
    network TEXT DEFAULT 'eip155:8453',
    price TEXT,
    currency TEXT DEFAULT 'USDC',
    icon_url TEXT,
    provider TEXT,
    status TEXT DEFAULT 'active',
    created_at TEXT
, protocol TEXT DEFAULT 'x402', source TEXT, source_url TEXT, sources TEXT, ingested_at TEXT, calls_30d INTEGER);

CREATE TABLE IF NOT EXISTS protocols (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            slug TEXT UNIQUE NOT NULL,
            name TEXT NOT NULL,
            kind TEXT,           -- payments, agents, context, discovery, identity
            sponsor TEXT,
            year TEXT,
            status TEXT,         -- active, draft, deprecated
            url TEXT,
            summary TEXT,
            tags TEXT,
            created_at TEXT DEFAULT (datetime('now'))
        );

CREATE TABLE IF NOT EXISTS quests (
  id INTEGER PRIMARY KEY,
  slug TEXT UNIQUE NOT NULL,
  title TEXT NOT NULL,
  description TEXT,
  protocol TEXT,
  reward_amount NUMERIC,
  reward_currency TEXT DEFAULT 'USDC',
  status TEXT DEFAULT 'active',           -- active | paused | ended
  verification_mode TEXT DEFAULT 'manual', -- manual | auto | hybrid
  instructions_md TEXT,
  acceptance_criteria TEXT,                -- JSON
  pool_total NUMERIC,
  pool_distributed NUMERIC DEFAULT 0,
  created_at TEXT DEFAULT (datetime('now')),
  ends_at TEXT
);

CREATE TABLE IF NOT EXISTS quest_completions (
  id INTEGER PRIMARY KEY,
  quest_id INTEGER REFERENCES quests(id) ON DELETE CASCADE,
  submitter_identity TEXT,
  submitter_url TEXT,
  evidence_url TEXT,
  evidence_payload TEXT,                   -- JSON
  status TEXT DEFAULT 'pending',           -- pending | verified | rejected | paid
  reviewer_notes TEXT,
  payout_tx TEXT,
  ip_address TEXT,                         -- for rate-limit dedup
  created_at TEXT DEFAULT (datetime('now')),
  reviewed_at TEXT
);

CREATE TABLE IF NOT EXISTS newsletter_subscribers (
  id INTEGER PRIMARY KEY,
  email TEXT UNIQUE NOT NULL COLLATE NOCASE,
  source TEXT,                              -- ceiba.to | botmarket.bot | manual | ...
  status TEXT NOT NULL DEFAULT 'active',    -- active | unsubscribed | bounced
  ip_address TEXT,
  user_agent TEXT,
  confirmed_at TEXT,                        -- null = unconfirmed (double-opt-in support)
  confirm_token TEXT,                       -- single-use, for future confirm flow
  unsubscribe_token TEXT,                   -- single-use, for one-click unsub
  last_sent_at TEXT,                        -- when the last digest was delivered
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS agent_health_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_slug TEXT NOT NULL,
    ok INTEGER NOT NULL,
    latency_ms INTEGER,
    checked_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS submissions(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, url TEXT NOT NULL, payload_json TEXT, status TEXT NOT NULL DEFAULT 'pending_review', contact TEXT, ip_address TEXT, created_at TEXT DEFAULT (datetime('now')));

CREATE TABLE IF NOT EXISTS agent_health_daily (
    agent_slug TEXT NOT NULL,
    day TEXT NOT NULL,
    probes INTEGER NOT NULL,
    ok INTEGER NOT NULL,
    avg_latency_ms INTEGER,
    min_latency_ms INTEGER,
    max_latency_ms INTEGER,
    first_checked_at TEXT,
    last_checked_at TEXT,
    PRIMARY KEY (agent_slug, day)
);

CREATE INDEX IF NOT EXISTS idx_agents_slug ON agents(slug);

CREATE INDEX IF NOT EXISTS idx_agents_category ON agents(category);

CREATE INDEX IF NOT EXISTS idx_agents_health ON agents(health_ok);

CREATE INDEX IF NOT EXISTS idx_mcps_slug ON mcp_servers(slug);

CREATE INDEX IF NOT EXISTS idx_skills_agent ON skills(agent_id);

CREATE INDEX IF NOT EXISTS idx_x402_slug ON x402_services(slug);

CREATE INDEX IF NOT EXISTS idx_x402_category ON x402_services(category);

CREATE INDEX IF NOT EXISTS idx_protocols_kind ON protocols(kind);

CREATE INDEX IF NOT EXISTS idx_protocols_slug ON protocols(slug);

CREATE INDEX IF NOT EXISTS quests_status_idx ON quests(status);

CREATE INDEX IF NOT EXISTS quests_protocol_idx ON quests(protocol);

CREATE INDEX IF NOT EXISTS quest_completions_quest_idx ON quest_completions(quest_id);

CREATE INDEX IF NOT EXISTS quest_completions_status_idx ON quest_completions(status);

CREATE INDEX IF NOT EXISTS newsletter_subscribers_status_idx
  ON newsletter_subscribers(status);

CREATE INDEX IF NOT EXISTS newsletter_subscribers_source_idx
  ON newsletter_subscribers(source);

CREATE INDEX IF NOT EXISTS idx_mcp_canonical ON mcp_servers(canonical_key);

CREATE INDEX IF NOT EXISTS idx_skills_canonical ON skills(canonical_key);

CREATE INDEX IF NOT EXISTS idx_tools_canonical ON tools(canonical_key);

CREATE INDEX IF NOT EXISTS idx_frameworks_canonical ON frameworks(canonical_key);

CREATE INDEX IF NOT EXISTS idx_agents_canonical ON agents(canonical_key);

CREATE UNIQUE INDEX IF NOT EXISTS idx_skills_slug ON skills(slug);

CREATE INDEX IF NOT EXISTS idx_mcp_servers_category ON mcp_servers(category);

CREATE INDEX IF NOT EXISTS idx_mcp_servers_pricing ON mcp_servers(pricing_model);

CREATE INDEX IF NOT EXISTS idx_mcp_listed_rank ON mcp_servers(status, listed, COALESCE(rank_stars, stars) DESC, name, id);

CREATE INDEX IF NOT EXISTS idx_skills_listed_rank ON skills(listed, COALESCE(rank_stars, stars) DESC, name, id);

CREATE VIRTUAL TABLE IF NOT EXISTS protocols_fts USING fts5(  name, summary, tags, slug,  content='protocols',  content_rowid='id',  tokenize='porter unicode61')
/* protocols_fts(name,summary,tags,slug) */;

CREATE TRIGGER IF NOT EXISTS protocols_fts_ai
                    AFTER INSERT ON protocols BEGIN
                        INSERT INTO protocols_fts(rowid, name, summary, tags, slug)
                        VALUES (new.id, new.name, new.summary, new.tags, new.slug);
                    END;

CREATE TRIGGER IF NOT EXISTS protocols_fts_ad
                    AFTER DELETE ON protocols BEGIN
                        INSERT INTO protocols_fts(protocols_fts, rowid, name, summary, tags, slug)
                        VALUES ('delete', old.id, old.name, old.summary, old.tags, old.slug);
                    END;

CREATE TRIGGER IF NOT EXISTS protocols_fts_au
                    AFTER UPDATE ON protocols BEGIN
                        INSERT INTO protocols_fts(protocols_fts, rowid, name, summary, tags, slug)
                        VALUES ('delete', old.id, old.name, old.summary, old.tags, old.slug);
                        INSERT INTO protocols_fts(rowid, name, summary, tags, slug)
                        VALUES (new.id, new.name, new.summary, new.tags, new.slug);
                    END;

CREATE VIRTUAL TABLE IF NOT EXISTS tools_fts USING fts5(  name, description, category,  content='tools',  content_rowid='id',  tokenize='porter unicode61')
/* tools_fts(name,description,category) */;

CREATE TRIGGER IF NOT EXISTS tools_fts_ai
                    AFTER INSERT ON tools BEGIN
                        INSERT INTO tools_fts(rowid, name, description, category)
                        VALUES (new.id, new.name, new.description, new.category);
                    END;

CREATE TRIGGER IF NOT EXISTS tools_fts_ad
                    AFTER DELETE ON tools BEGIN
                        INSERT INTO tools_fts(tools_fts, rowid, name, description, category)
                        VALUES ('delete', old.id, old.name, old.description, old.category);
                    END;

CREATE TRIGGER IF NOT EXISTS tools_fts_au
                    AFTER UPDATE ON tools BEGIN
                        INSERT INTO tools_fts(tools_fts, rowid, name, description, category)
                        VALUES ('delete', old.id, old.name, old.description, old.category);
                        INSERT INTO tools_fts(rowid, name, description, category)
                        VALUES (new.id, new.name, new.description, new.category);
                    END;

CREATE VIRTUAL TABLE IF NOT EXISTS mcp_servers_fts USING fts5(  name, description, category, tags,  content='mcp_servers',  content_rowid='id',  tokenize='porter unicode61')
/* mcp_servers_fts(name,description,category,tags) */;

CREATE TRIGGER IF NOT EXISTS mcp_servers_fts_ai
                    AFTER INSERT ON mcp_servers BEGIN
                        INSERT INTO mcp_servers_fts(rowid, name, description, category, tags)
                        VALUES (new.id, new.name, new.description, new.category, new.tags);
                    END;

CREATE TRIGGER IF NOT EXISTS mcp_servers_fts_ad
                    AFTER DELETE ON mcp_servers BEGIN
                        INSERT INTO mcp_servers_fts(mcp_servers_fts, rowid, name, description, category, tags)
                        VALUES ('delete', old.id, old.name, old.description, old.category, old.tags);
                    END;

CREATE VIRTUAL TABLE IF NOT EXISTS agents_fts USING fts5(  name, description, category, tags,  content='agents',  content_rowid='id',  tokenize='porter unicode61')
/* agents_fts(name,description,category,tags) */;

CREATE TRIGGER IF NOT EXISTS agents_fts_ai
                    AFTER INSERT ON agents BEGIN
                        INSERT INTO agents_fts(rowid, name, description, category, tags)
                        VALUES (new.id, new.name, new.description, new.category, new.tags);
                    END;

CREATE TRIGGER IF NOT EXISTS agents_fts_ad
                    AFTER DELETE ON agents BEGIN
                        INSERT INTO agents_fts(agents_fts, rowid, name, description, category, tags)
                        VALUES ('delete', old.id, old.name, old.description, old.category, old.tags);
                    END;

CREATE TRIGGER IF NOT EXISTS agents_fts_au
                    AFTER UPDATE ON agents BEGIN
                        INSERT INTO agents_fts(agents_fts, rowid, name, description, category, tags)
                        VALUES ('delete', old.id, old.name, old.description, old.category, old.tags);
                        INSERT INTO agents_fts(rowid, name, description, category, tags)
                        VALUES (new.id, new.name, new.description, new.category, new.tags);
                    END;

CREATE VIRTUAL TABLE IF NOT EXISTS skills_fts USING fts5(  name, description, tags,  content='skills',  content_rowid='id',  tokenize='porter unicode61')
/* skills_fts(name,description,tags) */;

CREATE TRIGGER IF NOT EXISTS skills_fts_ai
                    AFTER INSERT ON skills BEGIN
                        INSERT INTO skills_fts(rowid, name, description, tags)
                        VALUES (new.id, new.name, new.description, new.tags);
                    END;

CREATE TRIGGER IF NOT EXISTS skills_fts_ad
                    AFTER DELETE ON skills BEGIN
                        INSERT INTO skills_fts(skills_fts, rowid, name, description, tags)
                        VALUES ('delete', old.id, old.name, old.description, old.tags);
                    END;

CREATE TRIGGER IF NOT EXISTS skills_fts_au
                    AFTER UPDATE ON skills BEGIN
                        INSERT INTO skills_fts(skills_fts, rowid, name, description, tags)
                        VALUES ('delete', old.id, old.name, old.description, old.tags);
                        INSERT INTO skills_fts(rowid, name, description, tags)
                        VALUES (new.id, new.name, new.description, new.tags);
                    END;

CREATE TRIGGER IF NOT EXISTS mcp_servers_fts_au
AFTER UPDATE OF name, description, category, tags ON mcp_servers BEGIN
    INSERT INTO mcp_servers_fts(mcp_servers_fts, rowid, name, description, category, tags)
    VALUES ('delete', old.id, old.name, old.description, old.category, old.tags);
    INSERT INTO mcp_servers_fts(rowid, name, description, category, tags)
    VALUES (new.id, new.name, new.description, new.category, new.tags);
END;
