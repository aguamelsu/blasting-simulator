"""M4E - eligibility under scientific governance decisions, fingerprint fp4 and development schema 4.dev-m4e.1.

Every decision is authored by a SYNTHETIC person holding a synthetic grant; the automated pipeline never decides."""

from __future__ import annotations

import copy
import json

import pyarrow.parquet as pq
import pytest

from abc_pipeline import devstore, schema_history as sh
from abc_pipeline.eligibility import report
from abc_pipeline.eligibility.tables import M4E_DEV_SCHEMA_ID as M4E, M4E_TABLE_NAMES, definition_m4e
from abc_pipeline.governance import GovernanceError
from abc_pipeline.governance.definitions import definition_hashes
from abc_pipeline.governance.fingerprint import EvidenceContext, UnsupportedTarget, measurement_key
from abc_pipeline.identity.tables import M4D_DEV_SCHEMA_ID as M4D
from abc_pipeline.schema_history import freeze
from governance_fixtures import OWNER, POLICY, Clock, grant, new_store, register, with_engineer
from m4d_fixtures import CSV, EV1, PDF, Builder, sid
from m4e_fixtures import (C, D, DI, EA, GEO, NUM, PAIR, PHYS, T1, UNIT, body, codes, component_keys, one_deployment,
                          pairing, prediction, put, run_with, status, verify_primary)

POLICY_FP3 = POLICY.replace("policy-1", "policy-fp3").replace('fingerprint_version = "fp1"', 'fingerprint_version = "fp3"')
POLICY_FP4 = POLICY.replace("policy-1", "policy-fp4").replace('fingerprint_version = "fp1"', 'fingerprint_version = "fp4"')
ENG2 = "synthetic.engineer2"


@pytest.fixture
def gov(tmp_path):
    store = new_store(tmp_path, Clock())
    store.adopt_policy(POLICY_FP4, adopted_by=OWNER, reasoning="synthetic fp4 policy")
    with_engineer(store)
    return store


def second_engineer(store):
    register(store, ENG2, "Synthetic Engineer Two")
    grant(store, ENG2, ["engineering_authority"])


def verified(gov, **kw):
    """One deployment with the human decisions primary PPV research asks for."""
    b, dep = one_deployment()
    rid, ids = verify_primary(gov, b.d, dep, **kw)
    return b, dep, rid, ids


# ---------------------------------------------------------------- C: primary event-receiver PPV
def test_primary_ppv_is_eligible_only_with_each_required_human_verification(gov):
    b, dep = one_deployment()
    assert status(run_with(gov, b.d), C, dep) == "unresolved"                      # nothing verified, nothing assumed
    rid, _ = verify_primary(gov, b.d, dep, event=True, unit=False, physical=False, deployment=False)
    t = run_with(gov, b.d)
    assert status(t, C, dep) == "unresolved"
    assert {"unit_not_human_verified", "physical_validity_not_human_verified", "deployment_association_not_human_verified"} \
        <= set(codes(t, C, dep, "missing_evidence"))
    assert "event_association_human_verified" in codes(t, C, dep, "inclusion")
    verify_primary(gov, b.d, dep, event=False, deployment=False)                   # unit and physical now verified
    t = run_with(gov, b.d)
    assert status(t, C, dep) == "unresolved"                                       # E01: automatic_single is not enough
    assert codes(t, C, dep, "missing_evidence") == ["deployment_association_not_human_verified"]
    assert t["_res"][(C, dep)]["n_candidates"] == 1
    verify_primary(gov, b.d, dep, event=False, unit=False, physical=False)         # the deployment association
    t = run_with(gov, b.d)
    assert status(t, C, dep) == "eligible"
    assert not codes(t, C, dep, "missing_evidence", "exclusion", "conflicting_evidence")
    assert "deployment_association_human_verified" in codes(t, C, dep, "inclusion")
    assert "deployment_association_provisional" not in codes(t, C, dep)
    r = t["_res"][(C, dep)]
    assert json.loads(r["characteristics_json"])["canonical_unit"] == "in/s" and r["n_candidates"] == 1
    assert len(r["inputs_sha256"]) == 64 and r["physical_observation_key"] == rid
    assert not t["waveform_registry"]                                              # no raw waveform was needed


def test_a_provisional_association_stays_usable_for_exploratory_purposes(gov):
    b, dep, rid, _ = verified(gov, deployment=False)
    t = run_with(gov, b.d)
    assert status(t, C, dep) == "unresolved"
    assert status(t, "pop.deployment_association", rid) == "eligible"              # the population keeps it
    assert "deployment_association_provisional" in codes(t, "pop.deployment_association", rid, "limitation")
    assert status(t, "descriptive_vibration/physical_observation", rid) == "eligible"


