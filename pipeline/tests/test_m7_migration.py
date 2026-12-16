"""M7 §13 - side-by-side migration from production schema 3, backup, restore and recovery (synthetic only)."""

from __future__ import annotations

import hashlib
import json
import shutil

import pytest

from abc_pipeline import dbbackup, devingest, devstore, migration, research, store
from abc_pipeline.ingest import run_ingest
from governance_fixtures import OWNER
from m5_fixtures import Env, standard_event
from m7_fixtures import approve


def tree(path) -> dict[str, str]:
    return {p.relative_to(path).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(path.rglob("*")) if p.is_file()}


@pytest.fixture
def production(tmp_path):
    """A synthetic schema-3 production database built by production ingestion."""
    raw = tmp_path / "raw"
    raw.mkdir()
    env = Env(tmp_path, raw)
    standard_event(env)
    run_ingest(env.cfg)
    return env, env.cfg.output_dir


def run(env, source, target, **kw):
    return migration.migrate_database(source, target, env.gov, kw.pop("kind", "rehearsal"), **kw)


def test_migration_preserves_the_schema_3_evidence_and_leaves_the_source_untouched(tmp_path, production):
    env, source = production
    before = tree(source)
    report = run(env, source, tmp_path / "v4")
    assert tree(source) == before and store.load_current(source) is not None
    info = devstore.inspect(tmp_path / "v4")
    assert info["manifest"]["schema_version"] == "6" and info["snapshot_id"] == report["target_snapshot_id"]
    assert devstore.database_kind(tmp_path / "v4") == "rehearsal"
    old = store.load_current(source)
    for name, rows in old.items():
        assert len(info["tables"][name]) == len(rows), name
    provenance = json.loads((tmp_path / "v4" / migration.PROVENANCE_FILE).read_text(encoding="utf-8"))
    assert provenance["source_schema_version"] == "3" and provenance["preserved_tables"] == len(old)
    ok, lines = devingest.verify(tmp_path / "v4")
    assert ok, lines


def test_migration_is_deterministic(tmp_path, production):
    env, source = production
    a, b = run(env, source, tmp_path / "a"), run(env, source, tmp_path / "b")
    assert a["target_snapshot_id"] == b["target_snapshot_id"]


def test_an_interrupted_migration_leaves_no_destination_and_runs_again(tmp_path, production, monkeypatch):
    env, source = production
    before = tree(source)

    def fail(*_a, **_k):
        raise KeyboardInterrupt

    monkeypatch.setattr(devstore, "publish", fail)
    with pytest.raises(KeyboardInterrupt):
        run(env, source, tmp_path / "v4")
    assert not (tmp_path / "v4").exists() and not list(tmp_path.glob(".migrating-*")) and tree(source) == before
    monkeypatch.undo()
    (tmp_path / ".migrating-v4-leftover").mkdir()                       # as left by a killed process
    run(env, source, tmp_path / "v4")
    assert not list(tmp_path.glob(".migrating-*"))


def test_an_existing_or_overlapping_destination_is_refused(tmp_path, production):
    env, source = production
    (tmp_path / "used").mkdir()
    (tmp_path / "used" / "x.txt").write_text("x", encoding="utf-8")
    for target in (tmp_path / "used", source, source / "inside", source.parent):
        with pytest.raises(migration.MigrationError):
            run(env, source, target)


def test_only_a_schema_3_source_is_migrated(tmp_path, production, monkeypatch):
    """Otherwise the preservation check could not be made and would be skipped."""
    env, source = production
    real = store.validate_current
    monkeypatch.setattr(store, "validate_current", lambda *a, **k: {**real(*a, **k), "schema_version": "2"})
    with pytest.raises(migration.MigrationError, match="schema 3"):
        run(env, source, tmp_path / "v4")
    assert not (tmp_path / "v4").exists()


def test_a_damaged_source_is_not_migrated(tmp_path, production):
    env, source = production
    waveform = next((source / "waveforms").rglob("*.parquet"))
    waveform.write_bytes(b"not parquet")
    with pytest.raises(migration.MigrationError, match="referenced files"):
        run(env, source, tmp_path / "v4")
    assert not (tmp_path / "v4").exists()


def test_a_production_migration_needs_confirmation_and_refuses_synthetic_governance(tmp_path, production):
    env, source = production
    with pytest.raises(migration.MigrationError, match="confirm"):
        run(env, source, tmp_path / "v4", kind="production")
    with pytest.raises(devstore.DevStoreError, match="synthetic"):
        run(env, source, tmp_path / "v4", kind="production", confirm=migration.PRODUCTION_CONFIRMATION)
    assert not (tmp_path / "v4").exists()


