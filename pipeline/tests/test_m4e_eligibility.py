"""M4E - purpose-specific research eligibility from evidence alone (no human decisions; synthetic data only).

The decisions that move a result from ``unresolved`` to ``eligible`` are exercised in test_m4e_governance_devstore."""

from __future__ import annotations

import copy
import json

import pytest

from abc_pipeline.eligibility import report, rules
from abc_pipeline.eligibility.tables import STATUSES, REASON_ROLES
from m4d_fixtures import CSV, EV1, EV2, PDF, Builder, sid
from m4e_fixtures import C, D, T1, codes, one_deployment, prediction, pairing, run, status

TRANSCRIPTION = "report.vibration_reading"


def with_transcription(b, dep, value="0.50", unit=None, n=7):
    s = b.source(sid(n), "blast_report_pdf", EV1)
    return b.assertion(EV1, "deployment", dep, TRANSCRIPTION, f"{value} {unit}" if unit else value, s, "syn:t1", unit)


def waveform(b, dep, n, *, content, rate=1000.0, units="in/s|in/s|in/s|psi", link="documented_in_file", ref="R1"):
    s = b.source(sid(n), CSV, EV1)
    w = b.waveform(EV1, dep, s, ref, content, link=link)
    row = next(x for x in b.d["waveform_registry"] if x["waveform_id"] == w)
    row.update(sample_rate_hz=rate, channel_units=units)
    return w


# ---------------------------------------------------------------- rule definitions
def test_every_rule_is_versioned_explicit_and_development_only():
    rows = {r["rule_id"]: r for r in run(one_deployment()[0].d)["eligibility_rule_sets"]}
    assert set(rows) == {"er1", *rules.RULE_IDS} and {r["approval_status"] for r in rows.values()} == {"development_unapproved"}
    for rid, r in rules.RULES.items():
        assert {"purpose", "profile", "grain", "levels", "requires", "missing_values", "repeated_observations",
                "governance", "limitations", "outstanding_decisions"} <= set(r), rid
        assert json.loads(rows[rid]["definition_json"]) == json.loads(json.dumps(r))
    assert rules.RULES[C]["levels"]["unit"] == "H" and rules.level("pop.established_units", "unit") == "A"
    assert set(rules.REASONS) >= {z for r in run(one_deployment()[0].d)["eligibility_reasons"] for z in [r["reason_code"]]}


def test_evaluation_is_deterministic_and_independent_of_row_order():
    b, dep = one_deployment((("R1", T1), ("R2", "2026-01-15T10:31:00")))
    first = run(b.d)
    shuffled = copy.deepcopy(b.d)
    for rows in shuffled.values():
        rows.reverse()
    again = run(shuffled)
    for name in ("eligibility_rule_sets", "eligibility_results", "eligibility_reasons"):
        assert first[name] == again[name] == run(b.d)[name]
    assert {r["status"] for r in first["eligibility_results"]} <= set(STATUSES)
    assert {z["reason_role"] for z in first["eligibility_reasons"]} <= set(REASON_ROLES)


# ---------------------------------------------------------------- historical measurements: units and quantities
def test_historical_value_with_unknown_unit_is_kept_and_unresolved_not_assumed_in_per_second():
    b, dep = one_deployment()
    a = with_transcription(b, dep, "0.50", None)
    t = run(b.d)
    item = next(i for i in t["measurement_characteristics"] if i["assertion_id"] == a["assertion_id"])
    assert item["unit_status"] == "absent" and item["canonical_unit"] is None          # nothing inferred
    assert status(t, "pop.numerical_measurements", item["item_id"]) == "eligible"      # still a numerical record
    assert status(t, "pop.established_units", item["item_id"]) == "unresolved"
    assert codes(t, "pop.established_units", item["item_id"]) == ["unit_absent"]
    assert status(t, "descriptive_vibration/documentary_assertion", item["item_id"]) == "unresolved"
    assert status(t, "source_inventory", sid(7)) == "eligible"                         # the inventory never excludes
    assert "unit_absent_or_unrecognised_in_document" in codes(t, "source_inventory", sid(7), "limitation")


