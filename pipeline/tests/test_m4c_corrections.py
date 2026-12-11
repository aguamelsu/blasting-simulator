"""M4C review corrections C01-C05, Q1-Q2 (synthetic values only)."""

from __future__ import annotations

import json
from decimal import Decimal

import pytest

from abc_pipeline import devstore, schema_history as sh
from abc_pipeline.governance import GovernanceError
from abc_pipeline.governance.fingerprint import EvidenceContext, fp2_definition
from abc_pipeline.governance.definitions import definition_hashes
from abc_pipeline.measurement import compare
from abc_pipeline.measurement.tables import M4C_DEV_SCHEMA_ID, SUPERSEDED_M4C_SCHEMA_IDS
from governance_fixtures import OWNER, POLICY, Clock, new_store
from m4c_fixtures import (S_BLAST, S_CSV, build, decision_fp, deep, derived, recon, reported, standard,
                          transcription)
from abc_pipeline.governance.fingerprint import measurement_key

D = Decimal
NUM = "measurement_validity_numerical"
POLICY_FP2 = POLICY.replace("policy-1", "policy-fp2").replace('fingerprint_version = "fp1"', 'fingerprint_version = "fp2"')


def maxima(d):
    items = compare.characteristics(d)
    return [i for i in items if i["quantity_id"] == "max_component_ppv"]


def triax(t="0.125", v="0.250", l="0.050", unit="in/s", **kw):
    return [reported("Tran", "ppv", t, unit, **kw), reported("Vert", "ppv", v, unit, **kw),
            reported("Long", "ppv", l, unit, **kw)]


# =========================== C01: component completeness ===========================
def test_c01_reproduced_single_component_derives_nothing():
    assert maxima(build(measurements=[reported("Tran", "ppv", "0.125", "in/s")])) == []


def test_c01_two_of_three_required_components_derive_nothing():
    assert maxima(build(measurements=triax()[:2])) == []


def test_c01_complete_documented_triaxial_set_derives_the_maximum():
    [m] = maxima(build(measurements=triax()))
    assert m["value_canonical_text"] == "0.25" and len(json.loads(m["derived_from_json"])) == 3
    assert m["acquisition_status"] == "provisional_reference" and m["recording_ref"] == "R1"
    assert "component set Long|Tran|Vert documented by the source" in m["quantity_qualifier_text"]


def test_c01_undocumented_component_scheme_derives_nothing():
    assert maxima(build(measurements=triax(), scheme=None)) == []
    assert maxima(build(measurements=triax(), scheme="")) == []


def test_c01_no_component_count_is_assumed():
    two = build(measurements=triax()[:2], scheme="Tran|Vert")          # a documented two-component instrument
    assert [m["value_canonical_text"] for m in maxima(two)] == ["0.25"]


def test_c01_missing_component_unit():
    m = triax()
    m[2] = reported("Long", "ppv", "0.050", None)
    assert maxima(build(measurements=m)) == []


def test_c01_missing_component_value():
    m = triax()
    m[2] = reported("Long", "ppv", "0.050", "in/s", value=None, printed=False)
    m[2][0]["value"] = None
    assert maxima(build(measurements=m)) == []


def test_c01_component_without_printed_precision():
    m = triax()
    m[2] = reported("Long", "ppv", "0.050", "in/s", printed=False)
    assert maxima(build(measurements=m)) == []


@pytest.mark.parametrize("scheme,extra", [("Tran|Vert|Vert", None), ("Tran|Vert|vert", None),
                                          ("Tran|Vert|Long", "tran"), ("Tran|Vert|Long", "Radial")])
def test_c01_duplicate_or_ambiguous_component_identity(scheme, extra):
    m = triax()
    if extra:
        m.append(reported(extra, "ppv", "0.010", "in/s"))
    assert maxima(build(measurements=m, scheme=scheme)) == []


def test_c01_unidentified_recording_reference():
    d = build(measurements=triax(ref="-"))
    assert maxima(d) == []
    assert len([i for i in compare.characteristics(d) if i["quantity_id"] == "component_ppv"]) == 3   # kept


