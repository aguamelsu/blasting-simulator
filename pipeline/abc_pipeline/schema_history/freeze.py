"""Tools that produce frozen schema definitions (run by a developer, never by ingestion).

    python -m abc_pipeline.schema_history.freeze reconstruct --version 1 --snapshot DIR [--snapshot DIR ...]
    python -m abc_pipeline.schema_history.freeze check

* ``definition_from_schemas`` renders a definition from ``TableSchema`` objects (schema 3 and development schemas).
* ``reconstruct_from_snapshots`` reads ONLY Parquet footers and manifests of historical snapshots (read-only) and
  records exactly what they prove. It then verifies the reconstruction: every table's ``th1`` content hash recomputed
  with the recorded sort columns must equal the snapshot manifest (this reads the rows, still read-only).
* ``render`` produces the canonical file bytes; ``HASHES.json`` is updated only for a *new* identifier - an existing
  identifier whose bytes would change is refused.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any, Iterable

import pyarrow.parquet as pq

from . import ARROW_TO_DTYPE, HERE, SchemaDefinitionError, snapshot_id_sid1, table_hash_th1


def render(defn: dict[str, Any]) -> bytes:
    return (json.dumps(defn, indent=1, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")


def _column(c) -> dict[str, Any]:
    out: dict[str, Any] = {"name": c.name, "dtype": c.dtype, "nullable": c.nullable}
    for key in ("unit", "allowed", "pattern", "min", "max"):
        value = getattr(c, key)
        if value is not None:
            out[key] = list(value) if key == "allowed" else value
    return out


def definition_from_schemas(schema_id: str, status: str, tables: Iterable, introduced_in: dict[str, str],
                            provenance: dict[str, Any], snapshot_id_algorithm: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for t in tables:
        out[t.name] = {
            "introduced_in": introduced_in.get(t.name, "1"),
            "columns": [_column(c) for c in t.columns],
            "primary_key": list(t.primary_key),
            "hash_sort_columns": list(t.primary_key),
            "foreign_keys": [{"columns": list(fk.columns), "ref_table": fk.ref_table, "ref_columns": list(fk.ref_columns)}
                             for fk in t.foreign_keys],
            "column_constraints_status": "known",
        }
    return {"definition_format": 1, "schema_id": schema_id, "status": status, "provenance": provenance,
            "snapshot_id_algorithm": snapshot_id_algorithm, "table_hash_algorithm": "th1",
            "manifest_required_fields": ["row_counts", "schema_version", "snapshot_id", "table_hashes"], "tables": out}


def reconstruct_from_snapshots(version: str, snapshot_dirs: list[Path], sort_columns: dict[str, list[str]],
                               introduced_in: dict[str, str]) -> dict[str, Any]:
    """Definition of a historical schema from its snapshots. All snapshots must agree exactly."""
    found: dict[str, list] | None = None
    ids = []
    for d in snapshot_dirs:
        man = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
        if man.get("schema_version") != version:
            raise SchemaDefinitionError(f"{d.name}: manifest schema {man.get('schema_version')!r} != {version!r}")
        tables = {}
        for f in sorted(d.glob("*.parquet")):
            s = pq.read_schema(f)
            tables[f.stem] = [{"name": x.name, "dtype": ARROW_TO_DTYPE[str(x.type)], "nullable": x.nullable} for x in s]
        if set(tables) != set(man["table_hashes"]):
            raise SchemaDefinitionError(f"{d.name}: Parquet files {sorted(tables)} != manifest tables")
        if found is None:
            found = tables
        elif tables != found:
            raise SchemaDefinitionError(f"{d.name}: table structure differs from the other schema-{version} snapshots")
        ids.append(d.name)
    assert found is not None
    out = {name: {"introduced_in": introduced_in.get(name, "1"), "columns": cols, "primary_key": None,
                  "hash_sort_columns": sort_columns[name], "foreign_keys": None, "column_constraints_status": "unknown"}
           for name, cols in found.items()}
    return {"definition_format": 1, "schema_id": version, "status": "released",
            "provenance": {"method": "reconstructed_from_snapshots", "snapshots": sorted(ids),
                           "known": ["table set", "column names and order", "Arrow types", "declared nullability",
                                     "content-hash sort columns (verified against every manifest)"],
                           "unknown": ["primary keys", "foreign keys", "allowed values", "patterns", "value ranges"],
                           "notes": "Original code for this schema was never committed; unknown constraints are not "
                                    "enforced by validation."},
            "snapshot_id_algorithm": "sid1", "table_hash_algorithm": "th1",
            "manifest_required_fields": ["row_counts", "schema_version", "snapshot_id", "table_hashes"], "tables": out}


def verify_reconstruction(defn: dict[str, Any], snapshot_dirs: list[Path]) -> list[str]:
    """Recompute th1 hashes and the sid1 id of each snapshot with the definition (read-only). Returns problems."""
    problems = []
    for d in snapshot_dirs:
        man = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
        for name, t in defn["tables"].items():
            rows = pq.read_table(d / f"{name}.parquet").to_pylist()
            h = table_hash_th1(rows, tuple(c["name"] for c in t["columns"]), tuple(t["hash_sort_columns"]))
            if h != man["table_hashes"][name]:
                problems.append(f"{d.name}/{name}: th1 hash does not reproduce the manifest")
        if snapshot_id_sid1(defn["schema_id"], man["table_hashes"]) != d.name:
            problems.append(f"{d.name}: sid1 does not reproduce the snapshot id")
    return problems


def write_definition(schema_id: str, data: bytes, path: Path) -> None:
    """Write a new frozen definition and record its hash; refuse to change an existing identifier."""
    hashes_path = HERE / "HASHES.json"
    hashes = json.loads(hashes_path.read_text(encoding="utf-8")) if hashes_path.exists() else {}
    digest = hashlib.sha256(data).hexdigest()
    if schema_id in hashes and hashes[schema_id] != digest:
        raise SchemaDefinitionError(f"schema {schema_id!r} is frozen; its definition cannot change (create a new id)")
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_bytes(data)
    elif path.read_bytes() != data:
        raise SchemaDefinitionError(f"{path} exists with different content")
    hashes[schema_id] = digest
    # exact bytes with LF line ends: write_text would translate to CRLF on Windows (the file is -text, see .gitattributes)
    hashes_path.write_bytes((json.dumps(hashes, indent=1, sort_keys=True) + "\n").encode("utf-8"))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="abc_pipeline.schema_history.freeze")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("reconstruct")
    r.add_argument("--version", required=True)
    r.add_argument("--snapshot", action="append", required=True, type=Path)
    r.add_argument("--write", action="store_true")
    sub.add_parser("check")
    args = p.parse_args(argv)
    if args.cmd == "check":
        from . import definition, recorded_hashes
        for sid in recorded_hashes():
            d = definition(sid)
            print(f"{sid}: {d.status}, {len(d.tables)} tables, provenance {d.provenance.get('method')}, sha256 {d.sha256[:16]}")
        return 0
    from ..schemas import TABLES
    sort_cols = {n: list(t.primary_key) for n, t in TABLES.items()}
    defn = reconstruct_from_snapshots(args.version, args.snapshot, sort_cols, {})
    problems = verify_reconstruction(defn, args.snapshot)
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 3
    print(f"schema {args.version}: reconstruction reproduces {len(args.snapshot)} snapshot(s) exactly")
    if args.write:
        write_definition(args.version, render(defn), HERE / f"v{args.version}.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
