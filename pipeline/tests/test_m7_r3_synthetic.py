"""M7 R3 - a synthetic declaration survives migration and configuration changes. Synthetic only."""

from __future__ import annotations

import json

import pytest

from abc_pipeline import cli, devstore, research
from abc_pipeline.ingest import run_ingest
from m5_fixtures import Env, standard_event
from m6_fixtures import present
from m7_fixtures import approve, engineer_store, publish
from test_m6_eligibility import direct_report, verify

PRIMARY = research.SPECS["primary_ppv"]


@pytest.mark.parametrize("where", ["raw", "output"])
def test_a_marked_schema_3_input_is_never_migrated_to_production(tmp_path, monkeypatch, capsys, where):
    """The marker sits at the root of the raw or database directory, so no registered source path carries it."""
    for name in ("RAW_DIR", "OUTPUT_DIR", "DEV_DIR", "DATABASE_DIR", "REGISTER_DIR", "CONFIG"):
        monkeypatch.delenv("ABC_PIPELINE_" + name, raising=False)
    raw = tmp_path / "raw"
    raw.mkdir()
    env = Env(tmp_path, raw)
    monkeypatch.setenv("ABC_PIPELINE_DECISIONS_DIR", str(env.cfg.decisions_dir))
    monkeypatch.setenv("ABC_PIPELINE_GOVERNANCE_DIR", str(env.cfg.governance_dir))
    standard_event(env)
    run_ingest(env.cfg)
    ({"raw": raw, "output": env.cfg.output_dir}[where] / "SYNTHETIC_DATA.txt").write_text("x", encoding="utf-8")
    from abc_pipeline.migration import PRODUCTION_CONFIRMATION
    code = cli.main(["migrate", "--raw-dir", str(raw), "--output-dir", str(env.cfg.output_dir), "--database",
                     str(tmp_path / "prod"), "--kind", "production", "--confirm", PRODUCTION_CONFIRMATION])
    assert code == 3 and not (tmp_path / "prod").exists()
    assert "SYNTHETIC_DATA.txt" in capsys.readouterr().err


def test_synthetic_source_paths_keep_a_database_non_operational(tmp_path):
    store = engineer_store(tmp_path)
    b, dep = direct_report()
    present(b.d)
    b.d["source_paths"][0]["relative_path"] = "EV1/Synthetic/a.pdf"
    verify(store, b.d, dep)
    approve(store, PRIMARY)
    ds = research.validated(publish(tmp_path, store, b.d), PRIMARY, governance=store)
    assert "synthetic source paths" in ds.metadata["operational_status"]


def test_renaming_the_marker_of_a_rehearsal_database_does_not_make_synthetic_material_operational(tmp_path):
    store = engineer_store(tmp_path)
    b, dep = direct_report()
    present(b.d)
    verify(store, b.d, dep)
    approve(store, PRIMARY)
    db = devstore.init_governed_database(tmp_path / "db", "rehearsal")
    devstore.publish(db, b.d, store.read_state(), "syn")
    marker = db / "GOVERNED_DATABASE.json"
    data = json.loads(marker.read_text(encoding="utf-8"))
    marker.write_text(json.dumps({**data, "kind": "production"}), encoding="utf-8")
    status = research.validated(db, PRIMARY, governance=store).metadata["operational_status"]
    assert status.startswith("non_operational") and "synthetic identities" in status
