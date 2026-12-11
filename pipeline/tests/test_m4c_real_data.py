"""PRIVATE, read-only M4C checks against the local production database (skipped without it).

No real value is embedded here: the tests assert structural and scientific invariants only. Production files and
CURRENT.json are never written; the development snapshot is built in tmp_path with a SYNTHETIC governance state.
"""

from __future__ import annotations

import copy
import hashlib
import json
from decimal import Decimal

import pytest

from abc_pipeline import devstore, schema_history as sh
from abc_pipeline.config import DEFAULT_OUTPUT_DIR
from abc_pipeline.measurement import compare, quantities as Q
from abc_pipeline.measurement.tables import M4C_DEV_SCHEMA_ID, M4C_TABLE_NAMES, OUTCOMES
from abc_pipeline.store import CURRENT_FILE, current_pointer, load_current
from governance_fixtures import Clock, new_store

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


def test_m4c_tables_from_production_are_deterministic_and_respect_the_rules(prod):
    frozen = copy.deepcopy(prod)
    t = compare.build(prod)
    assert prod == frozen and compare.build(prod) == t
    items = {i["item_id"]: i for i in t["measurement_characteristics"]}
    for i in items.values():
        assert i["uncertainty_value"] is None and i["instrument_resolution_value"] is None      # never invented
        if i["item_kind"] == "derived":
            assert i["unit_status"] == "documented"                           # components checked below
        elif i["unit_status"] == "documented":
            assert i["unit_original"] and Q.unit_rule(i["unit_original"]) is not None             # never inferred
        else:
            assert i["value_canonical"] is None
        if i["evidence_role"] == "engineering_transcription":
            assert i["quantity_status"] == "undocumented"
    for c in t["comparisons"]:
        assert c["outcome"] in OUTCOMES
        a, b = items[c["item_a_id"]], items[c["item_b_id"]]
        if a["acquisition_key"] and b["acquisition_key"]:
            assert a["acquisition_key"] == b["acquisition_key"]                   # distinct acquisitions never paired
        if c["outcome"] in ("consistent", "inconsistent"):
            assert Q.documented(c["quantity_a"]) and c["quantity_a"] == c["quantity_b"]
            assert c["association_status"] != "unresolved"
        else:
            assert c["automated_status"] == "not_assessed" and c["signed_difference"] is None
        if c["association_depends_on_compared_values"] or c["association_status"] == "provisional_amplitude_match":
            assert c["automated_status"] == "not_assessed" and c["requires_review"]
        assert c["association_status"] in ("provisional_recording_reference", "provisional_amplitude_match",
                                           "unresolved")                     # nothing presented as verified
    ix = compare._Index(prod)
    for i in items.values():                         # C01 (R3): complete set documented by the source's own evidence
        if i["quantity_id"] == "max_component_ppv" and i["item_kind"] == "derived":
            expected = ix.components(i["source_id"])[0]
            assert ix.assignment_unreliable(i["source_id"]) is None
            comps = [items[x] for x in json.loads(i["derived_from_json"])]
            assert expected and sorted(c["channel_native"] for c in comps) == sorted(expected)
            assert i["recording_ref"] != "-" and len({c["source_id"] for c in comps}) == 1
            assert i["printed_resolution_canonical_text"] == compare.Q.dec_text(
                max(Decimal(c["printed_resolution_canonical_text"]) for c in comps))    # C02
    m2 = [c for c in t["comparisons"] if c["method_id"] == "m2_reported_vs_waveform"]
    matched = [r for r in prod["measurement_reconciliation"] if r["status"] in ("match_within_precision", "mismatch")]
    assert len(m2) == len(matched)                                              # every M2 row adopted, none invented
    for c in m2:
        r = next(r for r in matched if compare.reconciliation_key(r) == c["source_reconciliation_key"])
        assert (c["signed_difference"], c["tolerance_value"]) == (r["difference"], r["tolerance"])
        w = next(w for w in prod["waveform_registry"] if w["waveform_id"] == r["waveform_id"])
        assert c["association_depends_on_compared_values"] == (
            w["deployment_link_status"] == "corroborated_by_report" and r["metric"] in ("ppv", "peak_pressure"))


def test_production_builds_an_isolated_m4c_dev_snapshot(prod, tmp_path):
    pointer = current_pointer(DEFAULT_OUTPUT_DIR)
    store = new_store(tmp_path, Clock())                                       # synthetic governance only
    dev = devstore.init_dev_database(tmp_path / "dev")
    r1 = devstore.publish(dev, prod, store.read_state(), "private-m4c", schema_id=M4C_DEV_SCHEMA_ID)
    r2 = devstore.publish(dev, prod, store.read_state(), "private-m4c-2", schema_id=M4C_DEV_SCHEMA_ID)
    assert r1.changed and not r2.changed
    info = devstore.inspect(dev)
    assert info["manifest"]["schema_version"] == M4C_DEV_SCHEMA_ID
    man3 = json.loads((DEFAULT_OUTPUT_DIR / "snapshots" / pointer["snapshot_id"] / "manifest.json").read_text())
    for n in sh.definition("3").tables:                                         # evidence copied unchanged
        assert sh.table_hash(sh.definition("3"), n, info["tables"][n]) == man3["table_hashes"][n]
    assert all(n in info["tables"] for n in M4C_TABLE_NAMES) and info["tables"]["review_decisions"] == []
    assert current_pointer(DEFAULT_OUTPUT_DIR) == pointer
