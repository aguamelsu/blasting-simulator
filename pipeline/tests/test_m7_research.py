"""M7 §6 and §11 - analysis specifications, approval, validated research access (synthetic only)."""

from __future__ import annotations

import dataclasses
import json
import re
from pathlib import Path

import pytest

from abc_pipeline import devstore, research
from abc_pipeline.governance.definitions import PolicyError, parse_policy
from abc_pipeline.schemas import empty_dataset
from governance_fixtures import OWNER
from m4d_fixtures import EV1, sid
from m6_fixtures import present
from m4e_fixtures import PAIR, PHYS, pairing, prediction, put
from m5_fixtures import Env, standard_event
from governance_fixtures import with_engineer
from m7_fixtures import approval_policy, approve, engineer_store, publish, qualified_database
from test_m6_eligibility import direct_report, verify

PRIMARY = research.SPECS["primary_ppv"]
DISTANCE = research.SPECS["distance_vibration"]
BENCH = research.SPECS["supplier_benchmark"]


def keys(ds):
    return [r["key"] for r in ds.rows]


def test_without_an_approved_specification_nothing_is_served_as_validated(tmp_path):
    db, store, _b, _dep = qualified_database(tmp_path)
    with pytest.raises(research.ApprovalMissing):
        research.validated(db, PRIMARY, governance=store)


def test_an_approved_specification_serves_the_qualified_observation_with_its_provenance(tmp_path):
    db, store, _b, dep = qualified_database(tmp_path, PRIMARY)
    ds = research.validated(db, "primary_ppv", governance=store)
    [row] = ds.rows
    assert (row["key"], row["value_in_s"], row["unit"], row["quantity"]) == (dep, 0.2, "in/s", "max_component_ppv")
    m = ds.metadata
    assert ds.status == "ok" and m["mode"] == "validated"
    assert m["operational_status"].startswith("non_operational") and "synthetic" in m["operational_status"]
    assert (m["schema_version"], m["rule_set"], m["grain"]) == ("4.dev-m7.3", "er5", "receiver_deployment")
    assert m["spec_sha256"] == PRIMARY.sha256 and m["n_included"] == 1 and len(m["dataset_sha256"]) == 64
    for field in ("snapshot_id", "rules_sha256", "evidence_fingerprint", "governance", "approval", "disclosures",
                  "canonical_units", "reason_code_counts", "parameters", "generated_at_utc"):
        assert field in m, field
    assert ds.duckdb().execute("SELECT value_in_s FROM dataset").fetchall() == [(0.2,)]


def test_a_changed_specification_is_not_covered_by_the_earlier_approval(tmp_path):
    db, store, _b, _dep = qualified_database(tmp_path, PRIMARY)
    changed = dataclasses.replace(PRIMARY, version=2)
    with pytest.raises(research.ApprovalMissing, match="hash"):
        research.validated(db, changed, governance=store)


def test_approval_needs_an_engineering_authority(tmp_path):
    store = engineer_store(tmp_path)
    b, dep = direct_report()
    present(b.d)
    verify(store, b.d, dep)
    approve(store, PRIMARY, by=OWNER)
    with pytest.raises(research.ApprovalMissing, match="engineering_authority"):
        research.validated(publish(tmp_path, store, b.d), PRIMARY, governance=store)


def test_a_malformed_approval_entry_is_refused_by_the_policy_parser():
    bad = approval_policy(PRIMARY).replace('approval_ref = "SYNTHETIC-APPROVAL-REF"\n', "")
    with pytest.raises(PolicyError, match="approved_analyses"):
        parse_policy(bad)


def test_governance_changes_after_ingestion_make_current_access_fail_closed(tmp_path):
    db, store, b, dep = qualified_database(tmp_path, PRIMARY)
    put(store, b.d, "deployment", dep, PHYS, action="note")
    with pytest.raises(research.IntegrityError, match="governance"):
        research.validated(db, PRIMARY, governance=store)
    devstore.publish(db, b.d, store.read_state(), "syn-again")
    assert research.validated(db, PRIMARY, governance=store).status == "ok"


