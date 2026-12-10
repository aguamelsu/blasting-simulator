"""Deterministic, pure schema migrations between frozen definitions.

A migration never touches files: it maps an in-memory dataset ``{table: [rows]}`` of one schema to the next.
Rules (additive, as every production migration so far):

* a column that exists in both definitions keeps its value unchanged (identifiers and original values preserved);
* a column added by the newer definition is NULL;
* a column that no longer exists ("retired") is dropped from the migrated rows and reported - the historical
  snapshot keeps it on disk;
* a table introduced by the newer definition starts empty; a table that the older definition requires but the dataset
  lacks is an error (never silently empty).

Production chain: 1 -> 2 -> 3. A development definition is reached from 3 with the same step function.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from . import PRODUCTION_IDS, SchemaDefinition, SchemaDefinitionError, definition

Dataset = dict[str, list[dict[str, Any]]]


@dataclass
class MigrationReport:
    steps: list[tuple[str, str]] = field(default_factory=list)
    retired_columns: dict[str, list[str]] = field(default_factory=dict)
    added_columns: dict[str, list[str]] = field(default_factory=dict)
    added_tables: list[str] = field(default_factory=list)
    # NOT NULL columns introduced by a later schema cannot be filled without inventing values; they are left NULL and
    # reported. (In production all such columns belong to derived tables that ingestion recomputes from the sources.)
    unfilled_required_columns: dict[str, list[str]] = field(default_factory=dict)


def migrate_step(data: Dataset, src: SchemaDefinition, dst: SchemaDefinition, report: MigrationReport) -> Dataset:
    missing = [n for n in src.tables if n not in data]
    if missing:
        raise SchemaDefinitionError(f"dataset lacks tables required by schema {src.schema_id}: {missing}")
    out: Dataset = {}
    for name, t in dst.tables.items():
        if name not in src.tables:
            out[name] = []
            report.added_tables.append(name)
            continue
        old_cols = src.tables[name].column_names
        new_cols = t.column_names
        added = [c for c in new_cols if c not in old_cols]
        retired = [c for c in old_cols if c not in new_cols]
        if added:
            report.added_columns.setdefault(name, []).extend(added)
            required = [c["name"] for c in t.columns if c["name"] in added and not c["nullable"]]
            if required and data[name]:
                report.unfilled_required_columns.setdefault(name, []).extend(required)
        if retired:
            report.retired_columns.setdefault(name, []).extend(retired)
        out[name] = [{c: (row.get(c) if c in old_cols else None) for c in new_cols} for row in data[name]]
    report.steps.append((src.schema_id, dst.schema_id))
    return out


def path(from_id: str, to_id: str) -> list[str]:
    """Schema ids from ``from_id`` to ``to_id`` inclusive (production chain, optionally ending in a dev schema)."""
    if from_id not in PRODUCTION_IDS:
        raise SchemaDefinitionError(f"migrations start from a released production schema, not {from_id!r}")
    end = to_id if to_id in PRODUCTION_IDS else PRODUCTION_IDS[-1]
    if int(end) < int(from_id):
        raise SchemaDefinitionError(f"downgrade {from_id} -> {to_id} is not supported (roll back the pointer instead)")
    ids = [str(v) for v in range(int(from_id), int(end) + 1)]
    if to_id not in PRODUCTION_IDS:
        definition(to_id)  # must exist and be intact
        ids.append(to_id)
    return ids


def migrate(data: Dataset, from_id: str, to_id: str) -> tuple[Dataset, MigrationReport]:
    report = MigrationReport()
    ids = path(from_id, to_id)
    current = {n: [dict(r) for r in rows] for n, rows in data.items()}   # never mutate the caller's rows
    for a, b in zip(ids, ids[1:]):
        current = migrate_step(current, definition(a), definition(b), report)
    return current, report
