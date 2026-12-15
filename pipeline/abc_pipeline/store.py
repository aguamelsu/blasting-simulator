"""Snapshot-based Parquet storage with atomic multi-table publishing.

Layout (all under the output directory, never under the raw directory)::

    snapshots/<snapshot_id>/<table>.parquet + manifest.json   immutable, content-addressed
    CURRENT.json                                              pointer to the published snapshot
    logs/                                                     run logs (not scientific data)

Why snapshots: the dataset has several related tables (events, sources, flags,
...). Writing them one by one could leave them inconsistent if a run is
interrupted. Instead a run writes *all* tables into a temporary directory,
verifies them, renames it into ``snapshots/`` (atomic) and only then swaps
``CURRENT.json`` with ``os.replace`` (atomic). Readers always see either the old
complete snapshot or the new complete snapshot - never a mixture.

``snapshot_id`` is a hash of the table *contents* (no timestamps from the run),
so re-running on unchanged inputs yields the same id and publishes nothing:
scientific idempotency. Run logs live elsewhere and may differ per run.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from . import SCHEMA_VERSION
from . import fsretry
from . import schema_history as sh
from .schema_history.migrate import migrate
from .schemas import TABLES, empty_dataset, to_arrow

log = logging.getLogger("abc_pipeline.store")

CURRENT_FILE = "CURRENT.json"
SNAPSHOT_DIR = "snapshots"
TMP_PREFIX = ".tmp-"
# A development database (schema 4.dev-*, see devstore.py) carries this marker; production code refuses it.
DEV_MARKER = "DEVELOPMENT_DATABASE.json"
# A governed database (a proposed production schema, devstore.py); this schema-3 code refuses it too.
GOVERNED_MARKER = "GOVERNED_DATABASE.json"

Dataset = dict[str, list[dict[str, Any]]]


@dataclass(frozen=True)
class PublishResult:
    snapshot_id: str
    changed: bool
    previous_snapshot_id: str | None


def table_hash(name: str, rows: list[dict[str, Any]], columns: tuple[str, ...] | None = None) -> str:
    """Content hash (frozen algorithm ``th1``) of a table of the current schema."""
    schema = TABLES[name]
    return sh.table_hash_th1(rows, columns or schema.column_names, schema.primary_key)


def compute_snapshot_id(tables: Dataset) -> tuple[str, dict[str, str]]:
    hashes = {name: table_hash(name, tables.get(name, [])) for name in TABLES}
    return sh.snapshot_id_sid1(SCHEMA_VERSION, hashes), hashes


class SnapshotIntegrityError(RuntimeError):
    """A snapshot (or the CURRENT.json pointer) is missing, unreadable, inconsistent or of an unsupported schema.

    ``problems`` lists every defect found. Nothing is repaired, overwritten or deleted automatically: a person must
    decide (e.g. restore the snapshot from backup, or re-point CURRENT.json to an older valid snapshot)."""

    def __init__(self, where: str, problems: list[str]):
        self.where, self.problems = where, list(problems)
        super().__init__(f"Snapshot integrity check failed for {where}:\n  - " + "\n  - ".join(self.problems)
                         + "\nNo automatic repair was attempted; historical snapshots are never modified or deleted. "
                           "Restore the damaged files from a backup or point CURRENT.json at a valid snapshot.")


# Schema versions this code can read, and the schema version in which each table first existed (default "1").
# A table absent from a snapshot is legitimate ONLY if the snapshot's schema is older than the table's introduction
# (explicit migration: it is initialised empty in memory and written on the next publication). Any other missing
# table is corruption. Every snapshot is validated against the FROZEN definition of its own schema version
# (schema_history/v<N>.json): exact table set, exact columns/types/nullability, and the constraints that definition
# knows. Development schemas (4.dev-*) are never supported here.
SUPPORTED_SCHEMA_VERSIONS = sh.PRODUCTION_IDS
TABLE_INTRODUCED_IN = {"engineering_assets": "3", "engineering_asset_occurrences": "3"}


def required_tables(version: str) -> list[str]:
    return [n for n in TABLES if int(TABLE_INTRODUCED_IN.get(n, "1")) <= int(version)]


def _read_json(path: Path, what: str, problems: list[str]) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        problems.append(f"{what} is missing: {path}")
        return None
    except (OSError, ValueError) as exc:
        problems.append(f"{what} is unreadable or not valid JSON ({exc}): {path}")
        return None
    if not isinstance(data, dict):
        problems.append(f"{what} must be a JSON object: {path}")
        return None
    return data


def current_pointer(output_dir: Path) -> dict[str, Any] | None:
    """The validated CURRENT.json content, or None when no database has ever been initialised.

    Raises SnapshotIntegrityError for an invalid pointer, or when snapshots exist but the pointer is missing."""
    output_dir = Path(output_dir)
    if (output_dir / DEV_MARKER).exists():
        raise SnapshotIntegrityError(str(output_dir), [
            f"{output_dir} is a DEVELOPMENT database ({DEV_MARKER}); production code never reads or publishes "
            "development schemas - use abc_pipeline.devstore"])
    if (output_dir / GOVERNED_MARKER).exists():
        raise SnapshotIntegrityError(str(output_dir), [
            f"{output_dir} is a GOVERNED database ({GOVERNED_MARKER}, a proposed production schema); this schema-3 code never reads or "
            "publishes it - use abc_pipeline.devstore / abc_pipeline.research"])
    path = output_dir / CURRENT_FILE
    if not path.exists():
        snap_root = output_dir / SNAPSHOT_DIR
        existing = [c.name for c in snap_root.iterdir() if c.is_dir() and not c.name.startswith(TMP_PREFIX)] \
            if snap_root.is_dir() else []
        if existing:
            raise SnapshotIntegrityError(str(output_dir), [
                f"{CURRENT_FILE} is missing but snapshots exist ({', '.join(sorted(existing))}); refusing to treat "
                "the database as uninitialised"])
        return None
    problems: list[str] = []
    data = _read_json(path, CURRENT_FILE, problems)
    if data is not None:
        for key in ("snapshot_id", "schema_version"):
            if not isinstance(data.get(key), str) or not data[key]:
                problems.append(f"{CURRENT_FILE}: required string field {key!r} is missing or empty")
        sid = data.get("snapshot_id")
        if isinstance(sid, str) and not re.fullmatch(r"[0-9a-f]{16}", sid):
            problems.append(f"{CURRENT_FILE}: snapshot_id {sid!r} is not a 16-character hexadecimal identifier")
    if problems:
        raise SnapshotIntegrityError(str(path), problems)
    return data


def snapshot_path(output_dir: Path, snapshot_id: str) -> Path:
    return Path(output_dir) / SNAPSHOT_DIR / snapshot_id


def validate_snapshot(base: Path, snapshot_id: str, *, deep: bool = True,
                      pointer_schema_version: str | None = None) -> dict[str, Any]:
    """Check one snapshot directory and return ``{"schema_version", "tables", "columns"}``.

    Always (structural, reads only file footers - cheap): directory and manifest exist and are valid; manifest id equals
    the directory/pointer id and the identifier recomputed from the manifest hashes; schema version supported and equal
    to the pointer's; every table required by that version is declared and present; each Parquet file is readable,
    has the expected schema, and its row count equals the manifest.
    ``deep=True`` additionally reads every table and recomputes its content hash against the manifest (detects
    altered values that leave the file structurally intact)."""
    base = Path(base)
    problems: list[str] = []
    if not base.is_dir():
        raise SnapshotIntegrityError(str(base), [f"snapshot directory is missing: {base}"])
    man = _read_json(base / "manifest.json", "manifest.json", problems)
    if man is None:
        raise SnapshotIntegrityError(str(base), problems)
    for key, typ in (("snapshot_id", str), ("schema_version", str), ("row_counts", dict), ("table_hashes", dict)):
        if not isinstance(man.get(key), typ):
            problems.append(f"manifest.json: field {key!r} is missing or not a {typ.__name__}")
    if problems:
        raise SnapshotIntegrityError(str(base), problems)
    version = man["schema_version"]
    if man["snapshot_id"] != snapshot_id:
        problems.append(f"snapshot identifier mismatch: expected {snapshot_id}, manifest says {man['snapshot_id']}")
    if pointer_schema_version is not None and pointer_schema_version != version:
        problems.append(f"schema version mismatch: CURRENT.json says {pointer_schema_version}, manifest says {version}")
    if version not in SUPPORTED_SCHEMA_VERSIONS:
        hint = " (a development schema: production code never reads it; use abc_pipeline.devstore)" \
            if sh.is_development_id(version) else ""
        problems.append(f"unsupported schema version {version!r} (supported: {', '.join(SUPPORTED_SCHEMA_VERSIONS)})"
                        + hint)
        raise SnapshotIntegrityError(str(base), problems)
    defn = sh.definition(version)  # frozen definition of THIS snapshot's schema (hash-verified)

    hashes, counts = man["table_hashes"], man["row_counts"]
    recomputed = sh.snapshot_id_sid1(version, hashes)
    if recomputed != snapshot_id:
        problems.append(f"snapshot identifier {snapshot_id} is not the hash of the manifest's table hashes ({recomputed})")
    unknown = sorted(n for n in set(counts) | set(hashes) if n not in defn.tables)
    if unknown:
        problems.append(f"manifest declares tables that schema {version} does not define: {unknown}")

    columns: dict[str, tuple[str, ...]] = {}
    retired: dict[str, tuple[str, ...]] = {}
    loaded: dict[str, list[dict[str, Any]]] = {}
    for name in required_tables(version):
        t = defn.tables[name]
        path = base / f"{name}.parquet"
        if name not in counts or name not in hashes:
            problems.append(f"{name}: required table is not declared in the manifest")
            continue
        if not path.is_file():
            problems.append(f"{name}: required table file is missing ({path.name})")
            continue
        try:
            file_schema = pq.read_schema(path)
            nrows = pq.read_metadata(path).num_rows
        except Exception as exc:  # corrupted / truncated Parquet
            problems.append(f"{name}: Parquet file is unreadable ({type(exc).__name__}: {exc})")
            continue
        columns[name] = tuple(file_schema.names)
        if not file_schema.equals(t.arrow_schema(), check_metadata=False):
            what = "the schema" if version == SCHEMA_VERSION else f"the frozen schema-{version} definition"
            problems.append(f"{name}: columns/types do not match {what} (expected "
                            f"{[(f.name, str(f.type), f.nullable) for f in t.arrow_schema()]}, found "
                            f"{[(f.name, str(f.type), f.nullable) for f in file_schema]})")
            continue
        gone = [c for c in t.column_names if c not in TABLES[name].column_names]
        if gone:  # columns of an older schema that no longer exist: readable, reported, dropped on migration
            retired[name] = tuple(gone)
        if nrows != counts[name]:
            problems.append(f"{name}: row count {nrows} differs from manifest {counts[name]}")
            continue
        if deep:
            try:
                rows = pq.read_table(path).to_pylist()
            except Exception as exc:
                problems.append(f"{name}: Parquet data cannot be read ({type(exc).__name__}: {exc})")
                continue
            if sh.table_hash(defn, name, rows) != hashes[name]:
                problems.append(f"{name}: content hash differs from the manifest (data altered or corrupted)")
                continue
            problems += [f"constraint: {e}" for e in sh.validate_rows(t, rows)]
            loaded[name] = rows
    if deep and not problems:
        problems += [f"constraint: {e}" for e in sh.validate_foreign_keys(defn, loaded)]
    if problems:
        raise SnapshotIntegrityError(str(base), problems)
    return {"schema_version": version, "tables": list(columns), "columns": columns, "retired_columns": retired,
            "definition_sha256": defn.sha256, "definition_provenance": defn.provenance.get("method"),
            "unenforced_constraints": defn.unknown_constraints()}


def validate_current(output_dir: Path, *, deep: bool = True) -> dict[str, Any] | None:
    """Validate CURRENT.json and the snapshot it names. None when no database is initialised."""
    pointer = current_pointer(output_dir)
    if pointer is None:
        return None
    info = validate_snapshot(snapshot_path(output_dir, pointer["snapshot_id"]), pointer["snapshot_id"],
                             deep=deep, pointer_schema_version=pointer["schema_version"])
    return {**info, "snapshot_id": pointer["snapshot_id"], "deep": deep}


def load_current(output_dir: Path) -> Dataset | None:
    """Return the published dataset as ``{table: [row dicts]}``, or None if no database is initialised.

    The snapshot is fully validated first (deep). A table missing for any reason other than an explicitly supported
    schema migration raises SnapshotIntegrityError - it never silently becomes an empty table."""
    output_dir = Path(output_dir)
    info = validate_current(output_dir, deep=True)
    if info is None:
        return None
    base = snapshot_path(output_dir, info["snapshot_id"])
    data = {name: pq.read_table(base / f"{name}.parquet").to_pylist() for name in info["tables"]}
    if info["schema_version"] == SCHEMA_VERSION:
        tables = empty_dataset()
        tables.update(data)
        return tables
    # Explicit, deterministic migration between frozen definitions (schema_history/migrate.py); the snapshot on disk
    # is untouched. Columns of an older schema that no longer exist are reported and not carried over; columns and
    # tables added later start NULL / empty.
    tables, report = migrate(data, info["schema_version"], SCHEMA_VERSION)
    for name, cols in report.retired_columns.items():
        for col in cols:
            log.warning("Migration: column %s.%s no longer exists in schema %s and is not carried over",
                        name, col, SCHEMA_VERSION)
    return tables


def _cleanup_tmp(output_dir: Path) -> None:
    """Remove leftovers of interrupted runs (the run lock guarantees none is active)."""
    snap_root = output_dir / SNAPSHOT_DIR
    if snap_root.is_dir():
        for child in snap_root.iterdir():
            if child.name.startswith(TMP_PREFIX):
                shutil.rmtree(child, ignore_errors=True)
    for child in output_dir.glob(f"{CURRENT_FILE}.{TMP_PREFIX}*"):
        child.unlink(missing_ok=True)


def publish(output_dir: Path, tables: Dataset, run_id: str) -> PublishResult:
    """Atomically publish ``tables`` as the new current snapshot (no-op if identical)."""
    snap_root = output_dir / SNAPSHOT_DIR
    snap_root.mkdir(parents=True, exist_ok=True)
    _cleanup_tmp(output_dir)

    snapshot_id, hashes = compute_snapshot_id(tables)
    # A matching identifier is not proof of integrity: the current snapshot is validated (deep) before anything else,
    # so a damaged current snapshot can never be reported as "unchanged" nor silently built upon.
    current = validate_current(output_dir, deep=True)
    pointer = current_pointer(output_dir)
    previous = pointer["snapshot_id"] if pointer else None
    if previous == snapshot_id:
        log.info("Dataset unchanged (snapshot %s); nothing published", snapshot_id)
        return PublishResult(snapshot_id, False, previous)

    final = snap_root / snapshot_id
    if final.exists():  # reuse an existing directory only if it is intact; never overwrite or delete it
        validate_snapshot(final, snapshot_id, deep=True)
    else:
        tmp = snap_root / f"{TMP_PREFIX}{run_id}"
        tmp.mkdir()
        try:
            counts: dict[str, int] = {}
            for name, schema in TABLES.items():
                rows = tables.get(name, [])
                pq.write_table(to_arrow(schema, rows), tmp / f"{name}.parquet", compression="zstd")
                counts[name] = len(rows)
            for name, count in counts.items():  # verify before committing
                if pq.read_metadata(tmp / f"{name}.parquet").num_rows != count:
                    raise RuntimeError(f"Verification failed for table {name}")
            (tmp / "manifest.json").write_text(
                json.dumps({"snapshot_id": snapshot_id, "schema_version": SCHEMA_VERSION,
                            "row_counts": counts, "table_hashes": hashes}, indent=2),
                encoding="utf-8",
            )
            validate_snapshot(tmp, snapshot_id, deep=True)  # the new snapshot must pass the same checks as any reader
            # atomic: the snapshot appears complete or not at all (bounded retry of transient WinError 32/33, D08)
            fsretry.replace_with_retry(tmp, final, operation="snapshot publication", diagnostics_dir=output_dir / "logs")
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            raise

    # Commit point: atomically swap the pointer.
    new_pointer = output_dir / f"{CURRENT_FILE}.{TMP_PREFIX}{run_id}"
    with open(new_pointer, "w", encoding="utf-8") as handle:
        json.dump({"snapshot_id": snapshot_id, "previous_snapshot_id": previous,
                   "published_by_run_id": run_id, "schema_version": SCHEMA_VERSION}, handle, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    try:
        fsretry.replace_with_retry(new_pointer, output_dir / CURRENT_FILE, operation="CURRENT.json pointer",
                                   diagnostics_dir=output_dir / "logs")
    except BaseException:
        new_pointer.unlink(missing_ok=True)      # CURRENT.json is untouched: the previous snapshot stays current
        raise
    log.info("Published snapshot %s (previous: %s)", snapshot_id, previous)
    return PublishResult(snapshot_id, True, previous)