def test_a_damaged_snapshot_is_refused(tmp_path):
    db, store, _b, _dep = qualified_database(tmp_path, PRIMARY)
    sid_ = devstore.read_pointer(db)["snapshot_id"]
    path = db / "snapshots" / sid_ / "deployment_measurements.parquet"
    path.write_bytes(path.read_bytes()[:-20])
    with pytest.raises(research.IntegrityError):
        research.validated(db, PRIMARY, governance=store)


def test_a_missing_waveform_file_is_refused(tmp_path):
    store = engineer_store(tmp_path)
    b, dep = direct_report()
    verify(store, b.d, dep)
    approve(store, PRIMARY)
    b.waveform(EV1, dep, sid(1), "R1", "ab" * 32)
    db = publish(tmp_path, store, b.d)
    with pytest.raises(research.IntegrityError, match="referenced files"):
        research.validated(db, PRIMARY, governance=store)


def test_a_schema_3_directory_is_an_unsupported_request_and_an_absent_one_an_integrity_failure(tmp_path):
    from abc_pipeline import store as prodstore
    store = engineer_store(tmp_path)
    prodstore.publish(tmp_path / "prod", empty_dataset(), "syn")
    with pytest.raises(research.UnsupportedRequest, match="schema 3"):
        research.validated(tmp_path / "prod", PRIMARY, governance=store)
    with pytest.raises(research.IntegrityError):
        research.validated(tmp_path / "absent", PRIMARY, governance=store)


@pytest.mark.parametrize("change, error", [
    ({"grain": "recording"}, research.SpecificationError),
    ({"canonical_unit": "mm/s"}, research.SpecificationError),
    ({"required_verifications": ("nonsense",)}, research.SpecificationError),
    ({"rule_id": "no_such_rule"}, research.SpecificationError),
    ({"required_variables": ("charge_per_delay",)}, research.UnsupportedRequest),
])
def test_invalid_and_unsupported_specifications_are_told_apart(tmp_path, change, error):
    db, store, _b, _dep = qualified_database(tmp_path)
    with pytest.raises(error):
        research.validated(db, dataclasses.replace(PRIMARY, **change), governance=store)


def test_an_unknown_specification_name_is_unsupported(tmp_path):
    with pytest.raises(research.UnsupportedRequest):
        research.validated(tmp_path, "waveform_prediction_model", governance=engineer_store(tmp_path))


def test_the_three_kinds_of_empty_result_are_distinguished(tmp_path):
    db, store, _b, dep = qualified_database(tmp_path, PRIMARY, BENCH, value="-0.200")
    ds = research.validated(db, PRIMARY, governance=store)
    assert ds.status == "no_candidate_qualified" and ds.rows == []
    assert ds.excluded[0]["key"] == dep and "target_value_invalid" in ds.excluded[0]["reasons"]
    assert research.validated(db, BENCH, governance=store).status == "empty_population"

    other = tmp_path / "unverified"
    store2 = engineer_store(other)
    b, _dep2 = direct_report()
    present(b.d)
    approve(store2, PRIMARY)
    ds = research.validated(publish(other, store2, b.d), PRIMARY, governance=store2)
    assert ds.status == "missing_required_evidence"
    assert ds.metadata["reason_code_counts"]["unit_not_human_verified"] == 1


def test_replaced_evidence_is_kept_out_of_current_datasets(tmp_path):
    store = engineer_store(tmp_path)
    b, dep = direct_report()
    b.d["source_paths"].append({
        "source_id": sid(1), "event_id": EV1, "relative_path": "EV1/a.pdf", "file_name": "a.pdf",
        "path_status": "superseded", "first_seen_utc": None, "last_seen_utc": None, "first_run_id": "syn",
        "last_run_id": "syn"})
    verify(store, b.d, dep)
    approve(store, PRIMARY)
    ds = research.validated(publish(tmp_path, store, b.d), PRIMARY, governance=store)
    assert ds.rows == [] and "not_current:superseded" in ds.excluded[0]["reasons"]


