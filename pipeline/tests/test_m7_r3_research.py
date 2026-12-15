"""M7 R3 - the approved quantity, and the exact supporting evidence, decide what validated access serves.

Synthetic only."""

from __future__ import annotations

import dataclasses

import pytest

from abc_pipeline import assessment, devstore, research
from abc_pipeline.governance.fingerprint import source_event_key
from governance_fixtures import OWNER
from m4d_fixtures import EV1, PDF, sid
from m4e_fixtures import GEO, PAIR, PHYS, UNIT, pairing, prediction, put
from m6_fixtures import present
from m7_fixtures import approve, engineer_store, publish, qualified_database
from test_m6_eligibility import direct_report, verify

PRIMARY = research.SPECS["primary_ppv"]
HOLES = dataclasses.replace(PRIMARY, name="primary_with_holes", required_variables=("hole_count",))


def changed(name: str, **kw):
    return dataclasses.replace(research.SPECS[name], **kw)


def reasons(ds) -> list[str]:
    return [r for e in ds.excluded for r in e["reasons"]]


# --------------------------------------------------------------------------- #
# M7-01: the specification's quantity
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("spec", [
    changed("primary_ppv", quantity="peak_vector_sum"),
    changed("primary_ppv", quantity=None, canonical_unit=None),
    changed("distance_vibration", quantity="peak_vector_sum"),
    changed("distance_vibration", quantity=None, canonical_unit=None),
    changed("supplier_benchmark", quantity="peak_vector_sum"),
    changed("supplier_benchmark", quantity=None, canonical_unit=None),
], ids=["primary-pvs", "primary-none", "distance-pvs", "distance-none", "benchmark-pvs", "benchmark-none"])
def test_a_profile_with_a_fixed_quantity_refuses_any_other_declaration_even_when_approved(tmp_path, spec):
    db, store, _b, _dep = qualified_database(tmp_path, spec)
    with pytest.raises(research.SpecificationError, match="quantity"):
        research.validated(db, spec, governance=store)


@pytest.mark.parametrize("name", ["documentary_vibration", "physical_vibration", "waveform_content",
                                  "waveform_sampled", "waveform_physical"])
def test_a_quantity_restriction_on_a_descriptive_or_waveform_profile_is_refused_not_ignored(tmp_path, name):
    spec = changed(name, quantity="peak_vector_sum", canonical_unit="in/s")
    db, store, _b, _dep = qualified_database(tmp_path, spec)
    with pytest.raises(research.UnsupportedRequest, match="quantity"):
        research.validated(db, spec, governance=store)


def test_the_returned_rows_agree_with_the_approved_quantity_and_units(tmp_path):
    db, store, _b, _dep = qualified_database(tmp_path, PRIMARY)
    ds = research.validated(db, PRIMARY, governance=store)
    [row] = ds.rows
    assert {row["quantity"]: row["unit"]} == ds.metadata["canonical_units"] == {"max_component_ppv": "in/s"}
    assert ds.metadata["spec"]["quantity"] == row["quantity"] and ds.metadata["grain"] == PRIMARY.grain


# --------------------------------------------------------------------------- #
# Extra verification requirements attach to the evidence that supports the row
# --------------------------------------------------------------------------- #
def two_receivers(tmp_path, spec, verify_dimension=None, target=None):
    """One event, one verified primary observation; optionally one extra decision on ``target(dep)``."""
    store = engineer_store(tmp_path)
    b, dep = direct_report()
    b.assertion(EV1, "deployment", dep, "sensor_location", "SYN-STATION", sid(1), "syn:place")
    present(b.d)
    verify(store, b.d, dep)
    if verify_dimension:
        kind, key = target(b, dep)
        put(store, b.d, kind, key, verify_dimension, evidence_type="survey_record"
            if verify_dimension == GEO else "field_log")
    approve(store, spec)
    return publish(tmp_path, store, b.d), store, dep


def test_an_event_level_verification_does_not_stand_in_for_a_receiver_level_one(tmp_path):
    spec = dataclasses.replace(PRIMARY, name="primary_located", required_verifications=(GEO,))
    db, store, _dep = two_receivers(tmp_path, spec, GEO, lambda _b, _d: ("event", EV1))
    ds = research.validated(db, spec, governance=store)
    assert ds.rows == [] and reasons(ds) == [f"required_verification_missing:{GEO}"]


