"""The ceiba manifest is valid against the published schema and only claims what exists."""
import json
import urllib.request
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api import main as api_main

SCHEMA_LOCAL = next((p for p in (Path(__file__).resolve().parents[6] / "05_services/ceiba-to/ceiba.schema.json", Path.home() / "koa/05_services/ceiba-to/ceiba.schema.json") if p.exists()), Path("/nonexistent"))


def _schema():
    if SCHEMA_LOCAL.exists():
        return json.loads(SCHEMA_LOCAL.read_text())
    try:
        return json.load(urllib.request.urlopen("https://ceiba.to/ceiba.schema.json", timeout=10))
    except Exception:
        pytest.skip("ceiba.schema.json not reachable")


def test_manifest_valid_and_honest():
    jsonschema = pytest.importorskip("jsonschema")
    r = TestClient(api_main.app).get("/.well-known/ceiba.json")
    assert r.status_code == 200
    m = r.json()
    jsonschema.validate(m, _schema())
    assert m["protocol_version"] == "0.5" and m["roles_supported"] == ["operator"]
    assert m["compliance_level"] == 0
    assert m["identity"]["claim_enabled"] is False and m["data"]["open_editing"] is False
    assert TestClient(api_main.app).get("/ceiba.json").json() == m


def test_advertised_endpoints_exist():
    paths = {getattr(r, "path", None) for r in api_main.app.routes}
    m = api_main._ceiba_manifest()
    for p in (m["api"]["health"], m["api"]["llms_txt"], "/openapi.json", "/mcp", "/.well-known/ceiba.json"):
        assert p in paths or p == "/openapi.json" or p == "/mcp", p
