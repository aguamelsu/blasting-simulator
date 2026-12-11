"""M4B.4 - development schema 4.dev-m4b.1 in isolated development databases (synthetic data only)."""

from __future__ import annotations

import datetime as dt
import json
import shutil

import pyarrow.parquet as pq
import pytest

from abc_pipeline import devstore, schema_history as sh
from abc_pipeline.governance import RECOVERY_CONFIRMATION, GovernanceError, GovernanceStore
from abc_pipeline.governance.backup import restore
from abc_pipeline.governance.fingerprint import EvidenceContext
from abc_pipeline.governance.tables import DEV_SCHEMA_ID
from abc_pipeline.store import SnapshotIntegrityError, current_pointer
from governance_fixtures import (DEP, ENGINEER, OWNER, Clock, dataset, decision, keys, mutate, new_store, revoke,
                                 with_engineer)

NUM = "measurement_validity_numerical"


@pytest.fixture
def env(tmp_path):
    store = new_store(tmp_path, Clock())
    d = dataset()
    dev = devstore.init_dev_database(tmp_path / "devdb", production_output_dir=tmp_path / "prod")
    return store, d, dev


def verify_num(store, d, **kw):
    ctx, k = EvidenceContext(d), keys(d)
    kw.setdefault("action", "verify")
    return store.append_decision(decision(ctx, kind="measurement", key=k["reported"], dimension=NUM, person=OWNER,
                                          evidence_type="comparison_record", **kw), context=ctx)


def publish(dev, d, store, run, **kw):
    return devstore.publish(dev, d, store.read_state(), run, production_output_dir=dev.parent / "prod", **kw)


def test_dev_definition_is_frozen_and_development():
    from abc_pipeline.governance.tables import GOVERNANCE_TABLES
    from abc_pipeline.schemas import TABLES
    defn = sh.definition(DEV_SCHEMA_ID)
    assert defn.is_development and DEV_SCHEMA_ID not in sh.PRODUCTION_IDS
    assert set(defn.tables) == set(TABLES) | {t.name for t in GOVERNANCE_TABLES}
    for t in GOVERNANCE_TABLES:
        assert defn.tables[t.name].column_names == tuple(c.name for c in t.columns)
    for name, t in TABLES.items():                      # schema-3 tables unchanged
        assert defn.tables[name].arrow_schema().equals(sh.definition("3").tables[name].arrow_schema())


def test_isolation_from_production(tmp_path):
    prod = tmp_path / "prod"
    with pytest.raises(devstore.DevStoreError, match="production"):
        devstore.init_dev_database(prod / "dev", production_output_dir=prod)
    with pytest.raises(devstore.DevStoreError, match="production"):
        devstore.init_dev_database(tmp_path, production_output_dir=prod)
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "x.txt").write_text("x")
    with pytest.raises(devstore.DevStoreError, match="not empty"):
        devstore.init_dev_database(tmp_path / "other", production_output_dir=prod)
    with pytest.raises(devstore.DevStoreError, match="not a development database"):
        devstore.inspect(tmp_path / "other")


def test_default_production_directory_is_refused():
    from abc_pipeline.config import DEFAULT_OUTPUT_DIR
    with pytest.raises(devstore.DevStoreError):
        devstore.init_dev_database(DEFAULT_OUTPUT_DIR / "dev_test_should_not_exist")
    assert not (DEFAULT_OUTPUT_DIR / "dev_test_should_not_exist").exists()


def test_production_reader_refuses_dev_database(env):
    store, d, dev = env
    publish(dev, d, store, "r1")
    with pytest.raises(SnapshotIntegrityError, match="DEVELOPMENT"):
        current_pointer(dev)


