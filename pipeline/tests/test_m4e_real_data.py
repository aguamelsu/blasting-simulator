"""PRIVATE, read-only M4E checks against the local production database (skipped without it).

No real value is embedded: only structural invariants and aggregate shapes are asserted. Production files and
CURRENT.json are never written; the development snapshot is built in tmp_path with a SYNTHETIC governance state."""

from __future__ import annotations

import hashlib
import json

import pytest

from abc_pipeline import devstore, schema_history as sh
from abc_pipeline.config import DEFAULT_OUTPUT_DIR
from abc_pipeline.eligibility import report, rules
from abc_pipeline.eligibility.tables import DERIVED_TABLE_NAMES, M4E_DEV_SCHEMA_ID
from abc_pipeline.store import CURRENT_FILE, load_current
from governance_fixtures import Clock, new_store
from m4e_fixtures import run

pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(not (DEFAULT_OUTPUT_DIR / CURRENT_FILE).is_file(),
                                 reason="no local production database (pipeline/data/CURRENT.json)")]


def _digest_tree(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture(scope="module")
def prod():
    before = _digest_tree(DEFAULT_OUTPUT_DIR)
    data = load_current(DEFAULT_OUTPUT_DIR)
    yield data
    assert _digest_tree(DEFAULT_OUTPUT_DIR) == before


def test_eligibility_of_production_evidence_without_any_human_decision(prod):
    t = run(prod)
    assert t["eligibility_results"] == run(prod)["eligibility_results"]                       # deterministic
    rule_ids = {r["rule_id"] for r in t["eligibility_rule_sets"]} - {"er1"}
    assert rule_ids == set(rules.RULE_IDS)
    assert {r["rule_id"] for r in t["eligibility_results"]} <= rule_ids
    statuses = {(r["rule_id"], r["status"]) for r in t["eligibility_results"]}
    # without governance decisions nothing can reach the purposes that require explicit human verification
    assert not any(rule == "primary_event_receiver_ppv" and st == "eligible" for rule, st in statuses)
    assert not any(rule == "supplier_benchmarking" and st == "eligible" for rule, st in statuses)
    reasons = {z["result_id"] for z in t["eligibility_reasons"]}
    assert all(r["result_id"] in reasons for r in t["eligibility_results"])                   # nothing without a reason
    assert all(len(r["inputs_sha256"]) == 64 for r in t["eligibility_results"])
    grains = {c["grain"]: c["count"] for c in report.grain_counts(t)}
    assert grains["source_documents"] == len(prod["source_registry"])
    assert grains["candidate_recording_groups"] <= grains["measurement_assertions"]
    assert grains["receiver_deployments"] == len(prod["deployments"])
    primary = [r for r in t["eligibility_results"] if r["rule_id"] == "primary_event_receiver_ppv"]
    assert len(primary) == grains["receiver_deployments"]                                     # one per deployment
    for r in primary:
        assert r["target_kind"] == "receiver_deployment"
        assert r["status"] in ("unresolved", "ineligible")
        assert json.loads(r["reason_codes_json"])


def test_m4e_development_snapshot_of_production_evidence(prod, tmp_path):
    st = new_store(tmp_path, Clock()).read_state()
    dev = devstore.init_dev_database(tmp_path / "devdb", production_output_dir=DEFAULT_OUTPUT_DIR)
    r1 = devstore.publish(dev, prod, st, "private-m4e", production_output_dir=DEFAULT_OUTPUT_DIR,
                          schema_id=M4E_DEV_SCHEMA_ID)
    r2 = devstore.publish(dev, prod, st, "private-m4e-2", production_output_dir=DEFAULT_OUTPUT_DIR,
                          schema_id=M4E_DEV_SCHEMA_ID)
    assert r1.snapshot_id == r2.snapshot_id and r2.changed is False
    info = devstore.inspect(dev)
    assert info["manifest"]["schema_version"] == M4E_DEV_SCHEMA_ID
    defn = sh.definition(M4E_DEV_SCHEMA_ID)
    built = run(prod)
    for n in DERIVED_TABLE_NAMES:
        assert sh.table_hash(defn, n, info["tables"][n]) == sh.table_hash(defn, n, built[n])
    assert info["tables"]["predictions"] == [] and info["tables"]["prediction_pairings"] == []
