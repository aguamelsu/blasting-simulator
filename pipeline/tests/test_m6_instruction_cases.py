"""M6 - the cases of the M6 test list that the first M6 tests did not exercise (synthetic data and governance only)."""

from __future__ import annotations

import json

import pytest

from abc_pipeline import assessment, devstore
from abc_pipeline.extractors import register_xlsx
from abc_pipeline.ingest import IngestError
from governance_fixtures import Clock, new_store, with_engineer
from m4d_fixtures import EV1, sid
from m4e_fixtures import PAIR, T1, pairing, prediction, put
from m5_fixtures import nomis_pdf
from m6_fixtures import ROWS_2023, RegisterEnv, present, register_bytes, sheet
from office_builder import xlsx
from test_m6_eligibility import direct_report, publish, result, verify


@pytest.fixture
def store(tmp_path):
    s = new_store(tmp_path, Clock())
    with_engineer(s)
    return s


# --------------------------------------------------------------------------- values and units
def test_a_negative_directly_reported_maximum_is_never_an_eligible_observation(tmp_path, store):
    b, dep = direct_report(value="-0.200")
    verify(store, b.d, dep)
    t = publish(tmp_path, store, b.d)
    r = result(t, dep)
    assert r["status"] == "ineligible" and "target_value_invalid" in r["reason_codes_json"]
    [m] = t["deployment_measurements"]
    assert m["value"] == -0.2                                   # preserved as reported, never repaired


def test_a_negative_maximum_beside_a_positive_one_is_a_disagreement_not_a_discard(tmp_path, store):
    b, dep = direct_report()
    other = b.source(sid(2), "pdf_other", EV1)
    row = dict(b.d["deployment_measurements"][0], source_id=other, value=-0.2, value_standardized=-0.2,
               locator="syn:other")
    b.d["deployment_measurements"].append(row)
    b.assertion(EV1, "deployment", dep, "reported.max_component_ppv.Max", "-0.200 in/s", other, "syn:other", "in/s",
                normalized="-0.200")
    b.assertion(EV1, "deployment", dep, "instrument_event_datetime", T1, other, "syn:time2")
    verify(store, b.d, dep)
    r = result(publish(tmp_path, store, b.d), dep)
    assert r["status"] == "unresolved" and "competing_target_invalid" in r["reason_codes_json"]


@pytest.mark.parametrize("value", [float("inf"), float("-inf"), float("nan"), "1e999", "inf", "nan"])
def test_a_nonfinite_register_value_is_malformed(value):
    status, number, _ = register_xlsx.numeric_status(value, None)
    assert (status, number) == ("malformed", None)


def test_a_documented_metric_unit_is_converted_once_and_the_original_is_kept(tmp_path):
    env = RegisterEnv(tmp_path)
    header = ("BANCO", "FECHA", "PPV MÁXIMO COMPONENTE (mm/s)")
    env.put_register(data=xlsx([sheet("VC2023", header, [("SYN-A", "05/01/2023", 25.4)])]))
    env.ingest()
    t = env.state()
    [row] = t["historical_measurements"]
    assert (row["vibration_reported_value"], row["vibration_unit_original"],
            row["ppv_standardized_in_s"]) == (25.4, "mm/s", pytest.approx(1.0))
    [a] = [a for a in t["field_assertions"] if a["field_name"] == "register.max_component_ppv"]
    assert (a["value_original"], a["unit_original"], a["unit_standard"]) == ("25.4", "mm/s", "in/s")
    assert float(a["value_normalized"]) == pytest.approx(1.0)
    [item] = t["measurement_characteristics"]
    assert (item["unit_status"], float(item["value_canonical_text"])) == ("documented", pytest.approx(1.0))
    # still a transcription: converting the unit creates no event, deployment or recording
    assert t["events"] == [] and t["receiver_deployments"] == [] and t["recordings"] == []


