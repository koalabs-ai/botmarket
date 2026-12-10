"""Catalog quality: what a row really is, whether we show it, and how to install it.

The scrapers keep what their sources say. This module holds the judgement on top of that, so
nothing is deleted and a wrong call can be undone by changing a rule and re-running
``api.scripts.quality_pass`` (it runs at the end of every weekly ingest).

Columns (see :func:`ensure_schema`):

listed         1 = shown by default. Rows with 0 stay reachable by slug and with include_hidden.
hidden_reason  Why listed = 0: no-link, duplicate, template-clone, no-description, repo-gone, fork,
               not-a-server, agent-capability.
duplicate_of   Slug of the row a duplicate points at.
rank_stars     What ranking uses. Parent-repo stars are divided among the rows of that repo.
stars_scope    What `stars` measures: repo, repo-shared, listing, likes, unverified.
name_key       Normalised name ("Postgres MCP Server" -> "postgres") for search and dedupe.
raw_name       The scraped name, kept when we correct it.
install_kind   remote-http, remote-sse, npm, pypi, oci, docker-mcp, source (or NULL).
install_needs  JSON list of values the user must supply (env vars, headers, arguments).
repo_status    From GitHub (api.scripts.github_backfill): ok, archived, fork, gone.
"""

from __future__ import annotations

import json
import re
import shlex
from collections import Counter, defaultdict
from typing import Any, Iterable, Optional
from urllib.parse import urlsplit

# Sites that list servers. A link to one of these is not a way to get the server.
DIRECTORY_HOSTS = {
    "mcp.so", "glama.ai", "smithery.ai", "pulsemcp.com", "mcpservers.org", "mcp.run",
    "cursor.directory", "mcpmarket.com", "lobehub.com", "apify.com",
}
# Their star figures describe something else (mcp.so: documented in ingest/mcpso.py).
UNVERIFIED_STAR_SOURCES = {"mcp.so"}

_NAME_NOISE = {"mcp", "server", "servers", "model", "context", "protocol", "the"}
TEMPLATE_MIN_ROWS = 20
TEMPLATE_MAX_STARS = 5

SELF_SLUG = "botmarket"
SELF_URL = "https://botmarket.bot/mcp"

_COLUMNS = {
    "mcp_servers": {
        "listed": "INTEGER DEFAULT 1",
        "hidden_reason": "TEXT",
        "duplicate_of": "TEXT",
        "rank_stars": "INTEGER",
        "stars_scope": "TEXT",
        "name_key": "TEXT",
        "raw_name": "TEXT",
        "install_kind": "TEXT",
        "install_needs": "TEXT",
        "repo_status": "TEXT",
        "repo_checked_at": "TEXT",
        "forks": "INTEGER",
    },
    "skills": {
        "listed": "INTEGER DEFAULT 1",
        "hidden_reason": "TEXT",
        "duplicate_of": "TEXT",
        "rank_stars": "INTEGER",
        "stars_scope": "TEXT",
        "name_key": "TEXT",
        "repo_status": "TEXT",
        "repo_checked_at": "TEXT",
        "forks": "INTEGER",
    },
}
_INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_mcp_listed_rank ON mcp_servers"
    "(status, listed, COALESCE(rank_stars, stars) DESC, name, id)",
    "CREATE INDEX IF NOT EXISTS idx_skills_listed_rank ON skills"
    "(listed, COALESCE(rank_stars, stars) DESC, name, id)",
)


def ensure_schema(db: Any) -> None:
    """Add the quality columns. Idempotent, and safe to call at every API start."""
    for table, cols in _COLUMNS.items():
        have = {r[1] for r in db.execute(f"PRAGMA table_info({table})")}
        if not have:
            continue
        for col, decl in cols.items():
            if col not in have:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
    # Serves the default list without sorting: on 135k rows, first page 193 ms -> 1 ms.
    db.execute("DROP INDEX IF EXISTS idx_mcp_browse_stars")
    for sql in _INDEXES:
        db.execute(sql)
    db.commit()


# ---------------------------------------------------------------------------
# Names
# ---------------------------------------------------------------------------

def name_key(name: Optional[str]) -> str:
    """Lowercase words of a name without the words every MCP has."""
    words = re.findall(r"[^\W_]+", (name or "").lower())
    return " ".join(w for w in words if w not in _NAME_NOISE)


