"""SQLite helpers for botmarket-v3 backend."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

DB_PATH = os.getenv(
    "BOTMARKET_DB",
    str(Path(__file__).parent.parent / "data" / "botmarket.db"),
)


def get_db() -> sqlite3.Connection:
    """Open a SQLite connection with row_factory + WAL mode."""
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA foreign_keys=ON")
    return db
