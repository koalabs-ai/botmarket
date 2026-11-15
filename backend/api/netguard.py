"""Outbound-fetch guard: only public internet addresses, pinned.

BotMarket runs on the server, inside the tailnet. Any fetch whose URL comes from a
third party (public /v1/submit, quest manifests, the agent health probe) must
never reach loopback, RFC1918, CGNAT/tailnet (100.64.0.0/10), link-local or
other non-global space -- otherwise the public API becomes a port scanner for
the tailnet (confirmed 2026-09-18: dry_run submit told refused vs 404 apart
on a CGNAT address).

Resolve-then-connect-by-hostname is NOT safe: a DNS answer with TTL=0 can be
public on the check and private on the real connect a moment later ("DNS
rebinding"), because the underlying HTTP stack re-resolves the hostname
itself when it opens the socket. ``PublicOnlyTransport`` instead resolves
the host exactly ONCE (``resolve_public_ips``), validates every address that
came back, and then rewrites the request to connect to that first validated
IP literal -- httpcore never gets a hostname to re-resolve. The original
``Host`` header is preserved (so the server-side routing is unaffected) and
``sni_hostname`` is set to the original hostname (so TLS SNI and the
certificate hostname check still happen against the real name, not the IP).

Redirects are covered for free: httpx re-invokes the transport for every
hop (``Client._send_handling_redirects`` calls ``_send_single_request``, and
that calls the transport), so each hop gets its own fresh resolve-and-pin.
"""
from __future__ import annotations

import asyncio
import ipaddress
import socket

import httpx

BLOCKED_SUFFIXES = (".ts.net", ".internal", ".local", ".localhost", ".lan")

# CGNAT / Shared Address Space (RFC 6598) -- the KOA tailnet lives here.
# Checked explicitly: whether ``ipaddress.*.is_private`` folds this range in
# varies by Python version, and this guard must not depend on that.
_CGNAT_V4 = ipaddress.ip_network("100.64.0.0/10")
# NAT64 well-known prefix (RFC 6052): the low 32 bits embed an IPv4 address.
_NAT64_PREFIX = ipaddress.ip_network("64:ff9b::/96")


class BlockedURL(httpx.RequestError):
    """Raised when a URL resolves to a non-public address."""


def _unwrap_ip(
    addr: ipaddress.IPv4Address | ipaddress.IPv6Address,
) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    """Unwrap IPv4-mapped (``::ffff:a.b.c.d``) and NAT64 (``64:ff9b::/96``)
    IPv6 addresses to the IPv4 address they carry. Policy must be decided
    on the real endpoint, never the wrapper -- an attacker can hand back a
    globally-routable-looking IPv6 literal that only encodes a private
    IPv4 address underneath."""
    if isinstance(addr, ipaddress.IPv6Address):
        mapped = addr.ipv4_mapped
        if mapped is not None:
            return ipaddress.ip_address(str(mapped))
        if addr in _NAT64_PREFIX:
            return ipaddress.IPv4Address(addr.packed[12:])
    return addr


def _ip_is_public(ip: str) -> bool:
    """True iff ``ip`` is public global-unicast space.

    Explicit predicates rather than ``is_global`` alone, per the audit:
    private / loopback / link-local / reserved / multicast / unspecified
    are all rejected, plus an explicit CGNAT check (100.64.0.0/10) so this
    does not depend on whether a given Python version folds CGNAT into
    ``is_private``.
    """
    addr = _unwrap_ip(ipaddress.ip_address(ip))
    if isinstance(addr, ipaddress.IPv4Address) and addr in _CGNAT_V4:
        return False
    return not (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_reserved
        or addr.is_multicast
        or addr.is_unspecified
    )


def _dedup_ips(infos: list[tuple]) -> list[str]:
    seen: set[str] = set()
    ips: list[str] = []
    for info in infos:
        ip = str(info[4][0])
        if ip not in seen:
            seen.add(ip)
            ips.append(ip)
    return ips


def _reject_host(scheme: str, host: str) -> tuple[str, str | None]:
    """Checks that need no DNS lookup. Returns (normalized_host, error)."""
    if scheme not in ("http", "https"):
        return host, "url must be http(s)"
    host = (host or "").strip().rstrip(".").lower()
    if not host or host == "localhost" or host.endswith(BLOCKED_SUFFIXES):
        return host, "url host is not public"
    return host, None


