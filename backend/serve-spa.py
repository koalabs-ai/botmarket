#!/usr/bin/env python3
"""serve-spa.py — tiny SPA-aware static server.

Like `python -m http.server` but:
- Strips trailing slash and tries `<path>.html` then `<path>/index.html`.
- Serves the SPA shell for routes the client renders from a slug. Any other unknown path gets the
  shell with a 404, so a crawler or an agent can tell the page does not exist.
- Caches static assets aggressively (`_app/immutable/*` is content-hashed).
"""
import http.server
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from api import spa_head  # noqa: E402  (stdlib-only module: this script runs with the system python3)

PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
ROOT = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else Path(".").resolve()
# Bind localhost by default (KOA rule #24: no 0.0.0.0 except the Caddy edge). Override with
# BOTMARKET_SPA_HOST if the proxy lives off-box. The API listens on the same host (:8251).
HOST = os.getenv("BOTMARKET_SPA_HOST", "127.0.0.1")
# A wildcard bind address is not a place to connect to: fall back to loopback.
API_BASE = os.getenv("BOTMARKET_API_BASE", f"http://{HOST if HOST not in ('', '0.0.0.0', '::') else '127.0.0.1'}:8251")

os.chdir(ROOT)


class SpaHandler(http.server.SimpleHTTPRequestHandler):
    _fallback = False
    _orig_path = "/"

    def _html_target(self):
        """The HTML file this request resolves to, or None for assets/other files."""
        p = self.path.split("?", 1)[0]
        if p.endswith(".html"):
            return ROOT / p.lstrip("/")
        full = (ROOT / p.lstrip("/")).resolve()
        if full.is_dir() and (full / "index.html").exists():
            return full / "index.html"
        return None

    def _serve_html(self, head_only):
        """Serve an HTML page with its own canonical/OG/JSON-LD. True if handled.

        Unknown paths that fell back to the SPA shell are left untouched (nothing true to say
        about them), except detail routes (/skill/x, /mcp/x, /agent/x), which are enriched
        from the API and answer 404 when the API says the slug does not exist.
        """
        target = self._html_target()
        if target is None or not target.is_file():
            return False
        if self._fallback and not spa_head.is_client_route(self._orig_path):
            raw = target.read_bytes()
            self.send_response(404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            if not head_only:
                self.wfile.write(raw)
            return True
        if self._fallback and spa_head.detail_route(self._orig_path) is None:
            return False
        status, body = spa_head.render(target.read_text(encoding="utf-8"), self._orig_path, API_BASE)
        raw = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        if not head_only:
            self.wfile.write(raw)
        return True

    def _resolve_spa_path(self):
        """Mutate self.path so it points to a file the base handler can serve.
        Returns False if the path is outside ROOT (caller should 403)."""
        path = self.path.split("?", 1)[0]
        self._orig_path = path
        self._fallback = False
        rel = path.lstrip("/")
        full = (ROOT / rel).resolve()

        if ROOT not in full.parents and full != ROOT:
            return False

        # Exact file → leave as-is
        if full.is_file():
            return True

        # Directory containing index.html → leave as-is, base handler will pick it
        if full.is_dir() and (full / "index.html").exists():
            return True

        # <path>.html (e.g. /guia → /guia.html)
        no_slash = rel.rstrip("/")
        candidate = ROOT / f"{no_slash}.html"
        if candidate.is_file():
            self.path = "/" + str(candidate.relative_to(ROOT))
            return True

        # SPA fallback → 200.html (adapter-static fallback) so JS router takes over
        # without serving the prerendered home as a substitute for unknown paths.
        self._fallback = True
        if (ROOT / "200.html").exists():
            self.path = "/200.html"
        elif (ROOT / "index.html").exists():
            self.path = "/index.html"
        return True

    def do_GET(self):  # noqa: N802
        if not self._resolve_spa_path():
            self.send_error(403)
            return
        if self._serve_html(head_only=False):
            return
        return super().do_GET()

    def do_HEAD(self):  # noqa: N802
        if not self._resolve_spa_path():
            self.send_error(403)
            return
        if self._serve_html(head_only=True):
            return
        return super().do_HEAD()

    def end_headers(self):
        # Long-cache hashed assets (paths under _app/immutable/...)
        if "/_app/immutable/" in self.path:
            self.send_header("Cache-Control", "public, max-age=31536000, immutable")
        else:
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def log_message(self, format, *args):
        # Quieter logs — only errors
        if isinstance(args[1], str) and args[1].startswith(("4", "5")):
            super().log_message(format, *args)


if __name__ == "__main__":
    addr = (HOST, PORT)
    print(f"[serve-spa] {ROOT} on {HOST}:{PORT}", flush=True)
    # Threaded: a slow API lookup for one detail page must never stall static files for everyone else.
    http.server.ThreadingHTTPServer(addr, SpaHandler).serve_forever()
