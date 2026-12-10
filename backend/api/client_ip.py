"""Real client address behind the botmarket.bot edge.

The request path in production is:

    client -> Cloudflare -> Caddy (the edge proxy) -> the VM forwarder (NAT) -> uvicorn

so `request.client.host` is always the NAT gateway (100.64.1.1) or the
edge itself (100.64.1.1), never the visitor. That collapsed the per-IP rate
limit into one shared bucket and made every submission look like it came
from the same machine.

Caddy 2.10 ignores X-Forwarded-For from an untrusted remote (Cloudflare is
not in its `trusted_proxies`) and sends upstream `X-Forwarded-For: <the
address Caddy saw>`, which is a Cloudflare edge address. Cloudflare's own
`CF-Connecting-IP` header passes through Caddy untouched.

Resolution, in order:

1. If the direct peer is NOT a trusted proxy, the peer is the client. Every
   forwarding header is ignored, so nobody outside the proxy chain can spoof
   an address by sending headers straight to the API.
2. Walk X-Forwarded-For from the right, skipping trusted proxies. The first
   untrusted hop is the address the edge saw.
3. If that hop is a Cloudflare edge address and `CF-Connecting-IP` is a valid
   IP, that header is the client. A request that bypasses Cloudflare and hits
   Caddy directly carries its own address in X-Forwarded-For (not a
   Cloudflare one), so a forged CF-Connecting-IP is ignored.
4. Otherwise the hop from step 2 is the client.

Configuration (comma-separated CIDRs or addresses):

- BOTMARKET_TRUSTED_PROXIES: direct peers whose forwarding headers we read.
  Default: loopback, the libvirt NAT gateway on the server (100.64.1.1) and the
  Caddy edge on the tailnet (100.64.1.1). Those are only reachable from the
  hypervisor / tailnet, never from the public internet.
- BOTMARKET_CLOUDFLARE_RANGES: edge ranges whose CF-Connecting-IP we accept.
  Default: Cloudflare's published list (cloudflare.com/ips-v4, /ips-v6,
  fetched 2026-11-18). Set to an empty string to never trust it.
"""

from __future__ import annotations

import ipaddress
import os
from functools import lru_cache
from typing import Iterable, Optional, Union

DEFAULT_TRUSTED_PROXIES = "127.0.0.1/32,::1/128,100.64.1.1/32,100.64.1.1/32"

DEFAULT_CLOUDFLARE_RANGES = ",".join(
    [
        "173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22", "103.31.4.0/22",
        "141.101.64.0/18", "108.162.192.0/18", "190.93.240.0/20", "188.114.96.0/20",
        "197.234.240.0/22", "198.41.128.0/17", "162.158.0.0/15", "104.16.0.0/13",
        "104.24.0.0/14", "172.64.0.0/13", "131.0.72.0/22",
        "2400:cb00::/32", "2606:4700::/32", "2803:f800::/32", "2405:b500::/32",
        "2405:8100::/32", "2a06:98c0::/29", "2c0f:f248::/32",
    ]
)

Network = Union[ipaddress.IPv4Network, ipaddress.IPv6Network]


def _parse_networks(spec: str) -> tuple[Network, ...]:
    nets: list[Network] = []
    for part in (spec or "").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            nets.append(ipaddress.ip_network(part, strict=False))
        except ValueError:
            # A typo in the env must not take the API down; it just trusts less.
            continue
    return tuple(nets)


@lru_cache(maxsize=8)
def _networks(spec: str) -> tuple[Network, ...]:
    return _parse_networks(spec)


def trusted_proxies() -> tuple[Network, ...]:
    return _networks(os.getenv("BOTMARKET_TRUSTED_PROXIES", DEFAULT_TRUSTED_PROXIES))


def cloudflare_ranges() -> tuple[Network, ...]:
    return _networks(os.getenv("BOTMARKET_CLOUDFLARE_RANGES", DEFAULT_CLOUDFLARE_RANGES))


def _parse_ip(value: str) -> Optional[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    value = (value or "").strip()
    if not value:
        return None
    # "[2001:db8::1]:443" / "1.2.3.4:5678" forms some proxies emit.
    if value.startswith("[") and "]" in value:
        value = value[1 : value.index("]")]
    elif value.count(":") == 1 and "." in value:
        value = value.split(":", 1)[0]
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return None
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        return ip.ipv4_mapped
    return ip


def _in(ip, nets: Iterable[Network]) -> bool:
    return any(ip.version == n.version and ip in n for n in nets)


def resolve(peer: str, headers) -> str:
    """Pure resolver: `peer` is the direct TCP peer, `headers` a case-insensitive
    mapping (Starlette Headers) or a plain dict with lower-case keys."""
    peer_ip = _parse_ip(peer)
    if peer_ip is None:
        return peer or ""
    proxies = trusted_proxies()
    if not _in(peer_ip, proxies):
        return str(peer_ip)

    xff = headers.get("x-forwarded-for") or ""
    hops = [h for h in (p.strip() for p in xff.split(",")) if h]
    candidate = None
    for raw in reversed(hops):
        ip = _parse_ip(raw)
        if ip is None:
            # Garbage in the chain: stop trusting anything left of it.
            break
        if _in(ip, proxies):
            continue
        candidate = ip
        break
    if candidate is None:
        return str(peer_ip)

    if _in(candidate, cloudflare_ranges()):
        cf = _parse_ip(headers.get("cf-connecting-ip") or "")
        if cf is not None:
            return str(cf)
    return str(candidate)


def client_ip(request) -> str:
    """Real client address for a Starlette/FastAPI request ('' if unknown)."""
    peer = request.client.host if request.client else ""
    return resolve(peer, request.headers)


def is_trusted_proxy(ip: str) -> bool:
    """True when `ip` is one of the configured proxies (i.e. not a real client)."""
    parsed = _parse_ip(ip)
    return parsed is not None and _in(parsed, trusted_proxies())