async def _getaddrinfo(host: str, port: int) -> list[tuple]:
    """DNS resolution hook, isolated so tests can mock it directly to
    simulate a rebinding resolver (public on the first call, private on a
    hypothetical second one) without touching real sockets."""
    return await asyncio.get_running_loop().getaddrinfo(
        host, port, type=socket.SOCK_STREAM
    )


def _getaddrinfo_sync(host: str, port: int) -> list[tuple]:
    """Sync counterpart of ``_getaddrinfo``, for ``resolve_public_ips_sync``."""
    return socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)


async def resolve_public_ips(
    scheme: str, host: str, port: int | None
) -> tuple[list[str], str | None]:
    """Resolve ``host`` exactly once and validate every address it came
    back with. Returns ``(ips, error)``: on error ``ips`` is empty and the
    caller MUST NOT connect at all. On success every IP in ``ips`` is
    public and the caller must connect to ``ips[0]`` -- and must NEVER
    re-resolve the hostname afterwards, which is exactly how DNS rebinding
    defeats a check-then-connect guard.
    """
    host, err = _reject_host(scheme, host)
    if err:
        return [], err
    try:
        ipaddress.ip_address(host)
        ips = [host]
    except ValueError:
        try:
            infos = await _getaddrinfo(host, port or (443 if scheme == "https" else 80))
        except OSError:
            return [], "url host does not resolve"
        ips = _dedup_ips(infos)
    if not ips or not all(_ip_is_public(ip) for ip in ips):
        return [], "url host is not public"
    return ips, None


def resolve_public_ips_sync(
    scheme: str, host: str, port: int | None
) -> tuple[list[str], str | None]:
    """Sync mirror of ``resolve_public_ips``, for ``PublicOnlySyncTransport``."""
    host, err = _reject_host(scheme, host)
    if err:
        return [], err
    try:
        ipaddress.ip_address(host)
        ips = [host]
    except ValueError:
        try:
            infos = _getaddrinfo_sync(host, port or (443 if scheme == "https" else 80))
        except OSError:
            return [], "url host does not resolve"
        ips = _dedup_ips(infos)
    if not ips or not all(_ip_is_public(ip) for ip in ips):
        return [], "url host is not public"
    return ips, None


async def check_public_host(scheme: str, host: str, port: int | None) -> str | None:
    """Back-compat convenience wrapper: error string, or ``None`` if
    ``host`` is public right now. Resolves but does NOT pin -- any caller
    that goes on to actually connect must use ``resolve_public_ips`` (or
    ``PublicOnlyTransport``/``PublicOnlySyncTransport``) and connect to the
    IP it returns, never re-resolve the hostname itself.
    """
    _, err = await resolve_public_ips(scheme, host, port)
    return err


def _pin_request(request: httpx.Request, pinned_ip: str) -> None:
    """Rewrite ``request`` in place to connect to ``pinned_ip`` while
    keeping the original Host header and setting ``sni_hostname`` so TLS
    SNI and certificate-hostname validation still target the real name."""
    original_host = request.url.host
    request.url = request.url.copy_with(host=pinned_ip)
    request.extensions["sni_hostname"] = original_host


class PublicOnlyTransport(httpx.AsyncHTTPTransport):
    """Async transport: resolve once, validate, pin to the first IP."""

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        ips, err = await resolve_public_ips(url.scheme, url.host, url.port)
        if err:
            raise BlockedURL(err, request=request)
        _pin_request(request, ips[0])
        return await super().handle_async_request(request)


class PublicOnlySyncTransport(httpx.HTTPTransport):
    """Sync mirror of ``PublicOnlyTransport``, for callers using
    ``httpx.Client`` instead of ``httpx.AsyncClient``. No call site in this
    codebase currently fetches a third-party URL synchronously (every one
    of them is async) -- kept so a future sync caller doesn't have to
    reinvent pinning, and to not leave a sync hole next to the async guard.
    """

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        ips, err = resolve_public_ips_sync(url.scheme, url.host, url.port)
        if err:
            raise BlockedURL(err, request=request)
        _pin_request(request, ips[0])
        return super().handle_request(request)
