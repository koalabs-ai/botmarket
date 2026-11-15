"""Rate limiting via slowapi.

Public limits (no token): 10 req/s, 100/min, 1000/h per IP.
Excluded paths: /health, /.well-known/*, /llms.txt — these are critical for
discovery and must never 429.
"""

from __future__ import annotations

from slowapi import Limiter
from slowapi.util import get_remote_address

limiter = Limiter(
    key_func=get_remote_address,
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