def test_c01_components_from_different_recordings():
    m = triax()
    m[2] = reported("Long", "ppv", "0.050", "in/s", ref="R2")
    assert maxima(build(measurements=m)) == []


def test_c01_components_from_different_sources():
    m = triax()
    m[2] = reported("Long", "ppv", "0.050", "in/s", src=S_CSV)
    assert maxima(build(measurements=m)) == []


def test_c01_complete_components_with_equivalent_documented_units():
    m = triax()
    m[1] = reported("Vert", "ppv", "6.35", "mm/s")                      # 0.25 in/s exactly
    [mx] = maxima(build(measurements=m))
    assert mx["value_canonical_text"] == "0.25" and mx["canonical_unit"] == "in/s" and mx["unit_original"] is None
    assert D(mx["printed_resolution_canonical_text"]) == max(D("0.001"), compare.Q.DEC.divide(D("0.01"), D("25.4")))


def test_c01_original_components_are_retained_when_nothing_is_derived():
    d = build(measurements=triax()[:2])
    frozen = deep(d)
    items = compare.characteristics(d)
    assert d == frozen and len([i for i in items if i["item_kind"] == "measurement"]) == 2


# =========================== C02: derived precision bound ===========================
def bound(*texts, unit="in/s"):
    [mx] = maxima(build(measurements=triax(*texts, unit=unit)))
    return mx


def test_c02_identical_printed_precision():
    mx = bound("0.125", "0.250", "0.050")
    assert mx["printed_resolution_canonical_text"] == "0.001" and mx["precision_status"] == "derived_precision_bound"
    assert mx["printed_exponent"] is None and mx["value_text"] is None
    assert mx["instrument_resolution_value"] is None and mx["uncertainty_value"] is None


def test_c02_reviewer_example_coarser_component_sets_the_bound():
    mx = bound("0.2500", "0.25", "0.100")
    assert mx["value_canonical_text"] == "0.25" and mx["printed_resolution_canonical_text"] == "0.01"
    assert "selected Tran|Vert (tie)" in mx["quantity_qualifier_text"]


def test_c02_equal_maxima_with_different_precision_do_not_depend_on_which_is_selected():
    a, b = bound("0.2500", "0.25", "0.100"), bound("0.25", "0.2500", "0.100")
    assert a["printed_resolution_canonical_text"] == b["printed_resolution_canonical_text"] == "0.01"


def test_c02_non_winning_component_with_coarser_precision():
    mx = bound("0.2500", "0.1", "0.1000")
    assert mx["value_canonical_text"] == "0.25" and "selected Tran;" in mx["quantity_qualifier_text"]
    assert mx["printed_resolution_canonical_text"] == "0.1"


def test_c02_mixed_equivalent_units():
    m = [reported("Tran", "ppv", "0.2500", "in/s"), reported("Vert", "ppv", "2.5", "mm/s"),
         reported("Long", "ppv", "0.0100", "in/s")]
    [mx] = maxima(build(measurements=m))
    assert D(mx["printed_resolution_canonical_text"]) == compare.Q.DEC.divide(D("0.1"), D("25.4"))
    assert mx["value_canonical_text"] == "0.25"


def test_c02_bound_is_used_as_the_comparison_tolerance_and_rounding_is_not_applicable(monkeypatch):
    monkeypatch.setitem(compare.Q.TRANSCRIPTION_FIELDS, "report.syn_max", ("max_component_ppv", "geophone"))
    d = build(measurements=triax("0.2500", "0.25", "0.100"),
              assertions=[transcription("report.syn_max", "0.258 in/s", "in/s")])
    t = compare.build(d)
    [c] = [c for c in t["comparisons"] if c["quantity_b"] == "max_component_ppv"]
    assert D(repr(c["tolerance_value"])) == D("0.011") and c["outcome"] == "consistent"     # 0.008 <= 0.001 + 0.01
    assert json.loads(c["rounding_check_json"])["status"] == "not_applicable"
    assert c["method_version"] == "2"


