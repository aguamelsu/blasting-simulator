"""M4C - measurement quantities, units, precision, dependence and comparison outcomes (synthetic values only)."""

from __future__ import annotations

import json
from decimal import Decimal

import pytest

from abc_pipeline import schema_history as sh, units
from abc_pipeline.measurement import compare, quantities as Q
from abc_pipeline.measurement.tables import M4C_DEV_SCHEMA_ID, M4C_TABLES, OUTCOMES
from abc_pipeline.schema_history import validate_rows
from abc_pipeline.schemas import validate_dataset
from governance_fixtures import EV1, S_BLAST, S_REPORT
from m4c_fixtures import (DEP2, S_CSV, S_XLSX, build, by_outcome, deep, derived, recon, reported, standard,
                          transcription)


def run(d):
    t = compare.build(d)
    items = {i["item_id"]: i for i in t["measurement_characteristics"]}
    return t, items


def pair(t, items, **match):
    """Comparisons whose items match the given characteristic fields on side a / b (a_<field>, b_<field>)."""
    out = []
    for c in t["comparisons"]:
        a, b = items[c["item_a_id"]], items[c["item_b_id"]]
        if all((a if k.startswith("a_") else b)[k[2:]] == v for k, v in match.items()):
            out.append(c)
    return out


# ---------------- tables are valid and deterministic ----------------
def test_fixture_is_a_valid_schema3_dataset_and_m4c_rows_satisfy_their_schemas():
    d = standard()
    assert validate_dataset(d) == []
    t = compare.build(d)
    defn = sh.definition(M4C_DEV_SCHEMA_ID)
    for ts in M4C_TABLES:
        assert validate_rows(defn.tables[ts.name], t[ts.name], limit=1000) == [], ts.name
    assert {c["outcome"] for c in t["comparisons"]} <= set(OUTCOMES)


def test_build_is_deterministic_order_independent_and_never_mutates_the_evidence():
    d = standard()
    frozen = deep(d)
    a = compare.build(d)
    assert d == frozen                                              # original evidence untouched
    assert compare.build(deep(d)) == a
    shuffled = {n: list(reversed(rows)) for n, rows in d.items()}
    assert compare.build(shuffled) == a
    ids = [c["comparison_id"] for c in a["comparisons"]]
    assert ids == sorted(ids) and len(ids) == len(set(ids))


# ---------------- units ----------------
def test_unit_rules_agree_with_the_production_conversion_table():
    for label, (canon, _dim, num, den, _note) in Q.UNIT_RULES.items():
        if label in units.CONVERSIONS:
            std, factor, _n = units.CONVERSIONS[label]
            assert std == canon and abs(factor - float(Decimal(num) / Decimal(den))) < 1e-15, label


def test_equivalent_documented_units_are_converted_exactly():
    d = build(measurements=[reported("Tran", "ppv", "0.250", "in/s"), reported("Tran", "ppv", "6.35", "mm/s", src=S_CSV)])
    t, items = run(d)
    mm = next(i for i in items.values() if i["unit_original"] == "mm/s")
    assert mm["canonical_unit"] == "in/s" and mm["value_canonical_text"] == "0.25"          # 6.35 / 25.4 exactly
    assert mm["value_text"] == "6.35" and mm["value_original_f64"] == 6.35                    # original kept
    assert "25.4" in mm["conversion_rule"]
    assert Decimal(mm["printed_resolution_canonical_text"]) == Q.DEC.divide(Decimal("0.01"), Decimal("25.4"))
    [c] = t["comparisons"]
    assert c["outcome"] == "consistent" and c["signed_difference"] == 0.0
    assert c["relationship"] == "same_acquisition_repeated_report"


@pytest.mark.parametrize("unit,status,outcome", [(None, "absent", "unit_unresolved"),
                                                 ("furlongs/s", "unrecognised", "unit_unresolved"),
                                                 ("Hz", "dimension_mismatch", "incompatible_units")])
def test_unknown_absent_and_incompatible_units_are_never_inferred(unit, status, outcome):
    d = build(measurements=[reported("Tran", "ppv", "0.250", "in/s"), reported("Tran", "ppv", "0.250", unit, src=S_CSV)])
    t, items = run(d)
    odd = next(i for i in items.values() if i["source_id"] == S_CSV)
    assert odd["unit_status"] == status and odd["value_canonical"] is None and odd["canonical_unit"] is None
    assert odd["value_original_f64"] == 0.25                                                  # original preserved
    [c] = t["comparisons"]
    assert c["outcome"] == outcome and c["signed_difference"] is None and c["automated_status"] == "not_assessed"