def test_ingestion_continues_incrementally_in_the_migrated_database(tmp_path, production):
    env, source = production
    run(env, source, tmp_path / "v4")
    standard_event(env, "EV2")
    report = devingest.run(env.cfg, dev_dir=tmp_path / "v4", governance_store=env.gov)
    info = devstore.inspect(tmp_path / "v4")
    assert report.publication["schema"] == "6" and info["manifest"]["schema_version"] == "6"
    assert {e["event_id"] for e in info["tables"]["events"]} == {"EV1", "EV2"}
    assert devstore.database_kind(tmp_path / "v4") == "rehearsal"


def test_validated_access_on_a_migrated_rehearsal_is_labelled_non_operational(tmp_path, production):
    env, source = production
    approve(env.gov, research.SPECS["primary_ppv"], by=_engineer(env))
    run(env, source, tmp_path / "v4")
    ds = research.validated(tmp_path / "v4", "primary_ppv", governance=env.gov)
    assert ds.rows == [] and ds.status == "missing_required_evidence"
    assert "rehearsal" in ds.metadata["operational_status"]


def _engineer(env) -> str:
    from governance_fixtures import ENGINEER, with_engineer
    with_engineer(env.gov)
    return ENGINEER


# ---------------- backup and restore ----------------
def parts(env, database):
    return {"database": database, "raw": env.raw, "decisions": env.gov.decisions_dir,
            "governance": env.gov.governance_dir}


def test_a_backup_verifies_and_restores_a_usable_copy(tmp_path, production):
    env, source = production
    run(env, source, tmp_path / "v4")
    backup = dbbackup.create(parts(env, tmp_path / "v4"), tmp_path / "backup")
    assert dbbackup.verify(backup) == []
    restored = dbbackup.restore(backup, tmp_path / "restored")
    assert set(restored) == {"database", "raw", "decisions", "governance"}
    assert tree(restored["database"]) == tree(tmp_path / "v4") and tree(restored["raw"]) == tree(env.raw)
    ok, lines = devingest.verify(restored["database"])
    assert ok, lines
    from abc_pipeline.governance import GovernanceStore
    copy = GovernanceStore(restored["decisions"], restored["governance"])
    assert copy.read_state().state_hash == env.gov.read_state().state_hash


def test_the_schema_3_database_can_be_backed_up_and_restored_too(tmp_path, production):
    _env, source = production
    backup = dbbackup.create({"database": source}, tmp_path / "backup")
    restored = dbbackup.restore(backup, tmp_path / "restored")
    assert store.load_current(restored["database"]) == store.load_current(source)


@pytest.mark.parametrize("damage", ["alter", "delete", "add"])
def test_a_damaged_backup_is_reported_and_never_restored(tmp_path, production, damage):
    env, source = production
    backup = dbbackup.create({"database": source}, tmp_path / "backup")
    victim = next((backup / "database").rglob("*.parquet"))
    if damage == "alter":
        victim.write_bytes(victim.read_bytes() + b"x")
    elif damage == "delete":
        victim.unlink()
    else:
        (backup / "database" / "extra.bin").write_bytes(b"x")
    assert dbbackup.verify(backup)
    with pytest.raises(dbbackup.BackupError):
        dbbackup.restore(backup, tmp_path / "restored")
    assert not (tmp_path / "restored").exists()


def test_backup_and_restore_never_overwrite(tmp_path, production):
    env, source = production
    backup = dbbackup.create({"database": source}, tmp_path / "backup")
    with pytest.raises(dbbackup.BackupError):
        dbbackup.create({"database": source}, backup)
    with pytest.raises(dbbackup.BackupError):
        dbbackup.create({"database": source}, source / "inside")
    (tmp_path / "busy").mkdir()
    (tmp_path / "busy" / "x").write_text("x", encoding="utf-8")
    with pytest.raises(dbbackup.BackupError):
        dbbackup.restore(backup, tmp_path / "busy")


def test_an_interrupted_backup_leaves_nothing_that_looks_complete(tmp_path, production, monkeypatch):
    _env, source = production

    def fail(*_a, **_k):
        raise KeyboardInterrupt

    monkeypatch.setattr(shutil, "copy2", fail)
    with pytest.raises(KeyboardInterrupt):
        dbbackup.create({"database": source}, tmp_path / "backup")
    assert not (tmp_path / "backup").exists()

def test_a_manifest_cannot_name_a_part_outside_the_backup(tmp_path):
    (tmp_path / "raw").mkdir()
    (tmp_path / "raw" / "a.txt").write_text("x")
    backup = dbbackup.create({"raw": tmp_path / "raw"}, tmp_path / "backup")
    path = backup / dbbackup.MANIFEST
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["parts"] = {"..": "directory"}
    path.write_text(json.dumps(manifest), encoding="utf-8")
    assert "not a plain word" in dbbackup.verify(backup)[0]
    with pytest.raises(dbbackup.BackupError):
        dbbackup.restore(backup, tmp_path / "restored")