def test_c02_derived_bound_is_order_independent():
    d = build(measurements=triax("0.2500", "0.25", "0.100"))
    shuffled = {n: list(reversed(r)) for n, r in d.items()}
    assert compare.build(d) == compare.build(shuffled)


def test_c02_changed_contributing_precision_changes_fp2():
    d = standard()
    t = compare.build(d)
    items = {i["item_id"]: i for i in t["measurement_characteristics"]}
    [cid] = [c["comparison_id"] for c in t["comparisons"] if c["quantity_b"] == "max_component_ppv"
             and items[c["item_a_id"]]["source_id"] == S_BLAST]
    before = EvidenceContext(d).fingerprint("fp2", NUM, "comparison", cid).fingerprint
    x = deep(d)
    a = next(a for a in x["field_assertions"] if a["field_name"] == "reported.ppv.Long" and a["source_id"] != S_CSV)
    a.update(value_original="0.05 in/s", value_normalized="0.05")          # non-winning component, coarser
    mx = [i for i in compare.characteristics(x) if i["quantity_id"] == "max_component_ppv"]
    assert mx[0]["printed_resolution_canonical_text"] == "0.01"
    assert EvidenceContext(x).fingerprint("fp2", NUM, "comparison", cid).fingerprint != before
    k = measurement_key(next(m for m in x["deployment_measurements"] if m["channel_native"] == "Long"))
    assert EvidenceContext(x).fingerprint("fp2", NUM, "measurement", k).fingerprint != \
        EvidenceContext(d).fingerprint("fp2", NUM, "measurement", k).fingerprint


# =========================== C03: truncation toward zero ===========================
@pytest.mark.parametrize("v,u,expected", [
    ("0.12", "0.01", (D("0.12"), D("0.13"), True, False)),
    ("-0.12", "0.01", (D("-0.13"), D("-0.12"), False, True)),
    ("0", "0.1", (D("-0.1"), D("0.1"), False, False)),
    ("0.0", "0.1", (D("-0.1"), D("0.1"), False, False)),
    ("-0.0", "0.1", (D("-0.1"), D("0.1"), False, False))])
def test_c03_truncation_intervals(v, u, expected):
    assert compare.interval(D(v), D(u), "truncation_toward_zero") == expected


def test_c03_reproduced_example_zero_and_negative_value_are_compatible():
    r = compare.rounding_check(D("0.0"), D("0.1"), D("-0.05"), D("0.01"))
    assert r["truncation_toward_zero"] is True and r["round_half_to_nearest"] is True


def test_c03_open_boundaries():
    zero = compare.interval(D("0.0"), D("0.1"), "truncation_toward_zero")
    t = lambda v, u: compare.interval(D(v), D(u), "truncation_toward_zero")   # noqa: E731
    assert not compare.intervals_intersect(zero, t("0.10", "0.01"))      # [0.10, 0.11) misses (-0.1, 0.1)
    assert compare.intervals_intersect(zero, t("0.09", "0.01"))
    assert not compare.intervals_intersect(zero, t("-0.10", "0.01"))     # (-0.11, -0.10] misses (-0.1, 0.1)
    assert compare.intervals_intersect(zero, t("-0.09", "0.01"))
    assert compare.intervals_intersect(t("0.12", "0.01"), t("0.125", "0.001"))
    assert not compare.intervals_intersect(t("0.12", "0.01"), t("0.13", "0.01"))   # [0.12,0.13) vs [0.13,0.14)


def test_c03_round_half_to_nearest_includes_both_tie_boundaries():
    n = lambda v: compare.interval(D(v), D("0.01"), "round_half_to_nearest")  # noqa: E731
    assert n("0.12") == (D("0.115"), D("0.125"), True, True)
    assert compare.intervals_intersect(n("0.12"), compare.interval(D("0.125"), D("0.001"), "round_half_to_nearest"))
    rc = next(m for m in compare.method_rows() if m["method_id"] == "rounding_check")
    assert rc["method_version"] == "2" and "(-u, u) for v = 0" in rc["definition_json"]
    assert "tie convention is not documented" in rc["definition_json"]


