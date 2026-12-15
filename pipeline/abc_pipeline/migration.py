"""Side-by-side migration of a schema-3 database to a governed database of the proposed production schema.

The source is only read. The destination is assembled in a staging directory next to it and appears by one atomic
rename after everything has been verified, so an interrupted migration leaves no usable partial database.

Evidence is carried unchanged: the schema-3 rows are migrated between the frozen definitions (additive), the derived
tables are computed from them with the current governance state, and waveform, asset and extraction-cache files are
copied by content. Every schema-3 table must hash exactly as in the source manifest. Historical snapshots stay in the
source directory, which is kept as the archive and as the rollback target."""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import uuid
from pathlib import Path
from typing import Any

from . import __version__, devstore, schema_history as sh, store
from .devingest import SYNTHETIC_MARKER
from .filechecks import FileChecks, snapshot_references
from .governance import GovernanceStore
from .release import PRODUCTION_SCHEMA_ID
from .schema_history.migrate import migrate

PROVENANCE_FILE = "migration_provenance.json"
PRODUCTION_CONFIRMATION = f"MIGRATE PRODUCTION SCHEMA 3 TO {PRODUCTION_SCHEMA_ID}"
STAGING_PREFIX = ".migrating-"
COPIED = ("waveforms", "assets", "cache")


class MigrationError(RuntimeError):
    pass


def _overlaps(a: Path, b: Path) -> bool:
    return a == b or a in b.parents or b in a.parents


def _copy_tree(source: Path, target: Path) -> int:
    if not source.is_dir():
        return 0
    shutil.copytree(source, target, ignore=shutil.ignore_patterns(store.TMP_PREFIX + "*"))
    return sum(1 for p in target.rglob("*") if p.is_file())


def migrate_database(source: Path, target: Path, governance: GovernanceStore, kind: str, *,
                     confirm: str = "", input_dirs: tuple[Path | None, ...] = ()) -> dict[str, Any]:
    """Create the governed database ``target`` (kind ``rehearsal`` or ``production``) from ``source``.
    ``input_dirs`` are the raw and register directories configured for the source: like the source itself, they must
    not declare themselves synthetic when ``kind`` is ``production``.
    Returns the provenance record that is also written into ``target``."""
    source, target = Path(os.path.realpath(source)), Path(os.path.realpath(target))
    if kind not in devstore.GOVERNED_KINDS:
        raise MigrationError(f"unknown kind {kind!r} ({', '.join(devstore.GOVERNED_KINDS)})")
    if kind == "production" and confirm != PRODUCTION_CONFIRMATION:
        raise MigrationError(f"a production migration needs confirm={PRODUCTION_CONFIRMATION!r} (and the "
                             "authorisation described in docs/M7_MIGRATION_PLAN.md)")
    if _overlaps(source, target):
        raise MigrationError("the destination must be separate from the source: the source is never written")
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise MigrationError(f"{target} exists and is not empty: a migration never overwrites")
    if kind == "production":
        for directory in (source, *input_dirs):
            found = next(Path(directory).rglob(SYNTHETIC_MARKER), None) if directory is not None else None
            if found is not None:
                raise MigrationError(f"{found.parent} is marked synthetic ({SYNTHETIC_MARKER}): it is never migrated to "
                                     "a production database. Nothing was written.")

    try:
        info = store.validate_current(source, deep=True)
    except store.SnapshotIntegrityError as exc:
        raise MigrationError(f"the source is not intact: {exc}") from exc
    if info is None:
        raise MigrationError(f"{source} holds no published schema-3 database")
    if info["schema_version"] != "3":
        raise MigrationError(f"the source is schema {info['schema_version']!r}: only a schema 3 database is migrated")
    snapshot = store.snapshot_path(source, info["snapshot_id"])
    ok, text = snapshot_references(snapshot, FileChecks(source))
    if not ok:
        raise MigrationError(f"the source is not intact: {text}")
    manifest = json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))
    state = governance.read_state()
    data, _report = migrate(store.load_current(source), "3", PRODUCTION_SCHEMA_ID)

    target.parent.mkdir(parents=True, exist_ok=True)
    prefix = f"{STAGING_PREFIX}{target.name}-"
    for leftover in target.parent.glob(prefix + "*"):                  # from a killed earlier attempt
        shutil.rmtree(leftover)
    staging = target.parent / (prefix + uuid.uuid4().hex[:8])
    try:
        devstore.init_governed_database(staging, kind)
        files = {name: _copy_tree(source / name, staging / name) for name in COPIED}
        result = devstore.publish(staging, data, state, f"migration-3-to-{PRODUCTION_SCHEMA_ID}")

        ok, text = snapshot_references(devstore.snapshot_path(staging, result.snapshot_id), FileChecks(staging))
        if not ok:
            raise MigrationError(f"the migrated copy is not intact: {text}")
        old = sh.definition("3")
        for name, expected in manifest["table_hashes"].items():
            rows = [{c: r.get(c) for c in old.tables[name].column_names} for r in result.tables[name]]
            if sh.table_hash(old, name, rows) != expected:
                raise MigrationError(f"evidence table {name} is not preserved: nothing was published")
        record = {
            "migration": f"{info['schema_version']} -> {PRODUCTION_SCHEMA_ID}", "kind": kind,
            "source_snapshot_id": info["snapshot_id"], "source_schema_version": info["schema_version"],
            "source_table_hashes": manifest["table_hashes"], "preserved_tables": len(manifest["table_hashes"]),
            "target_snapshot_id": result.snapshot_id, "target_schema_version": PRODUCTION_SCHEMA_ID,
            "target_schema_sha256": sh.definition(PRODUCTION_SCHEMA_ID).sha256,
            "governance_state_hash": state.state_hash, "files_copied": files, "pipeline_version": __version__,
            "migrated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat()}
        (staging / PROVENANCE_FILE).write_text(json.dumps(record, indent=1, sort_keys=True), encoding="utf-8")
        if target.exists():
            target.rmdir()
        os.replace(staging, target)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return record