def _slug_words(slug: str, author: Optional[str]) -> list[str]:
    base = re.sub(r"^mcpso-", "", slug or "")
    words = [w for w in base.lower().split("-") if w]
    # mcp.so appends the owner when a name is taken: playwright-microsoft.
    if author and len(words) > 1 and words[-1] == author.lower():
        words = words[:-1]
    return words


_JUNK_NAME = re.compile(
    r"^(introduction|website|home|overview|readme|documentation|docs|tools|getting started|untitled|test\d*|\d+)$",
    re.IGNORECASE,
)


def corrected_name(name: str, slug: str, author: Optional[str], source: Optional[str]) -> Optional[str]:
    """The right name for a row mcp.so mislabelled, or None when the name should stay.

    Only clear damage counts. mcp.so slugs come from repo names, which are often generic, while a
    name that merely differs is usually better than the slug ("Inbox Zero AI" for mcp-server-elie222).
    So the slug replaces the name only when the name is scraper junk ("Slack Slack", "Introduction")
    or belongs to someone else: the slug names the owner as the project (firecrawl-firecrawl) and
    the name shares nothing with it ("Umut Naci").
    """
    if source != "mcp.so" or not name.isascii():
        return None
    words = _slug_words(slug, author)
    fixed = " ".join(w.capitalize() for w in words)
    if not name_key(fixed):
        return None
    tokens = name.split()
    doubled = len(tokens) == 2 and tokens[0].lower() == tokens[1].lower()
    if doubled or _JUNK_NAME.match(name.strip()):
        return fixed if name.lower() != fixed.lower() else None
    owner = (author or "").lower()
    raw_words = (slug or "").removeprefix("mcpso-").lower().split("-")
    name_words = set(re.findall(r"[a-z0-9]+", name.lower()))
    if owner and owner in raw_words and owner not in name_words and not name_words & set(words):
        return fixed
    return None


# ---------------------------------------------------------------------------
# Repos and links
# ---------------------------------------------------------------------------

def repo_key(url: Optional[str]) -> Optional[str]:
    """owner/repo for a GitHub URL, whatever path follows it. None for anything else."""
    if not url:
        return None
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return None
    if parts.hostname not in ("github.com", "www.github.com"):
        return None
    segs = [s for s in parts.path.split("/") if s]
    if len(segs) < 2:
        return None
    return f"{segs[0].lower()}/{re.sub(r'\.git$', '', segs[1].lower())}"


def _link_key(url: Optional[str]) -> Optional[str]:
    """The exact GitHub link a row points at (host + path, case/trailing-slash normalised).

    Unlike :func:`repo_key`, this keeps any `/tree/<branch>/<path>` suffix, so two rows at
    different paths inside a monorepo never share a link key even though they share a repo.
    """
    if not url:
        return None
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return None
    if parts.hostname not in ("github.com", "www.github.com"):
        return None
    path = re.sub(r"/+$", "", parts.path).lower()
    return f"{parts.hostname.lower()}{path}"


def _is_same_product_name(key_a: str, key_b: str) -> bool:
    """True when one name's words are entirely contained in the other's: same product,
    one source just gave it a longer or shorter name ("Ramp" / "Ramp Finance MCP")."""
    words_a, words_b = set(key_a.split()), set(key_b.split())
    return bool(words_a) and bool(words_b) and (words_a <= words_b or words_b <= words_a)


def _host(url: Optional[str]) -> Optional[str]:
    if not url:
        return None
    try:
        host = urlsplit(url.strip()).hostname
    except ValueError:
        return None
    return host[4:] if host and host.startswith("www.") else host


def own_link(url: Optional[str]) -> bool:
    """True when the URL leads to the project, not to a directory page about it."""
    host = _host(url)
    return bool(host) and host not in DIRECTORY_HOSTS


def _description_key(description: Optional[str]) -> str:
    text = re.sub(r"[^a-z0-9]+", " ", (description or "").lower()).strip()
    return text[:100] if len(text) >= 30 else ""


# ---------------------------------------------------------------------------
# Categories
# ---------------------------------------------------------------------------

