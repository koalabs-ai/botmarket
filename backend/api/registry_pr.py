"""Open a PR to a registry repo from a BotMarket submission.

Two flows share the same fetch/validate/PR machinery:

1. ceiba-replication quest: fetch .well-known/ceiba.json, validate against
   ceiba.schema.json v0.5, open a PR adding the entry to ceibas.json.
2. Generic /v1/submit: per-kind validation (agent / mcp / service) and a PR
   appending the entry to the per-kind registry file.

Env vars:
  FORGEJO_REGISTRY_URL    base Forgejo URL (e.g. http://forgejo:3000)
  FORGEJO_REGISTRY_TOKEN  PAT with write:repository scope on the registry repo
  FORGEJO_REGISTRY_REPO   owner/name (default: your-org/registry)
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
from urllib.parse import urljoin, urlparse

import httpx

from .netguard import PublicOnlyTransport


REGISTRY_URL = os.getenv("FORGEJO_REGISTRY_URL", "").rstrip("/")
REGISTRY_TOKEN = os.getenv("FORGEJO_REGISTRY_TOKEN", "")
REGISTRY_REPO = os.getenv("FORGEJO_REGISTRY_REPO", "your-org/registry")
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


async def validate_mcp_submission(
    url: str,
) -> tuple[dict[str, Any] | None, list[str]]:
    """Validate an MCP server submission.

    Accepts either an mcp.so server URL (pattern-matched) or any URL that
    returns HTTP 200 + a JSON object with name + description. Returns
    (preview, errors).
    """
    err = _check_url(url)
    if err:
        return None, [err]

    host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    if host in ("smithery.ai", "glama.ai"):
        return None, [
            f"{host} is no longer a BotMarket source (closed terms, removed "
            "2026-10-08) — submit an mcp.so URL or a URL returning JSON "
            "name+description instead"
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


async def validate_service_submission(
    url: str, fields: dict[str, Any],
) -> tuple[dict[str, Any] | None, list[str]]:
    """Validate an x402 service submission.

    Expects a reachable URL plus pricing metadata in the payload:
    price (required), currency (default USDC), network (default eip155:8453).
    Returns (preview, errors).
    """
    err = _check_url(url)
    if err:
        return None, [err]

    price = str(fields.get("price") or "").strip()
    currency = str(fields.get("currency") or "USDC").strip()
    network = str(fields.get("network") or "eip155:8453").strip()
    if not price:
        return None, ["service: missing field 'price'"]

    async with httpx.AsyncClient(headers={"User-Agent": "BotMarket-Submit/1.0"}, transport=PublicOnlyTransport()) as client:
        try:
            r = await client.get(url, timeout=8.0, follow_redirects=True)
        except httpx.RequestError as e:
            return None, [f"service url: unreachable: {type(e).__name__}: {e}"]
        if r.status_code >= 400:
            return None, [f"service url: fetch returned {r.status_code}"]

    name = str(fields.get("name") or "").strip() or urlparse(url).netloc
    preview: dict[str, Any] = {
        "name": name,
        "slug": _slugify(name),
        "url": url,
        "price": price,
        "currency": currency,
        "network": network,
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