def test_explicit_event_association_rejection_excludes_despite_every_other_verification(gov):
    b, dep, rid, _ = verified(gov, event=False)
    put(gov, b.d, "recording", rid, EA, "reject")
    t = run_with(gov, b.d)
    assert status(t, C, dep) == "ineligible" and "event_association_rejected" in codes(t, C, dep, "exclusion")
    assert status(t, "pop.event_association", rid) == "ineligible"
    assert status(t, "pop.deployment_association", rid) == "unresolved"            # M4D gated the association
    assert "deployment_association_gated_by_event_or_identity" in codes(t, "pop.deployment_association", rid)
    assert status(t, "descriptive_vibration/physical_observation", rid) == "eligible"      # B needs no association


@pytest.mark.parametrize("change,code", [
    (lambda d: d["deployment_measurements"][0].update(value_standardized=0.5), "unit_verification_stale"),
    (lambda d: d["deployments"][0].update(instrument_version_text="v9"), "deployment_association_review_required")])
def test_stale_verification_blocks_and_is_never_silently_reactivated(gov, change, code):
    b, dep, rid, ids = verified(gov)
    assert status(run_with(gov, b.d), C, dep) == "eligible"
    changed = copy.deepcopy(b.d)
    change(changed)
    t = run_with(gov, changed)
    assert status(t, C, dep) == "unresolved" and code in codes(t, C, dep, "missing_evidence")
    assert status(run_with(gov, b.d), C, dep) == "eligible"                          # the original evidence still holds


def test_supersession_and_withdrawal_follow_the_lifecycle_without_reactivation(gov):
    b, dep, rid, ids = verified(gov)
    key = component_keys(b.d, dep)[0]
    first = ids["unit"][0]
    second = put(gov, b.d, "measurement", key, UNIT, "reject", supersedes=[first], evidence_type="instrument_report")["entry_id"]
    t = run_with(gov, b.d)
    assert status(t, C, dep) == "ineligible" and "unit_rejected" in codes(t, C, dep, "exclusion")
    put(gov, b.d, "measurement", key, UNIT, "withdraw", withdraws=second, evidence_type="instrument_report")
    t = run_with(gov, b.d)
    assert status(t, C, dep) == "unresolved"                                        # not eligible again: verify was superseded
    assert "unit_review_required" in codes(t, C, dep, "missing_evidence")           # review required, never silently verified


def test_conflicting_deployment_decisions_leave_the_association_unresolved(gov):
    second_engineer(gov)
    b, dep, rid, _ = verified(gov, deployment=True)
    put(gov, b.d, "recording", rid, DI, "reject", person=ENG2)
    t = run_with(gov, b.d)
    assert status(t, C, dep) == "unresolved" and "deployment_association_disputed" in codes(t, C, dep, "conflicting_evidence")


def test_ambiguous_identity_stays_unresolved_whatever_deployment_decision_is_recorded(gov):
    b, dep = one_deployment((("R1", None), ("R1", None)))                          # candidate group, no acquisition time
    rid, _ = verify_primary(gov, b.d, dep, deployment=True)
    t = run_with(gov, b.d)
    assert status(t, C, dep) == "unresolved" and "recording_identity_unestablished" in codes(t, C, dep)
    from abc_pipeline.identity.recordings import IDENTITY_KIND
    put(gov, b.d, IDENTITY_KIND, rid, DI)                                           # a human establishes the identity
    t = run_with(gov, b.d)
    assert status(t, C, dep) == "eligible" and "recording_identity_established" in codes(t, C, dep, "inclusion")
    assert "repeated_assertions_unreconciled" not in codes(t, C, dep)


def test_repeated_established_recordings_are_preserved_and_never_selected(gov):
    b, dep = one_deployment((("R1", T1), ("R2", "2026-01-15T10:31:00")))
    ctx = EvidenceContext(b.d)
    for r in [x for x in __import__("m4e_fixtures").run(b.d)["recordings"] if x["record_scope"] == "candidate_group"]:
        put(gov, b.d, "recording", r["recording_id"], DI)                           # each confirmed by an engineer
    t = run_with(gov, b.d)
    r = t["_res"][(C, dep)]
    assert r["status"] == "unresolved" and r["n_candidates"] == 2
    assert "repeated_recordings_no_selection_rule" in codes(t, C, dep) and not json.loads(r["characteristics_json"])
    assert len(report.repeated_recording_cases(t)[0]["recordings"]) == 2


