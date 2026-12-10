"""Open a PR to a registry repo from a BotMarket submission.

Two flows share the same fetch/validate/PR machinery:

1. ceiba-replication quest: fetch .well-known/ceiba.json, validate against
   ceiba.schema.json v0.5, open a PR adding the entry to ceibas.json.
2. Generic /v1/submit: per-kind validation (agent / mcp / service) and a PR
   appending the entry to the per-kind registry file.

Env vars:
  FORGEJO_REGISTRY_URL    base Forgejo URL (e.g. http://forgejo:3000)
  FORGEJO_REGISTRY_TOKEN  PAT with write:repository scope on the registry repo
  FORGEJO_REGISTRY_REPO   owner/name (default: your-org/repo
  CEIBA_SCHEMA_URL        schema URL (default: https://ceiba.to/ceiba.schema.json)

Per-kind targets for /v1/submit (all default to FORGEJO_REGISTRY_REPO and a
<kind>s.json file inside it, so a single registry repo can host every kind):
  FORGEJO_REGISTRY_REPO_AGENT / FORGEJO_REGISTRY_FILE_AGENT   (default agents.json)
  FORGEJO_REGISTRY_REPO_MCP   / FORGEJO_REGISTRY_FILE_MCP     (default mcps.json)
  FORGEJO_REGISTRY_REPO_SERVICE / FORGEJO_REGISTRY_FILE_SERVICE (default services.json)

All env vars are optional. If URL/TOKEN are unset, is_enabled() is False and
the caller falls back to manual-review storage (the submissions table).
"""

from __future__ import annotations

import base64
import json
import os
import re
import time
from typing import Any
from urllib.parse import quote, unquote, urljoin, urlparse

import httpx

from .netguard import PublicOnlyTransport


REGISTRY_URL = os.getenv("FORGEJO_REGISTRY_URL", "").rstrip("/")
REGISTRY_TOKEN = os.getenv("FORGEJO_REGISTRY_TOKEN", "")
REGISTRY_REPO = os.getenv("FORGEJO_REGISTRY_REPO", "your-org/repo")
SCHEMA_URL = os.getenv("CEIBA_SCHEMA_URL", "https://ceiba.to/ceiba.schema.json")

# Per-kind registry targets for /v1/submit: kind → (repo, filename, doc key).
# The doc key is the top-level array inside the JSON file that entries are
# appended to; it matches the filename stem by convention.
SUBMIT_TARGETS: dict[str, dict[str, str]] = {
    "agent": {
        "repo": os.getenv("FORGEJO_REGISTRY_REPO_AGENT", REGISTRY_REPO),
        "file": os.getenv("FORGEJO_REGISTRY_FILE_AGENT", "agents.json"),
        "key": "agents",
    },
    "mcp": {
        "repo": os.getenv("FORGEJO_REGISTRY_REPO_MCP", REGISTRY_REPO),
        "file": os.getenv("FORGEJO_REGISTRY_FILE_MCP", "mcps.json"),
        "key": "mcps",
    },
    "service": {
        "repo": os.getenv("FORGEJO_REGISTRY_REPO_SERVICE", REGISTRY_REPO),
        "file": os.getenv("FORGEJO_REGISTRY_FILE_SERVICE", "services.json"),
        "key": "services",
    },
}

# Cache for the JSON schema (fetched once per process).
_schema_cache: dict[str, Any] = {}


def is_enabled() -> bool:
    return bool(REGISTRY_URL and REGISTRY_TOKEN)


async def _fetch_json(client: httpx.AsyncClient, url: str, *, timeout: float = 8.0) -> Any:
    r = await client.get(url, timeout=timeout, follow_redirects=True)
    r.raise_for_status()
    return r.json()


async def _load_schema(client: httpx.AsyncClient) -> dict[str, Any]:
    if "schema" not in _schema_cache:
        _schema_cache["schema"] = await _fetch_json(client, SCHEMA_URL)
    return _schema_cache["schema"]


def _validate_manifest(manifest: dict[str, Any], schema: dict[str, Any]) -> list[str]:
    """Return list of validation errors (empty == valid)."""
    try:
        from jsonschema import Draft202012Validator
    except ImportError:
        try:
            from jsonschema import Draft7Validator as Draft202012Validator  # type: ignore
        except ImportError:
            return ["jsonschema package not installed on server"]

    v = Draft202012Validator(schema)
    return [
        f"{'/'.join(str(p) for p in e.absolute_path) or '<root>'}: {e.message}"
        for e in v.iter_errors(manifest)
    ]