def test_a_verification_of_the_rows_own_receiver_meets_the_requirement(tmp_path):
    spec = dataclasses.replace(PRIMARY, name="primary_located", required_verifications=(GEO,))
    db, store, dep = two_receivers(tmp_path, spec, GEO, lambda _b, d: ("deployment", d))
    assert [r["key"] for r in research.validated(db, spec, governance=store).rows] == [dep]


def test_a_unit_requirement_is_met_by_the_verification_of_the_value_that_is_served(tmp_path):
    spec = dataclasses.replace(PRIMARY, name="primary_units", required_verifications=(UNIT,))
    db, store, _b, dep = qualified_database(tmp_path, spec)      # verify() records the unit of the measurement
    assert [r["key"] for r in research.validated(db, spec, governance=store).rows] == [dep]


@pytest.mark.parametrize("name, dimension", [
    ("waveform_physical", UNIT), ("waveform_content", GEO), ("primary_ppv", "waveform_integrity"),
    ("primary_ppv", "prediction_pairing")])
def test_a_requirement_without_a_defined_evidence_scope_is_refused(tmp_path, name, dimension):
    spec = changed(name, required_verifications=(dimension,))
    db, store, _b, _dep = qualified_database(tmp_path, spec)
    with pytest.raises(research.UnsupportedRequest, match=dimension):
        research.validated(db, spec, governance=store)


# --------------------------------------------------------------------------- #
# Required variables rest on current, undisputed evidence
# --------------------------------------------------------------------------- #
def holes(tmp_path, *values, status=("present",), decision=None):
    """``values``: (text, source number). ``status``: path statuses of source 2."""
    store = engineer_store(tmp_path)
    b, dep = direct_report()
    for n, (text, src) in enumerate(values):
        if src != 1:                      # direct_report already registered source 1
            b.source(sid(src), PDF, EV1)
        b.assertion(EV1, "event", EV1, "hole_count", text, sid(src), f"syn:holes:{n}")
    present(b.d, {sid(2): list(status)})
    verify(store, b.d, dep)
    if decision:
        kind, key = decision(b)
        put(store, b.d, kind, key, "source_provenance" if kind != "source_event" else "event_association",
            action="reject", evidence_type="source_document",
            person=OWNER if kind != "source_event" else "synthetic.engineer")
    approve(store, HOLES)
    return research.validated(publish(tmp_path, store, b.d), HOLES, governance=store)


def test_a_variable_from_present_evidence_is_served(tmp_path):
    ds = holes(tmp_path, ("10", 2))
    assert [r["hole_count"] for r in ds.rows] == [10]


@pytest.mark.parametrize("status, values", [
    (("superseded",), [("10", 2)]),
    (("missing",), [("10", 2)]),
    (("superseded",), [("10", 1), ("10", 2)]),
], ids=["superseded", "missing", "mixed"])
def test_a_variable_resting_on_replaced_or_removed_evidence_is_not_current(tmp_path, status, values):
    ds = holes(tmp_path, *values, status=status)
    assert ds.rows == [] and reasons(ds) == ["required_variable_not_current:hole_count"]


@pytest.mark.parametrize("text", ["10.5", "-3", "1e999", "many"])
def test_a_variable_that_is_not_a_whole_number_is_not_rounded_or_converted(tmp_path, text):
    ds = holes(tmp_path, (text, 2))
    assert ds.rows == [] and reasons(ds) == ["invalid_required_variable:hole_count"]


@pytest.mark.parametrize("decision", [
    lambda b: ("source", sid(2)),
    lambda b: ("assertion", next(a["assertion_id"] for a in b.d["field_assertions"] if a["field_name"] == "hole_count")),
    lambda b: ("source_event", source_event_key(EV1, sid(2))),
], ids=["source", "assertion", "association"])
def test_a_variable_whose_evidence_a_person_rejected_is_not_served(tmp_path, decision):
    ds = holes(tmp_path, ("10", 2), decision=decision)
    assert ds.rows == [] and reasons(ds) == ["required_variable_blocked:hole_count"]


def test_a_blocking_flag_on_the_source_of_the_served_value_excludes_the_row(tmp_path):
    store = engineer_store(tmp_path)
    b, dep = direct_report()
    b.d["review_flags"].append({
        "flag_id": "syn-flag", "event_id": None, "severity": "warning", "code": "SOURCE_SHARED_ACROSS_EVENTS",
        "subject": sid(1), "message": "synthetic", "status": "open", "first_run_id": "syn", "cleared_run_id": None,
        "resolution_note": None})
    present(b.d)
    verify(store, b.d, dep)
    approve(store, PRIMARY)
    ds = research.validated(publish(tmp_path, store, b.d), PRIMARY, governance=store)
    assert ds.rows == [] and reasons(ds) == ["blocking_review_flag:SOURCE_SHARED_ACROSS_EVENTS"]


