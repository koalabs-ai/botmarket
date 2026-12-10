"""Regression test: get_db must set busy_timeout (sqlite connect timeout).

Without it, two writers (ingest vs health probe) collide instantly with
OperationalError: database is locked (GlitchTip auto-ine#AUTO-INE-M).
"""

import sqlite3

from api.db import get_db


def test_get_db_sets_busy_timeout():
    db = get_db()
    try:
        timeout = db.execute("PRAGMA busy_timeout").fetchone()[0]
        assert timeout >= 30000, (
            f"get_db() busy_timeout={timeout} ms: too short — a writer holding the "
            "lock longer than this (daily ingest) raises 'database is locked' "
            "instead of waiting (GlitchTip auto-ine#AUTO-INE-M)"
        )
    finally:
        db.close()


def test_get_db_waits_for_lock_under_concurrent_writer(tmp_path, monkeypatch):
    """A write while another connection briefly holds the write lock must NOT raise."""
    import threading

    import api.db as dbmod

    path = tmp_path / "t.db"
    monkeypatch.setattr(dbmod, "DB_PATH", str(path))

    holder = sqlite3.connect(str(path), check_same_thread=False)
    holder.execute("PRAGMA journal_mode=WAL")
    holder.execute("CREATE TABLE t (v TEXT)")
    holder.execute("BEGIN IMMEDIATE")  # hold the write lock...

    def release_soon():
        holder.rollback()  # ...and let it go after 1 s
        holder.close()

    threading.Timer(1.0, release_soon).start()
    db = get_db()
    try:
        db.execute("INSERT INTO t VALUES ('x')")  # waits instead of raising
        db.commit()
    finally:
        db.close()