def test_unknown_physical_quantity_is_unresolved_for_every_purpose_that_needs_it():
    b, dep = one_deployment(sensor_check=False)
    a = with_transcription(b, dep, "0.50", "in/s")
    t = run(b.d)
    item = next(i for i in t["measurement_characteristics"] if i["assertion_id"] == a["assertion_id"])
    assert item["quantity_id"] == "vibration_velocity_unspecified" and item["quantity_status"] == "undocumented"
    assert status(t, "pop.established_quantity", item["item_id"]) == "unresolved"
    assert status(t, "pop.established_units", item["item_id"]) == "eligible"           # the unit is established
    assert status(t, "descriptive_vibration/documentary_assertion", item["item_id"]) == "unresolved"
    assert status(t, C, dep) == "unresolved" and "quantity_definition_undocumented" in codes(t, C, dep)
    assert not any(i["quantity_id"] == "max_component_ppv" for i in t["measurement_characteristics"])


def test_peak_vector_sum_is_never_a_maximum_component_ppv():
    b = Builder()
    dep = b.deployment(EV1, "S1")
    s = b.source(sid(1), PDF, EV1)
    b.d["deployment_measurements"].append({
        "deployment_id": dep, "recording_ref": "R1", "origin": "instrument_reported", "channel_native": "Vector",
        "metric": "vector_sum", "source_id": s, "waveform_id": None, "value": 0.4, "unit": "in/s",
        "value_standardized": 0.4, "unit_standardized": "in/s", "conversion_note": "synthetic", "sample_index": None,
        "locator": "syn:vs"})
    t = run(b.d)
    assert codes(t, C, dep, "exclusion") == ["peak_vector_sum_is_not_maximum_component"]
    assert status(t, C, dep) == "ineligible"
    # with a complete component set the vector sum stays unused and is reported
    b2, dep2 = one_deployment()
    b2.d["deployment_measurements"].append(dict(b.d["deployment_measurements"][0], deployment_id=dep2,
                                               source_id=sid(1), locator="syn:vs2"))
    t2 = run(b2.d)
    assert "peak_vector_sum_not_used" in codes(t2, C, dep2, "limitation")
    assert {i["quantity_id"] for i in t2["measurement_characteristics"] if i["item_kind"] == "derived"} == {"max_component_ppv"}


def test_complete_and_incomplete_component_evidence():
    b, dep = one_deployment(sensor_check=True)
    t = run(b.d)
    assert "quantity_defined" in codes(t, C, dep, "inclusion")
    assert any(i["quantity_id"] == "max_component_ppv" for i in t["measurement_characteristics"])
    b2, dep2 = one_deployment(sensor_check=False)                  # components present, but no independent set evidence
    t2 = run(b2.d)
    assert not any(i["quantity_id"] == "max_component_ppv" for i in t2["measurement_characteristics"])
    assert status(t2, C, dep2) == "unresolved" and "component_set_incomplete_or_ambiguous" in codes(t2, C, dep2)


def test_reported_maximum_needs_no_raw_waveform():
    b, dep = one_deployment()
    t = run(b.d)
    assert not t["waveform_registry"]
    assert "waveform_content_unavailable" not in codes(t, C, dep)          # waveform content is not a requirement of C
    assert not any(c.startswith("waveform_") for c in codes(t, C, dep))


# ---------------------------------------------------------------- identity consumed from M4D
def test_repeated_documentary_assertions_of_one_recording_are_one_physical_observation():
    b, dep = one_deployment((("R1", T1), ("R1", T1)))          # two documents, one reference, one stated time
    t = run(b.d)
    [g] = [r for r in t["recordings"] if r["record_scope"] == "candidate_group"]
    assert g["identity_status"] == "corroborated_by_acquisition_time"
    docs = [r for k, r in t["_res"].items() if k[0] == "descriptive_vibration/documentary_assertion"
            and r["status"] != "not_applicable"]
    assert len(docs) == 6 and {r["physical_observation_key"] for r in docs} == {g["recording_id"]}
    assert all("repeated_documentary_assertions_of_candidate_group" in json.loads(r["reason_codes_json"]) for r in docs)
    phys = [r for k, r in t["_res"].items() if k[0] == "descriptive_vibration/physical_observation"
            and r["status"] != "not_applicable"]
    assert [p["target_key"] for p in phys] == [g["recording_id"]] and phys[0]["status"] == "eligible"
    assert "identity_metadata_corroboration_only" in codes(t, "descriptive_vibration/physical_observation",
                                                           g["recording_id"], "limitation")
    counts = {c["grain"]: c["count"] for c in report.grain_counts(t)}
    assert counts["measurement_assertions"] == 6 and counts["candidate_recording_groups"] == 1
    assert counts["source_documents"] == 2 and counts["established_recordings"] == 1