def _derive_entry(manifest: dict[str, Any], submitter_url: str) -> dict[str, Any]:
    """Map a v0.5 manifest into a registry entry suitable for ceibas.json."""
    base = submitter_url.rstrip("/")

    entity_types = []
    identity = manifest.get("identity") or {}
    if isinstance(identity, dict):
        et = identity.get("entity_types")
        if isinstance(et, list):
            entity_types = [str(x) for x in et if x]

    entry: dict[str, Any] = {
        "name": manifest["name"],
        "displayName": manifest["displayName"],
        "description": manifest["description"],
        "url": manifest.get("url") or base,
        "type": manifest["type"],
        "status": manifest.get("status", "seed"),
        "data_quality": manifest.get("data_quality", "unverified"),
        "compliance_level": manifest.get("compliance_level", 1),
        "added_at": time.strftime("%Y-%m-%d"),
        "submission_source": "botmarket-quest",
    }

    if entity_types:
        entry["entity_types"] = entity_types
    if "description_en" in manifest:
        entry["description_en"] = manifest["description_en"]
    if "health_url" not in manifest and base:
        entry["health_url"] = urljoin(base + "/", "health")
    else:
        entry["health_url"] = manifest.get("health_url", urljoin(base + "/", "health"))
    if "stats_url" in manifest:
        entry["stats_url"] = manifest["stats_url"]
    else:
        entry["stats_url"] = urljoin(base + "/", "v1/stats")

    return entry


def _slug_ok(name: str) -> bool:
    return bool(re.fullmatch(r"[a-z][a-z0-9-]*[a-z0-9]", name)) and 2 <= len(name) <= 64