def test_numerical_verification_unsupported_by_identity_does_not_clear_a_discrepancy(gov):
    b = Builder()
    dep = b.deployment(EV1, "S1")
    b.report(dep, "R1", b.source(sid(1), PDF, EV1), time=T1)
    b.report(dep, "R1", b.source(sid(2), PDF, EV1), values=(("Tran", "0.300"), ("Vert", "0.400"), ("Long", "0.250")),
             time=T1)
    t = run_with(gov, b.d)
    assert {"numerical_discrepancy_open", "repeated_assertions_disagree"} <= set(codes(t, C, dep))
    g = next(r["recording_id"] for r in t["recordings"] if r["record_scope"] == "candidate_group")
    ver = put(gov, b.d, "recording_identity", g, DI)                                 # a human establishes one acquisition
    for c in [c for c in t["comparisons"] if c["outcome"] == "inconsistent"]:
        put(gov, b.d, "comparison", c["comparison_id"], NUM, evidence_type="comparison_record")
    t = run_with(gov, b.d)                                                             # supported verification: dispositioned
    assert not {"numerical_discrepancy_open", "repeated_assertions_disagree"} & set(codes(t, C, dep))
    put(gov, b.d, "recording_identity", g, DI, "reject", supersedes=[ver["entry_id"]])  # a later separation
    t = run_with(gov, b.d)
    assert {a["applicability"] for a in t["comparison_identity_applicability"]} == {"distinct_acquisitions"}
    assert status(t, C, dep) == "unresolved"
    assert "deployment_association_ambiguous_multiple_recordings" in codes(t, C, dep)
    docs = [k for k in t["_res"] if k[0] == "descriptive_vibration/documentary_assertion"]
    assert all(t["_res"][k]["status"] in ("eligible", "not_applicable") for k in docs)   # assertions stay describable


# ---------------------------------------------------------------- E02: scope of the physical-validity verification
def physical_case(gov, n_verified, *, deployment_level=False):
    b, dep = one_deployment()
    rid, _ = verify_primary(gov, b.d, dep, physical=deployment_level)
    keys = component_keys(b.d, dep)
    assert len(keys) == 3
    done = [put(gov, b.d, "measurement", k, PHYS, evidence_type="instrument_report")["entry_id"] for k in keys[:n_verified]]
    return b, dep, rid, keys, done


@pytest.mark.parametrize("n,expected,code", [(0, "unresolved", "physical_validity_not_human_verified"),
                                              (1, "unresolved", "physical_validity_partially_verified"),
                                              (2, "unresolved", "physical_validity_partially_verified"),
                                              (3, "eligible", "physical_validity_human_verified")])
def test_physical_validity_needs_every_contributing_component(gov, n, expected, code):
    b, dep, *_ = physical_case(gov, n)
    t = run_with(gov, b.d)
    assert status(t, C, dep) == expected and code in codes(t, C, dep)
    if n in (1, 2):
        assert "physical_validity_human_verified" not in codes(t, C, dep)           # one component never verifies the rest


def test_a_deployment_level_verification_covers_the_whole_measurement_set(gov):
    b, dep, *_ = physical_case(gov, 0, deployment_level=False)
    assert status(run_with(gov, b.d), C, dep) == "unresolved"
    put(gov, b.d, "deployment", dep, PHYS)
    t = run_with(gov, b.d)
    assert status(t, C, dep) == "eligible" and "physical_validity_human_verified" in codes(t, C, dep)


def test_a_broader_verification_never_overrides_a_rejected_component(gov):
    b, dep, rid, keys, done = physical_case(gov, 1, deployment_level=True)                 # deployment + one component
    assert status(run_with(gov, b.d), C, dep) == "eligible"
    put(gov, b.d, "measurement", keys[1], PHYS, "reject", evidence_type="instrument_report")
    t = run_with(gov, b.d)
    assert status(t, C, dep) == "ineligible" and "physical_validity_rejected" in codes(t, C, dep, "exclusion")


def test_a_broader_verification_never_overrides_a_stale_or_disputed_component(gov):
    second_engineer(gov)
    b, dep, rid, keys, done = physical_case(gov, 1, deployment_level=True)
    changed = copy.deepcopy(b.d)
    next(m for m in changed["deployment_measurements"] if measurement_key(m) == keys[0]).update(conversion_note="edited")
    t = run_with(gov, changed)                                                              # the component decision is stale
    assert status(t, C, dep) == "unresolved"
    assert "physical_validity_verification_stale" in codes(t, C, dep, "missing_evidence")
    put(gov, b.d, "measurement", keys[2], PHYS, evidence_type="instrument_report")
    put(gov, b.d, "measurement", keys[2], PHYS, "reject", person=ENG2, evidence_type="instrument_report")
    t = run_with(gov, b.d)
    assert status(t, C, dep) == "unresolved" and "physical_validity_disputed" in codes(t, C, dep, "conflicting_evidence")