def test_decibel_values_with_undocumented_weighting_are_not_equated_with_linear_weighting():
    d = build(measurements=[reported("MicL", "peak_sound_level", "120", "dB(L)")],
              assertions=[transcription("report.air_overpressure_db", "120 dB", "dB")])
    t, _ = run(d)
    [c] = t["comparisons"]
    assert c["outcome"] == "quantity_definition_unresolved"
    assert "canonical_units_not_interconvertible" in json.loads(c["reason_codes_json"])
    assert c["numerical_coincidence_json"] is None


# ---------------- quantities ----------------
def test_max_component_ppv_and_peak_vector_sum_are_distinct_quantities():
    d = standard()
    t, items = run(d)
    mx = [i for i in items.values() if i["quantity_id"] == "max_component_ppv"]
    pvs = [i for i in items.values() if i["quantity_id"] == "peak_vector_sum"]
    rep_mx = next(i for i in mx if i["source_id"] == S_REPORT)
    assert rep_mx["value_canonical_text"] == "0.25" and "selected Vert" in rep_mx["quantity_qualifier_text"]
    assert rep_mx["value_text"] is None and rep_mx["precision_status"] == "derived_precision_bound"
    assert len(json.loads(rep_mx["derived_from_json"])) == 3 and rep_mx["quantity_status"] == "derived_by_rule"
    assert not [i for i in mx if i["source_id"] == S_CSV]        # that report gives only two of three components
    assert pvs and all(p["value_canonical_text"] != rep_mx["value_canonical_text"] for p in pvs)
    for c in t["comparisons"]:                     # never declared equal to each other
        qs = {c["quantity_a"], c["quantity_b"]}
        if qs == {"max_component_ppv", "peak_vector_sum"}:
            assert c["outcome"] != "consistent"


def test_documented_vector_sum_statement_is_incompatible_with_max_component_and_comparable_with_pvs(monkeypatch):
    monkeypatch.setitem(Q.TRANSCRIPTION_FIELDS, "report.syn_pvs", ("peak_vector_sum", "geophone"))
    d = build(measurements=[reported("Tran", "ppv", "0.300", "in/s"), reported("Vert", "ppv", "0.100", "in/s"),
                            reported("Long", "ppv", "0.050", "in/s"), reported("VectorSum", "vector_sum", "0.300", "in/s")],
              assertions=[transcription("report.syn_pvs", "0.300 in/s", "in/s")])
    t, items = run(d)
    got = {(c["quantity_b"]): c["outcome"] for c in t["comparisons"] if c["quantity_a"] == "peak_vector_sum"}
    assert got["peak_vector_sum"] == "consistent"            # same documented quantity
    assert got["max_component_ppv"] == "incompatible_quantities"   # equal numbers, different quantity
    assert got["component_ppv"] == "incompatible_quantities"


def test_undocumented_quantity_never_yields_an_equivalence_conclusion():
    t, items = run(standard())
    rows = pair(t, items, a_evidence_role="engineering_transcription", a_acquisition_status="provisional_reference",
                b_evidence_role="instrument_report")
    assert rows and all(c["outcome"] == "quantity_definition_unresolved" for c in rows)
    for c in rows:
        assert c["signed_difference"] is None and c["automated_status"] == "not_assessed" and c["requires_review"]
        co = json.loads(c["numerical_coincidence_json"])
        assert "NOT a conclusion" in co["statement"]
    vert = next(c for c in rows if items[c["item_b_id"]]["channel_native"] == "Vert")
    assert json.loads(vert["numerical_coincidence_json"])["within_printed_precision"] is True


def test_nomis_style_frequency_without_definition_is_undocumented():
    d = build(measurements=[reported("Radial", "reported_frequency", "12", "Hz"),
                            reported("Radial", "zero_crossing_frequency", "12", "Hz", src=S_CSV)])
    t, items = run(d)
    rf = next(i for i in items.values() if i["quantity_id"] == "frequency_unspecified")
    assert rf["quantity_status"] == "undocumented"
    assert t["comparisons"] == []        # different metrics of instruments are not paired with each other


