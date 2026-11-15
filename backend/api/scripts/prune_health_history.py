"""Retención de `agent_health_history`: resumen por día y borrado del crudo.

La sonda escribe una fila por agente y por ping. A 3,615 agentes cada 5
minutos eso eran 45 M de filas y 2.1 GB de los 2.2 GB de la base (2026-09-19)
— el 94 %, para una franja de salud que sólo mira tendencia.

Este script conserva la tendencia y tira el detalle viejo:

  1. `agent_health_daily` (agent_slug, day): probes, ok, avg/min/max latencia,
     first/last del día. Una vez por agente+día (ver abajo).
  2. Borra de `agent_health_history` lo anterior a `--keep-days` (default 30)
     salvo una muestra: la primera fila de cada agente por ventana de
     `--sample-hours` (default 60). Con la sonda horaria eso es ~1 de cada 60
     filas, y cada agente conserva la suya (un `rowid % 60` global sólo
     muestreaba ~1/15 de los agentes, porque cada tick inserta ~3,615 filas en
     el mismo orden). Decisión c88f7d13 (the maintainer, 2026-10-13): 30 días crudos +
     muestreo 1/60 + poda diaria.
  3. `--vacuum` compacta el archivo (necesita espacio libre ~= tamaño de la
     base; corre fuera de la ventana de la sonda).

Uso:
    python3 -m api.scripts.prune_health_history --dry-run
    python3 -m api.scripts.prune_health_history --keep-days 30 --sample-hours 60 --vacuum

Un día se resume una sola vez (cuando cruza el corte): tras la poda sólo quedan
sus muestras, y volver a resumirlas pisaría el conteo real con 1/60 de él.

Corre diario por `deploy/botmarket-health-prune.timer`.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone

from api.db import get_db

DEFAULT_KEEP_DAYS = 30
DEFAULT_SAMPLE_HOURS = 60

# Fuera de la muestra: lo viejo que no es la primera fila de su agente en su
# ventana. Idempotente: la muestra que ya quedó es el MIN de su ventana.
DOOMED = """
  FROM agent_health_history
 WHERE checked_at < :cutoff
   AND id NOT IN (
       SELECT MIN(id) FROM agent_health_history
        WHERE checked_at < :cutoff
        GROUP BY agent_slug,
                 CAST((julianday(checked_at) - 2440587.5) * 24 / :hours AS INTEGER))
"""

DDL = """
CREATE TABLE IF NOT EXISTS agent_health_daily (
    agent_slug TEXT NOT NULL,
    day TEXT NOT NULL,
    probes INTEGER NOT NULL,
    ok INTEGER NOT NULL,
    avg_latency_ms INTEGER,
    min_latency_ms INTEGER,
    max_latency_ms INTEGER,
    first_checked_at TEXT,
    last_checked_at TEXT,
    PRIMARY KEY (agent_slug, day)
)
"""

ROLLUP = """
INSERT INTO agent_health_daily
    (agent_slug, day, probes, ok, avg_latency_ms, min_latency_ms, max_latency_ms,
     first_checked_at, last_checked_at)
SELECT agent_slug,
       substr(checked_at, 1, 10) AS day,
       COUNT(*),
       SUM(CASE WHEN ok = 1 THEN 1 ELSE 0 END),
       CAST(AVG(latency_ms) AS INTEGER),
       MIN(latency_ms),
       MAX(latency_ms),
       MIN(checked_at),
       MAX(checked_at)
  FROM agent_health_history h
 WHERE checked_at < ?
   AND NOT EXISTS (SELECT 1 FROM agent_health_daily d
                    WHERE d.agent_slug = h.agent_slug
                      AND d.day = substr(h.checked_at, 1, 10))
 GROUP BY agent_slug, day
ON CONFLICT(agent_slug, day) DO UPDATE SET
    probes = excluded.probes,
    ok = excluded.ok,
    avg_latency_ms = excluded.avg_latency_ms,
    min_latency_ms = excluded.min_latency_ms,
    max_latency_ms = excluded.max_latency_ms,
    first_checked_at = excluded.first_checked_at,
    last_checked_at = excluded.last_checked_at
"""


def cutoff_iso(keep_days: int, now: datetime | None = None) -> str:
    """Medianoche UTC de hace `keep_days` días: sólo se resume día completo."""
    now = now or datetime.now(timezone.utc)
    day = (now - timedelta(days=keep_days)).date()
    return f"{day.isoformat()}T00:00:00Z"


def run(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--keep-days", type=int, default=DEFAULT_KEEP_DAYS)
    ap.add_argument("--sample-hours", type=int, default=DEFAULT_SAMPLE_HOURS,
                    help="del crudo viejo conserva la 1a fila por agente cada N horas")
    ap.add_argument("--dry-run", action="store_true", help="resume y cuenta, sin escribir")
    ap.add_argument("--vacuum", action="store_true", help="compacta el archivo al final")
    ns = ap.parse_args(argv)

    if ns.sample_hours < 1:
        ap.error("--sample-hours debe ser >= 1")
    cutoff = cutoff_iso(ns.keep_days)
    db = get_db()
    try:
        db.execute(DDL)
        before = db.execute("SELECT COUNT(*) FROM agent_health_history").fetchone()[0]
        params = {"cutoff": cutoff, "hours": ns.sample_hours}
        old = db.execute("SELECT COUNT(*)" + DOOMED, params).fetchone()[0]
        db.execute(ROLLUP, (cutoff,))
        days = db.execute("SELECT COUNT(*) FROM agent_health_daily").fetchone()[0]
        if ns.dry_run:
            db.rollback()
            print(f"prune-health dry-run: cutoff={cutoff} filas={before} a_borrar={old} "
                  f"resumen_filas={days} (nada escrito)")
            return 0
        db.execute("DELETE" + DOOMED, params)
        db.commit()
        after = db.execute("SELECT COUNT(*) FROM agent_health_history").fetchone()[0]
        print(f"prune-health: cutoff={cutoff} borradas={before - after} quedan={after} "
              f"resumen_filas={days}")
        if ns.vacuum:
            db.execute("VACUUM")
            print("prune-health: vacuum ok")
        return 0
    except Exception as exc:  # noqa: BLE001 — CLI boundary
        db.rollback()
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(run())