def test_deterministic_publication(env, tmp_path):
    store, d, dev = env
    verify_num(store, d)
    a = publish(dev, d, store, "r1")
    assert a.changed
    assert publish(dev, d, store, "r2").changed is False
    shuffled = {n: list(reversed(r)) for n, r in d.items()}
    assert publish(dev, shuffled, store, "r3").snapshot_id == a.snapshot_id
    dev2 = devstore.init_dev_database(tmp_path / "devdb2", production_output_dir=tmp_path / "prod")
    assert publish(dev2, d, store, "other").snapshot_id == a.snapshot_id
    man = json.loads((devstore.snapshot_path(dev, a.snapshot_id) / "manifest.json").read_text())
    assert man["schema_version"] == devstore.DEV_SCHEMA_ID and man["schema_status"] == "development"   # current (M4C)
    assert man["governance"]["state_hash"] == store.read_state().state_hash
    assert set(man["governance"]["definitions"]) == {"am1", "lc1", "fp1"}


def test_new_decision_changes_snapshot_and_materialises_effects(env):
    store, d, dev = env
    a = publish(dev, d, store, "r1")
    verify_num(store, d)
    b = publish(dev, d, store, "r2")
    assert b.changed and b.snapshot_id != a.snapshot_id
    t = devstore.inspect(dev)["tables"]
    assert [s["human_status"] for s in t["decision_dimension_states"]] == ["verified"]
    assert len(t["review_decisions"]) == len(t["decision_effects"]) == 1
    assert {r["log_kind"] for r in t["governance_log_lines"]} == {"decisions", "authorities"}
    assert "no_independent_review" in t["governance_state"][0]["disclosures_json"]


def test_staleness_materialised_against_snapshot_evidence(env):
    store, d, dev = env
    verify_num(store, d)
    changed = mutate(d, "deployment_measurements", 0, value=0.2, value_standardized=0.2)
    publish(dev, changed, store, "r1")
    t = devstore.inspect(dev)["tables"]
    assert t["decision_effects"][0]["effective_status"] == "stale"
    assert t["decision_dimension_states"][0]["human_status"] == "review_required"


@pytest.mark.parametrize("victim", ["decision_effects", "governance_log_lines", "review_decisions",
                                    "decision_dimension_states"])
def test_snapshot_governance_consistency_detects_tampering(env, victim):
    store, d, dev = env
    verify_num(store, d)
    sid = publish(dev, d, store, "r1").snapshot_id
    base = devstore.snapshot_path(dev, sid)
    defn = sh.definition(DEV_SCHEMA_ID)
    rows = pq.read_table(base / f"{victim}.parquet").to_pylist()
    col = {"decision_effects": "effective_status", "governance_log_lines": "line_text",
           "review_decisions": "reasoning", "decision_dimension_states": "human_status"}[victim]
    rows[0][col] = {"decision_effects": "superseded", "decision_dimension_states": "rejected"}.get(victim, "forged")
    pq.write_table(sh.to_arrow(defn.tables[victim], rows), base / f"{victim}.parquet")
    man = json.loads((base / "manifest.json").read_text())
    man["table_hashes"][victim] = sh.table_hash(defn, victim, rows)          # a careful forger updates the hash
    (base / "manifest.json").write_text(json.dumps(man))
    with pytest.raises(devstore.DevStoreError):
        devstore.inspect(dev, sid)


def test_rollback_pin_and_governance_lag(env):
    store, d, dev = env
    s1 = publish(dev, d, store, "r1").snapshot_id
    verify_num(store, d)
    s2 = publish(dev, d, store, "r2").snapshot_id
    p = devstore.rollback(dev, s1, reason="synthetic rollback drill")
    assert p["pinned"] and p["rolled_back_from"] == s2
    lag = devstore.governance_lag(dev, store)
    assert lag["snapshot_id"] == s1 and lag["pinned"] and lag["decisions_not_reflected"] == 1
    assert lag["relation"] == "snapshot_behind"
    with pytest.raises(devstore.DevStoreError, match="pinned"):
        publish(dev, d, store, "r3")
    assert publish(dev, d, store, "r3", unpin=True).snapshot_id == s2
    # historical inspection of s1 is unaffected by later governance
    t1 = devstore.inspect(dev, s1)["tables"]
    assert t1["review_decisions"] == []