# ---------------- precision, tolerance, rounding ----------------
def test_printed_decimal_precision_is_preserved_and_sets_the_tolerance():
    t, items = run(standard())
    tran = [i for i in items.values() if i["channel_native"] == "Tran" and i["evidence_role"] == "instrument_report"]
    assert sorted((i["value_text"], i["printed_exponent"]) for i in tran) == [("0.125", -3), ("0.1250", -4)]
    [c] = pair(t, items, a_channel_native="Tran", b_channel_native="Tran", a_evidence_role="instrument_report",
               b_evidence_role="instrument_report")
    assert c["outcome"] == "consistent" and c["tolerance_kind"] == "printed_precision_sum"
    assert Decimal(repr(c["tolerance_value"])) == Decimal("0.0011")
    assert "0.001" in c["tolerance_basis"] and "0.0001" in c["tolerance_basis"]


@pytest.mark.parametrize("b,outcome", [("0.102", "consistent"), ("0.103", "inconsistent"), ("0.098", "consistent"),
                                       ("0.0979", "inconsistent")])
def test_tolerance_boundary_is_inclusive_and_exact(b, outcome):
    d = build(measurements=[reported("Tran", "ppv", "0.100", "in/s"), reported("Tran", "ppv", b, "in/s", src=S_CSV)])
    t, _ = run(d)
    [c] = t["comparisons"]
    assert c["outcome"] == outcome


def test_rounding_compatibility_is_explicit_and_separate_from_the_outcome():
    d = build(measurements=[reported("Tran", "ppv", "0.13", "in/s"), reported("Tran", "ppv", "0.124", "in/s", src=S_CSV)])
    t, _ = run(d)
    [c] = t["comparisons"]
    assert c["outcome"] == "consistent"                         # |diff| 0.006 <= 0.01 + 0.001 (no convention assumed)
    rc = json.loads(c["rounding_check_json"])
    assert rc["round_half_to_nearest"] is False and rc["truncation_toward_zero"] is False
    assert "hypothetical" in rc["assumption"] and "not physical agreement" in rc["assumption"]


def test_rounding_interval_boundaries():
    D = Decimal
    near = lambda v: compare.interval(D(v), D("0.01"), "round_half_to_nearest")   # noqa: E731
    trunc = lambda v: compare.interval(D(v), D("0.01"), "truncation_toward_zero")  # noqa: E731
    assert compare.intervals_intersect(near("0.12"), near("0.13"))                 # closed intervals touch
    assert not compare.intervals_intersect(trunc("0.12"), trunc("0.13"))           # [0.12,0.13) vs [0.13,0.14)
    assert compare.interval(D("-0.12"), D("0.01"), "truncation_toward_zero") == (D("-0.13"), D("-0.12"), False, True)


def test_spreadsheet_numbers_without_display_format_have_unknown_precision():
    d = build(measurements=[reported("MicL", "peak_sound_level", "120", "dB(L)")],
              assertions=[transcription("report.sound_level_db", "120.0", "dB", src=S_XLSX, entity_type="event",
                                        entity_id=EV1, locator="xlsx:'Hoja'!C9")])
    _, items = run(d)
    x = next(i for i in items.values() if i["source_id"] == S_XLSX)
    assert x["precision_status"] == "stored_number_display_format_unknown" and x["printed_exponent"] is None


# ---------------- uncertainty ----------------
def test_undocumented_uncertainty_and_resolution_stay_null_and_tolerance_is_not_copied():
    t, items = run(standard())
    cols = ("uncertainty_value", "uncertainty_unit", "uncertainty_kind", "uncertainty_coverage_factor",
            "uncertainty_basis_ref", "instrument_resolution_value", "instrument_resolution_unit",
            "instrument_resolution_basis_ref")
    assert all(i[c] is None for i in items.values() for c in cols)
    assert any(c["tolerance_value"] for c in t["comparisons"])
    assert {c["uncertainty_comparison_status"] for c in t["comparisons"]} == {"not_performed_uncertainty_undocumented"}


def test_uncertainty_comparison_requires_documented_values_and_independence():
    a = {"uncertainty_value": None, "uncertainty_kind": None, "value_canonical_text": "0.25"}
    b = {"uncertainty_value": 0.01, "uncertainty_kind": "standard", "value_canonical_text": "0.27"}
    assert compare.uncertainty_comparison(a, b, independence_documented=True, k=2.0)["status"] == \
        "not_performed_uncertainty_undocumented"
    a.update(uncertainty_value=0.01, uncertainty_kind="standard")
    assert compare.uncertainty_comparison(a, b, independence_documented=False, k=2.0)["status"] == \
        "not_performed_dependence_undocumented"
    res = compare.uncertainty_comparison(a, b, independence_documented=True, k=2.0)
    assert res["status"] == "performed" and res["within"] is True                  # 0.02 <= 2*sqrt(2)*0.01


