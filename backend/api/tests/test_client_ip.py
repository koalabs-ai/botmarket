"""Real client address behind Cloudflare -> Caddy -> vmfwd (api/client_ip.py)."""

from __future__ import annotations

import sqlite3
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from starlette.datastructures import Headers

import api.db
from api import access_log, client_ip
from api.main import app
from api.rate_limit import limiter

NAT_GW = "100.64.1.1"  # libvirt NAT on the server: what uvicorn sees today
EDGE = "100.64.1.1"  # Caddy edge on the tailnet
CF_EDGE = "172.71.203.108"  # a real Cloudflare edge address (from the Caddy log)
VISITOR = "138.186.28.37"


def _req(peer, headers=None):
    return SimpleNamespace(
        client=SimpleNamespace(host=peer) if peer else None,
        headers=Headers(headers or {}),
    )


@pytest.fixture(autouse=True)
def _default_env(monkeypatch):
    monkeypatch.delenv("BOTMARKET_TRUSTED_PROXIES", raising=False)
    monkeypatch.delenv("BOTMARKET_CLOUDFLARE_RANGES", raising=False)


def test_production_chain_uses_cf_connecting_ip():
    # Caddy replaced XFF with the Cloudflare edge it saw; CF header passes through.
    r = _req(NAT_GW, {"X-Forwarded-For": CF_EDGE, "CF-Connecting-IP": VISITOR})
    assert client_ip.client_ip(r) == VISITOR


def test_edge_peer_is_trusted_too():
    r = _req(EDGE, {"X-Forwarded-For": CF_EDGE, "CF-Connecting-IP": VISITOR})
    assert client_ip.client_ip(r) == VISITOR


def test_spoof_headers_ignored_when_peer_is_not_a_trusted_proxy():
    # Someone reaching the API directly cannot pick their own address.
    r = _req("203.0.113.9", {"X-Forwarded-For": "1.2.3.4", "CF-Connecting-IP": "5.6.7.8"})
    assert client_ip.client_ip(r) == "203.0.113.9"


def test_forged_cf_header_ignored_when_edge_saw_a_non_cloudflare_address():
    # Request that bypassed Cloudflare and hit Caddy directly: Caddy writes the
    # attacker's own address into XFF, so a forged CF-Connecting-IP is ignored.
    r = _req(NAT_GW, {"X-Forwarded-For": "198.51.100.7", "CF-Connecting-IP": "1.1.1.1"})
    assert client_ip.client_ip(r) == "198.51.100.7"


def test_xff_walks_from_the_right_skipping_trusted_hops():
    r = _req(NAT_GW, {"X-Forwarded-For": f"9.9.9.9, 198.51.100.7, {EDGE}"})
    assert client_ip.client_ip(r) == "198.51.100.7"


def test_trusted_peer_without_headers_falls_back_to_peer():
    assert client_ip.client_ip(_req(NAT_GW)) == NAT_GW


def test_garbage_xff_falls_back_to_peer():
    assert client_ip.client_ip(_req(NAT_GW, {"X-Forwarded-For": "not-an-ip"})) == NAT_GW


def test_invalid_cf_header_falls_back_to_edge_hop():
    r = _req(NAT_GW, {"X-Forwarded-For": CF_EDGE, "CF-Connecting-IP": "nope"})
    assert client_ip.client_ip(r) == CF_EDGE


def test_ipv6_visitor_through_cloudflare_v6_edge():
    r = _req(NAT_GW, {"X-Forwarded-For": "2606:4700::1", "CF-Connecting-IP": "2001:db8::42"})
    assert client_ip.client_ip(r) == "2001:db8::42"


def test_env_overrides_trusted_proxies(monkeypatch):
    monkeypatch.setenv("BOTMARKET_TRUSTED_PROXIES", "10.0.0.0/8")
    # Default NAT gateway no longer trusted -> headers ignored.
    r = _req(NAT_GW, {"X-Forwarded-For": CF_EDGE, "CF-Connecting-IP": VISITOR})
    assert client_ip.client_ip(r) == NAT_GW
    r = _req("10.1.2.3", {"X-Forwarded-For": CF_EDGE, "CF-Connecting-IP": VISITOR})
    assert client_ip.client_ip(r) == VISITOR


def test_empty_cloudflare_ranges_disables_cf_header(monkeypatch):
    monkeypatch.setenv("BOTMARKET_CLOUDFLARE_RANGES", "")
    r = _req(NAT_GW, {"X-Forwarded-For": CF_EDGE, "CF-Connecting-IP": VISITOR})
    assert client_ip.client_ip(r) == CF_EDGE


def test_no_client_and_non_ip_peer():
    assert client_ip.client_ip(_req(None)) == ""
    assert client_ip.client_ip(_req("testclient")) == "testclient"


def test_rate_limiter_keys_on_real_client():
    r1 = _req(NAT_GW, {"X-Forwarded-For": CF_EDGE, "CF-Connecting-IP": VISITOR})
    r2 = _req(NAT_GW, {"X-Forwarded-For": CF_EDGE, "CF-Connecting-IP": "203.0.113.50"})
    assert limiter._key_func(r1) == VISITOR
    assert limiter._key_func(r1) != limiter._key_func(r2)


def _app_client(tmp_path, monkeypatch, peer):
    from api.tests.conftest import _seed

    db_path = tmp_path / "bm.db"
    db = sqlite3.connect(db_path)
    try:
        _seed(db)
    finally:
        db.close()
    monkeypatch.setattr(api.db, "DB_PATH", str(db_path))
    monkeypatch.setattr(access_log, "ACCESS_DB_PATH", str(tmp_path / "access.db"))
    access_log.reset_salt_cache()
    return TestClient(app, client=(peer, 40000))


def test_access_log_hash_uses_real_client(tmp_path, monkeypatch):
    limiter.enabled = False
    try:
        with _app_client(tmp_path, monkeypatch, NAT_GW) as c:
            for visitor in (VISITOR, "203.0.113.50"):
                c.get("/v1/stats", headers={"X-Forwarded-For": CF_EDGE, "CF-Connecting-IP": visitor})
            access_log.writer.flush()
        db = sqlite3.connect(tmp_path / "access.db")
        hashes = {r[0] for r in db.execute(
            "SELECT client_ip_hash FROM access_log WHERE path='/v1/stats'")}
        db.close()
        assert len(hashes) == 2
        salt = access_log._get_salt()
        assert access_log.hash_ip(VISITOR, salt) in hashes
    finally:
        limiter.enabled = True
        access_log.reset_salt_cache()