# Exact GitHub topic / npm keyword -> category. A topic is the author's own label, so an
# exact match on one of these beats the word-guessing GENERAL_RULES below. Covers both
# synonyms of a GENERAL_RULES category (database, security, ...) and categories that have
# no text rule at all (legal, science-research, travel-location, design, social-media,
# crm-sales, project-mgmt, health, communication, version-control, vector-search) — checked
# against the live category set on 2026-11-15 (`select distinct category from mcp_servers`).
TOPIC_CATEGORY: dict[str, str] = {
    "database": "database", "databases": "database", "sqlite": "database",
    "postgres": "database", "postgresql": "database", "mysql": "database", "mongodb": "database",
    "security": "security", "privacy": "security", "oauth": "security", "oauth2": "security",
    "pentest": "security", "penetration-testing": "security", "vulnerability": "security",
    "monitoring": "monitoring", "observability": "monitoring", "devops": "monitoring",
    "devtools": "devtools", "developer-tools": "devtools",
    "finance": "finance", "personal-finance": "finance", "trading": "finance",
    "fintech": "finance", "payments": "finance",
    "blockchain": "crypto-web3", "defi": "crypto-web3", "web3": "crypto-web3",
    "crypto": "crypto-web3", "cryptocurrency": "crypto-web3",
    "ecommerce": "ecommerce", "e-commerce": "ecommerce", "shopify": "ecommerce",
    "web-scraping": "web-scraping", "scraper": "web-scraping", "scraping": "web-scraping",
    "webscraping": "web-scraping",
    "browser-automation": "browser-automation", "playwright": "browser-automation",
    "puppeteer": "browser-automation", "selenium": "browser-automation",
    "cloud": "cloud", "kubernetes": "cloud", "k8s": "cloud", "terraform": "cloud",
    "news": "news", "weather": "news",
    "notes": "notes-knowledge", "knowledge-base": "notes-knowledge", "memory": "notes-knowledge",
    "note-taking": "notes-knowledge",
    "productivity": "productivity", "task-management": "productivity",
    "code-generation": "code", "code-review": "code",
    "image-generation": "media", "video-generation": "media", "text-to-speech": "media",
    "speech-to-text": "media", "tts": "media",
    "web-search": "search", "search-engine": "search",
    "llm": "ai-ml", "machine-learning": "ai-ml", "langchain": "ai-ml", "langgraph": "ai-ml",
    "rag": "ai-ml",
    "etl": "data", "data-pipeline": "data",
    "legal": "legal", "legal-tech": "legal", "compliance": "legal",
    "science-research": "science-research", "research": "science-research",
    "bioinformatics": "science-research", "scientific": "science-research",
    "travel": "travel-location", "travel-location": "travel-location",
    "design": "design", "design-system": "design", "ui-design": "design",
    "social-media": "social-media",
    "crm": "crm-sales", "crm-sales": "crm-sales",
    "project-management": "project-mgmt", "project-mgmt": "project-mgmt", "kanban": "project-mgmt",
    "health": "health", "healthcare": "health", "medical": "health",
    "communication": "communication", "messaging": "communication",
    "version-control": "version-control",
    "vector-search": "vector-search", "embeddings": "vector-search",
}

# Used only on rows the ingest classifier left as `general`; its rules look for product names.
# These look for what a server does. Ordered: the first match wins.
GENERAL_RULES: tuple[tuple[str, str], ...] = (
    ("notes-knowledge", r"persistent memory|long[- ]term memory|agent memory|memory (layer|system|server|store|bank)|"
                        r"knowledge graph|\bknowledge\b|\bnotes?\b|\bpdfs?\b|\bdocuments?\b|\bdocs\b|documentation|markdown"),
    ("security", r"\bsecurity\b|vulnerabilit|prompt injection|\bsecrets?\b|\bcves?\b|malware|\bthreats?\b"),
    ("database", r"\bsql\b|\bdatabases?\b|\bcrud\b|\bpostgres|\bmysql\b"),
    ("browser-automation", r"\bbrowsers?\b"),
    ("web-scraping", r"\bweb ?pages?\b|\bscrape|\bwebsites?\b"),
    ("search", r"\bweb search\b|\bsemantic search\b|\bfull-text search\b|\bsearch engine\b"),
    ("finance", r"\bprices?\b|\bpricing\b|\bstocks?\b|\bfinancial\b|\bpayments?\b|\btax\b"),
    ("news", r"\bweather\b|\bnews\b"),
    ("media", r"\bimages?\b|\bvideos?\b|\baudio\b|\bspeech\b|\bvoice\b|\bffmpeg\b"),
    ("monitoring", r"\bmonitoring\b|\bhealth checks?\b|\blogging\b|\bmetrics\b"),
    ("code", r"\bcoding\b|\bcodebases?\b|\bsource code\b|\brefactor"),
    ("devtools", r"\btest(s|ing)?\b|\bsdks?\b|\bdebug|\bci/cd\b|\bdevelopers?\b"),
    ("data", r"\banalytics\b|\bdata analysis\b|\bdatasets?\b|\bstatistics\b"),
    ("cloud", r"\bgpus?\b|\bcloud\b|\binfrastructure\b"),
    ("productivity", r"\btasks?\b|\bworkflows?\b|\bschedul|\bcalendars?\b"),
    ("ecommerce", r"\bproducts?\b|\breal estate\b|\bbooking\b"),
    ("search", r"\bsearch\b|\blookups?\b"),
    ("ai-ml", r"\bllms?\b|\bprompts?\b|\bagentic\b|\brag\b|multi-agent|\bai-powered\b"),
)
_GENERAL_RES = tuple((slug, re.compile(p, re.IGNORECASE)) for slug, p in GENERAL_RULES)