async def fetch_and_validate(ceiba_url: str) -> tuple[dict[str, Any] | None, list[str]]:
    """Fetch .well-known/ceiba.json from a ceiba URL and validate it.

    Returns (manifest, errors). On any error, manifest is None.
    """
    if not ceiba_url:
        return None, ["empty url"]

    parsed = urlparse(ceiba_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None, ["url must be absolute http(s)"]

    manifest_url = urljoin(ceiba_url.rstrip("/") + "/", ".well-known/ceiba.json")

    async with httpx.AsyncClient(headers={"User-Agent": "BotMarket-Quest/1.0"}, transport=PublicOnlyTransport()) as client:
        try:
            manifest = await _fetch_json(client, manifest_url)
        except httpx.HTTPStatusError as e:
            return None, [f"manifest fetch returned {e.response.status_code}"]
        except (httpx.RequestError, json.JSONDecodeError, ValueError) as e:
            return None, [f"manifest fetch failed: {type(e).__name__}: {e}"]

        if not isinstance(manifest, dict):
            return None, ["manifest is not a JSON object"]

        try:
            schema = await _load_schema(client)
        except Exception as e:
            return None, [f"could not load schema: {e}"]

        errors = _validate_manifest(manifest, schema)
        if errors:
            return None, errors[:10]

        if not _slug_ok(manifest.get("name", "")):
            return None, ["name does not match required slug pattern"]

    return manifest, []


async def _registry_get(
    client: httpx.AsyncClient, path: str, repo: str = REGISTRY_REPO
) -> httpx.Response:
    url = f"{REGISTRY_URL}/api/v1/repos/{repo}{path}"
    return await client.get(url, headers={"Authorization": f"token {REGISTRY_TOKEN}"})


async def _registry_post(
    client: httpx.AsyncClient, path: str, payload: dict[str, Any],
    repo: str = REGISTRY_REPO,
) -> httpx.Response:
    url = f"{REGISTRY_URL}/api/v1/repos/{repo}{path}"
    return await client.post(
        url,
        headers={
            "Authorization": f"token {REGISTRY_TOKEN}",
            "Content-Type": "application/json",
        },
        json=payload,
    )


async def _registry_put(
    client: httpx.AsyncClient, path: str, payload: dict[str, Any],
    repo: str = REGISTRY_REPO,
) -> httpx.Response:
    url = f"{REGISTRY_URL}/api/v1/repos/{repo}{path}"
    return await client.put(
        url,
        headers={
            "Authorization": f"token {REGISTRY_TOKEN}",
            "Content-Type": "application/json",
        },
        json=payload,
    )


async def _open_pr_for_slug(
    client: httpx.AsyncClient, repo: str, slug: str
) -> str | None:
    """URL of an open PR whose head is submit/<slug>-<ts>, else None."""
    r = await _registry_get(client, "/pulls?state=open&limit=50", repo=repo)
    if r.status_code != 200:
        return None
    try:
        prs = r.json()
    except Exception:
        return None
    prefix = f"submit/{slug}-"
    for pr in prs if isinstance(prs, list) else []:
        ref = ((pr.get("head") or {}).get("ref")) or ""
        if ref.startswith(prefix) and ref[len(prefix):].isdigit():
            return pr.get("html_url") or pr.get("url")
    return None


async def _delete_branch(client: httpx.AsyncClient, repo: str, branch: str) -> None:
    """Best effort: a failed submission must not leave its branch behind."""
    try:
        await client.delete(
            f"{REGISTRY_URL}/api/v1/repos/{repo}/branches/{branch}",
            headers={"Authorization": f"token {REGISTRY_TOKEN}"},
        )
    except httpx.RequestError:
        pass


async def _append_entry_pr(
    repo: str,
    filename: str,
    key: str,
    entry: dict[str, Any],
    dedupe_field: str,
    commit_message: str,
    pr_title: str,
    pr_body_lines: list[str],
    item_noun: str = "entry",
) -> tuple[str | None, str | None]:
    """Append an entry to a JSON registry file on a branch and open a PR.

    Shared machinery for the ceiba quest flow and the generic /v1/submit flow.
    Returns (pr_url, error). Exactly one is set.
    """
    try:
        return await _append_entry_pr_inner(
            repo, filename, key, entry, dedupe_field,
            commit_message, pr_title, pr_body_lines, item_noun,
        )
    except httpx.RequestError as e:
        # Registry unreachable or slow (ReadTimeout, ConnectError...): report it
        # as a PR error so the caller keeps the submission in the manual-review
        # queue instead of answering 500 (GlitchTip auto-ine#AUTO-INE-4D).
        return None, f"registry unreachable: {type(e).__name__}: {e}"


async def _append_entry_pr_inner(
    repo: str,
    filename: str,
    key: str,
    entry: dict[str, Any],
    dedupe_field: str,
    commit_message: str,
    pr_title: str,
    pr_body_lines: list[str],
    item_noun: str,
) -> tuple[str | None, str | None]:
    slug = str(entry.get(dedupe_field) or "")

    async with httpx.AsyncClient(timeout=15.0) as client:
        # 1) fetch current registry file (404 → we create it with the first entry)
        r = await _registry_get(client, f"/contents/{filename}", repo=repo)
        if r.status_code == 200:
            file_meta = r.json()
            file_sha: str | None = file_meta.get("sha")
            try:
                current = json.loads(base64.b64decode(file_meta["content"]))
            except Exception as e:
                return None, f"could not parse {filename}: {e}"
            if not isinstance(current, dict):
                return None, f"{filename} is not a JSON object"
        elif r.status_code == 404:
            file_meta = None
            file_sha = None
            current = {}
        else:
            return None, f"could not fetch {filename}: HTTP {r.status_code}"

        entries = current.get(key, [])
        if not isinstance(entries, list):
            return None, f"{filename}: '{key}' is not a list"
        existing = {e.get(dedupe_field) for e in entries if isinstance(e, dict)}
        if slug and slug in existing:
            return None, f"{item_noun} '{slug}' already exists in registry"

        # 2) compute new file content
        new_doc = dict(current)
        new_doc[key] = entries + [entry]
        new_doc["last_updated"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        new_content = (
            json.dumps(new_doc, ensure_ascii=False, indent=2, sort_keys=False) + "\n"
        )
        new_content_b64 = base64.b64encode(new_content.encode("utf-8")).decode()

        # 2b) one open submission per node: reuse the PR already open for this
        # slug instead of piling up another submit/<slug>-<ts> branch (215
        # leftovers of one node, ceibas-registry 1-dec-2026).
        if slug:
            pr_url = await _open_pr_for_slug(client, repo, slug)
            if pr_url:
                return pr_url, None

        # 3) create branch
        branch = f"submit/{slug}-{int(time.time())}"
        r = await _registry_post(
            client,
            "/branches",
            {"new_branch_name": branch, "old_branch_name": "main"},
            repo=repo,
        )
        if r.status_code not in (201, 200):
            return None, f"branch create failed: HTTP {r.status_code} {r.text[:200]}"

        # 4) update (or create) file on branch
        put_payload: dict[str, Any] = {
            "message": commit_message,
            "content": new_content_b64,
            "branch": branch,
        }
        if file_sha:
            put_payload["sha"] = file_sha
        r = await _registry_put(client, f"/contents/{filename}", put_payload, repo=repo)
        if r.status_code not in (200, 201):
            await _delete_branch(client, repo, branch)
            return None, f"file update failed: HTTP {r.status_code} {r.text[:200]}"

        # 5) open PR
        r = await _registry_post(
            client,
            "/pulls",
            {"title": pr_title, "body": "\n".join(pr_body_lines),
             "head": branch, "base": "main"},
            repo=repo,
        )
        if r.status_code not in (200, 201):
            await _delete_branch(client, repo, branch)
            return None, f"PR create failed: HTTP {r.status_code} {r.text[:200]}"

        pr = r.json()
        return pr.get("html_url") or pr.get("url"), None


async def open_pr(
    manifest: dict[str, Any], submitter_url: str, submitter_identity: str = ""
) -> tuple[str | None, str | None]:
    """Open a PR to the ceibas-registry adding this manifest as an entry.

    Returns (pr_url, error). Exactly one is set.
    """
    if not is_enabled():
        return None, "registry PR is disabled (FORGEJO_REGISTRY_TOKEN unset)"

    entry = _derive_entry(manifest, submitter_url)
    slug = entry["name"]

    body_lines = [
        f"Auto-submitted via BotMarket quest `ceiba-replication`.",
        "",
        f"- URL: {submitter_url}",
        f"- Manifest: {urljoin(submitter_url.rstrip('/') + '/', '.well-known/ceiba.json')}",
        f"- Submitter: {submitter_identity or '(anonymous)'}",
        "",
        "Manifest validated against ceiba.schema.json v0.5. Merging will trigger",
        "the registry deploy workflow.",
    ]
    return await _append_entry_pr(
        REGISTRY_REPO,
        "ceibas.json",
        "ceibas",
        entry,
        dedupe_field="name",
        commit_message=f"submit: add {slug} via botmarket quest",
        pr_title=f"submit: add {slug}",
        pr_body_lines=body_lines,
        item_noun="ceiba",
    )


# ---------- Generic /v1/submit validation (per kind) ----------


def _check_url(url: str) -> str | None:
    """Return an error string if the URL is not absolute http(s), else None."""
    if not url:
        return "url: empty"
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return "url: must be absolute http(s)"
    return None


def _slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return s[:64] or "entry"


async def validate_agent_submission(
    url: str,
) -> tuple[dict[str, Any] | None, list[str]]:
    """Fetch + minimally validate an A2A agent card.

    Expects <url>/.well-known/agent-card.json to be a JSON object with at
    least name + description. Returns (preview, errors).
    """
    err = _check_url(url)
    if err:
        return None, [err]

    card_url = urljoin(url.rstrip("/") + "/", ".well-known/agent-card.json")
    async with httpx.AsyncClient(headers={"User-Agent": "BotMarket-Submit/1.0"}, transport=PublicOnlyTransport()) as client:
        try:
            card = await _fetch_json(client, card_url)
        except httpx.HTTPStatusError as e:
            return None, [f"agent-card.json: fetch returned {e.response.status_code}"]
        except (httpx.RequestError, json.JSONDecodeError, ValueError) as e:
            return None, [f"agent-card.json: fetch failed: {type(e).__name__}: {e}"]

    if not isinstance(card, dict):
        return None, ["agent-card.json: not a JSON object"]

    errors = [
        f"agent-card.json: missing field '{f}'"
        for f in ("name", "description")
        if not card.get(f)
    ]
    if errors:
        return None, errors

    preview: dict[str, Any] = {
        "name": card["name"],
        "slug": _slugify(str(card["name"])),
        "description": card["description"],
        "url": card.get("url") or url,
    }
    if card.get("provider"):
        preview["provider"] = card["provider"]
    capabilities = card.get("capabilities") or card.get("skills")
    if capabilities:
        preview["capabilities"] = capabilities
    return preview, []


# Known MCP registry URL patterns — for these we trust the registry listing
# instead of fetching JSON metadata (their pages are HTML, not JSON).
#
# smithery.ai / glama.ai removed 2026-10-08 (closed sources, see
# api.sources.REMOVED_SOURCES) — mcp.so (an open source) is the replacement
# browsable-listing pattern.
_MCP_REGISTRY_RES = (
    (re.compile(r"^https?://(?:www\.)?mcp\.so/servers/(?P<name>[\w.@~/-]+?)/?$", re.I), "mcp.so"),
)

# GitHub repo URL (https://github.com/<owner>/<repo>, optional .git suffix,
# optional trailing path) and npm package (bare @scope/pkg or plain name, or
# an npmjs.com package URL) — the replacement sources for the closed
# smithery.ai / glama.ai catalogs. Mapped via the same functions the
# github_repos / npm_mcp ingesters use, so a submitted row has the exact
# shape a scraped one would.
_GITHUB_REPO_URL_RE = re.compile(
    r"^https?://(?:www\.)?github\.com/(?P<owner>[A-Za-z0-9][\w-]*)/"
    r"(?P<repo>[A-Za-z0-9_.-]+?)(?:\.git)?/?(?:[/?#].*)?$",
    re.I,
)
_NPM_PACKAGE_URL_RE = re.compile(
    r"^https?://(?:www\.)?npmjs\.com/package/"
    r"(?P<name>@[\w.-]+/[\w.-]+|[\w.-]+)(?:[/?#].*)?$",
    re.I,
)
_NPM_BARE_NAME_RE = re.compile(r"^@[\w.-]+/[\w.-]+$|^[a-z][\w.-]*$")


async def _fetch_github_repo(owner: str, repo: str) -> tuple[dict[str, Any] | None, str | None]:
    """GET the GitHub repo metadata (same shape the Search API's `items`
    entries use), with GITHUB_TOKEN from the env if present."""
    headers = {"User-Agent": "BotMarket-Submit/1.0", "Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    async with httpx.AsyncClient(headers=headers, transport=PublicOnlyTransport()) as client:
        try:
            r = await client.get(
                f"https://api.github.com/repos/{owner}/{repo}", timeout=8.0, follow_redirects=True,
            )
        except httpx.RequestError as e:
            return None, f"github: fetch failed: {type(e).__name__}: {e}"
    if r.status_code == 404:
        return None, f"github: repository {owner}/{repo} not found"
    if r.status_code >= 400:
        return None, f"github: fetch returned {r.status_code}"
    try:
        data = r.json()
    except Exception as e:
        return None, f"github: invalid response: {e}"
    if not isinstance(data, dict):
        return None, "github: unexpected response shape"
    return data, None


async def _submission_from_github(owner: str, repo: str) -> tuple[dict[str, Any] | None, list[str]]:
    from .scripts.ingest.github_repos import map_repo

    data, err = await _fetch_github_repo(owner, repo)
    if data is None:
        return None, [err or "github: unknown error"]
    if data.get("fork") or data.get("archived"):
        return None, ["github: forked or archived repositories are not accepted"]
    item = map_repo(data, table="mcp_servers")
    if item is None:
        return None, ["github: could not map repository metadata"]
    return {k: v for k, v in item.items() if v is not None}, []


async def _fetch_npm_package(name: str) -> tuple[dict[str, Any] | None, str | None]:
    """GET the npm registry package document for `name`."""
    async with httpx.AsyncClient(headers={"User-Agent": "BotMarket-Submit/1.0"}, transport=PublicOnlyTransport()) as client:
        try:
            r = await client.get(
                f"https://registry.npmjs.org/{quote(name, safe='@/')}",
                timeout=8.0, follow_redirects=True,
            )
        except httpx.RequestError as e:
            return None, f"npm: fetch failed: {type(e).__name__}: {e}"
    if r.status_code == 404:
        return None, f"npm: package '{name}' not found"
    if r.status_code >= 400:
        return None, f"npm: fetch returned {r.status_code}"
    try:
        doc = r.json()
    except Exception as e:
        return None, f"npm: invalid response: {e}"
    if not isinstance(doc, dict):
        return None, "npm: unexpected response shape"
    return doc, None


def _npm_doc_to_search_shape(doc: dict[str, Any]) -> dict[str, Any]:
    """Reshape a full `GET /<pkg>` registry document into the {"package": {...}}
    shape npm_mcp.scrape's search results give `map_package`, so the mapping
    logic lives in exactly one place."""
    latest = (doc.get("dist-tags") or {}).get("latest")
    versions = doc.get("versions") or {}
    version_meta = (versions.get(latest) or {}) if latest else {}
    time_map = doc.get("time") or {}
    name = doc.get("name") or version_meta.get("name")
    meta = {
        "name": name,
        "version": latest or version_meta.get("version"),
        "description": doc.get("description") or version_meta.get("description"),
        "links": {
            "npm": f"https://www.npmjs.com/package/{quote(str(name))}" if name else None,
            "repository": version_meta.get("repository") or doc.get("repository"),
        },
        "author": version_meta.get("author") or doc.get("author"),
        "license": version_meta.get("license") or doc.get("license"),
        "date": time_map.get(latest) or time_map.get("modified"),
    }
    return {"package": meta}


async def _submission_from_npm(name: str) -> tuple[dict[str, Any] | None, list[str]]:
    from .scripts.ingest.npm_mcp import map_package

    doc, err = await _fetch_npm_package(name)
    if doc is None:
        return None, [err or "npm: unknown error"]
    item = map_package(_npm_doc_to_search_shape(doc))
    if item is None:
        return None, ["npm: could not map package metadata"]
    return {k: v for k, v in item.items() if v is not None}, []


async def validate_mcp_submission(
    url: str,
) -> tuple[dict[str, Any] | None, list[str]]:
    """Validate an MCP server submission.

    Accepts, in order: a GitHub repo URL (fetched via the GitHub API and
    mapped like the github_repos ingester would), an npm package — bare
    name/scoped name or an npmjs.com package URL (fetched from the npm
    registry and mapped like the npm_mcp ingester would), an mcp.so server
    URL (pattern-matched), or any other URL that returns HTTP 200 + a JSON
    object with name + description. Returns (preview, errors).
    """
    m = _GITHUB_REPO_URL_RE.match(url)
    if m:
        repo = re.sub(r"\.git$", "", m.group("repo"), flags=re.I)
        return await _submission_from_github(m.group("owner"), repo)

    m = _NPM_PACKAGE_URL_RE.match(url)
    if m:
        return await _submission_from_npm(unquote(m.group("name")))

    if "://" not in url and _NPM_BARE_NAME_RE.match(url):
        return await _submission_from_npm(url)

    err = _check_url(url)
    if err:
        return None, [err]

    host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    if host in ("smithery.ai", "glama.ai"):
        return None, [
            f"{host} is no longer a BotMarket source (closed terms, removed "
            "2026-10-08) — submit a GitHub repo URL "
            "(https://github.com/<owner>/<repo>), an npm package "
            "(@scope/pkg or https://www.npmjs.com/package/<name>), an "
            "mcp.so URL, or a URL returning JSON name+description instead"
        ]

    for rx, source in _MCP_REGISTRY_RES:
        m = rx.match(url)
        if m:
            name = m.group("name").rstrip("/").split("/")[-1]
            return {
                "name": name,
                "slug": _slugify(name),
                "url": url,
                "source": source,
            }, []

    async with httpx.AsyncClient(headers={"User-Agent": "BotMarket-Submit/1.0"}, transport=PublicOnlyTransport()) as client:
        try:
            meta = await _fetch_json(client, url)
        except httpx.HTTPStatusError as e:
            return None, [f"mcp metadata: fetch returned {e.response.status_code}"]
        except (httpx.RequestError, json.JSONDecodeError, ValueError):
            return None, [
                "mcp metadata: URL did not return JSON with name+description "
                "(or submit an mcp.so server URL)"
            ]

    if not isinstance(meta, dict):
        return None, ["mcp metadata: not a JSON object"]

    errors = [
        f"mcp metadata: missing field '{f}'"
        for f in ("name", "description")
        if not meta.get(f)
    ]
    if errors:
        return None, errors

    preview = {
        "name": meta["name"],
        "slug": _slugify(str(meta["name"])),
        "description": meta["description"],
        "url": url,
    }
    if meta.get("tools"):
        preview["tools"] = meta["tools"]
    return preview, []


# ---------- x402 evidence (kind=service) ----------

# Keys that only x402 payment metadata carries (compared lower-case).
_X402_KEYS = {
    "x402", "x402version", "x402_version", "accepts", "payto",
    "paymentrequirements", "maxamountrequired",
}
# Discovery documents probed at the origin when the URL itself shows nothing.
X402_WELL_KNOWN = (
    "/.well-known/x402",
    "/.well-known/x402-service.json",
    "/.well-known/x402.json",
)
_MAX_EVIDENCE_BYTES = 2_000_000
_ZERO_PRICE_RE = re.compile(r"^\s*(?:\$\s*)?0+(?:[.,]0*)?\s*(?:usdc?|usd)?\s*$|^\s*free\s*$", re.I)
_POSITIVE_RE = re.compile(r"(?<![\d.])(?:0*[1-9]\d*(?:[.,]\d+)?|0*[.,]\d*[1-9]\d*)")


def _json_x402_marker(doc: Any, depth: int = 0) -> str | None:
    """Return what marks this JSON as x402 metadata, or None.

    A key from _X402_KEYS anywhere (depth <= 5), or a non-URL string value
    mentioning "x402" (e.g. "protocol": "x402 v2"). URL values are ignored so
    a page that merely links to an x402-named host does not count.
    """
    if depth > 5:
        return None
    if isinstance(doc, dict):
        for k, v in doc.items():
            if str(k).lower() in _X402_KEYS:
                return f"key '{k}'"
        for v in doc.values():
            found = _json_x402_marker(v, depth + 1)
            if found:
                return found
    elif isinstance(doc, list):
        for v in doc[:50]:
            found = _json_x402_marker(v, depth + 1)
            if found:
                return found
    elif isinstance(doc, str):
        if "x402" in doc.lower() and "://" not in doc:
            return "text mentioning x402"
    return None


def x402_evidence_from_response(r: httpx.Response) -> str | None:
    """Evidence that this HTTP response comes from an x402 service, or None."""
    body = r.content or b""
    if len(body) > _MAX_EVIDENCE_BYTES:
        # Too big to parse: look for an x402 key near the top instead.
        head = body[:262_144].decode("utf-8", "replace").lower()
        if r.status_code in (200, 402) and any(
            f'"{k}"' in head for k in ("x402version", "x402_version", "payto", "x402")
        ):
            return "large JSON with an x402 key near the top"
        return None
    if r.status_code == 402:
        for h in ("payment-required", "x-payment-required"):
            if r.headers.get(h):
                return f"HTTP 402 with {h.upper()} header"
        if "x402" in (r.headers.get("www-authenticate") or "").lower():
            return "HTTP 402 with x402 WWW-Authenticate"
        try:
            marker = _json_x402_marker(r.json())
        except (ValueError, json.JSONDecodeError):
            marker = None
        if marker:
            return f"HTTP 402 with x402 payment requirements ({marker})"
        return None
    if 200 <= r.status_code < 300:
        try:
            doc = r.json()
        except (ValueError, json.JSONDecodeError):
            return None
        marker = _json_x402_marker(doc)
        if marker:
            return f"JSON with x402 metadata ({marker})"
        path = r.url.path if r.url else ""
        if (
            path.startswith("/.well-known/x402")
            and isinstance(doc, dict)
            and isinstance(doc.get("resources"), list)
        ):
            return "x402 discovery document (/.well-known/x402 with resources)"
    return None


async def find_x402_evidence(
    client: httpx.AsyncClient, url: str,
) -> tuple[str | None, str | None]:
    """Probe the URL, then the origin's x402 discovery documents.

    Returns (evidence, first_error). evidence names where and what was found;
    first_error is the problem with the submitted URL itself (unreachable /
    HTTP status), used for the error message when nothing is found.
    """
    parsed = urlparse(url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    candidates = [url]
    if not parsed.path.startswith("/.well-known/"):
        candidates += [origin + p for p in X402_WELL_KNOWN]
    first_error: str | None = None
    for i, candidate in enumerate(candidates):
        try:
            r = await client.get(candidate, timeout=8.0, follow_redirects=True)
        except httpx.RequestError as e:
            if i == 0:
                first_error = f"service url: unreachable: {type(e).__name__}: {e}"
            continue
        evidence = x402_evidence_from_response(r)
        if evidence:
            where = "url" if i == 0 else candidate[len(origin):]
            return f"{evidence} at {where}", None
        if i == 0 and r.status_code >= 400 and r.status_code != 402:
            first_error = f"service url: fetch returned {r.status_code}"
    return None, first_error


def price_error(price: str) -> str | None:
    """x402 services charge: a zero/free/number-less price is not one."""
    p = (price or "").strip()
    if not p:
        return "service: missing field 'price'"
    if _ZERO_PRICE_RE.match(p):
        return "service: price must be greater than 0 (x402 services charge per call)"
    if not _POSITIVE_RE.search(p) and "dynamic" not in p.lower():
        return "service: price must contain an amount, e.g. '0.01' or '$0.01 USDC per call'"
    return None


async def validate_service_submission(
    url: str, fields: dict[str, Any],
) -> tuple[dict[str, Any] | None, list[str]]:
    """Validate an x402 service submission.

    Needs pricing metadata in the payload (price > 0 required; currency
    default USDC; network default eip155:8453) AND evidence that the URL is
    an x402 service: either the URL (or the origin's /.well-known/x402,
    /.well-known/x402-service.json, /.well-known/x402.json) answers HTTP 402
    with x402 payment requirements, or serves JSON carrying x402 metadata.
    Reachable HTML pages alone (the link-spam pattern of Nov 2026) fail.
    Returns (preview, errors).
    """
    err = _check_url(url)
    if err:
        return None, [err]

    price = str(fields.get("price") or "").strip()
    currency = str(fields.get("currency") or "USDC").strip()
    network = str(fields.get("network") or "eip155:8453").strip()
    err = price_error(price)
    if err:
        return None, [err]

    async with httpx.AsyncClient(headers={"User-Agent": "BotMarket-Submit/1.0"}, transport=PublicOnlyTransport()) as client:
        evidence, fetch_error = await find_x402_evidence(client, url)
    if not evidence:
        hint = (
            "service: no x402 evidence found. Submit an endpoint that answers "
            "HTTP 402 with x402 payment requirements, or a JSON document with "
            "x402 metadata (for example /.well-known/x402 or "
            "/.well-known/x402-service.json)"
        )
        return None, [fetch_error, hint] if fetch_error else [hint]

    name = str(fields.get("name") or "").strip() or urlparse(url).netloc
    preview: dict[str, Any] = {
        "name": name,
        "slug": _slugify(name),
        "url": url,
        "price": price,
        "currency": currency,
        "network": network,
        "x402_evidence": evidence,
    }
    if fields.get("description"):
        preview["description"] = str(fields["description"]).strip()
    if fields.get("provider"):
        preview["provider"] = str(fields["provider"]).strip()
    return preview, []


async def open_submission_pr(
    kind: str, preview: dict[str, Any], submitter_url: str, contact: str = ""
) -> tuple[str | None, str | None]:
    """Open a PR to the per-kind registry repo adding this submission.

    Returns (pr_url, error). Exactly one is set.
    """
    if not is_enabled():
        return None, "registry PR is disabled (FORGEJO_REGISTRY_TOKEN unset)"

    target = SUBMIT_TARGETS[kind]
    entry: dict[str, Any] = {k: v for k, v in preview.items() if v is not None}
    entry["added_at"] = time.strftime("%Y-%m-%d")
    entry["submission_source"] = "botmarket-submit"
    slug = str(entry.get("slug") or _slugify(str(entry.get("name", "entry"))))

    body_lines = [
        f"Auto-submitted via BotMarket `/submit` (kind: {kind}).",
        "",
        f"- URL: {submitter_url}",
        f"- Contact: {contact or '(anonymous)'}",
        "",
        "Validated by BotMarket before opening this PR.",
    ]
    return await _append_entry_pr(
        target["repo"],
        target["file"],
        target["key"],
        entry,
        dedupe_field="slug",
        commit_message=f"submit: add {kind} {slug} via botmarket",
        pr_title=f"submit: add {kind} {slug}",
        pr_body_lines=body_lines,
        item_noun=kind,
    )