def test_references_reused_within_one_register_are_kept_as_separate_rows(tmp_path):
    env = RegisterEnv(tmp_path)
    header = ("BANCO", "FECHA", "HORARIO DET", "VIBRACIÓN (IN/S)")
    rows = [("SYN-A", "05/01/2023", "14:00", 0.111), ("SYN-A", "05/01/2023", "14:00", 0.222),
            ("SYN-B", "05/01/2023", None, None)]                      # the last one is only partly filled in
    env.put_register(data=xlsx([sheet("VC2023", header, rows)]))
    env.ingest()
    t = env.state()
    assert [r["vibration_reported_value"] for r in t["historical_measurements"]] == [0.111, 0.222, None]
    a = assessment.assess(t)
    assert a["documentary_rows"]["keys_with_several_rows_in_one_source"] == 1
    assert any("repeated within one source" in c["item"] and c["count"] == 1 for c in a["to_confirm"])


# --------------------------------------------------------------------------- several recordings, corrected reports
def test_maxima_of_two_recordings_of_one_deployment_are_preserved_and_not_selected(tmp_path, store):
    b, dep = direct_report()
    other = b.source(sid(2), "pdf_other", EV1)
    row = dict(b.d["deployment_measurements"][0], source_id=other, recording_ref="R2", value=0.4,
               value_standardized=0.4, locator="syn:other")
    b.d["deployment_measurements"].append(row)
    b.assertion(EV1, "deployment", dep, "reported.max_component_ppv.Max", "0.400 in/s", other, "syn:other", "in/s",
                normalized="0.400")
    b.assertion(EV1, "deployment", dep, "instrument_event_datetime", "2026-01-15T11:45:00", other, "syn:time2")
    t = publish(tmp_path, store, b.d)
    assert result(t, dep)["status"] == "unresolved"
    assert sorted(m["value"] for m in t["deployment_measurements"]) == [0.2, 0.4]


def test_a_corrected_instrument_report_keeps_the_earlier_one_and_nothing_is_chosen(tmp_path):
    env = RegisterEnv(tmp_path)
    env.put("EV1/report.pdf", nomis_pdf())
    env.ingest()
    env.put("EV1/report.pdf", nomis_pdf(ppv="0.011 in/s 0.022 in/s 0.044 in/s"))
    env.ingest()
    t = env.state()
    assert sorted(p["path_status"] for p in t["source_paths"]) == ["present", "superseded"]
    reported = {m["value"] for m in t["deployment_measurements"] if m["channel_native"] == "Vertical"}
    assert reported == {0.033, 0.044}                                  # both preserved, neither averaged
    primary = [r for r in t["eligibility_results"] if r["rule_id"] == "primary_event_receiver_ppv"]
    assert [r["status"] for r in primary] == ["unresolved"]
    a = assessment.assess(t)
    assert a["source_inventory"]["sources_by_currency"] == {"current": 1, "superseded": 1}
    assert a["physical"]["qualified_primary_observations"]["current"] == 0
    current = [s for s in t["source_paths"] if s["path_status"] == "present"][0]["source_id"]
    assert a["measurement"]["current_items"] == sum(
        i["source_id"] == current for i in t["measurement_characteristics"])


@pytest.mark.parametrize("path_status, currency", [("superseded", "superseded"), ("missing", "retained_missing")])
def test_an_observation_resting_on_replaced_or_removed_content_is_not_counted_as_current(tmp_path, store,
                                                                                         path_status, currency):
    b, dep = direct_report()
    present(b.d, {sid(1): [path_status]})
    verify(store, b.d, dep)
    a = assessment.assess(publish(tmp_path, store, b.d))
    qualified = a["physical"]["qualified_primary_observations"]
    assert (qualified["current"], qualified[currency]) == (0, 1)


# --------------------------------------------------------------------------- supplier evidence
def verified_benchmark(store, predicted: str):
    b, dep = direct_report()
    verify(store, b.d, dep)
    pid = prediction(b, EV1, "P1")
    pr = pairing(b, pid, dep)
    present(b.d, {b.d["predictions"][0]["source_id"]: [predicted]})
    put(store, b.d, "prediction_pair", pr, PAIR, evidence_type="supplier_report")
    return b, pid