def test_a_deployment_verification_is_not_inherited_after_the_recording_is_reassigned(gov):
    b, dep, rid, _ = verified(gov)                                                          # verified under the legacy deployment
    assert status(run_with(gov, b.d), C, dep) == "eligible"
    put(gov, b.d, "recording", rid, DI, "select_value", outcome="new_deployment:second position",
        supersedes=[e["entry_id"] for e in gov.read_state().decisions.records
                    if e["body"].get("dimension") == DI and e["body"].get("target_key") == rid])
    t = run_with(gov, b.d)
    minted = next(d["deployment_id"] for d in t["receiver_deployments"] if d["deployment_origin"] == "decision_minted")
    r = t["_res"][(C, minted)]
    assert r["status"] == "unresolved"
    assert "physical_validity_not_human_verified" in codes(t, C, minted, "missing_evidence")
    assert "physical_validity_human_verified" not in codes(t, C, minted)
    assert status(t, C, dep) == "unresolved"                                                # nor does the old deployment keep it
    assert "no_established_recording_in_deployment" in codes(t, C, dep, "missing_evidence")


# ---------------------------------------------------------------- E03: one defensible numerical target
def two_reports(gov, second_values=(("Tran", "0.300"), ("Vert", "0.400"), ("Long", "0.250")), dispose=True):
    b = Builder()
    dep = b.deployment(EV1, "S1")
    b.report(dep, "R1", b.source(sid(1), PDF, EV1), time=T1)
    b.report(dep, "R1", b.source(sid(2), PDF, EV1), values=second_values, time=T1)
    rid, _ = verify_primary(gov, b.d, dep)
    if dispose:
        for c in [c for c in __import__("m4e_fixtures").run(b.d)["comparisons"] if c["outcome"] == "inconsistent"]:
            put(gov, b.d, "comparison", c["comparison_id"], NUM, evidence_type="comparison_record")
    return b, dep, rid


def test_disposing_a_discrepancy_does_not_select_a_numerical_target(gov):
    b, dep, rid = two_reports(gov)
    t = run_with(gov, b.d)
    r = t["_res"][(C, dep)]
    assert json.loads(r["characteristics_json"])["values"] == ["0.2", "0.4"]            # both preserved, none chosen
    assert r["status"] == "unresolved" and "multiple_distinct_numerical_values" in codes(t, C, dep, "conflicting_evidence")
    assert not {"numerical_discrepancy_open", "repeated_assertions_disagree"} & set(codes(t, C, dep))   # disposed, not selected
    assert len(json.loads(r["characteristics_json"])["max_component_ppv_items"]) == 2          # provenance of both kept
    assert len([c for c in t["comparisons"] if c["outcome"] == "inconsistent"]) == 3           # nothing deleted
    assert status(t, D, dep) == "unresolved" and "primary_ppv_unresolved" in codes(t, D, dep, "missing_evidence")


def test_identical_canonical_values_establish_one_target_and_keep_both_sources(gov):
    b, dep, rid = two_reports(gov, second_values=(("Tran", "0.100"), ("Vert", "0.2000"), ("Long", "0.050")), dispose=False)
    t = run_with(gov, b.d)
    r = t["_res"][(C, dep)]
    chars = json.loads(r["characteristics_json"])
    assert chars["values"] == ["0.2"] and len(chars["max_component_ppv_items"]) == 2
    assert r["status"] == "eligible" and "multiple_distinct_numerical_values" not in codes(t, C, dep)


def test_dependent_purposes_inherit_the_unresolved_numerical_target(gov):
    b, dep, rid = two_reports(gov)
    pid = prediction(b, EV1, "P1")
    pr = pairing(b, pid, dep)
    put(gov, b.d, "prediction_pair", pr, PAIR, evidence_type="supplier_report")
    t = run_with(gov, b.d)
    assert status(t, "supplier_benchmarking", pid) == "unresolved"
    assert "measured_counterpart_unresolved" in codes(t, "supplier_benchmarking", pid, "missing_evidence")
    assert status(t, D, dep) == "unresolved"


# ---------------------------------------------------------------- D: distance-related research
def verified_with(gov, *assertions):
    """Evidence first (distance assertions), then the human decisions on exactly that evidence."""
    b, dep = one_deployment()
    for n, (field, scope, value, unit) in enumerate(assertions, 1):
        b.assertion(EV1, scope, dep if scope == "deployment" else EV1, field, value, sid(n), f"syn:d{n}", unit)
    verify_primary(gov, b.d, dep)
    return b, dep


def test_documented_distance_without_coordinates_satisfies_the_distance_purpose(gov):
    b, dep = verified_with(gov, ("distance_to_source", "deployment", "120", "m"))
    t = run_with(gov, b.d)
    assert status(t, D, dep) == "eligible" and "distance_documented" in codes(t, D, dep, "inclusion")
    assert all(not d.get("distance_to_blast_m") for d in t["deployments"])            # no distance computed or invented


def test_primary_ppv_without_any_documented_distance_is_not_distance_eligible(gov):
    b, dep = verified_with(gov)
    t = run_with(gov, b.d)
    assert status(t, C, dep) == "eligible" and status(t, D, dep) == "unresolved"
    assert codes(t, D, dep, "missing_evidence") == ["distance_not_documented"]


