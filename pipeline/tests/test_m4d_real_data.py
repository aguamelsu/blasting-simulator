"""PRIVATE, read-only M4D checks against the local production database (skipped without it).

No real value is embedded: only structural invariants are asserted. Production files and CURRENT.json are never
written; the development snapshot is built in tmp_path with a SYNTHETIC governance state."""

from __future__ import annotations

import hashlib

import pytest

from abc_pipeline import devstore, schema_history as sh
from abc_pipeline.config import DEFAULT_OUTPUT_DIR
from abc_pipeline.identity.tables import M4D_DEV_SCHEMA_ID, M4D_TABLE_NAMES
from abc_pipeline.measurement import compare
from abc_pipeline.store import CURRENT_FILE, load_current
from governance_fixtures import Clock, new_store
from m4d_fixtures import groups, identity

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


def test_identity_invariants_hold_on_production_evidence(prod):
    t = identity(prod)                                   # invariants checked inside (no pooling, one link per row)
    assert groups(t) and identity(prod)["recordings"] == t["recordings"]
    deps = {d["deployment_id"] for d in prod["deployments"]}
    assert all(r["legacy_deployment_id"] in deps for r in t["recordings"])
    assert {d["deployment_id"] for d in t["receiver_deployments"]} == deps          # nothing minted without decisions
    assert all(c["origin"] == "legacy_schema3" for c in t["recording_deployment_associations"])
    assert all(e["human_status"] == "no_human_decision" and e["identity_human_status"] == "no_human_decision"
               and e["effective_status"] in ("automatic_single", "unresolved", "not_in_effect")
               for e in t["recording_deployment_effective"])
    by_id = {x["recording_id"]: x for x in t["recordings"]}
    for e in t["recording_deployment_effective"]:
        r = by_id[e["recording_id"]]
        if e["effective_status"] == "automatic_single":              # never on an unestablished or conflicting identity
            assert r["same_instrument_candidate_groups_in_event"] == 1 and e["identity_established"]
            assert r["identity_status"] in ("single_document", "corroborated_by_acquisition_time")
        if r["record_scope"] == "source_candidate":
            assert e["effective_status"] == "not_in_effect"
    assert {a["comparison_id"] for a in t["comparison_identity_applicability"]} == \
        {c["comparison_id"] for c in t["m4c"]["comparisons"]}


def test_m4d_development_snapshot_of_production_evidence(prod, tmp_path):
    st = new_store(tmp_path, Clock()).read_state()
    dev = devstore.init_dev_database(tmp_path / "devdb", production_output_dir=DEFAULT_OUTPUT_DIR)
    r1 = devstore.publish(dev, prod, st, "private-m4d", production_output_dir=DEFAULT_OUTPUT_DIR, schema_id=M4D_DEV_SCHEMA_ID)
    r2 = devstore.publish(dev, prod, st, "private-m4d-2", production_output_dir=DEFAULT_OUTPUT_DIR, schema_id=M4D_DEV_SCHEMA_ID)
    assert r1.snapshot_id == r2.snapshot_id and r2.changed is False
    info = devstore.inspect(dev)
    assert info["manifest"]["schema_version"] == M4D_DEV_SCHEMA_ID
    defn = sh.definition(M4D_DEV_SCHEMA_ID)
    built, m4c = identity(prod), compare.build(prod)
    for n in M4D_TABLE_NAMES:
        assert sh.table_hash(defn, n, info["tables"][n]) == sh.table_hash(defn, n, built[n])
    for n, rows in m4c.items():                          # cm3 results unchanged
        assert sh.table_hash(defn, n, info["tables"][n]) == sh.table_hash(defn, n, rows)