def classify_general(
    name: Optional[str], description: Optional[str], tags: Optional[str] = None
) -> Optional[str]:
    """Topics first: they are the author's own label. Then what the name and description say."""
    for tag in (tags or "").split(","):
        hit = TOPIC_CATEGORY.get(tag.strip().lower())
        if hit:
            return hit
    words = (tags or "").replace(",", " ").replace("-", " ")
    for text in (words, f"{name or ''} {description or ''}"):
        for slug, rx in _GENERAL_RES:
            if rx.search(text):
                return slug
    return None


# ---------------------------------------------------------------------------
# Install: everything here ends up in a command someone pastes, and the inputs are third-party.
# Anything that does not match these patterns gets no command at all.
# ---------------------------------------------------------------------------

_NPM_NAME = re.compile(r"^(@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*(@[A-Za-z0-9][A-Za-z0-9._-]*)?$")
_PYPI_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_OCI_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]*(:[0-9]+)?(/[a-z0-9][a-z0-9._-]*)+(:[A-Za-z0-9._-]+)?(@sha256:[a-f0-9]{64})?$")
_SAFE_URL = re.compile(r"^https://[A-Za-z0-9.-]+(:[0-9]+)?(/[A-Za-z0-9._~%/+=-]*)?$")
_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")
_DOCKER_MCP = re.compile(r"^docker mcp server enable [A-Za-z0-9][A-Za-z0-9._/-]*$")
_NPX = re.compile(r"^npx( -y)? (\S+)$")


def registry_install(server: dict[str, Any]) -> tuple[Optional[str], Optional[str], list[str]]:
    """(install_kind, install_command, needs) from an Official MCP Registry entry.

    A remote is preferred: it needs nothing installed. For remotes the "command" is the URL.
    """
    for remote in server.get("remotes") or []:
        url = (remote.get("url") or "").strip()
        rtype = remote.get("type")
        if not _SAFE_URL.match(url) or rtype not in ("streamable-http", "sse"):
            continue
        needs = [h["name"] for h in remote.get("headers") or []
                 if h.get("isRequired") and _ENV_NAME.match(h.get("name") or "")]
        return ("remote-http" if rtype == "streamable-http" else "remote-sse"), url, needs
    for pkg in server.get("packages") or []:
        ident = (pkg.get("identifier") or "").strip()
        rtype = pkg.get("registryType") or pkg.get("registry_type")
        needs = [e["name"] for e in pkg.get("environmentVariables") or []
                 if e.get("isRequired") and _ENV_NAME.match(e.get("name") or "")]
        needs += [a["name"] for a in [*(pkg.get("packageArguments") or []), *(pkg.get("runtimeArguments") or [])]
                  if a.get("isRequired") and _ENV_NAME.match(a.get("name") or "")]
        if rtype == "npm" and _NPM_NAME.match(ident):
            return "npm", f"npx -y {ident}", needs
        if rtype == "pypi" and _PYPI_NAME.match(ident):
            return "pypi", f"uvx {ident}", needs
        if rtype == "oci" and _OCI_NAME.match(ident):
            return "oci", f"docker run -i --rm {ident}", needs
    return None, None, []


_DOCKER_HUB_NAME = re.compile(r"^mcp/[a-z0-9][a-z0-9._-]*$")


