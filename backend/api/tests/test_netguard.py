import asyncio
import socket

import httpx
import pytest

from api import netguard
from api.netguard import (
    BlockedURL,
    PublicOnlyTransport,
    PublicOnlySyncTransport,
    check_public_host,
    resolve_public_ips,
    resolve_public_ips_sync,
)

# Example addresses only (this repo is published): 100.64.1.1 stands in for
# "some CGNAT/internal address", never a real KOA tailnet host.
PRIVATE_EXAMPLE = "100.64.1.1"
PUBLIC_EXAMPLE = "1.1.1.1"


@pytest.mark.parametrize(
    "host",
    ["127.0.0.1", "100.64.1.1", "100.100.100.100", "10.0.0.5", "172.16.0.10",
     "169.254.169.254", "::1", "::ffff:127.0.0.1", "localhost",
     "localhost-0.tail351ad9.ts.net", "example.internal"],
)
def test_blocks_non_public(host):
    assert asyncio.run(check_public_host("http", host, None)) is not None


def test_allows_public_ip():
    assert asyncio.run(check_public_host("https", "1.1.1.1", None)) is None


def test_rejects_non_http_scheme():
    assert asyncio.run(check_public_host("file", "1.1.1.1", None)) is not None


def test_transport_raises_request_error_before_connecting():
    async def go():
        async with httpx.AsyncClient(transport=PublicOnlyTransport()) as c:
            await c.get(f"http://{PRIVATE_EXAMPLE}:8770/.well-known/agent-card.json")

    with pytest.raises(BlockedURL) as exc:
        asyncio.run(go())
    assert isinstance(exc.value, httpx.RequestError)


def test_blocks_ipv4_mapped_cgnat():
    """::ffff:100.64.1.1 is 100.64.1.1 wearing an IPv6-mapped costume."""
    assert asyncio.run(check_public_host("https", f"::ffff:{PRIVATE_EXAMPLE}", None)) is not None


def test_blocks_nat64_embedded_private_ip():
    # 64:ff9b::6440:101 embeds 100.64.1.1 (0x64='d', 0x40, 0x01, 0x01).
    assert asyncio.run(check_public_host("https", "64:ff9b::6440:101", None)) is not None


# ---------------------------------------------------------------------------
# DNS-rebinding: a resolver that answers public on the first call and
# private on a second one. The fix must resolve exactly once and connect
# only to the first (validated) answer -- never trigger or honor a second
# resolution.
# ---------------------------------------------------------------------------

@pytest.fixture
def rebinding_resolver(monkeypatch):
    calls: list[str] = []

    async def fake(host, port):
        calls.append(host)
        ip = PUBLIC_EXAMPLE if len(calls) == 1 else PRIVATE_EXAMPLE
        return [(socket.AF_INET, socket.SOCK_STREAM, 0, "", (ip, port))]

    monkeypatch.setattr(netguard, "_getaddrinfo", fake)
    return calls


def test_resolve_is_single_shot_and_returns_first_answer_only(rebinding_resolver):
    ips, err = asyncio.run(resolve_public_ips("https", "rebinding.example", 443))
    assert err is None
    assert ips == [PUBLIC_EXAMPLE]
    assert rebinding_resolver == ["rebinding.example"]  # exactly one DNS call


def test_transport_connects_to_first_ip_never_a_rebound_second(monkeypatch, rebinding_resolver):
    captured: dict = {}

    async def fake_super(self, request):
        captured["host"] = request.url.host
        captured["sni_hostname"] = request.extensions.get("sni_hostname")
        captured["host_header"] = request.headers.get("host")
        return httpx.Response(200, request=request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", fake_super)

    async def go():
        async with httpx.AsyncClient(transport=PublicOnlyTransport()) as client:
            return await client.get("https://rebinding.example/path")

    resp = asyncio.run(go())
    assert resp.status_code == 200
    assert captured["host"] == PUBLIC_EXAMPLE
    assert captured["sni_hostname"] == "rebinding.example"
    assert captured["host_header"] == "rebinding.example"
    assert rebinding_resolver == ["rebinding.example"]  # never resolved twice


def test_sni_hostname_extension_set_to_original_host(monkeypatch, rebinding_resolver):
    """Unit test of the extensions dict the transport hands to httpcore:
    sni_hostname must be the real hostname (so TLS SNI + cert validation
    target it), while the connection itself goes to the pinned IP."""
    captured: dict = {}

    async def fake_super(self, request):
        captured["extensions"] = dict(request.extensions)
        captured["host"] = request.url.host
        return httpx.Response(200, request=request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", fake_super)

    async def go():
        transport = PublicOnlyTransport()
        request = httpx.Request("GET", "https://rebinding.example/")
        return await transport.handle_async_request(request)

    asyncio.run(go())
    assert captured["host"] == PUBLIC_EXAMPLE
    assert captured["extensions"]["sni_hostname"] == "rebinding.example"


def test_blocks_mixed_public_and_private_answers(monkeypatch):
    """One hostname, two A/AAAA records: one public, one private. Must
    block entirely rather than gamble on which one gets connected to."""
    async def fake(host, port):
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 0, "", (PUBLIC_EXAMPLE, port)),
            (socket.AF_INET, socket.SOCK_STREAM, 0, "", (PRIVATE_EXAMPLE, port)),
        ]

    monkeypatch.setattr(netguard, "_getaddrinfo", fake)
    ips, err = asyncio.run(resolve_public_ips("https", "mixed.example", 443))
    assert ips == []
    assert err is not None


def test_redirect_to_private_ip_is_blocked(monkeypatch, rebinding_resolver):
    """The first hop resolves to a public IP and 302s to a literal private
    IP. The redirect hop must be blocked before ever reaching the network
    transport (fake_super below asserts it's never called for that host)."""

    async def fake_super(self, request):
        if request.url.host == PUBLIC_EXAMPLE:
            return httpx.Response(
                302,
                headers={"location": f"http://{PRIVATE_EXAMPLE}:8770/"},
                request=request,
            )
        raise AssertionError(f"redirect target {request.url.host} reached the transport")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", fake_super)

    async def go():
        async with httpx.AsyncClient(
            transport=PublicOnlyTransport(), follow_redirects=True
        ) as client:
            return await client.get("http://rebinding.example/start")

    with pytest.raises(BlockedURL):
        asyncio.run(go())


# ---------------------------------------------------------------------------
# Sync transport (PublicOnlySyncTransport / resolve_public_ips_sync) mirrors
# the async one. No current call site needs it, but it must not be a hole.
# ---------------------------------------------------------------------------

def test_sync_resolve_blocks_private_literal():
    ips, err = resolve_public_ips_sync("http", PRIVATE_EXAMPLE, None)
    assert ips == []
    assert err is not None


def test_sync_resolve_allows_public_literal():
    ips, err = resolve_public_ips_sync("https", "1.1.1.1", None)
    assert ips == ["1.1.1.1"]
    assert err is None


def test_sync_transport_raises_before_connecting():
    with httpx.Client(transport=PublicOnlySyncTransport()) as client:
        with pytest.raises(BlockedURL):
            client.get(f"http://{PRIVATE_EXAMPLE}:8770/")