def test_a_required_variable_that_is_not_documented_excludes_the_row_with_a_reason(tmp_path):
    spec = dataclasses.replace(PRIMARY, name="primary_with_holes", required_variables=("hole_count",))
    db, store, _b, dep = qualified_database(tmp_path, spec)
    ds = research.validated(db, spec, governance=store)
    assert ds.excluded[0] == {"key": dep, "reasons": ["missing_required_variable:hole_count"]}


def test_a_required_variable_with_competing_values_is_not_chosen_from(tmp_path):
    spec = dataclasses.replace(PRIMARY, name="primary_with_holes", required_variables=("hole_count",))
    store = engineer_store(tmp_path)
    b, dep = direct_report()
    for n, value in enumerate(("10", "12")):
        b.assertion(EV1, "event", EV1, "hole_count", value, sid(1), f"syn:holes:{n}")
    present(b.d)
    verify(store, b.d, dep)
    approve(store, spec)
    ds = research.validated(publish(tmp_path, store, b.d), spec, governance=store)
    assert ds.excluded[0]["reasons"] == ["conflicting_required_variable:hole_count"]


def test_an_extra_verification_requirement_is_enforced(tmp_path):
    spec = dataclasses.replace(PRIMARY, name="primary_timed", required_verifications=("timestamp_verification",))
    db, store, _b, _dep = qualified_database(tmp_path, spec)
    ds = research.validated(db, spec, governance=store)
    assert ds.excluded[0]["reasons"] == ["required_verification_missing:timestamp_verification"]


def test_an_earlier_dataset_is_reproduced_from_its_snapshot_and_an_export_learns_it_is_outdated(tmp_path):
    db, store, b, dep = qualified_database(tmp_path, PRIMARY)
    first = research.validated(db, PRIMARY, governance=store)
    out = tmp_path / "export"
    first.export(out)
    assert research.check_export(out, db, governance=store) == {
        "data_intact": True, "exclusions_intact": True, "metadata_intact": True, "content_intact": True,
        "reproducible": True, "current_status": "current", "reason": ""}

    put(store, b.d, "deployment", dep, PHYS, action="reject")           # governance changes after the export
    devstore.publish(db, b.d, store.read_state(), "syn-later")
    assert research.validated(db, PRIMARY, governance=store).rows == []
    again = research.reproduce(db, PRIMARY, first.metadata["snapshot_id"])
    assert again.metadata["mode"] == "historical_reproduction"
    assert again.metadata["dataset_sha256"] == first.metadata["dataset_sha256"]
    checked = research.check_export(out, db, governance=store)
    assert checked["reproducible"] and checked["current_status"] == "superseded"

    data = (out / "dataset.parquet").read_bytes()
    (out / "dataset.parquet").write_bytes(data[:-10])
    assert research.check_export(out, db, governance=store)["content_intact"] is False


def test_an_export_is_never_written_into_the_database(tmp_path):
    db, store, _b, _dep = qualified_database(tmp_path, PRIMARY)
    ds = research.validated(db, PRIMARY, governance=store)
    with pytest.raises(research.ResearchError):
        ds.export(db / "export")


def test_a_retroactive_revocation_of_the_approver_withdraws_the_approval(tmp_path):
    db, store, b, _dep = qualified_database(tmp_path, PRIMARY)
    grant = next(r["entry_id"] for r in store.read_state().authorities.records if r["record_type"] == "grant")
    store.append_registry("revoke", {
        "grant_id": grant, "revoked_by": OWNER, "retroactive": True,
        "effective_from_utc": "2026-02-28T00:00:00.000000Z", "reasoning": "synthetic"})
    devstore.publish(db, b.d, store.read_state(), "syn-revoked")
    with pytest.raises(research.ApprovalMissing):
        research.validated(db, PRIMARY, governance=store)


def test_exploration_shows_invalid_and_unresolved_observations_and_says_it_is_not_validated(tmp_path):
    db, _store, _b, _dep = qualified_database(tmp_path, value="-0.200")
    con = research.explore(db)
    [(access, status)] = con.execute(
        "SELECT DISTINCT access, numerical_status FROM exploratory_observations "
        "WHERE quantity_id = 'max_component_ppv'").fetchall()
    assert access == "exploratory_not_validated" and status == "ineligible"
    codes = con.execute("SELECT reason_code FROM eligibility_reasons").fetchall()
    assert ("value_negative_magnitude",) in codes
    assert "NOT validated" in con.execute("SELECT notice FROM exploratory_notice").fetchone()[0]