def test_candidate_group_with_unresolved_identity_is_not_an_observation():
    b, dep = one_deployment((("R1", None), ("R1", None)))      # same reference, no acquisition time
    t = run(b.d)
    [g] = [r for r in t["recordings"] if r["record_scope"] == "candidate_group"]
    assert g["identity_status"] == "unestablished_candidate_group"
    assert status(t, C, dep) == "unresolved" and "recording_identity_unestablished" in codes(t, C, dep)
    assert status(t, "descriptive_vibration/physical_observation", g["recording_id"]) == "unresolved"
    docs = [r for k, r in t["_res"].items() if k[0] == "descriptive_vibration/documentary_assertion"
            and r["status"] != "not_applicable"]
    assert len(docs) == 6 and all(r["status"] == "eligible" for r in docs)           # assertions remain describable
    counts = {c["grain"]: c["count"] for c in report.grain_counts(t)}
    assert counts["established_recordings"] == 0 and counts["candidate_recording_groups"] == 1


def test_multiple_independent_recordings_in_one_deployment_are_preserved_not_selected():
    b, dep = one_deployment((("R1", T1), ("R2", "2026-01-15T10:31:00")))
    t = run(b.d)
    r = t["_res"][(C, dep)]
    assert r["status"] == "unresolved" and r["n_candidates"] == 2
    assert "deployment_association_ambiguous_multiple_recordings" in codes(t, C, dep)
    cases = report.repeated_recording_cases(t)
    assert [c["deployment_id"] for c in cases] == [dep] and len(cases[0]["recordings"]) == 2
    assert not r["characteristics_json"] or "values" not in json.loads(r["characteristics_json"])      # nothing selected


def test_provisional_waveform_members_do_not_become_established_by_their_group():
    b, dep = one_deployment()
    w = waveform(b, dep, 2, content="3" * 64, link="corroborated_by_report")      # tied to the report by amplitudes only
    b.derived(dep, "R1", w, sid(2))
    t = run(b.d)
    [g] = [r for r in t["recordings"] if r["record_scope"] == "candidate_group"]
    derived = [k[1] for k, r in t["_res"].items() if k[0] == "descriptive_vibration/documentary_assertion"
               and "recording_link_provisional" in json.loads(r["reason_codes_json"])]
    assert derived                                                                    # the waveform-derived value
    phys = t["_res"][("descriptive_vibration/physical_observation", g["recording_id"])]
    qualifying = json.loads(phys["characteristics_json"])["qualifying_items"]
    assert qualifying and not set(qualifying) & set(derived)                          # members never qualify the group
    assert "waveform_association_circular_amplitude_match" in codes(t, "waveform_signal/content", w, "limitation")


# ---------------------------------------------------------------- waveform purposes
def test_waveform_unknown_sampling_rate_and_unknown_amplitude_unit_are_unresolved_not_invented():
    b, dep = one_deployment()
    ok = waveform(b, dep, 2, content="a" * 64)
    norate = waveform(b, dep, 3, content="b" * 64, rate=None)
    nounit = waveform(b, dep, 4, content="c" * 64, units="in/s||in/s|psi")
    t = run(b.d)
    assert [status(t, "waveform_signal/" + p, ok) for p in ("content", "sampled_signal", "physical_amplitude")] == \
        ["eligible"] * 3
    assert status(t, "waveform_signal/content", norate) == "eligible"                  # content needs no sampling rate
    assert status(t, "waveform_signal/sampled_signal", norate) == "unresolved"
    assert codes(t, "waveform_signal/sampled_signal", norate, "missing_evidence") == ["sampling_rate_unknown"]
    assert status(t, "waveform_signal/physical_amplitude", nounit) == "unresolved"
    assert codes(t, "waveform_signal/physical_amplitude", nounit, "missing_evidence") == ["amplitude_unit_unknown"]
    assert status(t, "waveform_signal/sampled_signal", nounit) == "eligible"