@pytest.mark.parametrize("assertions,expected_status,expected_codes", [
    ((("distance_to_source", "deployment", "120", None),), "unresolved", ["distance_unit_not_established"]),
    ((("distance_to_source", "deployment", "120", "m"), ("distance_to_source", "deployment", "180", "m")),
     "unresolved", ["distance_assertions_conflicting"]),
    ((("distance", "event", "120", "m"),), "unresolved", ["distance_association_unresolved"])])
def test_distance_without_unit_conflicting_or_only_at_event_level_stays_unresolved(
        gov, assertions, expected_status, expected_codes):
    b, dep = verified_with(gov, *assertions)
    t = run_with(gov, b.d)
    assert status(t, C, dep) == "eligible"
    assert status(t, D, dep) == expected_status
    assert set(expected_codes) <= set(codes(t, D, dep)) and "distance_documented" not in codes(t, D, dep)


def test_distance_purpose_inherits_an_ineligible_primary_result(gov):
    b, dep = one_deployment()
    b.assertion(EV1, "deployment", dep, "distance_to_source", "120", sid(1), "syn:dist", "m")
    t = run_with(gov, b.d)
    assert status(t, C, dep) == "unresolved" and codes(t, D, dep, "missing_evidence") == ["primary_ppv_unresolved"]


# ---------------------------------------------------------------- F: supplier prediction benchmarking
def benchmark(gov, **kw):
    b, dep, rid, _ = verified(gov)
    pid = prediction(b, EV1, "P1", **kw)
    return b, dep, pid


def test_a_pairing_named_in_the_prediction_document_is_candidate_evidence_not_verification(gov):
    b, dep, pid = benchmark(gov)
    pr = pairing(b, pid, dep)                                                          # named_in_prediction_document
    t = run_with(gov, b.d)
    assert status(t, "supplier_benchmarking", pid) == "unresolved"
    assert "pairing_not_human_verified" in codes(t, "supplier_benchmarking", pid, "missing_evidence")
    assert "pairing_documented" in codes(t, "supplier_benchmarking", pid, "limitation")    # documentary evidence is kept
    put(gov, b.d, "prediction_pair", pr, PAIR, evidence_type="supplier_report")
    t = run_with(gov, b.d)
    assert status(t, "supplier_benchmarking", pid) == "eligible"
    assert {"prediction_independent_supplier", "pairing_human_verified"} <= set(codes(t, "supplier_benchmarking", pid, "inclusion"))
    assert json.loads(t["_res"][("supplier_benchmarking", pid)]["characteristics_json"])["deployment_id"] == dep
    assert t["predictions"][0]["provider_label"] == "SYN-SUPPLIER-A"                  # provenance preserved verbatim


def test_prediction_without_measured_counterpart_and_measurement_without_prediction(gov):
    b, dep, pid = benchmark(gov)
    t = run_with(gov, b.d)
    assert status(t, "supplier_benchmarking", pid) == "unresolved" and "no_measured_counterpart" in codes(t, "supplier_benchmarking", pid)
    assert status(t, "supplier_benchmarking", dep) == "not_applicable"
    assert codes(t, "supplier_benchmarking", dep) == ["no_supplier_prediction_for_deployment"]


def test_ambiguous_or_provisional_pairing_is_not_resolved_by_numerical_similarity(gov):
    b, dep, pid = benchmark(gov, value="0.2000")                                      # equal to the measured maximum
    other = b.deployment(EV1, "S2")
    b.report(other, "R1", b.source(sid(8), PDF, EV1), time=T1)
    pairing(b, pid, dep, basis="location_description_only")
    t = run_with(gov, b.d)
    assert status(t, "supplier_benchmarking", pid) == "unresolved" and "pairing_provisional" in codes(t, "supplier_benchmarking", pid)
    pairing(b, pid, other, n=2)
    t = run_with(gov, b.d)
    assert "ambiguous_pairing" in codes(t, "supplier_benchmarking", pid, "conflicting_evidence")
    assert status(t, "supplier_benchmarking", pid) == "unresolved"


def test_human_verification_or_rejection_of_a_pairing_through_fp4(gov):
    b, dep, pid = benchmark(gov)
    pr = pairing(b, pid, dep, basis="assigned_by_note")
    assert status(run_with(gov, b.d), "supplier_benchmarking", pid) == "unresolved"
    first = put(gov, b.d, "prediction_pair", pr, PAIR, evidence_type="supplier_report")["entry_id"]
    t = run_with(gov, b.d)
    assert status(t, "supplier_benchmarking", pid) == "eligible" and "pairing_human_verified" in codes(t, "supplier_benchmarking", pid)
    put(gov, b.d, "prediction_pair", pr, PAIR, "reject", supersedes=[first], evidence_type="supplier_report")
    t = run_with(gov, b.d)
    assert status(t, "supplier_benchmarking", pid) == "ineligible" and "pairing_rejected" in codes(t, "supplier_benchmarking", pid)