def test_every_example_of_the_research_access_guide_runs(tmp_path):
    """docs/M7_RESEARCH_ACCESS.md must use the interface that exists."""
    doc = (Path(__file__).resolve().parent.parent / "docs" / "M7_RESEARCH_ACCESS.md").read_text(encoding="utf-8")
    blocks = re.findall(r"```python\n(.*?)```", doc, re.S)
    assert len(blocks) == 6
    db, store, _b, _dep = qualified_database(tmp_path, *research.SPECS.values())
    scope = {"database": db, "governance": store, "export_dir": tmp_path / "export"}
    for block in blocks:
        exec(block, scope)
    assert len(scope["primary"].rows) == 1 and scope["check"]["current_status"] == "current"


def test_an_invalid_value_beside_a_valid_one_is_neither_served_nor_blocks_the_dataset(tmp_path):
    store = engineer_store(tmp_path)
    b, dep = direct_report("0.200")
    first = b.d["deployment_measurements"][0]
    bad = {**first, "channel_native": "Tran", "metric": "ppv", "value": -0.3, "value_standardized": -0.3,
           "locator": "syn:tran:ppv"}
    b.d["deployment_measurements"].append(bad)
    b.assertion(EV1, "deployment", dep, "reported.ppv.Tran", "-0.3 in/s", bad["source_id"], "syn:tran:ppv", "in/s",
                normalized="-0.3")
    present(b.d)
    approve(store, research.SPECS["physical_vibration"])
    db = publish(tmp_path, store, b.d)
    ds = research.validated(db, "physical_vibration", governance=store)
    [row] = ds.rows
    assert [v[2] for v in json.loads(row["values_json"])] == ["0.2"] and ds.status == "ok"

# --------------------------------------------------------------------------- #
# Successful access for every specification: the rows, not only the refusals
# --------------------------------------------------------------------------- #
def full_evidence(tmp_path):
    """One verified primary observation with a documented distance and a verified supplier pairing."""
    store = engineer_store(tmp_path)
    b, dep = direct_report()
    b.assertion(EV1, "deployment", dep, "distance_to_source", "120", sid(1), "syn:distance", "m", normalized="120")
    prediction(b, EV1, "P1")
    claim = pairing(b, "P1", dep)
    present(b.d)
    rid = verify(store, b.d, dep)
    put(store, b.d, "prediction_pair", claim, PAIR, evidence_type="supplier_report")
    approve(store, *research.SPECS.values())
    return publish(tmp_path, store, b.d), store, b, dep, rid


def check_provenance(ds, spec, database, store):
    m = ds.metadata
    assert ds.status == "ok" and m["mode"] == "validated" and m["operational_status"].startswith("non_operational")
    assert m["snapshot_id"] == devstore.read_pointer(database)["snapshot_id"]
    assert (m["schema_version"], m["rule_set"], m["grain"]) == (devstore.DEV_SCHEMA_ID, "er5", spec.grain)
    assert m["rules_sha256"] == research.specs.R.rules_sha256("er5") and m["spec_sha256"] == spec.sha256
    assert m["canonical_units"] == ({spec.quantity: spec.canonical_unit} if spec.quantity else {})
    state = store.read_state()
    assert m["governance"]["decisions_seq"] == state.decisions.records[-1]["seq"]
    assert m["governance"]["authorities_seq"] == state.authorities.records[-1]["seq"]
    assert m["approval"]["name"] == spec.name and m["approval"]["approved_by"] == "synthetic.engineer"
    assert m["approval"]["policy_id"] == "synthetic-approved-1" and m["disclosures"]
    assert m["n_included"] == len(ds.rows) and m["n_excluded"] == len(ds.excluded)
    assert sum(m["reason_code_counts"].values()) == sum(len(e["reasons"]) for e in ds.excluded)
    assert m["dataset_sha256"] == research.database.content_sha256(ds.columns, ds.rows)
    assert research.reproduce(database, spec, m["snapshot_id"]).metadata["dataset_sha256"] == m["dataset_sha256"]


