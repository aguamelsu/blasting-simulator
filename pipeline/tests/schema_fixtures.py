"""Synthetic snapshots built from the frozen schema definitions (no real values)."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from abc_pipeline import schema_history as sh

NOW = dt.datetime(2026, 1, 2, 3, 4, 5, tzinfo=dt.timezone.utc)
_PATTERN_VALUES = {r"[0-9a-f]{64}": "a" * 64, r"\d{2}:\d{2}(:\d{2})?": "10:30"}


def value_for(col: dict[str, Any], i: int) -> Any:
    if col.get("allowed"):
        return col["allowed"][0]
    if col.get("pattern"):
        return f"{i + 10:064x}" if col["pattern"] == r"[0-9a-f]{64}" else _PATTERN_VALUES[col["pattern"]]
    lo = col.get("min") or 0
    return {"string": f"{col['name']}-{i}", "int32": int(lo) + i, "int64": int(lo) + i, "float64": float(lo) + i + 0.5,
            "bool": i % 2 == 0, "date": dt.date(2026, 1, 1 + i), "timestamp": NOW}[col["dtype"]]


def rows_for(t: sh.TableDef, n: int, fill_nullable: bool = True) -> list[dict[str, Any]]:
    return [{c["name"]: (value_for(c, i) if (not c["nullable"] or fill_nullable) else None) for c in t.columns}
            for i in range(n)]


def rows_v3_compatible(schema_id: str, table: str, n: int) -> list[dict[str, Any]]:
    """Rows of an older schema whose shared columns satisfy the schema-3 constraints (so a migrated dataset can be
    checked against the known v3 constraints). Columns only the older schema has get generic values."""
    old, v3 = sh.definition(schema_id).tables[table], sh.definition("3").tables[table]
    spec = {c["name"]: c for c in v3.columns}
    return [{c["name"]: value_for(spec.get(c["name"], c), i) for c in old.columns} for i in range(n)]


def write_snapshot(out: Path, schema_id: str, data: dict[str, list[dict[str, Any]]], point: bool = True) -> tuple[str, Path]:
    """Write a snapshot exactly as a writer of that schema would (sid1/th1), optionally pointing CURRENT.json at it."""
    defn = sh.definition(schema_id)
    hashes, counts = {}, {}
    tmp = out / "snapshots" / ".build"
    tmp.mkdir(parents=True, exist_ok=True)
    for name, t in defn.tables.items():
        rows = data.get(name, [])
        pq.write_table(sh.to_arrow(t, rows), tmp / f"{name}.parquet")
        hashes[name], counts[name] = sh.table_hash(defn, name, rows), len(rows)
    sid = sh.snapshot_id_sid1(schema_id, hashes)
    (tmp / "manifest.json").write_text(json.dumps({"snapshot_id": sid, "schema_version": schema_id,
                                                   "row_counts": counts, "table_hashes": hashes}), encoding="utf-8")
    final = out / "snapshots" / sid
    tmp.rename(final)
    if point:
        (out / "CURRENT.json").write_text(json.dumps({"snapshot_id": sid, "previous_snapshot_id": None,
                                                     "published_by_run_id": "fixture", "schema_version": schema_id}))
    return sid, final


def file_state(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}