def test_unassociated_waveform_is_eligible_for_signal_work_without_event_conclusions():
    b = Builder()
    b.event(EV1)
    s = b.source(sid(1), CSV, EV1)
    w = b.waveform(EV1, None, s, None, "d" * 64, link="unresolved")
    row = b.d["waveform_registry"][0]
    row.update(sample_rate_hz=500.0, channel_units="in/s|in/s|in/s|psi")
    t = run(b.d)
    assert status(t, "waveform_signal/sampled_signal", w) == "eligible"
    assert "waveform_not_associated_with_a_deployment" in codes(t, "waveform_signal/content", w, "limitation")


# ---------------------------------------------------------------- same record, different purposes; overlaps; counts
def test_one_record_has_different_outcomes_under_different_purposes():
    b, dep = one_deployment()
    t = run(b.d)
    out = {rule: status(t, rule, dep) for rule in (C, D)}
    item = next(i["item_id"] for i in t["measurement_characteristics"] if i["measurement_key"])
    out["assertion"] = status(t, "descriptive_vibration/documentary_assertion", item)
    out["inventory"] = status(t, "source_inventory", sid(1))
    assert out == {C: "unresolved", D: "unresolved", "assertion": "eligible", "inventory": "eligible"}


def test_reasons_overlap_and_counts_name_their_grain():
    b, dep = one_deployment((("R1", T1), ("R2", "2026-01-15T10:31:00")))
    with_transcription(b, dep, "0.5", None)
    t = run(b.d)
    rc = [r for r in report.reason_counts(t, C)]
    assert sum(r["n_results"] for r in rc) > len([r for r in t["eligibility_results"] if r["rule_id"] == C])
    assert {r["grain"] for r in rc} == {"receiver_deployment"}
    summary = report.population_summary(t)
    assert all(row["grain"] for row in summary)
    grains = {c["grain"]: c["count"] for c in report.grain_counts(t)}
    assert grains["candidate_recording_groups"] == 2 and grains["established_recordings"] == 2
    assert grains["established_recordings"] != grains["receiver_deployments"] == 1          # grains are not interchangeable
    with pytest.raises(ValueError, match="different analytical grains"):
        report.population_differences(t, C, "pop.sources")
    assert report.population_differences(t, "pop.established_units", "descriptive_vibration/documentary_assertion")


def test_event_scoped_evidence_of_other_events_never_leaks():
    b, dep = one_deployment()
    other = b.deployment(EV2, "S1")
    b.report(other, "R1", b.source(sid(5), PDF, EV2), time=T1)
    t = run(b.d)
    assert {status(t, C, dep), status(t, C, other)} == {"unresolved"}
    assert t["_res"][(C, dep)]["event_id"] == EV1 and t["_res"][(C, other)]["event_id"] == EV2
    assert json.loads(t["_res"][(C, dep)]["characteristics_json"])["max_component_ppv_items"] != \
        json.loads(t["_res"][(C, other)]["characteristics_json"])["max_component_ppv_items"]


# ---------------------------------------------------------------- vocabulary and documentation stay in step with the code
GATE_LABELS = ("unit", "event_association", "physical_validity", "geographic", "pairing")


def test_every_gate_reason_the_evaluator_can_build_is_defined():
    suffixes = ("rejected", "disputed", "verification_stale", "review_required", "marked_not_applicable",
                "human_verified", "not_human_verified")
    for label in GATE_LABELS:
        for suf in suffixes:
            assert f"{label}_{suf}" in rules.REASONS, f"{label}_{suf}"
        assert f"{label}_established" in rules.REASONS and f"{label}_not_established" in rules.REASONS, label


def test_documentation_lists_every_rule_and_reason_code():
    from pathlib import Path
    text = (Path(__file__).resolve().parents[1] / "docs" / "ELIGIBILITY.md").read_text(encoding="utf-8")
    assert all(f"`{rid}`" in text for rid in rules.RULE_IDS)
    assert all(f"`{code}`" in text for code in rules.REASONS)


# ---------------------------------------------------------------- E05: distances are converted exactly once
import pathlib
import tempfile

from abc_pipeline import derive
from abc_pipeline.eligibility.evaluate import Evaluator
from abc_pipeline.extract import Entry
from abc_pipeline.extractors.common import Assertion, Extraction