def test_a_pairing_verification_goes_stale_when_the_prediction_changes(gov):
    b, dep, pid = benchmark(gov)
    pr = pairing(b, pid, dep)
    put(gov, b.d, "prediction_pair", pr, PAIR, evidence_type="supplier_report")
    assert status(run_with(gov, b.d), "supplier_benchmarking", pid) == "eligible"
    changed = copy.deepcopy(b.d)
    changed["predictions"][0].update(value_text="0.50", value_original_f64=0.5)
    t = run_with(gov, changed)
    assert status(t, "supplier_benchmarking", pid) == "unresolved"
    assert "pairing_verification_stale" in codes(t, "supplier_benchmarking", pid, "missing_evidence")


def test_every_pairing_claim_is_examined_a_rejected_duplicate_claim_is_not_ignored(gov):
    """E04.2: two claims for one deployment; the second is rejected by a human; the prediction must not stay eligible."""
    b, dep, pid = benchmark(gov)
    first = pairing(b, pid, dep)
    second = pairing(b, pid, dep, basis="assigned_by_note", n=2)
    put(gov, b.d, "prediction_pair", first, PAIR, evidence_type="supplier_report")
    assert status(run_with(gov, b.d), "supplier_benchmarking", pid) == "eligible"          # an undecided duplicate of the same pair
    put(gov, b.d, "prediction_pair", second, PAIR, "reject", evidence_type="supplier_report")
    t = run_with(gov, b.d)
    r = t["_res"][("supplier_benchmarking", pid)]
    assert r["status"] == "unresolved" and "pairing_claims_conflicting" in codes(t, "supplier_benchmarking", pid, "conflicting_evidence")
    claims = json.loads(r["decisions_json"])["claims"]
    assert sorted(c[0] for c in claims) == sorted([first, second]) and {c[2] for c in claims} == {"verified", "rejected"}
    assert r["n_candidates"] == 2                                                         # nothing silently ignored


def test_a_rejected_claim_to_another_deployment_does_not_block_a_verified_claim(gov):
    b, dep, pid = benchmark(gov)
    other = b.deployment(EV1, "S2")
    b.report(other, "R1", b.source(sid(8), PDF, EV1), time=T1)
    good, bad = pairing(b, pid, dep), pairing(b, pid, other, n=2)
    put(gov, b.d, "prediction_pair", good, PAIR, evidence_type="supplier_report")
    put(gov, b.d, "prediction_pair", bad, PAIR, "reject", evidence_type="supplier_report")
    t = run_with(gov, b.d)
    r = t["_res"][("supplier_benchmarking", pid)]
    assert r["status"] == "eligible" and json.loads(r["characteristics_json"])["deployment_id"] == dep
    assert {c[2] for c in json.loads(r["decisions_json"])["claims"]} == {"verified", "rejected"}      # still recorded


def test_all_claims_rejected_makes_the_prediction_ineligible(gov):
    b, dep, pid = benchmark(gov)
    pr = pairing(b, pid, dep)
    put(gov, b.d, "prediction_pair", pr, PAIR, "reject", evidence_type="supplier_report")
    t = run_with(gov, b.d)
    assert status(t, "supplier_benchmarking", pid) == "ineligible" and "pairing_rejected" in codes(t, "supplier_benchmarking", pid)


@pytest.mark.parametrize("kw,code,expected", [
    ({}, "pairing_human_verified", "eligible"),
    ({"origin": "internal_model"}, "internal_prediction_not_supplier_benchmark", "not_applicable"),
    ({"independence": "not_documented"}, "independence_not_documented", "unresolved"),
    ({"independence": "derived_from_measurement"}, "prediction_derived_from_measurement", "ineligible"),
    ({"quantity": None}, "prediction_quantity_undocumented", "unresolved"),
    ({"quantity": "peak_vector_sum"}, "prediction_quantity_incompatible", "ineligible"),
    ({"unit": None}, "prediction_unit_not_established", "unresolved"),
    ({"unit": "psi"}, "prediction_unit_not_established", "unresolved"),
    ({"value": None}, "prediction_value_missing", "unresolved"),
    ({"value": "-0.30"}, "prediction_value_negative", "ineligible"),                    # E04.3
    ({"value": "abc", "f64": None}, "prediction_value_malformed", "unresolved"),
    ({"value": "nan", "f64": None}, "prediction_value_malformed", "unresolved"),
    ({"value": "0.30", "f64": float("inf")}, "prediction_value_malformed", "unresolved"),
    ({"value": "0.30", "f64": 0.5}, "prediction_value_inconsistent", "unresolved"),
    ({"value": "0.30 mm/s", "f64": 0.3}, "prediction_value_inconsistent", "unresolved"),
    ({"value": "0.30 in/s", "f64": 0.3}, "pairing_human_verified", "eligible")])
