"""Retención del historial de salud: el resumen conserva la tendencia."""
import sqlite3

from api.scripts import prune_health_history as p


class _KeepOpen:
    """run() cierra su conexión; en tests la reusamos para inspeccionarla."""

    def __init__(self, conn):
        self._conn = conn

    def __getattr__(self, name):
        return getattr(self._conn, name)

    def close(self):
        pass


def _db(tmp_path, rows):
    conn = sqlite3.connect(tmp_path / "t.db")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE agent_health_history (id INTEGER PRIMARY KEY AUTOINCREMENT,"
                 " agent_slug TEXT, ok INTEGER, latency_ms INTEGER, checked_at TEXT)")
    conn.executemany("INSERT INTO agent_health_history(agent_slug, ok, latency_ms, checked_at)"
                     " VALUES (?,?,?,?)", rows)
    conn.commit()
    return _KeepOpen(conn)


def test_cutoff_is_midnight_utc_keep_days_ago():
    from datetime import datetime, timezone
    now = datetime(2026, 9, 19, 15, 30, tzinfo=timezone.utc)
    assert p.cutoff_iso(7, now) == "2026-09-12T00:00:00Z"


def test_rollup_keeps_trend_and_deletes_old(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    recent = datetime.now(timezone.utc).strftime("%Y-%m-%dT00:00:00Z")  # fecha fija caducaba
    rows = [
        ("a", 1, 100, "2026-08-01T00:00:00Z"),
        ("a", 0, None, "2026-08-01T12:00:00Z"),
        ("a", 1, 300, "2026-08-01T23:00:00Z"),
        ("b", 1, 50, "2026-08-02T05:00:00Z"),
        ("a", 1, 70, recent),  # dentro de la ventana: se queda
    ]
    conn = _db(tmp_path, rows)
    monkeypatch.setattr(p, "get_db", lambda: conn)
    assert p.run(["--keep-days", "7"]) == 0
    daily = {(r["agent_slug"], r["day"]): r for r in conn.execute("SELECT * FROM agent_health_daily")}
    a = daily[("a", "2026-08-01")]
    assert (a["probes"], a["ok"], a["avg_latency_ms"], a["min_latency_ms"], a["max_latency_ms"]) == (3, 2, 200, 100, 300)
    assert a["first_checked_at"] == "2026-08-01T00:00:00Z" and a["last_checked_at"] == "2026-08-01T23:00:00Z"
    assert daily[("b", "2026-08-02")]["probes"] == 1
    left = [r[0] for r in conn.execute("SELECT checked_at FROM agent_health_history ORDER BY id")]
    assert left[-1] == recent and len(left) < len(rows)
    # del crudo viejo sólo queda muestra, y cada agente conserva la suya
    assert {r[0] for r in conn.execute(
        "SELECT agent_slug FROM agent_health_history WHERE checked_at < '2026-09-01'")} == {"a", "b"}


def test_rerun_is_idempotent_and_dry_run_writes_nothing(tmp_path, monkeypatch):
    conn = _db(tmp_path, [("a", 1, 10, "2026-08-01T00:00:00Z")])
    monkeypatch.setattr(p, "get_db", lambda: conn)
    assert p.run(["--dry-run"]) == 0
    assert conn.execute("SELECT COUNT(*) FROM agent_health_history").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM agent_health_daily").fetchone()[0] == 0
    assert p.run([]) == 0
    assert p.run([]) == 0  # segunda corrida: nada que borrar, resumen intacto
    assert conn.execute("SELECT COUNT(*) FROM agent_health_daily").fetchone()[0] == 1


def test_sample_is_per_agent_window_and_rerun_does_not_rollup_samples(tmp_path, monkeypatch):
    # 30 agentes sondeados cada hora durante 120 h, siempre en el mismo orden:
    # cada agente conserva 2 filas (una por ventana de 60 h), no sólo unos pocos.
    from datetime import datetime, timedelta, timezone
    epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
    t0 = epoch + timedelta(hours=60 * 8200)  # 2026-02-16: inicio exacto de una ventana de 60 h
    rows = [(f"ag{a}", 1, 10, (t0 + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M:%SZ"))
            for h in range(120) for a in range(30)]
    conn = _db(tmp_path, rows)
    monkeypatch.setattr(p, "get_db", lambda: conn)
    assert p.run(["--keep-days", "30", "--sample-hours", "60"]) == 0
    per_agent = dict(conn.execute(
        "SELECT agent_slug, COUNT(*) FROM agent_health_history GROUP BY agent_slug").fetchall())
    assert len(per_agent) == 30 and set(per_agent.values()) == {2}
    total = lambda: conn.execute("SELECT SUM(probes) FROM agent_health_daily").fetchone()[0]
    assert total() == 3600
    assert p.run(["--keep-days", "30", "--sample-hours", "60"]) == 0  # no re-resume ni re-muestrea
    assert total() == 3600
    assert conn.execute("SELECT COUNT(*) FROM agent_health_history").fetchone()[0] == 60


def test_default_keeps_30_days_raw():
    from datetime import datetime, timezone
    now = datetime(2026, 10, 14, 9, 0, tzinfo=timezone.utc)
    assert p.DEFAULT_KEEP_DAYS == 30 and p.DEFAULT_SAMPLE_HOURS == 60
    assert p.cutoff_iso(p.DEFAULT_KEEP_DAYS, now) == "2026-09-14T00:00:00Z"
