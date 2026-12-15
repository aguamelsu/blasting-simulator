"""M7 - command line and configuration for governed databases, migration, backup and acceptance (synthetic only)."""

from __future__ import annotations

import json

import pytest

from abc_pipeline import cli, devstore, store
from abc_pipeline.config import ConfigError, load_config
from abc_pipeline.ingest import run_ingest
from m5_fixtures import Env, standard_event


@pytest.fixture
def env(tmp_path, monkeypatch):
    for name in ("RAW_DIR", "OUTPUT_DIR", "DEV_DIR", "DATABASE_DIR", "REGISTER_DIR", "CONFIG"):
        monkeypatch.delenv("ABC_PIPELINE_" + name, raising=False)
    raw = tmp_path / "raw"
    raw.mkdir()
    e = Env(tmp_path, raw)
    monkeypatch.setenv("ABC_PIPELINE_DECISIONS_DIR", str(e.cfg.decisions_dir))
    monkeypatch.setenv("ABC_PIPELINE_GOVERNANCE_DIR", str(e.cfg.governance_dir))
    standard_event(e)
    run_ingest(e.cfg)
    return e


def run(*argv) -> int:
    return cli.main([str(a) for a in argv])


def common(env):
    return ["--raw-dir", env.raw, "--output-dir", env.cfg.output_dir]


def test_migrate_then_ingest_verify_and_status_use_the_configured_database(tmp_path, env, capsys):
    db = tmp_path / "v4"
    assert run("migrate", *common(env), "--database", db, "--kind", "rehearsal") == 0
    before = store.current_pointer(env.cfg.output_dir)["snapshot_id"]
    standard_event(env, "EV2")
    assert run("ingest", *common(env), "--database", db, "--settle-seconds", 0) == 0
    assert run("verify", *common(env), "--database", db) == 0
    assert run("status", *common(env), "--database", db) == 0
    assert devstore.inspect(db)["manifest"]["schema_version"] == "5"
    assert store.current_pointer(env.cfg.output_dir)["snapshot_id"] == before       # schema 3 is not written
    assert "schema 5" in capsys.readouterr().out


def test_the_database_setting_of_a_config_file_points_ingestion_at_the_governed_database(tmp_path, env):
    db = tmp_path / "v4"
    run("migrate", *common(env), "--database", db, "--kind", "rehearsal")
    config = tmp_path / "pipeline.toml"
    config.write_text(f"database_dir = {json.dumps(str(db))}\n", encoding="utf-8")
    assert load_config(env={}, config_file=config).database_dir == db
    standard_event(env, "EV2")
    assert run("ingest", *common(env), "--config", config, "--settle-seconds", 0) == 0
    assert len(devstore.inspect(db)["tables"]["events"]) == 2


def test_the_database_option_never_creates_a_database_by_accident(tmp_path, env, capsys):
    assert run("ingest", *common(env), "--database", tmp_path / "nothing", "--settle-seconds", 0) == 3
    assert not (tmp_path / "nothing").exists() and "migrate" in capsys.readouterr().err
    assert run("ingest", *common(env), "--database", tmp_path / "a", "--dev-dir", tmp_path / "b") == 2


def test_database_dir_must_be_separate_from_raw_and_output(tmp_path):
    with pytest.raises(ConfigError, match="database_dir"):
        load_config({"output_dir": tmp_path / "out", "database_dir": tmp_path / "out" / "v4"}, env={})


def test_backup_verify_restore_from_the_command_line(tmp_path, env):
    backup, restored = tmp_path / "backup", tmp_path / "restored"
    assert run("backup", "create", "--out", backup, "--part", f"database={env.cfg.output_dir}",
               "--part", f"raw={env.raw}") == 0
    assert run("backup", "verify", "--path", backup) == 0
    assert run("backup", "restore", "--path", backup, "--out", restored) == 0
    assert store.load_current(restored / "database") == store.load_current(env.cfg.output_dir)
    (backup / "raw" / "extra").write_bytes(b"x")
    assert run("backup", "verify", "--path", backup) == 3


def test_accept_exits_with_the_outcome_of_the_manifest(tmp_path, env, capsys):
    db = tmp_path / "v4"
    run("migrate", *common(env), "--database", db, "--kind", "rehearsal")
    manifest = tmp_path / "m.json"
    for count, code in ((1, 0), (2, 3)):
        manifest.write_text(json.dumps({"abc_acceptance_manifest": 1, "checks": [
            {"id": "events", "check": "count", "table": "events", "count": count}]}), encoding="utf-8")
        assert run("accept", "--database", db, "--manifest", manifest) == code
    assert "expected 2 row(s), found 1" in capsys.readouterr().out


def test_an_unconfirmed_production_migration_is_refused(tmp_path, env, capsys):
    assert run("migrate", *common(env), "--database", tmp_path / "v4", "--kind", "production") == 3
    assert not (tmp_path / "v4").exists() and "confirm" in capsys.readouterr().err