def test_prediction_requirements_are_explicit(gov, kw, code, expected):
    b, dep, pid = benchmark(gov, **kw)
    pr = pairing(b, pid, dep)
    put(gov, b.d, "prediction_pair", pr, PAIR, evidence_type="supplier_report")           # verified: only the prediction varies
    t = run_with(gov, b.d)
    assert status(t, "supplier_benchmarking", pid) == expected and code in codes(t, "supplier_benchmarking", pid)


def test_an_eligible_benchmark_changes_its_input_hash_when_the_prediction_value_changes(gov):
    """E06: two eligible results over different predicted values must not share an input hash."""
    b, dep, pid = benchmark(gov)
    pr = pairing(b, pid, dep)
    first = put(gov, b.d, "prediction_pair", pr, PAIR, evidence_type="supplier_report")["entry_id"]
    t1 = run_with(gov, b.d)
    changed = copy.deepcopy(b.d)
    changed["predictions"][0].update(value_text="0.50", value_original_f64=0.5)
    put(gov, changed, "prediction_pair", pr, PAIR, supersedes=[first], evidence_type="supplier_report")
    t2 = run_with(gov, changed)
    r1, r2 = t1["_res"][("supplier_benchmarking", pid)], t2["_res"][("supplier_benchmarking", pid)]
    assert (r1["status"], r2["status"]) == ("eligible", "eligible")
    assert r1["inputs_sha256"] != r2["inputs_sha256"] and r1["reason_codes_json"] == r2["reason_codes_json"]


def test_independence_is_never_inferred_from_a_different_value(gov):
    b, dep, pid = benchmark(gov, independence="not_documented", value="0.9100")          # differs from the measurement
    pr = pairing(b, pid, dep)
    put(gov, b.d, "prediction_pair", pr, PAIR, evidence_type="supplier_report")
    t = run_with(gov, b.d)
    assert status(t, "supplier_benchmarking", pid) == "unresolved"
    assert codes(t, "supplier_benchmarking", pid, "missing_evidence") == ["independence_not_documented"]


def test_a_prediction_never_becomes_a_measurement_and_the_measured_side_must_be_eligible(gov):
    b, dep = one_deployment()                                                           # nothing verified yet
    pid = prediction(b, EV1, "P1")
    pairing(b, pid, dep)
    t = run_with(gov, b.d)
    assert status(t, "supplier_benchmarking", pid) == "unresolved" and "measured_counterpart_unresolved" in codes(t, "supplier_benchmarking", pid)
    assert not any(i["evidence_role"] for i in t["measurement_characteristics"] if i["event_id"] == EV1 and "P1" in str(i))
    assert report.grain_counts(t)[8] == {"grain": "predictions", "count": 1, "meaning": report.GRAINS["predictions"]}


# ---------------------------------------------------------------- fp4 and governance infrastructure
def test_fp4_extends_the_decision_targets_without_touching_fp1_to_fp3(tmp_path):
    b, dep = one_deployment()
    pid = prediction(b, EV1, "P1")
    pr = pairing(b, pid, dep)
    ctx = EvidenceContext(b.d)
    with pytest.raises(UnsupportedTarget):
        ctx.fingerprint("fp3", PAIR, "prediction_pair", pr)
    f = ctx.fingerprint("fp4", PAIR, "prediction_pair", pr)
    assert f.fingerprint.startswith("fp4:") and {i["kind"] for i in f.items} >= {"prediction", "prediction_pairing", "recording"}
    moved = copy.deepcopy(b.d)
    moved["predictions"][0]["value_text"] = "0.9"
    assert EvidenceContext(moved).fingerprint("fp4", PAIR, "prediction_pair", pr).fingerprint != f.fingerprint
    irrelevant = copy.deepcopy(b.d)
    irrelevant["source_registry"][0]["first_file_name"] = "renamed.bin"
    assert EvidenceContext(irrelevant).fingerprint("fp4", PAIR, "prediction_pair", pr).fingerprint == f.fingerprint
    h = definition_hashes()
    assert set(h) == {"am1", "lc1", "fp1", "fp2", "fp3", "fp4"}
    assert h["fp1"].startswith("883f9421") and h["fp2"].startswith("5f511cb0")        # unchanged since M4B/M4C
    store = new_store(tmp_path, Clock())
    store.adopt_policy(POLICY_FP3, adopted_by=OWNER, reasoning="synthetic fp3 policy")
    with_engineer(store)
    with pytest.raises(UnsupportedTarget):
        store.append_decision(body(ctx, "prediction_pair", pr, PAIR, version="fp3"), context=ctx)


def test_the_pipeline_never_authors_a_decision_and_eligibility_has_no_manual_override(gov):
    b, dep = one_deployment()
    ctx = EvidenceContext(b.d)
    with pytest.raises(GovernanceError):
        gov.append_decision(body(ctx, "deployment", dep, PHYS, person="automated_pipeline"), context=ctx)
    with pytest.raises(Exception):
        gov.append_decision(body(ctx, "receiver_deployment", dep, "research_eligibility"), context=ctx)


