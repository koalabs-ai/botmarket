"""BotMarket's own access log — separate from Caddy's shared, 24h-rotating log.

Caddy's log is shared by 118 sites and keeps no history, so there is no way
to answer "who calls botmarket.bot externally" (plan KPI 2: external MCP /
/v1 callers per week). Touching the Caddy route is off-limits for this item
(sensitive path, see item 932ab7a1) — this logs from inside the app instead,
to its OWN SQLite file (BOTMARKET_ACCESS_DB), never the catalog DB.

Writes must never slow or break a request: `log_middleware` only enqueues a
row (in-memory, bounded); a background task batches real commits. A write
failure here is swallowed and counted (`writer.write_errors`), not raised.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import re
import secrets
import sqlite3
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Lock
from typing import Optional
from urllib.parse import parse_qsl

from .client_ip import client_ip as _client_ip

ACCESS_DB_PATH = os.getenv(
    "BOTMARKET_ACCESS_DB",
    str(Path(__file__).parent.parent / "data" / "access.db"),
)

RETENTION_DAYS = 35
QUEUE_MAXSIZE = 2000
BATCH_SIZE = 200
BATCH_INTERVAL_S = 1.0
UA_TRUNCATE = 200

INSERT_SQL = (
    "INSERT INTO access_log(ts, method, path, status, duration_ms, "
    "ua_class, ua, client_ip_hash, route_kind) VALUES (?,?,?,?,?,?,?,?,?)"
)

# Known crawlers/bots. Not exhaustive — good enough to keep them out of the
# "human" bucket; anything unrecognized that isn't a browser UA falls to
# "unknown" rather than being guessed as a bot.
_BOT_UA_RE = re.compile(
    r"bot|spider|crawl|slurp|facebookexternalhit|curl/|wget/|python-requests|"
    r"httpx|libwww-perl|scrapy|go-http-client|axios/|node-fetch",
    re.IGNORECASE,
)
_HUMAN_UA_RE = re.compile(r"mozilla|chrome/|safari/|firefox/|edg/|opr/", re.IGNORECASE)

_WELL_KNOWN_PATHS = (
    "/llms.txt", "/llms-full.txt", "/robots.txt", "/sitemap.xml",
    "/opensearch.xml", "/ceiba.json", "/openapi.json",
)


def get_access_db() -> sqlite3.Connection:
    """Open the access-log SQLite file — separate from botmarket.db."""
    Path(ACCESS_DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(ACCESS_DB_PATH)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    return db


def ensure_schema(db: sqlite3.Connection) -> None:
    db.execute(
        "CREATE TABLE IF NOT EXISTS access_log("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "ts TEXT NOT NULL, "
        "method TEXT NOT NULL, "
        "path TEXT NOT NULL, "
        "status INTEGER NOT NULL, "
        "duration_ms INTEGER NOT NULL, "
        "ua_class TEXT NOT NULL, "
        "ua TEXT, "
        "client_ip_hash TEXT, "
        "route_kind TEXT NOT NULL"
        ")"
    )
    db.execute("CREATE INDEX IF NOT EXISTS idx_access_log_ts ON access_log(ts)")
    db.commit()


def prune_old(db: sqlite3.Connection, keep_days: int = RETENTION_DAYS,
              now: Optional[datetime] = None) -> int:
    """Delete rows older than `keep_days`. Returns rows deleted."""
    now = now or datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=keep_days)).isoformat()
    cur = db.execute("DELETE FROM access_log WHERE ts < ?", (cutoff,))
    db.commit()
    return cur.rowcount


def classify_ua(ua: str) -> str:
    """human | bot | koa-internal | unknown."""
    if not ua:
        return "unknown"
    if ua.startswith("koa-internal/"):
        return "koa-internal"
    if _BOT_UA_RE.search(ua):
        return "bot"
    if _HUMAN_UA_RE.search(ua):
        return "human"
    return "unknown"


def route_kind(path: str) -> str:
    """mcp | api | well-known | other."""
    if path.startswith("/mcp"):
        return "mcp"
    if path.startswith("/.well-known/") or path in _WELL_KNOWN_PATHS:
        return "well-known"
    if path.startswith("/v1") or path.startswith("/api"):
        return "api"
    return "other"


def sanitize_path(path: str, query_string) -> str:
    """Path plus query PARAMETER NAMES only — never their values."""
    qs = query_string.decode() if isinstance(query_string, bytes) else query_string
    if not qs:
        return path
    names = sorted({k for k, _ in parse_qsl(qs, keep_blank_values=True)})
    if not names:
        return path
    return f"{path}?{','.join(names)}"


def _salt_path() -> Path:
    return Path(ACCESS_DB_PATH).with_name("access-salt.bin")


def _load_or_create_salt() -> bytes:
    path = _salt_path()
    try:
        return path.read_bytes()
    except FileNotFoundError:
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        # Another worker won the race to create it.
        return path.read_bytes()
    try:
        salt = secrets.token_bytes(32)
        os.write(fd, salt)
    finally:
        os.close(fd)
    os.chmod(path, 0o600)
    return salt


_salt_cache: Optional[bytes] = None


def _get_salt() -> bytes:
    global _salt_cache
    if _salt_cache is None:
        _salt_cache = _load_or_create_salt()
    return _salt_cache


def reset_salt_cache() -> None:
    """Test hook: forget the cached salt so a new ACCESS_DB_PATH gets its own."""
    global _salt_cache
    _salt_cache = None


def hash_ip(ip: str, salt: bytes, when: Optional[datetime] = None) -> str:
    """sha256(ip + day + salt) — never the raw IP. Rotates daily via `day`."""
    when = when or datetime.now(timezone.utc)
    day = when.strftime("%Y-%m-%d")
    return hashlib.sha256(f"{ip}|{day}|".encode() + salt).hexdigest()


class AccessLogWriter:
    """In-memory bounded buffer + a background task that batches commits.

    `enqueue` never blocks and never raises — a full buffer just drops and
    counts. `flush` (sync, lock-protected) does the actual write and is safe
    to call from any thread, which is what makes it usable both from the
    background task's event loop and directly from tests.
    """

    def __init__(self, maxsize: int = QUEUE_MAXSIZE):
        self._lock = Lock()
        self._items: deque = deque()
        self._maxsize = maxsize
        self.dropped = 0
        self.write_errors = 0
        self._task: Optional[asyncio.Task] = None
        self._prune_task: Optional[asyncio.Task] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None

    def enqueue(self, row: tuple) -> None:
        with self._lock:
            if len(self._items) >= self._maxsize:
                self.dropped += 1
                return
            self._items.append(row)

    def flush(self) -> int:
        with self._lock:
            if not self._items:
                return 0
            batch = list(self._items)
            self._items.clear()
        self._write_batch(batch)
        return len(batch)

    def _write_batch(self, batch: list[tuple]) -> None:
        try:
            db = get_access_db()
        except Exception:
            self.write_errors += len(batch)
            return
        try:
            ensure_schema(db)
            db.executemany(INSERT_SQL, batch)
            db.commit()
        except Exception:
            self.write_errors += len(batch)
        finally:
            db.close()

    def _prune_once(self) -> None:
        try:
            db = get_access_db()
        except Exception:
            self.write_errors += 1
            return
        try:
            ensure_schema(db)
            prune_old(db)
        except Exception:
            self.write_errors += 1
        finally:
            db.close()

    async def _run_forever(self) -> None:
        while True:
            n = self.flush()
            await asyncio.sleep(0 if n >= BATCH_SIZE else BATCH_INTERVAL_S)

    async def _prune_forever(self) -> None:
        while True:
            await asyncio.sleep(86400)
            await asyncio.to_thread(self._prune_once)

    def ensure_started(self) -> None:
        """Idempotent; re-arms if the running loop changed (e.g. between tests)."""
        loop = asyncio.get_running_loop()
        if self._loop is not loop:
            self._loop = loop
            self._task = None
            self._prune_task = None
        if self._task is None or self._task.done():
            self._task = loop.create_task(self._run_forever())
        if self._prune_task is None or self._prune_task.done():
            self._prune_task = loop.create_task(self._prune_forever())


writer = AccessLogWriter()


def _record(request, status_code: int, elapsed_s: float) -> None:
    ua_raw = (request.headers.get("user-agent") or "")[:UA_TRUNCATE]
    client_ip = _client_ip(request)
    row = (
        datetime.now(timezone.utc).isoformat(),
        request.method,
        sanitize_path(request.url.path, request.url.query),
        int(status_code),
        int(elapsed_s * 1000),
        classify_ua(ua_raw),
        ua_raw,
        hash_ip(client_ip, _get_salt()) if client_ip else "",
        route_kind(request.url.path),
    )
    writer.enqueue(row)


async def log_middleware(request, call_next):
    writer.ensure_started()
    start = time.monotonic()
    response = await call_next(request)
    try:
        _record(request, response.status_code, time.monotonic() - start)
    except Exception:
        writer.write_errors += 1
    return response