def detect_install(
    command: Optional[str], kind: Optional[str], github_url: Optional[str],
    name: Optional[str] = None, source: Optional[str] = None,
) -> tuple[Optional[str], Optional[str]]:
    """(install_kind, install_command) for a row, from what the scrapers already stored."""
    cmd = (command or "").strip()
    if kind in ("remote-http", "remote-sse", "npm", "pypi", "oci", "docker-mcp") and cmd:
        return kind, cmd
    if cmd.startswith("https://") and _SAFE_URL.match(cmd):
        return ("remote-sse" if cmd.rstrip("/").endswith("/sse") else "remote-http"), cmd
    if _DOCKER_MCP.match(cmd):
        return "docker-mcp", cmd
    m = _NPX.match(cmd)
    if m and _NPM_NAME.match(m.group(2)):
        return "npm", f"npx -y {m.group(2)}"
    # Docker's own catalog: the listing's name is the image.
    if source == "docker-mcp" and name and _DOCKER_HUB_NAME.match(name):
        return "oci", f"docker run -i --rm {name}"
    if repo_key(github_url):
        return "source", None
    return None, None


def _client_name(slug: str, name: Optional[str]) -> str:
    base = re.sub(r"[^a-z0-9-]+", "-", (name_key(name) or slug or "server").lower()).strip("-")
    return (base or "server")[:40]


INSTALL_NOTE = "Third-party software. BotMarket lists it and has not reviewed it: read it before you run it."


def install_info(row: dict[str, Any]) -> dict[str, Any]:
    """What an agent needs to use this server. Always returns a dict with `kind`."""
    kind = row.get("install_kind")
    cmd = row.get("install_command")
    slug = row.get("slug") or ""
    label = _client_name(slug, row.get("name"))
    needs: list[str] = []
    try:
        parsed = json.loads(row.get("install_needs") or "[]")
        if isinstance(parsed, list):
            needs = [n for n in parsed if isinstance(n, str)]
    except ValueError:
        pass

    if kind in ("remote-http", "remote-sse") and cmd and _SAFE_URL.match(cmd):
        transport = "http" if kind == "remote-http" else "sse"
        entry: dict[str, Any] = {"type": transport, "url": cmd}
        if needs:
            entry["headers"] = {n: "<value>" for n in needs}
        return {
            "kind": "remote", "transport": transport, "url": cmd,
            "command": f"claude mcp add --transport {transport} {label} {cmd}",
            "config": {"mcpServers": {label: entry}},
            "needs": needs, "note": INSTALL_NOTE,
        }
    if kind in ("npm", "pypi", "oci") and cmd:
        parts = shlex.split(cmd)
        entry = {"command": parts[0], "args": parts[1:]}
        if needs:
            entry["env"] = {n: "<value>" for n in needs}
        return {
            "kind": kind, "run": cmd,
            "command": f"claude mcp add {label} -- {cmd}",
            "config": {"mcpServers": {label: entry}},
            "needs": needs, "note": INSTALL_NOTE,
        }
    if kind == "docker-mcp" and cmd:
        return {"kind": kind, "command": cmd, "needs": needs, "note": INSTALL_NOTE}
    github = row.get("github_url")
    if kind == "source" and repo_key(github):
        return {
            "kind": "source", "repo": github, "command": None, "needs": [],
            "note": "No published package we could verify. Follow the setup steps in the repository's README.",
        }
    return {"kind": "none", "command": None, "needs": [],
            "note": "We have no install path for this listing, only the link below."}


def present_mcp(row: dict[str, Any]) -> dict[str, Any]:
    """Public shape of an MCP row. `stars` is dropped when it cannot be trusted."""
    row["install"] = install_info(row)
    if row.get("stars_scope") == "unverified":
        row["stars"] = None
    for internal in ("name_key", "raw_name", "rank_stars", "install_needs", "repo_checked_at"):
        row.pop(internal, None)
    if not row.get("hidden_reason"):
        row.pop("hidden_reason", None)
        row.pop("duplicate_of", None)
    return row


def present_skill(row: dict[str, Any]) -> dict[str, Any]:
    for internal in ("name_key", "rank_stars", "repo_checked_at"):
        row.pop(internal, None)
    if not row.get("hidden_reason"):
        row.pop("hidden_reason", None)
        row.pop("duplicate_of", None)
    return row