# ---------------------------------------------------------------- development schema, snapshots, reporting
def test_schema_4_dev_m4e_1_is_frozen_and_earlier_definitions_are_untouched():
    assert M4E == "4.dev-m4e.1" and len(sh.definition(M4E).tables) == 37 and set(M4E_TABLE_NAMES) <= set(sh.definition(M4E).tables)
    assert sh.definition(M4E).is_development
    assert freeze.render(definition_m4e()) == sh._file_for(M4E).read_bytes()
    hashes = sh.recorded_hashes()
    assert hashes[M4D].startswith("b89717e4") and hashes["4.dev-m4d.1"].startswith("b69fb2cb")
    assert hashes["4.dev-m4c.2"].startswith("d872d437") and hashes["3"].startswith("8fe5d8bd")


def publish(gov, tmp_path, d, run="r1", **kw):
    dev = devstore.init_dev_database(tmp_path / "devdb")
    return dev, devstore.publish(dev, d, gov.read_state(), run, **kw)


def test_snapshot_reproduces_results_and_detects_tampering(gov, tmp_path):
    b, dep, rid, _ = verified(gov)
    dev, res = publish(gov, tmp_path, b.d, schema_id=M4E)          # rule set er1, as M4E wrote and verifies it
    info = devstore.validate_snapshot(devstore.snapshot_path(dev, res.snapshot_id), res.snapshot_id)
    tables = info["tables"]
    t = run_with(gov, b.d)
    for name in ("eligibility_rule_sets", "eligibility_results", "eligibility_reasons"):
        assert tables[name] == t[name]
    assert tables["predictions"] == [] and tables["prediction_pairings"] == []
    again = devstore.publish(dev, b.d, gov.read_state(), "r2", schema_id=M4E)
    assert again.snapshot_id == res.snapshot_id and not again.changed                 # deterministic
    base = devstore.snapshot_path(dev, res.snapshot_id)
    orig = pq.read_table(base / "eligibility_results.parquet").to_pylist()
    forged = [dict(r, status="eligible") if r["status"] == "unresolved" else r for r in orig]
    assert forged != orig
    from abc_pipeline import schema_history as sh2
    defn = sh2.definition(M4E)
    pq.write_table(sh2.to_arrow(defn.tables["eligibility_results"], forged), base / "eligibility_results.parquet")
    with pytest.raises(devstore.DevStoreError):
        devstore.validate_snapshot(base, res.snapshot_id)


def test_governance_change_changes_the_snapshot_and_historical_inspection_is_unchanged(gov, tmp_path):
    b, dep, rid, _ = verified(gov, physical=False)
    dev, first = publish(gov, tmp_path, b.d)
    before = {r["target_key"]: r["status"] for r in devstore.inspect(dev, first.snapshot_id)["tables"]["eligibility_results"]
              if r["rule_id"] == C}
    assert before[dep] == "unresolved"
    put(gov, b.d, "deployment", dep, PHYS)
    second = devstore.publish(dev, b.d, gov.read_state(), "r2")
    assert second.changed and second.snapshot_id != first.snapshot_id
    now = {r["target_key"]: r["status"] for r in devstore.inspect(dev, second.snapshot_id)["tables"]["eligibility_results"]
           if r["rule_id"] == C}
    assert now[dep] == "eligible"
    old = {r["target_key"]: r["status"] for r in devstore.inspect(dev, first.snapshot_id)["tables"]["eligibility_results"]
           if r["rule_id"] == C}
    assert old == before                                                                # a snapshot keeps its own history


def test_earlier_development_schemas_stay_publishable_and_readable(gov, tmp_path):
    b, dep, rid, _ = verified(gov)
    dev, res = publish(gov, tmp_path, b.d, schema_id=M4D)
    info = devstore.inspect(dev, res.snapshot_id)
    assert info["manifest"]["schema_version"] == M4D and "eligibility_results" not in info["tables"]


def test_duckdb_population_views_name_their_grain(gov, tmp_path):
    b, dep, rid, _ = verified(gov)
    dev, res = publish(gov, tmp_path, b.d)
    con = report.connect(devstore.snapshot_path(dev, res.snapshot_id))
    grains = dict(con.execute("SELECT grain, n FROM analytical_grain_counts").fetchall())
    assert grains["candidate_recording_groups"] == 1 and grains["primary_ppv_eligible_deployments"] == 1
    rows = con.execute("SELECT status, n FROM eligibility_population_summary WHERE rule_id = 'primary_event_receiver_ppv'").fetchall()
    assert rows == [("eligible", 1)]
    assert con.execute("SELECT count(*) FROM eligibility_reason_counts WHERE reason_code = 'event_association_human_verified'").fetchone()[0] >= 1
