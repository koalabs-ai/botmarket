"""Regression: la discovery pública vuelve a anunciar `/openapi.json` y `/docs-api`.

Bug premise: koa-bugs `e179f5d5`. En 2026-09-23, `llms.txt`, `/v1/discover`, el
campo `api` de `ai-plugin.json` y la página `/developers` dejaron de anunciar
`{BASE_URL}/openapi.json` y `{BASE_URL}/docs-api` porque en público ambas caían
muertas: `/openapi.json` daba 404 (bloque `@public_docs_block` del Caddyfile de
ash) y `/docs-api` caía en el shell genérico de la SPA sin una página real.

Verificado en vivo el 2026-11-15 (item 32f0ab42):

    GET https://botmarket.bot/openapi.json  -> 200, JSON real
    GET https://botmarket.bot/docs-api      -> seguía cayendo al shell de la
                                                SPA con 404 (la ruta no tenía
                                                página propia)

`/openapi.json` ya es público sin que este repo lo haya tocado (cambio en el
Caddyfile de the edge proxy, fuera de este worktree). `/docs-api` se arregla aquí
con una página real en `frontend/src/routes/docs-api` que la SPA ahora sirve
con 200 (antes caía al shell genérico); ver `backend/serve-spa.py`.

Con las dos rutas vivas, no tiene sentido seguir afirmando que la discovery
las omite — lo contrario sería el bug otra vez. Si alguna vez se vuelven a
bloquear en el edge (decisión de the maintainer), estos asserts son lo que hay que
voltear.
"""
from __future__ import annotations

LIVE_DISCOVERY_URLS = ("/openapi.json", "/docs-api")


def test_llms_txt_advertises_openapi_and_docs(client):
    body = client.get("/llms.txt").text
    for path in LIVE_DISCOVERY_URLS:
        assert path in body, f"llms.txt no anuncia {path}, que ya responde 200 en público"


def test_llms_txt_still_lists_the_other_live_discovery(client):
    """Adding the two URLs back must not drop what already worked."""
    body = client.get("/llms.txt").text
    for path in (
        "/.well-known/agent-card.json",
        "/.well-known/mcp/server-card.json",
        "/.well-known/ai-plugin.json",
    ):
        assert path in body, f"llms.txt perdió {path}, que sí responde 200"


def test_discover_json_advertises_openapi_and_docs(client):
    r = client.get("/v1/discover")
    assert r.status_code == 200, "/v1/discover dejó de responder"
    disc = r.json()
    assert disc["endpoints"]["openapi"].endswith("/openapi.json")
    assert disc["endpoints"]["docs"].endswith("/docs-api")


def test_ai_plugin_advertises_its_own_openapi_spec(client):
    plugin = client.get("/.well-known/ai-plugin.json").json()
    api = plugin.get("api")
    assert api is not None, "ai-plugin.json no anuncia su propio spec OpenAPI"
    assert api["url"].endswith("/openapi.json")


def test_ceiba_manifest_advertises_docs(client):
    manifest = client.get("/.well-known/ceiba.json").json()
    assert manifest["api"]["docs"] == "/docs-api"