def extracted_distance(field, text, norm, unit, n=7, scope="deployment"):
    """The REAL extraction -> standardisation path: derive.build standardises the assertion (e.g. 100 ft -> 30.48 m)
    and the resulting field_assertions row is what eligibility consumes."""
    b, dep = one_deployment()
    b.source(sid(n), PDF, EV1)
    ex = Extraction(doc_type="instantel_event_report_pdf", vendor="synvendor", extractor="syn-1",
                    instrument={"vendor": "synvendor", "serial": "S1", "version_text": None}, recording_ref="R1",
                    assertions=[Assertion(scope, field, text, "pdf:p1:Distance", norm, unit, None)])
    out = derive.build({"source_event_associations": [{"event_id": EV1, "source_id": sid(n)}]},
                       {sid(n): Entry("instantel_event_report_pdf", "synvendor", "syn-1", ex)},
                       pathlib.Path(tempfile.mkdtemp()), "r1")
    rows = [a for a in out.tables["field_assertions"] if a["field_name"] == field]
    b.d["field_assertions"].extend(rows)
    return b, dep, rows[0]


@pytest.mark.parametrize("text,norm,unit,expected_m", [("100 ft", "100", "ft", "30.48"), ("120 m", "120", "m", "120"),
                                                       ("400 feet", "400", "feet", None)])
def test_a_standardised_distance_is_never_converted_twice(text, norm, unit, expected_m):
    b, dep, row = extracted_distance("distance_to_source", text, norm, unit)
    if expected_m is None:                      # 'feet' is not a project unit label: nothing is standardised, nothing invented
        assert row["unit_standard"] is None
    else:
        assert (row["value_normalized"], row["unit_standard"]) == (norm if unit == "m" else "30.48", "m")
    t = run(b.d)
    d = json.loads(t["_res"][(D, dep)]["characteristics_json"])["definitions"]["assertion.distance_to_source"]
    if expected_m is not None:
        assert d["values_m"] == [expected_m] and d["problems"] == []
        assert "distance_documented" in codes(t, D, dep, "inclusion")
    else:
        assert d["values_m"] == ["121.92"] and "distance_documented" in codes(t, D, dep)
    e = d["entries"][0]                                                                     # both representations preserved
    assert (e["value_original"], e["unit_original"], e["unit_standard"]) == (text, unit, row["unit_standard"])
    assert e["value_normalized"] == row["value_normalized"]


def assertion_row(**kw):
    base = {"assertion_id": "a" * 40, "field_name": "distance_to_source", "source_id": sid(1), "locator": "syn:1",
            "value_original": None, "unit_original": None, "value_normalized": None, "unit_standard": None}
    return {**base, **kw}


@pytest.mark.parametrize("row,canonical,problem", [
    (dict(value_original="100", unit_original="ft", value_normalized="30.48", unit_standard="m"), "30.48", None),
    (dict(value_original="100 ft", unit_original="ft", value_normalized="30.48", unit_standard="m"), "30.48", None),
    (dict(value_original=None, value_normalized="30.48", unit_standard="m"), "30.48", None),
    (dict(value_original="100", unit_original="ft"), "30.48", None),
    (dict(value_original=None, value_normalized="100", unit_original="ft"), "30.48", None),              # as extracted
    (dict(value_original="120 m", unit_original="m", value_normalized="120", unit_standard="m"), "120", None),
    (dict(value_original="100 ft", unit_original="ft", value_normalized="100", unit_standard="m"), None, "inconsistent"),
    (dict(value_original="100 ft", unit_original="m"), None, "inconsistent"),
    (dict(value_original="100", unit_original="ft", value_normalized="31", unit_standard="m"), None, "inconsistent"),
    (dict(value_original="abc", unit_original="m"), None, "invalid"),
    (dict(value_original="NaN", unit_original="m"), None, "invalid"),
    (dict(value_original="Infinity", unit_original="m"), None, "invalid"),
    (dict(value_original="-5 m", unit_original="m"), None, "invalid"),
    (dict(value_original="1,5", unit_original="m"), None, "invalid"),
    (dict(value_original=None), None, "invalid"),
    (dict(value_original="100"), None, "unit_unknown"),
    (dict(value_original="100", unit_original="in/s"), None, "unit_unknown"),
    (dict(value_original="0", unit_original="m", field_name="gps_distance"), None, "placeholder")])
def test_distance_entry_reads_one_consistent_representation(row, canonical, problem):
    e = Evaluator.distance_entry(assertion_row(**row))
    assert (e["canonical_m"], e["problem"]) == (canonical, problem)
    assert (e["value_original"], e["unit_original"], e["value_normalized"], e["unit_standard"]) == (
        row.get("value_original"), row.get("unit_original"), row.get("value_normalized"), row.get("unit_standard"))