def test_primary_distance_and_documentary_datasets_hold_the_expected_observations(tmp_path):
    db, store, _b, dep, rid = full_evidence(tmp_path)

    primary = research.validated(db, "primary_ppv", governance=store)
    [row] = primary.rows
    assert (row["key"], row["deployment_id"], row["event_id"]) == (dep, dep, EV1)
    assert json.loads(row["recording_ids_json"]) == [rid] and len(json.loads(row["item_ids_json"])) == 1
    assert (row["quantity"], row["value_in_s"], row["value_text"], row["unit"]) == ("max_component_ppv", 0.2, "0.2", "in/s")
    check_provenance(primary, PRIMARY, db, store)

    distance = research.validated(db, "distance_vibration", governance=store)
    [pair] = distance.rows
    assert (pair["deployment_id"], pair["distance_m"], pair["value_in_s"], pair["unit"]) == (dep, 120.0, 0.2, "in/s")
    check_provenance(distance, DISTANCE, db, store)

    spec = research.SPECS["documentary_vibration"]
    documentary = research.validated(db, spec, governance=store)
    [item] = documentary.rows
    assert (item["quantity"], item["value"], item["value_text"], item["unit"], item["source_id"]) == (
        "max_component_ppv", 0.2, "0.2", "in/s", sid(1))
    check_provenance(documentary, spec, db, store)

    spec = research.SPECS["physical_vibration"]
    physical = research.validated(db, spec, governance=store)
    [recording] = physical.rows
    assert (recording["recording_id"], recording["deployment_id"], recording["n_values"]) == (rid, dep, 1)
    check_provenance(physical, spec, db, store)


def test_the_supplier_benchmark_dataset_keeps_prediction_and_measurement_apart(tmp_path):
    db, store, _b, dep, _rid = full_evidence(tmp_path)
    ds = research.validated(db, "supplier_benchmark", governance=store)
    [row] = ds.rows
    assert (row["key"], row["deployment_id"], row["provider_label"]) == ("P1", dep, "SYN-SUPPLIER-A")
    assert (row["predicted_in_s"], row["measured_in_s"], row["unit"]) == (0.3, 0.2, "in/s")
    check_provenance(ds, BENCH, db, store)
    assert [r["value_in_s"] for r in research.validated(db, PRIMARY, governance=store).rows] == [0.2]


@pytest.mark.parametrize("name", ["waveform_content", "waveform_sampled", "waveform_physical"])
def test_each_waveform_dataset_serves_the_stored_samples(tmp_path, name):
    raw = tmp_path / "raw"
    raw.mkdir()
    env = Env(tmp_path, raw)
    with_engineer(env.gov)
    spec = research.SPECS[name]
    approve(env.gov, spec)
    standard_event(env)
    env.ingest()
    ds = research.validated(env.dev, spec, governance=env.gov)
    [row] = ds.rows
    assert row["event_id"] == "EV1" and row["deployment_id"] and row["n_samples"] > 0 and row["sample_rate_hz"] > 0
    assert len(ds.load_waveform(row["waveform_id"])) == row["n_samples"]
    check_provenance(ds, spec, env.dev, env.gov)


def test_a_verification_made_stale_by_changed_evidence_serves_nothing(tmp_path):
    db, store, b, dep = qualified_database(tmp_path, PRIMARY)
    changed = b.d["deployment_measurements"][0]
    changed.update(value=0.25, value_standardized=0.25)
    for a in b.d["field_assertions"]:
        if a["field_name"] == "reported.max_component_ppv.Max":
            a.update(value_original="0.25 in/s", value_normalized="0.25")
    devstore.publish(db, b.d, store.read_state(), "syn-changed")
    ds = research.validated(db, PRIMARY, governance=store)
    assert ds.rows == [] and ds.status != "ok" and ds.excluded[0]["key"] == dep
    assert any("stale" in reason or "review" in reason for reason in ds.excluded[0]["reasons"]), ds.excluded[0]