# --------------------------------------------------------------------------- #
# A value the output type cannot hold is not a usable measurement
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("text", ["1e-999", "1e999"])
def test_a_value_outside_the_range_of_the_output_type_is_never_served(tmp_path, text):
    db, store, _b, _dep = qualified_database(tmp_path, PRIMARY, value=text)
    ds = research.validated(db, PRIMARY, governance=store)
    assert ds.rows == [] and ds.excluded
    items = devstore.inspect(db)["tables"]["measurement_characteristics"]
    assert any(i["value_text"] or i["value_canonical_text"] for i in items)       # the stated value is preserved


def test_a_documentary_zero_stays_distinct_from_an_invalid_value(tmp_path):
    db, _store, _b, _dep = qualified_database(tmp_path, value="0.000")
    from abc_pipeline.eligibility import validity as V
    [item] = [i for i in devstore.inspect(db)["tables"]["measurement_characteristics"]
              if i["quantity_id"] == "max_component_ppv"]
    assert V.value_status(item) == V.VALID        # an instrument's zero is a magnitude
    assert V.value_status({**item, "evidence_role": "engineering_transcription"}) == V.ZERO_UNCONFIRMED


@pytest.mark.parametrize("text", ["1e-999", "0.30"])
def test_a_supplier_prediction_outside_the_range_of_the_output_type_is_never_served(tmp_path, text):
    store = engineer_store(tmp_path)
    b, dep = direct_report()
    prediction(b, EV1, "P1", value=text)
    claim = pairing(b, "P1", dep)
    present(b.d)
    verify(store, b.d, dep)
    put(store, b.d, "prediction_pair", claim, PAIR, evidence_type="supplier_report")
    spec = research.SPECS["supplier_benchmark"]
    approve(store, spec)
    ds = research.validated(publish(tmp_path, store, b.d), spec, governance=store)
    if text == "0.30":
        assert [r["predicted_in_s"] for r in ds.rows] == [0.3]
    else:
        assert ds.rows == [] and "prediction_value_malformed" in reasons(ds)      # refused already in R2

def test_the_population_assessment_does_not_count_an_unrepresentable_value_as_valid(tmp_path):
    db, _store, _b, _dep = qualified_database(tmp_path, value="1e-999")
    counts = assessment.assess(devstore.inspect(db)["tables"])["value_validity"]["current_by_status"]
    assert counts == {"not_representable": 1}

def benchmark(tmp_path, spec, provenance_of=()):
    """A supplier prediction paired with a verified measurement; ``provenance_of``: verified source provenance of
    the measurement ("measured") and / or of the prediction document ("prediction")."""
    store = engineer_store(tmp_path)
    b, dep = direct_report()
    prediction(b, EV1, "P1")
    claim = pairing(b, "P1", dep)
    present(b.d)
    verify(store, b.d, dep)
    put(store, b.d, "prediction_pair", claim, PAIR, evidence_type="supplier_report")
    sources = {"measured": sid(1), "prediction": b.d["predictions"][0]["source_id"]}
    for which in provenance_of:
        put(store, b.d, "source", sources[which], "source_provenance", evidence_type="source_document", person=OWNER)
    approve(store, spec)
    return research.validated(publish(tmp_path, store, b.d), spec, governance=store)


@pytest.mark.parametrize("verified, served", [(("measured",), 0), (("prediction",), 0),
                                              (("measured", "prediction"), 1)],
                         ids=["measurement-only", "prediction-only", "both"])
def test_a_benchmark_needs_the_provenance_of_both_documents_it_compares(tmp_path, verified, served):
    spec = dataclasses.replace(research.SPECS["supplier_benchmark"], name="benchmark_provenance",
                               required_verifications=("source_provenance",))
    ds = benchmark(tmp_path, spec, verified)
    assert len(ds.rows) == served
    if not served:
        assert reasons(ds) == ["required_verification_missing:source_provenance"]


def test_a_unit_requirement_on_a_benchmark_is_refused_because_a_predicted_unit_cannot_be_verified(tmp_path):
    spec = dataclasses.replace(research.SPECS["supplier_benchmark"], name="benchmark_units",
                               required_verifications=(UNIT,))
    with pytest.raises(research.UnsupportedRequest, match="unit_verification"):
        benchmark(tmp_path, spec)