def test_eligible_and_verified_benchmarks_are_counted_by_the_currency_of_all_their_evidence(tmp_path, store):
    b, _ = verified_benchmark(store, "present")
    current = assessment.assess(publish(tmp_path / "a", store, b.d))["supplier"]
    assert current["eligible_benchmarks"] == {"current": 1}
    assert current["current_research_eligible_benchmarks"] == 1
    assert current["current_pairings_human_verified"] == 1
    for row in b.d["source_paths"]:
        if row["source_id"] == b.d["predictions"][0]["source_id"]:
            row["path_status"] = "superseded"
    replaced = assessment.assess(publish(tmp_path / "b", store, b.d))["supplier"]
    assert replaced["eligible_benchmarks"] == {"mixed": 1}            # the measured counterpart is still present
    assert replaced["current_research_eligible_benchmarks"] == 0
    assert replaced["current_pairings_human_verified"] == 0


def test_a_document_named_pairing_is_a_claim_not_a_verified_pairing(tmp_path, store):
    b, dep = direct_report()
    verify(store, b.d, dep)
    pairing(b, prediction(b, EV1, "P1"), dep)
    s = assessment.assess(publish(tmp_path, store, b.d))["supplier"]
    assert (s["pairing_claims"], s["current_pairings_human_verified"], s["eligible_benchmarks"]) == (1, 0, {})


def test_a_changed_register_prediction_is_a_new_prediction_and_inherits_no_pairing(tmp_path):
    env = RegisterEnv(tmp_path)
    env.put_register()
    env.ingest()
    before = {p["prediction_id"] for p in env.state()["predictions"]}
    changed = [("S", "SYN-D", "05/01/2025", "12:00", 20, 3, 3, "N-S", 200, 0.333, 0.999, None, 30, "TRAN", 103.0)]
    env.put_register(data=register_bytes(rows_2025=changed))
    env.ingest()
    t = env.state()
    paths = {p["source_id"]: p["path_status"] for p in t["source_paths"]}
    by_status = {s: {p["prediction_id"] for p in t["predictions"] if paths[p["source_id"]] == s}
                 for s in ("present", "superseded")}
    assert by_status["superseded"] == before                       # the earlier evidence is kept, unchanged
    assert by_status["present"] and not by_status["present"] & before
    assert t["prediction_pairings"] == []


def test_historical_documents_that_no_extractor_reads_are_reported(tmp_path):
    env = RegisterEnv(tmp_path)
    env.put_register()
    from conftest import make_pdf_bytes
    env.put_register("supplier_memo.pdf", make_pdf_bytes(pages=[["SYNTHETIC SUPPLIER MEMORANDUM"]]))
    env.ingest()
    a = assessment.assess(env.state())
    assert a["supplier"]["current_historical_documents_registered_only"] == {"pdf_other": 1}


# --------------------------------------------------------------------------- assessment content
def test_the_assessment_states_records_examined_and_its_limitations(tmp_path):
    env = RegisterEnv(tmp_path)
    env.put_register()
    env.ingest()
    a = assessment.assess(env.state())
    inv = a["source_inventory"]
    assert inv["register_rows_examined"] == inv["register_rows_extracted"] + sum(
        inv["register_rows_excluded_by_reason"].values())
    assert inv["register_rows_with_malformed_date"] == 1
    assert a["limitations"] and all(isinstance(x, str) for x in a["limitations"])
    assert "## Research limitations" in assessment.markdown(a)


def test_two_copies_show_distinct_row_keys_beside_every_doubled_register_count(tmp_path):
    env = RegisterEnv(tmp_path)
    env.put_register("a.xlsx", register_bytes())
    env.put_register("b.xlsx", register_bytes(with_compilation=False))
    env.ingest()
    a = assessment.assess(env.state())
    supplier = a["supplier"]
    assert supplier["predictions_by_currency"] == {"current": 4}
    assert supplier["current_distinct_register_row_keys"] == 2
    text = assessment.markdown(a)
    assert "eligible_distinct_row_keys" in text
    assert "| pop.established_units | vibration_velocity | 4 | 2 |" in text


# --------------------------------------------------------------------------- the register directory
def test_an_empty_register_directory_is_refused_instead_of_marking_everything_missing(tmp_path):
    env = RegisterEnv(tmp_path)
    env.put_register()
    env.ingest()
    first = env.pointer()
    (env.registers / "register.xlsx").unlink()
    with pytest.raises(IngestError, match="register"):
        env.ingest()
    assert env.pointer() == first
