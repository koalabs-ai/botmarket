"""Public catalog export — JSONL / CSV dumps of the open catalog.

Pure module: no FastAPI import, no DB writes, no network. It only reads the
catalog tables and formats them, so the same code powers the HTTP endpoint
(`/v1/export`) and any offline dump.

Data licence: the licence text below is a PROPOSAL (CC-BY 4.0). It lives in
this single META constant so it can be changed in one place.

Attribution: every exported record carries its own `source` / `source_url`
(the catalogue it was gathered from) plus `sources` (the extra catalogues the
same record also appears in), so a consumer can always credit the origin.
"""

from __future__ import annotations

import csv
import io
import json

# Data licence for the exported catalog (proposal — change here only).
META = {
    "license": "CC-BY-4.0",
    "license_url": "https://creativecommons.org/licenses/by/4.0/",
    "attribution": (
        "Every record carries the catalogue it was gathered from in `source` "
        "and `source_url` (plus `sources` for the extra catalogues it also "
        "appears in). Credit the source of each record, and BotMarket, when "
        "reusing this data."
    ),
}

# kind -> table name
TABLES = {
    "mcps": "mcp_servers",
    "agents": "agents",
    "skills": "skills",
}

# Only these columns are exported, and only the ones the table actually has.
ALLOWED_COLUMNS = (
    "name",
    "slug",
    "description",
    "url",
    "github_url",
    "category",
    "stars",
    "source",
    "source_url",
    "sources",
)

# Column order used for the CSV header (subset of ALLOWED_COLUMNS).
CSV_COLUMNS = (
    "name",
    "slug",
    "description",
    "url",
    "github_url",
    "category",
    "stars",
    "source",
    "source_url",
    "sources",
)


def _table_columns(db, table: str) -> list[str]:
    """Column names of `table` (empty list when the table does not exist)."""
    rows = db.execute(f"PRAGMA table_info({table})").fetchall()
    cols = []
    for row in rows:
        # sqlite3.Row supports index access; plain tuples too.
        cols.append(row[1])
    return cols


def records(db, kind: str) -> list[dict]:
    """Public records of one catalog kind, ready to be dumped.

    Only `status='active'` rows are exported, and only rows that are
    `listed=1` when the table has a `listed` column. Records are ordered by
    id, so the dump is stable between runs.
    """
    table = TABLES.get(kind)
    if table is None:
        raise ValueError(f"unknown kind: {kind}")
    cols = _table_columns(db, table)
    if not cols:
        return []
    wanted = [c for c in ALLOWED_COLUMNS if c in cols]
    if not wanted:
        return []
    where = ["status='active'"] if "status" in cols else []
    if "listed" in cols:
        where.append("listed=1")
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    sql = (
        f"SELECT {', '.join(wanted)} FROM {table}{clause} ORDER BY id"
    )
    out = []
    for row in db.execute(sql).fetchall():
        rec = {}
        for i, col in enumerate(wanted):
            # sqlite3.Row supports key access; a plain connection (default row
            # factory) yields tuples, so fall back to positional access.
            try:
                value = row[col]
            except (IndexError, KeyError, TypeError):
                value = row[i]
            if isinstance(value, (bytes, bytearray)):
                value = value.decode("utf-8", "replace")
            rec[col] = value
        out.append(rec)
    return out


def to_jsonl(recs: list[dict]) -> str:
    """One JSON object per line (JSON Lines)."""
    lines = []
    for rec in recs:
        lines.append(json.dumps(rec, ensure_ascii=False, default=str))
    return "\n".join(lines) + ("\n" if lines else "")


def to_csv(recs: list[dict]) -> str:
    """CSV with a header row. Uses the csv module so commas and quotes in
    names/descriptions are escaped properly."""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(CSV_COLUMNS), extrasaction="ignore")
    writer.writeheader()
    for rec in recs:
        writer.writerow({col: rec.get(col) for col in CSV_COLUMNS})
    return buf.getvalue()