# =========================== C04: provisional associations ===========================
def test_c04_no_association_is_presented_as_verified():
    t = compare.build(standard())
    assert {i["acquisition_status"] for i in t["measurement_characteristics"]} <= \
        {"provisional_reference", "recording_unidentified", "recording_unresolved", "deployment_unresolved"}
    assert {c["association_status"] for c in t["comparisons"]} <= \
        {"provisional_recording_reference", "provisional_amplitude_match", "unresolved"}
    for c in t["comparisons"]:
        if c["association_status"] == "provisional_recording_reference":
            assert "not a verified physical recording identity" in c["association_basis"]
    s = next(m for m in compare.method_rows() if m["method_id"] == compare.METHOD_SET)
    assert "never physical validity, verification or research eligibility" in s["definition_json"]


def test_c04_single_recording_association_is_kept_provisionally():
    d = build(measurements=triax(), assertions=[transcription("report.vibration_reading", "0.250 in/s", "in/s")])
    tr = next(i for i in compare.characteristics(d) if i["evidence_role"] == "engineering_transcription")
    assert tr["acquisition_status"] == "provisional_reference" and "provisional single association" in tr["acquisition_basis"]


# =========================== C05: circularity and dependence ===========================
def circular_dataset():
    d = build(measurements=triax() + [derived("Tran", "ppv", 0.1251), derived("Tran", "zero_crossing_frequency", 20.1, "Hz"),
                                      reported("Tran", "zero_crossing_frequency", "20", "Hz")],
              reconciliation=[recon("Tran", "ppv", 0.125, 0.1251, 0.0011, "match_within_precision"),
                              recon("Tran", "zero_crossing_frequency", 20.0, 20.1, 1.1, "match_within_precision", "Hz")])
    d["waveform_registry"][0]["deployment_link_status"] = "corroborated_by_report"
    return d


def test_c05_metrics_of_an_amplitude_matched_waveform_are_not_independent_corroboration():
    d = circular_dataset()
    frozen = deep(d["measurement_reconciliation"])
    rows = {c["quantity_a"]: c for c in compare.build(d)["comparisons"] if c["method_id"] == "m2_reported_vs_waveform"}
    ppv, zcf = rows["component_ppv"], rows["zero_crossing_frequency"]
    assert ppv["association_depends_on_compared_values"] and not zcf["association_depends_on_compared_values"]
    for c in (ppv, zcf):
        assert c["association_status"] == "provisional_amplitude_match" and c["outcome"] == "consistent"
        assert c["automated_status"] == "not_assessed" and c["requires_review"]
        assert c["relationship"] == "same_acquisition_derived"
    assert "association_supported_only_by_amplitude_match" in zcf["reason_codes_json"]
    assert d["measurement_reconciliation"] == frozen                      # M2 rows unchanged


def test_c05_documented_waveform_link_keeps_the_automated_status():
    d = circular_dataset()
    d["waveform_registry"][0]["deployment_link_status"] = "documented_in_file"
    rows = [c for c in compare.build(d)["comparisons"] if c["method_id"] == "m2_reported_vs_waveform"]
    assert {c["association_status"] for c in rows} == {"provisional_recording_reference"}
    assert {c["automated_status"] for c in rows} == {"automated_consistent"}


# =========================== Q1 / Q2 governance guards ===========================
@pytest.fixture
def gov(tmp_path):
    return new_store(tmp_path, Clock())


def _comparison(d, outcome):
    return next(c for c in compare.build(d)["comparisons"] if c["outcome"] == outcome)["comparison_id"]