# ---------------- dependence and association ----------------
def test_m2_reconciliation_is_adopted_unchanged_as_a_dependent_comparison():
    d = standard()
    t, items = run(d)
    [c] = by_outcome(t["comparisons"], method_id="m2_reported_vs_waveform")
    r = d["measurement_reconciliation"][0]
    assert c["relationship"] == "same_acquisition_derived"
    assert (c["signed_difference"], c["tolerance_value"], c["tolerance_basis"]) == \
        (r["difference"], r["tolerance"], r["tolerance_basis"])
    assert c["outcome"] == "consistent" and c["automated_status"] == "automated_consistent"
    assert c["relative_difference_status"] == "no_reference_established"
    assert items[c["item_a_id"]]["evidence_role"] == "instrument_report"
    assert items[c["item_b_id"]]["evidence_role"] == "waveform_derivation"
    assert items[c["item_a_id"]]["acquisition_key"] == items[c["item_b_id"]]["acquisition_key"]


def test_agreement_used_to_establish_the_waveform_association_is_not_assessed():
    d = standard()
    d["waveform_registry"][0]["deployment_link_status"] = "corroborated_by_report"
    t, _ = run(d)
    [c] = by_outcome(t["comparisons"], method_id="m2_reported_vs_waveform")
    assert c["association_depends_on_compared_values"] is True
    assert c["outcome"] == "consistent" and c["automated_status"] == "not_assessed" and c["requires_review"]


def test_repeated_reports_of_one_acquisition_are_compared_and_discrepancies_kept():
    d = standard()
    t, items = run(d)
    [c] = pair(t, items, a_channel_native="Vert", b_channel_native="Vert", a_evidence_role="instrument_report",
               b_evidence_role="instrument_report")
    assert c["relationship"] == "same_acquisition_repeated_report"
    assert c["outcome"] == "inconsistent" and c["automated_status"] == "automated_inconsistent" and c["requires_review"]
    assert abs(c["absolute_difference"] - 0.010) < 1e-12 and c["relative_difference"] is None
    # both original values remain, nothing selected or overwritten
    assert sorted(m["value"] for m in d["deployment_measurements"] if m["channel_native"] == "Vert") == [0.25, 0.26]


def test_independent_acquisitions_and_distinct_recordings_are_never_paired_or_pooled():
    d = build(measurements=[reported("Tran", "ppv", "0.125", "in/s"),
                            reported("Tran", "ppv", "0.125", "in/s", src=S_CSV, dep=DEP2),        # other instrument
                            reported("Tran", "ppv", "0.125", "in/s", src=S_CSV, ref="R2")],       # other recording
              second_deployment=True)
    t, items = run(d)
    assert t["comparisons"] == []
    assert len({i["acquisition_key"] for i in items.values() if i["item_kind"] == "measurement"}) == 3
    assert not [i for i in items.values() if i["quantity_id"] == "max_component_ppv"]   # single components only


def test_unidentified_recording_keeps_the_association_unresolved():
    d = build(measurements=[reported("Tran", "ppv", "0.125", "in/s"),
                            reported("Tran", "ppv", "0.125", "in/s", src=S_CSV, ref="-")])
    t, _ = run(d)
    [c] = t["comparisons"]
    assert c["relationship"] == "unresolved" and c["association_status"] == "unresolved"
    assert c["outcome"] == "insufficient_association" and c["value_a"] is None and c["signed_difference"] is None


def test_transcription_is_not_an_independent_measurement_and_unresolved_ones_are_not_compared():
    t, items = run(standard())
    linked = pair(t, items, a_source_id=S_BLAST, b_evidence_role="instrument_report")
    assert linked and {c["relationship"] for c in linked} == {"transcription_of_report"}
    event_level = pair(t, items, a_source_id=S_XLSX)
    assert event_level and {c["outcome"] for c in event_level} == {"insufficient_association"}
    assert all(c["value_a"] is None and c["numerical_coincidence_json"] is None for c in event_level)
    x = next(i for i in items.values() if i["source_id"] == S_XLSX)
    assert x["acquisition_status"] == "deployment_unresolved" and x["quantity_qualifier_text"] is None
    tt = pair(t, items, a_evidence_role="engineering_transcription", b_evidence_role="engineering_transcription")
    assert tt and all(c["outcome"] == "insufficient_association" for c in tt)


