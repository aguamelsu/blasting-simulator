"""Frozen schema definitions (M4B.1).

Every schema that has ever been written to disk has one immutable JSON definition in this package:

* ``v1.json``, ``v2.json``  - released production schemas, **reconstructed** from the historical snapshots (their code was
  never committed). Only what a Parquet file proves is recorded as known (table set, column names/order, types,
  nullability, content-hash sort columns verified against the stored manifests); allowed values, primary and foreign
  keys are recorded as ``unknown`` and are not enforced.
* ``v3.json``               - released production schema, generated from ``schemas.py`` at commit 3408572 (all
  constraints known).
* ``dev/<id>.json``         - development schemas (M4B-M4E). Their identifiers are never plain integers
  (``4.dev-m4b.1``), so they cannot be mistaken for a released production schema and production code refuses them.

``HASHES.json`` records the SHA-256 of every definition file; a released or development definition can never change
under the same identifier (enforced by tests and by :func:`definition`).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import pyarrow as pa

HERE = Path(__file__).resolve().parent
PRODUCTION_IDS = ("1", "2", "3")
PROPOSED_IDS = ("4", "5", "6")     # proposed production schemas (governed databases only, devstore); 6 supersedes 5 and 4
DTYPES = {
    "string": pa.string(), "int32": pa.int32(), "int64": pa.int64(), "float64": pa.float64(), "bool": pa.bool_(),
    "date": pa.date32(), "timestamp": pa.timestamp("us", tz="UTC"),
}
ARROW_TO_DTYPE = {str(v): k for k, v in DTYPES.items()}
DEV_ID_PATTERN = re.compile(r"\d+\.dev-[a-z0-9]+\.\d+")


class SchemaDefinitionError(RuntimeError):
    """A frozen definition is missing, altered, or an identifier is unknown."""


@dataclass(frozen=True)
class TableDef:
    name: str
    introduced_in: str
    columns: tuple[dict[str, Any], ...]
    primary_key: tuple[str, ...] | None
    hash_sort_columns: tuple[str, ...]
    foreign_keys: tuple[dict[str, Any], ...] | None
    column_constraints_known: bool

    @property
    def column_names(self) -> tuple[str, ...]:
        return tuple(c["name"] for c in self.columns)

    def arrow_schema(self) -> pa.Schema:
        return pa.schema([pa.field(c["name"], DTYPES[c["dtype"]], nullable=c["nullable"]) for c in self.columns])


@dataclass(frozen=True)
class SchemaDefinition:
    schema_id: str
    status: str                       # released | development
    provenance: dict[str, Any]
    snapshot_id_algorithm: str
    table_hash_algorithm: str
    tables: dict[str, TableDef]
    sha256: str
    raw: dict[str, Any]

    @property
    def is_development(self) -> bool:
        return self.status == "development"

    def unknown_constraints(self) -> dict[str, list[str]]:
        """Which constraint kinds this definition cannot prove (reconstructed definitions)."""
        out: dict[str, list[str]] = {}
        for t in self.tables.values():
            kinds = []
            if t.primary_key is None:
                kinds.append("primary_key")
            if t.foreign_keys is None:
                kinds.append("foreign_keys")
            if not t.column_constraints_known:
                kinds.append("allowed_values/pattern/range")
            if kinds:
                out[t.name] = kinds
        return out


def _file_for(schema_id: str) -> Path:
    if schema_id in PRODUCTION_IDS + PROPOSED_IDS:
        return HERE / f"v{schema_id}.json"
    if DEV_ID_PATTERN.fullmatch(schema_id):
        return HERE / "dev" / f"{schema_id}.json"
    raise SchemaDefinitionError(f"unknown schema identifier {schema_id!r}")


@lru_cache(maxsize=None)
def recorded_hashes() -> dict[str, str]:
    return json.loads((HERE / "HASHES.json").read_text(encoding="utf-8"))


def known_ids() -> tuple[str, ...]:
    return tuple(recorded_hashes())


def is_development_id(schema_id: str) -> bool:
    return bool(DEV_ID_PATTERN.fullmatch(schema_id or ""))


@lru_cache(maxsize=None)
def definition(schema_id: str) -> SchemaDefinition:
    """Load a frozen definition and verify it against ``HASHES.json`` (an altered file is refused)."""
    path = _file_for(schema_id)
    if schema_id not in recorded_hashes():
        raise SchemaDefinitionError(f"schema {schema_id!r} has no recorded definition hash")
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != recorded_hashes()[schema_id]:
        raise SchemaDefinitionError(f"frozen definition {path.name} was modified (sha256 {digest} != recorded "
                                    f"{recorded_hashes()[schema_id]}); definitions are immutable - add a new id instead")
    raw = json.loads(data.decode("utf-8"))
    if raw.get("schema_id") != schema_id:
        raise SchemaDefinitionError(f"{path.name} declares schema_id {raw.get('schema_id')!r}")
    tables = {}
    for name, t in raw["tables"].items():
        tables[name] = TableDef(
            name=name, introduced_in=t["introduced_in"], columns=tuple(t["columns"]),
            primary_key=None if t["primary_key"] is None else tuple(t["primary_key"]),
            hash_sort_columns=tuple(t["hash_sort_columns"]),
            foreign_keys=None if t["foreign_keys"] is None else tuple(t["foreign_keys"]),
            column_constraints_known=t["column_constraints_status"] == "known")
    return SchemaDefinition(schema_id, raw["status"], raw["provenance"], raw["snapshot_id_algorithm"],
                            raw["table_hash_algorithm"], tables, digest, raw)


# --------------------------------------------------------------------------- #
# Hashing (frozen algorithms)
# --------------------------------------------------------------------------- #
def _json_default(value: Any) -> str:
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def table_hash_th1(rows: list[dict[str, Any]], columns: tuple[str, ...], sort_columns: tuple[str, ...]) -> str:
    """Algorithm ``th1`` - the content hash used by every snapshot written so far (schemas 1-3). Frozen: do not change.
    Rows are ordered by the string form of ``sort_columns`` (absent columns sort as ''), serialised with
    ``json.dumps(sort_keys=True, ensure_ascii=False)``."""
    def key(r: dict[str, Any]) -> tuple:
        return tuple("" if r.get(c) is None else str(r.get(c)) for c in sort_columns)
    ordered = sorted(rows, key=key)
    payload = json.dumps([{c: r.get(c) for c in columns} for r in ordered],
                         sort_keys=True, default=_json_default, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def table_hash(defn: SchemaDefinition, name: str, rows: list[dict[str, Any]],
               columns: tuple[str, ...] | None = None) -> str:
    if defn.table_hash_algorithm != "th1":
        raise SchemaDefinitionError(f"unknown table hash algorithm {defn.table_hash_algorithm!r}")
    t = defn.tables[name]
    return table_hash_th1(rows, columns or t.column_names, t.hash_sort_columns)


def snapshot_id_sid1(schema_id: str, hashes: dict[str, str]) -> str:
    """Algorithm ``sid1`` (schemas 1-3): first 16 hex of sha256(version | name:hash ...)."""
    return hashlib.sha256((schema_id + "|" + "|".join(f"{n}:{h}" for n, h in sorted(hashes.items()))).encode()
                          ).hexdigest()[:16]


def sort_rows(t: TableDef, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(rows, key=lambda r: tuple("" if r.get(c) is None else str(r.get(c)) for c in t.hash_sort_columns))


def to_arrow(t: TableDef, rows: list[dict[str, Any]]) -> pa.Table:
    ordered = sort_rows(t, rows)
    return pa.table({c["name"]: [r.get(c["name"]) for r in ordered] for c in t.columns}, schema=t.arrow_schema())


# --------------------------------------------------------------------------- #
# Constraint validation (only what the definition marks as known)
# --------------------------------------------------------------------------- #
_PY = {"string": (str,), "int32": (int,), "int64": (int,), "float64": (int, float), "bool": (bool,),
       "date": (dt.date,), "timestamp": (dt.datetime,)}


def validate_rows(t: TableDef, rows: list[dict[str, Any]], limit: int = 20) -> list[str]:
    """Known constraints of one table: nullability and type always; allowed/pattern/range and primary-key uniqueness
    only when the definition knows them."""
    errors: list[str] = []
    seen: set[tuple] = set()
    for i, row in enumerate(rows):
        if len(errors) >= limit:
            break
        where = f"{t.name}[{i}]"
        if t.primary_key is not None:
            key = tuple(row.get(c) for c in t.primary_key)
            if key in seen:
                errors.append(f"{where}: duplicate primary key {key}")
            seen.add(key)
        for c in t.columns:
            v = row.get(c["name"])
            if v is None:
                if not c["nullable"]:
                    errors.append(f"{where}.{c['name']}: NULL in non-nullable column")
                continue
            ok = _PY[c["dtype"]]
            if not isinstance(v, ok) or (c["dtype"] != "bool" and isinstance(v, bool)) or (
                    c["dtype"] == "date" and isinstance(v, dt.datetime)):
                errors.append(f"{where}.{c['name']}: {type(v).__name__} is not {c['dtype']}")
                continue
            if not t.column_constraints_known:
                continue
            if c.get("allowed") is not None and v not in c["allowed"]:
                errors.append(f"{where}.{c['name']}: {v!r} not in {tuple(c['allowed'])}")
            if c.get("pattern") is not None and not re.fullmatch(c["pattern"], str(v)):
                errors.append(f"{where}.{c['name']}: {v!r} does not match {c['pattern']}")
            if c.get("min") is not None and isinstance(v, (int, float)) and v < c["min"]:
                errors.append(f"{where}.{c['name']}: {v} < {c['min']}")
            if c.get("max") is not None and isinstance(v, (int, float)) and v > c["max"]:
                errors.append(f"{where}.{c['name']}: {v} > {c['max']}")
    return errors


def validate_foreign_keys(defn: SchemaDefinition, tables: dict[str, list[dict[str, Any]]], limit: int = 20) -> list[str]:
    errors: list[str] = []
    for name, t in defn.tables.items():
        for fk in t.foreign_keys or ():
            targets = {tuple(r.get(c) for c in fk["ref_columns"]) for r in tables.get(fk["ref_table"], [])}
            for i, row in enumerate(tables.get(name, [])):
                value = tuple(row.get(c) for c in fk["columns"])
                if any(v is None for v in value) or value in targets:
                    continue
                errors.append(f"{name}[{i}]: foreign key {tuple(fk['columns'])}={value} not found in {fk['ref_table']}")
                if len(errors) >= limit:
                    return errors
    return errors