def distance_case(*assertions, consolidated=None):
    b, dep = one_deployment()
    for n, a in enumerate(assertions, 1):
        row = b.assertion(EV1, "deployment", dep, a["field"], a["value"], sid(n), f"syn:d{n}", a.get("unit"),
                          normalized=a.get("normalized", "same"))
        row["unit_standard"] = a.get("std", row["unit_standard"])
    if consolidated is not None:
        b.d["deployments"][0].update(distance_to_blast_m=consolidated, distance_basis="manual_report")
    return run(b.d), dep


def test_a_consolidated_distance_that_differs_from_an_assertion_is_not_silently_resolved():
    t, dep = distance_case({"field": "distance_to_source", "value": "120", "unit": "m"}, consolidated=180.0)
    assert "distance_definitions_differ" in codes(t, D, dep, "conflicting_evidence")
    assert "distance_documented" not in codes(t, D, dep) and status(t, D, dep) == "unresolved"
    defs = json.loads(t["_res"][(D, dep)]["characteristics_json"])["definitions"]
    assert {k: v["values_m"] for k, v in defs.items()} == {"assertion.distance_to_source": ["120"],
                                                           "deployment.distance_to_blast_m:manual_report": ["180"]}


def test_a_consolidated_distance_is_not_independent_agreement_with_its_source():
    t, dep = distance_case({"field": "distance_to_source", "value": "120", "unit": "m"}, consolidated=120.0)
    assert "distance_documented" in codes(t, D, dep, "inclusion")
    assert {"distance_consolidated_value_not_independent", "distance_definitions_not_proven_equivalent"} <= set(
        codes(t, D, dep, "limitation"))
    assert not codes(t, D, dep, "conflicting_evidence")


@pytest.mark.parametrize("second,expected", [({"field": "report.seismograph_distance", "value": "120", "unit": "m"}, "same"),
                                              ({"field": "report.seismograph_distance", "value": "121", "unit": "m"}, "differ")])
def test_distinct_distance_definitions_are_preserved_and_never_selected(second, expected):
    t, dep = distance_case({"field": "distance_to_source", "value": "120", "unit": "m"}, second)
    defs = json.loads(t["_res"][(D, dep)]["characteristics_json"])["definitions"]
    assert set(defs) == {"assertion.distance_to_source", "assertion.report.seismograph_distance"}
    if expected == "differ":
        assert "distance_definitions_differ" in codes(t, D, dep, "conflicting_evidence") and status(t, D, dep) == "unresolved"
    else:
        assert "distance_definitions_not_proven_equivalent" in codes(t, D, dep, "limitation")
        assert "distance_documented" in codes(t, D, dep, "inclusion")


def test_the_same_distance_in_two_units_agrees_and_different_distances_conflict():
    t, dep = distance_case({"field": "distance_to_source", "value": "100", "unit": "ft", "normalized": "30.48", "std": "m"},
                           {"field": "distance_to_source", "value": "30.48", "unit": "m"})
    assert not codes(t, D, dep, "conflicting_evidence") and "distance_documented" in codes(t, D, dep)
    t, dep = distance_case({"field": "distance_to_source", "value": "100", "unit": "ft", "normalized": "30.48", "std": "m"},
                           {"field": "distance_to_source", "value": "100", "unit": "m"})
    assert "distance_assertions_conflicting" in codes(t, D, dep, "conflicting_evidence")


@pytest.mark.parametrize("a,code", [
    ({"field": "distance_to_source", "value": "abc", "unit": "m"}, "distance_value_invalid"),
    ({"field": "distance_to_source", "value": "-5", "unit": "m"}, "distance_value_invalid"),
    ({"field": "distance_to_source", "value": "100", "unit": None}, "distance_unit_not_established"),
    ({"field": "distance_to_source", "value": "100", "unit": "ft", "normalized": "100"}, None)])
def test_malformed_or_ambiguous_distances_are_unresolved_not_dropped(a, code):
    t, dep = distance_case({**a, "unit": a["unit"]})
    if code:
        assert code in codes(t, D, dep, "missing_evidence") and "distance_documented" not in codes(t, D, dep)
    d = json.loads(t["_res"][(D, dep)]["characteristics_json"])["definitions"]["assertion.distance_to_source"]
    assert d["entries"] and d["entries"][0]["value_original"] == a["value"]                      # preserved verbatim


