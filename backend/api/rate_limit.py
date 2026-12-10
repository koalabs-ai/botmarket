"""Rate limiting via slowapi.

Public limits (no token): 10 req/s, 100/min, 1000/h per client IP.

The key is the REAL client address (api.client_ip), not the socket peer:
behind the edge the peer is always the proxy, which made the limit one
shared bucket for every visitor.
Excluded paths: /health, /.well-known/*, /llms.txt — these are critical for
discovery and must never 429.
"""

from __future__ import annotations

from slowapi import Limiter

from .client_ip import client_ip

limiter = Limiter(
    key_func=client_ip,
    default_limits=["1000/hour", "100/minute", "10/second"],
    # headers_enabled requires every limited endpoint to take `response: Response`,
    # which adds boilerplate. We emit X-RateLimit-* manually from the middleware.
    headers_enabled=False,
)

# Paths that bypass rate limiting (critical discovery surface).
EXEMPT_PATH_PREFIXES = (
    "/health",
    "/.well-known/",
    "/llms.txt",
    "/llms-full.txt",
    "/robots.txt",
    "/sitemap.xml",
    "/opensearch.xml",
    "/ceiba.json",
    "/openapi.json",
)


def is_exempt(path: str) -> bool:
    return any(path == p.rstrip("/") or path.startswith(p) for p in EXEMPT_PATH_PREFIXES)