def test_transcription_of_a_deployment_with_several_recordings_stays_unresolved():
    d = build(measurements=[reported("Tran", "ppv", "0.125", "in/s"), reported("Tran", "ppv", "0.150", "in/s", ref="R2")],
              assertions=[transcription("report.vibration_reading", "0.125 in/s", "in/s")])
    t, items = run(d)
    tr = next(i for i in items.values() if i["evidence_role"] == "engineering_transcription")
    assert tr["acquisition_status"] == "recording_unresolved" and tr["acquisition_key"] is None
    assert {c["outcome"] for c in pair(t, items, a_item_id=tr["item_id"])} == {"insufficient_association"}


def test_axis_label_is_kept_as_raw_text_only():
    d = build(measurements=[reported("Vert", "ppv", "0.250", "in/s")],
              assertions=[transcription("report.vibration_reading", "0.250 in/s", "in/s", locator="xlsx:'H'!B7"),
                          transcription("report.vibration_axis_label", "(Vert)", None, locator="xlsx:'H'!B7")])
    t, items = run(d)
    tr = next(i for i in items.values() if i["evidence_role"] == "engineering_transcription")
    assert tr["quantity_qualifier_text"] == "(Vert)" and tr["quantity_id"] == "vibration_velocity_unspecified"


# ---------------- missing values, relative differences ----------------
def test_missing_numerical_evidence():
    d = build(measurements=[reported("Vert", "ppv", "0.250", "in/s")],
              assertions=[transcription("report.vibration_reading", "N/D", "in/s", normalized=None)])
    t, items = run(d)
    tr = next(i for i in items.values() if i["evidence_role"] == "engineering_transcription")
    assert tr["precision_status"] == "not_numeric" and tr["value_canonical"] is None
    assert {c["outcome"] for c in t["comparisons"]} == {"missing_numerical_evidence"}


@pytest.mark.parametrize("ref,status", [("0.000", "reference_indistinguishable_from_zero"),
                                        ("0.001", "reference_indistinguishable_from_zero"),
                                        ("0.200", "computed")])
def test_relative_difference_only_against_an_established_nonzero_reference(monkeypatch, ref, status):
    monkeypatch.setitem(Q.TRANSCRIPTION_FIELDS, "report.syn_max", ("max_component_ppv", "geophone"))
    d = build(measurements=[reported("Tran", "ppv", ref, "in/s"), reported("Vert", "ppv", "0.000", "in/s"),
                            reported("Long", "ppv", "0.000", "in/s")],
              assertions=[transcription("report.syn_max", "0.201 in/s", "in/s")])
    t, items = run(d)
    [c] = [c for c in t["comparisons"] if c["quantity_b"] == "max_component_ppv"]
    assert c["relationship"] == "transcription_of_report" and c["relative_difference_status"] == status
    if status == "computed":
        assert c["outcome"] == "consistent" and abs(c["relative_difference"] - 0.005) < 1e-12
        assert "transcribed value minus" in c["difference_definition"]
    else:
        assert c["relative_difference"] is None


def test_derived_maximum_is_not_formed_from_incomplete_evidence():
    d = build(measurements=[reported("Tran", "ppv", "0.125", "in/s"), reported("Vert", "ppv", "0.250", None)])
    _, items = run(d)
    assert not [i for i in items.values() if i["quantity_id"] == "max_component_ppv"]


def test_reported_value_without_printed_text_has_unknown_precision():
    d = build(measurements=[reported("Tran", "ppv", "0.125", "in/s"),
                            reported("Tran", "ppv", "0.125", "in/s", src=S_CSV, printed=False)])
    t, items = run(d)
    x = next(i for i in items.values() if i["source_id"] == S_CSV)
    assert x["precision_status"] == "printed_text_unavailable" and x["value_canonical"] == 0.125
    [c] = t["comparisons"]
    assert c["outcome"] == "unresolved" and "printed_precision_unknown" in c["reason_codes_json"]


def test_method_definitions_are_hashed_and_named():
    rows = compare.method_rows()
    assert {r["method_id"] for r in rows} == {"cm3", "m2_reported_vs_waveform", "printed_precision", "rounding_check"}
    s = next(r for r in rows if r["method_id"] == "cm3")
    assert json.loads(s["definition_json"])["method_hashes"]["printed_precision"] == \
        next(r for r in rows if r["method_id"] == "printed_precision")["definition_sha256"]