def test_q1_numerical_validity_decision_cannot_settle_an_undocumented_quantity(gov):
    gov.adopt_policy(POLICY_FP2, adopted_by=OWNER, reasoning="synthetic fp2 policy")
    d = standard()
    ctx = EvidenceContext(d)
    for outcome in ("quantity_definition_unresolved", "insufficient_association"):
        cid = _comparison(d, outcome)
        for action in ("verify", "reject"):
            body = decision_fp(ctx, version="fp2", kind="comparison", key=cid, dimension=NUM, person=OWNER, action=action)
            with pytest.raises(GovernanceError, match="cannot establish"):
                gov.append_decision(body, context=ctx, allow_inert=True)
        note = decision_fp(ctx, version="fp2", kind="comparison", key=cid, dimension=NUM, person=OWNER, action="note")
        gov.append_decision(note, context=ctx)                         # a note stays possible
    cid = _comparison(d, "inconsistent")
    with pytest.raises(GovernanceError, match="requires the evidence"):
        gov.append_decision(decision_fp(ctx, version="fp2", kind="comparison", key=cid, dimension=NUM, person=OWNER))


def test_q2_new_decisions_cannot_select_fp1_under_an_fp2_policy_but_recorded_fp1_decisions_keep_their_meaning(gov):
    from abc_pipeline.governance.engine import evaluate
    d = standard()
    ctx = EvidenceContext(d)
    k = measurement_key(next(m for m in d["deployment_measurements"] if m["channel_native"] == "Vert"
                             and m["source_id"] != S_CSV))
    old = gov.append_decision(decision_fp(ctx, version="fp1", kind="measurement", key=k, dimension=NUM, person=OWNER),
                              context=ctx)                                # legitimate under the fp1 policy
    gov.adopt_policy(POLICY_FP2, adopted_by=OWNER, reasoning="synthetic fp2 policy")
    body = decision_fp(ctx, version="fp1", kind="measurement", key=k, dimension=NUM, person=OWNER)
    with pytest.raises(GovernanceError, match="older than fp2"):
        gov.append_decision(body, context=ctx, allow_inert=True)
    new = gov.append_decision(decision_fp(ctx, version="fp2", kind="measurement", key=k, dimension=NUM, person=OWNER,
                                          action="reaffirm") | {"reaffirms": old["entry_id"], "supersedes": [old["entry_id"]]},
                              context=ctx)
    st = gov.read_state()
    ev = evaluate(st.decisions.records, st.authorities.records, ctx)
    assert ev.effects[old["entry_id"]].entry_status == "valid"           # not retroactively invalidated
    assert ev.effects[new["entry_id"]].effective_status == "active"


# =========================== versioning ===========================
def test_fp2_definition_is_static_and_pinned():
    import abc_pipeline.measurement.compare as cmp
    before = definition_hashes()["fp2"]
    assert "comparison_method_set_sha256" not in fp2_definition()
    saved = cmp.PP_METHOD["definition"]["tolerance"]
    try:
        cmp.PP_METHOD["definition"]["tolerance"] = "changed"
        assert definition_hashes()["fp2"] == before                         # a rule change is evidence, not a redefinition
    finally:
        cmp.PP_METHOD["definition"]["tolerance"] = saved
    assert before == FP2_DEFINITION_SHA256


FP2_DEFINITION_SHA256 = "5f511cb0ce02da4c12090522313806e91c86ec997110ca8ddcf8995971b70669"   # fp2 as corrected in M4C R2 (static)


def test_superseded_candidate_stays_frozen_and_is_refused_by_the_development_store(tmp_path):
    assert M4C_DEV_SCHEMA_ID == "4.dev-m4c.2" and SUPERSEDED_M4C_SCHEMA_IDS == ("4.dev-m4c.1",)
    assert sh.definition("4.dev-m4c.1").sha256 == "76b802c5d96839becdb8e4204fcba2ae083fa4cfb011b2a46fd8be68e6a39575"
    assert sh.recorded_hashes()["4.dev-m4c.1"] == sh.definition("4.dev-m4c.1").sha256
    dev = devstore.init_dev_database(tmp_path / "dev", production_output_dir=tmp_path / "prod")
    with pytest.raises(devstore.DevStoreError, match="unknown development schema"):
        devstore.publish(dev, standard(), new_store(tmp_path, Clock()).read_state(), "r1",
                         production_output_dir=tmp_path / "prod", schema_id="4.dev-m4c.1")