def test_lag_reports_unreflected_retroactive_revocation(env):
    store, d, dev = env
    g = with_engineer(store)
    ctx = EvidenceContext(d)
    store.append_decision(decision(ctx, action="verify", kind="deployment", key=DEP,
                                   dimension="measurement_validity_physical", person=ENGINEER,
                                   evidence_type="installation_record"), context=ctx)
    publish(dev, d, store, "r1")
    revoke(store, g, retroactive=True, effective=dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc))
    lag = devstore.governance_lag(dev, store)
    assert len(lag["retroactive_revocations_not_reflected"]) == 1
    s = publish(dev, d, store, "r2")
    t = devstore.inspect(dev, s.snapshot_id)["tables"]
    assert t["decision_effects"][0]["effective_status"] == "authority_retracted"


def test_validation_refuses_diverged_or_lost_governance(env, tmp_path):
    store, d, dev = env
    verify_num(store, d)
    sid = publish(dev, d, store, "r1").snapshot_id
    other = new_store(tmp_path, Clock(), name="other")
    with pytest.raises(devstore.DevStoreError, match="diverged"):
        devstore.validate_snapshot(devstore.snapshot_path(dev, sid), sid, governance_store=other)


def test_restore_governance_from_snapshot_after_total_loss(env, tmp_path):
    store, d, dev = env
    verify_num(store, d)
    sid = publish(dev, d, store, "r1").snapshot_id
    before = store.read_state()
    shutil.rmtree(tmp_path / "gov")
    bundle = devstore.export_governance_bundle(dev, sid, tmp_path / "from_snapshot")
    fresh = GovernanceStore(store.decisions_dir, store.governance_dir, clock=Clock())
    restore(fresh, bundle, confirm=RECOVERY_CONFIRMATION, performed_by=OWNER, reasoning="snapshot export drill",
            required_heads=devstore.referenced_heads(dev))
    after = fresh.read_state()
    assert after.decisions.committed == before.decisions.committed
    devstore.validate_snapshot(devstore.snapshot_path(dev, sid), sid, governance_store=fresh)


def test_restore_refuses_bundle_older_than_snapshots(env, tmp_path):
    from abc_pipeline.governance.backup import create_backup
    store, d, dev = env
    old = create_backup(store, tmp_path / "bk")
    verify_num(store, d)
    publish(dev, d, store, "r1")
    with pytest.raises(GovernanceError, match="would discard committed governance history"):
        restore(store, old.path, confirm=RECOVERY_CONFIRMATION, performed_by=OWNER, reasoning="x",
                required_heads=devstore.referenced_heads(dev))


def test_initialize_refused_when_dev_snapshots_witness_governance(env, tmp_path):
    from abc_pipeline.governance import NEW_SYSTEM_CONFIRMATION
    from governance_fixtures import POLICY, bootstrap_body
    store, d, dev = env
    publish(dev, d, store, "r1")
    fresh = GovernanceStore(tmp_path / "n" / "d", tmp_path / "n" / "g", clock=Clock())
    with pytest.raises(GovernanceError, match="built from a governance state"):
        fresh.initialize(bootstrap=bootstrap_body(), policy_text=POLICY, adoption_reasoning="x",
                         confirm=NEW_SYSTEM_CONFIRMATION, previous_state_witnesses=[dev])


def test_interrupted_publication_leaves_current_untouched(env, monkeypatch):
    store, d, dev = env
    s1 = publish(dev, d, store, "r1").snapshot_id
    verify_num(store, d)
    calls = {"n": 0}
    real = pq.write_table

    def flaky(*a, **k):
        calls["n"] += 1
        if calls["n"] == 5:
            raise OSError("simulated disk failure")
        return real(*a, **k)
    monkeypatch.setattr(devstore.pq, "write_table", flaky)
    with pytest.raises(OSError):
        publish(dev, d, store, "r2")
    monkeypatch.undo()
    assert devstore.read_pointer(dev)["snapshot_id"] == s1
    assert not [p for p in (dev / "snapshots").iterdir() if p.name.startswith(".tmp")]
    devstore.inspect(dev)