def test_a_zero_instrument_gps_distance_is_a_placeholder_not_a_distance():
    t, dep = distance_case({"field": "gps_distance", "value": "0", "unit": "m"})
    assert "distance_placeholder_ignored" in codes(t, D, dep, "limitation") and "distance_documented" not in codes(t, D, dep)
    assert "distance_not_documented" in codes(t, D, dep, "missing_evidence")


# ---------------------------------------------------------------- E06: the input hash binds the consumed evidence
def hash_of(t, rule, key):
    return t["_res"][(rule, key)]["inputs_sha256"]


def benchmark_data(**kw):
    b, dep = one_deployment()
    pid = prediction(b, EV1, "P1", **kw)
    pairing(b, pid, dep)
    return b, dep, pid


@pytest.mark.parametrize("change", [dict(value="0.50"), dict(unit="mm/s"), dict(quantity="peak_vector_sum"),
                                    dict(provider="SYN-SUPPLIER-B"), dict(independence="not_documented")])
def test_the_hash_of_a_benchmark_binds_the_prediction_evidence(change):
    b, dep, pid = benchmark_data()
    b2, _d2, _p2 = benchmark_data(**change)
    assert hash_of(run(b.d), "supplier_benchmarking", pid) != hash_of(run(b2.d), "supplier_benchmarking", pid)


def test_the_hash_of_a_benchmark_binds_pairing_evidence_and_the_measured_counterpart():
    b, dep, pid = benchmark_data()
    h = hash_of(run(b.d), "supplier_benchmarking", pid)
    c = copy.deepcopy(b.d)
    c["prediction_pairings"][0]["pairing_basis"] = "assigned_by_note"
    assert hash_of(run(c), "supplier_benchmarking", pid) != h
    c = copy.deepcopy(b.d)
    c["deployment_measurements"][0].update(value_standardized=0.9, value=0.9)
    assert hash_of(run(c), "supplier_benchmarking", pid) != h


def test_the_hash_of_a_primary_result_binds_measurements_and_ignores_administrative_metadata():
    b, dep = one_deployment()
    t = run(b.d)
    h = hash_of(t, C, dep)
    assert run(b.d)["_res"][(C, dep)]["inputs_sha256"] == h
    for table, col, value in (("source_registry", "first_seen_utc", "2030-01-01T00:00:00"),
                              ("source_registry", "first_run_id", "other-run"),
                              ("source_registry", "first_file_name", "renamed.pdf")):
        c = copy.deepcopy(b.d)
        c[table][0][col] = value
        assert hash_of(run(c), C, dep) == h, (table, col)
    c = copy.deepcopy(b.d)
    c["deployment_measurements"][0].update(value=0.7, value_standardized=0.7)
    assert hash_of(run(c), C, dep) != h
    c = copy.deepcopy(b.d)
    c["deployment_measurements"][0].update(unit="mm/s")
    assert hash_of(run(c), C, dep) != h


def test_the_hash_of_a_distance_result_binds_each_representation():
    t, dep = distance_case({"field": "distance_to_source", "value": "100", "unit": "ft", "normalized": "30.48", "std": "m"})
    h = hash_of(t, D, dep)
    t2, dep2 = distance_case({"field": "distance_to_source", "value": "100", "unit": "ft", "normalized": "31", "std": "m"})
    assert dep == dep2 and hash_of(t2, D, dep2) != h
    t3, _ = distance_case({"field": "distance_to_source", "value": "100", "unit": "ft", "normalized": "30.48", "std": "m"})
    assert hash_of(t3, D, dep) == h


# ---------------------------------------------------------------- E07: reason counts are distinct-result counts
def test_a_result_is_counted_once_per_reason_even_when_the_reason_spans_dimensions():
    b, dep = one_deployment()
    t = run(b.d)
    r = t["_res"][(C, dep)]
    extra = dict(next(z for z in t["eligibility_reasons"] if z["result_id"] == r["result_id"]))
    for dim in ("event_association", "deployment_identity", "quantity"):                      # the same code under 3 dimensions
        t["eligibility_reasons"].append(dict(extra, reason_id=f"x{dim}", dimension=dim))
    n = [x for x in report.reason_counts(t, C) if x["reason_code"] == extra["reason_code"]
         and x["reason_role"] == extra["reason_role"]]
    assert len(n) == 1 and n[0]["n_results"] == 1