# ---------------------------------------------------------------------------
# The decisions (pure: rows in, changes out)
# ---------------------------------------------------------------------------

def _mcp_score(r: dict[str, Any]) -> tuple:
    """Which of several same-server rows survives."""
    kind = r["_kind"]
    return (
        kind not in (None, "source"),
        bool(repo_key(r.get("github_url"))),
        r.get("stars") or 0,
        r.get("source") not in UNVERIFIED_STAR_SOURCES,
        -r["id"],
    )


def mcpso_repo_guess(r: dict[str, Any]) -> Optional[str]:
    """owner/repo implied by an mcp.so row's author and slug."""
    author = (r.get("author") or "").lower()
    words = _slug_words(r.get("slug") or "", r.get("author"))
    return f"{author}/{'-'.join(words)}" if author and words else None


def _is_list_repo(repo: Optional[str]) -> bool:
    """An awesome-list repository catalogs servers; it is not one."""
    return bool(repo) and repo.split("/", 1)[1].startswith("awesome")


def decide_mcps(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Fill the quality fields of every active row. Returns the same dicts."""
    rows = list(rows)
    for r in rows:
        # Some sources put the repository in `url`.
        if not r.get("github_url") and repo_key(r.get("url")):
            r["github_url"] = r["url"]
            r["_github_url"] = r["url"]
        fixed = corrected_name(r.get("raw_name") or r["name"], r["slug"], r.get("author"), r.get("source"))
        r["_name"] = fixed or r.get("raw_name") or r["name"]
        r["_raw_name"] = (r.get("raw_name") or r["name"]) if fixed else None
        r["_key"] = name_key(r["_name"])
        r["_category"] = r.get("category")
        if r.get("category") in (None, "", "general"):
            r["_category"] = classify_general(r["_name"], r.get("description"), r.get("tags")) or "general"
        r["_kind"], r["_command"] = detect_install(
            r.get("install_command"), r.get("install_kind"), r.get("github_url"), r["_name"], r.get("source")
        )
        r["_dup_of"] = None
        r["_reason"] = None

    # 1. Same server, several rows.
    by_slug = {r["slug"]: r for r in rows}
    groups: dict[tuple, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        repo = repo_key(r.get("github_url"))
        if repo:
            groups[("repo", repo, r["_key"])].append(r)
        dkey = _description_key(r.get("description"))
        if r["_key"] and dkey:
            groups[("text", r["_key"], dkey)].append(r)
    for group in groups.values():
        if len(group) < 2:
            continue
        best = max(group, key=_mcp_score)
        for r in group:
            if r is not best and not r["_dup_of"]:
                r["_dup_of"] = best["slug"]

    # 1b. Same exact link, named loosely by different sources (name_key differs but one
    # name's words are wholly inside the other's, e.g. "Ramp" and "Ramp Finance MCP"). A
    # monorepo's distinct sub-projects never share a link this exactly, so this is safe
    # without the (repo, name_key) grouping above's monorepo protection.
    by_link: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        link = _link_key(r.get("github_url"))
        if link:
            by_link[link].append(r)
    for group in by_link.values():
        if len(group) < 2:
            continue
        best = max(group, key=_mcp_score)
        for r in group:
            if r is not best and not r["_dup_of"] and _is_same_product_name(r["_key"], best["_key"]):
                r["_dup_of"] = best["slug"]
    # A chain (a -> b, b -> c) must end at a row that is shown.
    for r in rows:
        seen = {r["slug"]}
        target = r["_dup_of"]
        while target and by_slug.get(target, {}).get("_dup_of") and target not in seen:
            seen.add(target)
            target = by_slug[target]["_dup_of"]
        r["_dup_of"] = target

    # 2. An mcp.so row whose owner/name is a repo we already list is that repo.
    best_by_repo: dict[str, dict[str, Any]] = {}
    for r in rows:
        repo = repo_key(r.get("github_url"))
        if repo and not r["_dup_of"]:
            if repo not in best_by_repo or _mcp_score(r) > _mcp_score(best_by_repo[repo]):
                best_by_repo[repo] = r
    for r in rows:
        if r.get("source") == "mcp.so" and not repo_key(r.get("github_url")) and not r["_dup_of"]:
            hit = best_by_repo.get(mcpso_repo_guess(r) or "")
            if hit:
                r["_dup_of"] = hit["slug"]

    # 3. The scaffold everybody forks: same generic name, nobody starred it.
    name_counts = Counter(r["_key"] for r in rows if not r["_dup_of"])

    live_per_repo: Counter = Counter()
    for r in rows:
        repo = repo_key(r.get("github_url"))
        if repo and not r["_dup_of"]:
            live_per_repo[repo] += 1

    for r in rows:
        stars = r.get("stars") or 0
        repo = repo_key(r.get("github_url"))
        src = r.get("source")
        if src == "huggingface":
            scope, rank = "likes", stars
        elif repo and live_per_repo[repo] > 1:
            scope, rank = "repo-shared", stars // live_per_repo[repo]
        elif repo:
            scope, rank = "repo", stars
        elif src in UNVERIFIED_STAR_SOURCES:
            scope, rank = "unverified", 0
        else:
            scope, rank = "listing", stars
        r["_scope"], r["_rank"] = scope, rank

        real_install = r["_kind"] not in (None, "source")
        status = r.get("repo_status")
        if r["_dup_of"]:
            r["_reason"] = "duplicate"
        elif _is_list_repo(repo):
            r["_reason"] = "not-a-server"
        elif not real_install and status == "gone":
            r["_reason"] = "repo-gone"
        elif not real_install and status == "fork" and stars < TEMPLATE_MAX_STARS:
            r["_reason"] = "fork"
        elif not real_install and not repo and not own_link(r.get("url")):
            r["_reason"] = "no-link"
        elif not real_install and stars < TEMPLATE_MAX_STARS and (
            not r["_key"] or name_counts[r["_key"]] >= TEMPLATE_MIN_ROWS
        ):
            r["_reason"] = "template-clone"
        elif not real_install and not (r.get("description") or "").strip() and rank < 10:
            r["_reason"] = "no-description"

        if r["slug"] == SELF_SLUG:
            r["_reason"], r["_dup_of"] = None, None
    return rows


def _skill_score(r: dict[str, Any]) -> tuple:
    return (r.get("stars") or 0, -r["id"])


def decide_skills(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = list(rows)
    groups: dict[tuple, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        r["_key"] = name_key(r.get("name"))
        r["_dup_of"] = None
        r["_reason"] = None
        dkey = _description_key(r.get("description"))
        if r["_key"] and dkey and r.get("url"):
            groups[("text", r["_key"], dkey)].append(r)
        # One repo often ships a skill several times, once per harness (.cursor/, .kiro/, ...).
        repo = repo_key(r.get("url"))
        if r["_key"] and repo:
            groups[("repo", repo, r["_key"])].append(r)
    for group in groups.values():
        if len(group) < 2:
            continue
        best = max(group, key=_skill_score)
        for r in group:
            if r is not best and not r["_dup_of"]:
                r["_dup_of"] = best.get("slug")

    # Same exact link, named loosely by different sources — see decide_mcps' "1b".
    by_link: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        link = _link_key(r.get("url"))
        if link:
            by_link[link].append(r)
    for group in by_link.values():
        if len(group) < 2:
            continue
        best = max(group, key=_skill_score)
        for r in group:
            if r is not best and not r["_dup_of"] and _is_same_product_name(r["_key"], best["_key"]):
                r["_dup_of"] = best.get("slug")
    by_slug = {r.get("slug"): r for r in rows}
    for r in rows:
        seen = {r.get("slug")}
        target = r["_dup_of"]
        while target and by_slug.get(target, {}).get("_dup_of") and target not in seen:
            seen.add(target)
            target = by_slug[target]["_dup_of"]
        r["_dup_of"] = target

    live_per_repo: Counter = Counter()
    for r in rows:
        repo = repo_key(r.get("url"))
        if repo and not r["_dup_of"]:
            live_per_repo[repo] += 1
    for r in rows:
        stars = r.get("stars") or 0
        repo = repo_key(r.get("url"))
        if repo and live_per_repo[repo] > 1:
            r["_scope"], r["_rank"] = "repo-shared", stars // live_per_repo[repo]
        elif repo:
            r["_scope"], r["_rank"] = "repo", stars
        else:
            r["_scope"], r["_rank"] = "listing", stars
        if not r.get("url"):
            r["_reason"] = "agent-capability"  # part of an agent card, nothing to install
        elif r["_dup_of"]:
            r["_reason"] = "duplicate"
        elif r.get("repo_status") == "gone":
            r["_reason"] = "repo-gone"
    return rows
