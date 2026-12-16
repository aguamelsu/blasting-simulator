"""M7 R4 addendum - IR4-01..IR4-04, reproduced and corrected through REAL PDF extraction and the ingest path.

IR4-01 extra measurement tokens, IR4-02 repeated headers / PPV rows, IR4-03 Sensor Check positional slots,
IR4-04 dimensional and numerical validation (including the legacy Sensor Check derivation)."""

from __future__ import annotations

import pytest

from abc_pipeline import store
from abc_pipeline.extractors import instantel_pdf
from abc_pipeline.ingest import run_ingest
from abc_pipeline.measurement import compare
from conftest import make_pdf_bytes, write_file

HEADER = "ISEE Triaxial Geophone Tran Vert Long USBM RI8507 And OSMRE"
PPV = "Peak Particle Velocity 0.0500 in/s 0.0400 in/s 0.0300 in/s Velocity versus Frequency (Zero Crossing)"
TOP = ["Event Report", "Waveform Trigger Source Long at January 1, 2026 12:00:00 Serial Number S1",
       "Trigger Level(s) Geo 0.0100 in/s Model Number Minimate Pro 4 10.75",
       "Sample Rate 1024 sps Geophone Calibration SE1, October 7, 2026 by Instantel",
       "Operator Op Event File Name S1_20260101.IDFW"]


def report(*body: str, header: str | None = HEADER, ppv: str | None = PPV) -> bytes:
    rows = [*TOP]
    if header:
        rows.append(header)
    if ppv:
        rows.append(ppv)
    return make_pdf_bytes(pages=[[*rows, *body]])


def extract(tmp_path, data: bytes):
    return instantel_pdf.extract(write_file(tmp_path / "r.pdf", data))


def ingest(cfg, raw, data: bytes):
    write_file(raw / "EV1" / "r.pdf", data)
    run_ingest(cfg)
    return store.load_current(cfg.output_dir)


def codes(ex) -> list[str]:
    return sorted(d["code"] for d in ex.diagnostics)


def ppv_values(ex) -> dict[str, float]:
    return {m.channel_native: m.value for m in ex.measurements if m.metric == "ppv"}


def maxima(t):
    return [i for i in t["measurement_characteristics"] if i["quantity_id"] == "max_component_ppv"]


# ------------------------------------------------------------------ IR4-01 extra measurement tokens
def test_a_fourth_velocity_value_makes_the_row_ambiguous_and_blocks_the_maximum(tmp_path, cfg, raw):
    data = report(ppv="Peak Particle Velocity 0.0500 in/s 0.0400 in/s 0.0300 in/s 0.0900 in/s")
    ex = extract(tmp_path, data)
    assert ppv_values(ex) == {} and codes(ex) == ["PPV_ROW_EXTRA_VALUES"]
    [a] = [a for a in ex.assertions if a.field_name == instantel_pdf.UNASSIGNED_PPV_FIELD]
    assert "0.0900 in/s" in a.value_original                                 # every printed value is preserved verbatim
    d = ingest(cfg, raw, data)
    assert maxima(compare.build(d)) == []                                    # no derived maximum from ambiguous positions
    assert [f for f in d["review_flags"] if f["code"] == "PARTIAL_EXTRACTION"]


def test_additional_text_that_is_not_a_velocity_value_is_preserved_and_does_not_block_the_row(tmp_path, cfg, raw):
    data = report(ppv="Peak Particle Velocity 0.0500 in/s 0.0400 in/s 0.0300 in/s 10")
    ex = extract(tmp_path, data)
    assert ppv_values(ex) == {"Tran": 0.05, "Vert": 0.04, "Long": 0.03} and codes(ex) == ["PPV_ROW_EXTRA_TOKENS"]
    assert [a.value_original for a in ex.assertions if a.field_name == "unexplained_row_tokens.ppv"] == ["10"]
    assert len(maxima(compare.build(ingest(cfg, raw, data)))) == 1


def test_the_printed_chart_title_is_not_additional_measurement_evidence(tmp_path):
    ex = extract(tmp_path, report())
    assert ppv_values(ex) == {"Tran": 0.05, "Vert": 0.04, "Long": 0.03} and ex.diagnostics == []


# ------------------------------------------------------------------ IR4-02 repeated headers and PPV rows
def test_an_identical_repetition_of_the_header_and_the_ppv_row_changes_nothing_but_is_preserved(tmp_path, cfg, raw):
    data = report(HEADER, PPV)
    ex = extract(tmp_path, data)
    assert ppv_values(ex) == {"Tran": 0.05, "Vert": 0.04, "Long": 0.03} and ex.diagnostics == []
    headers = [a for a in ex.assertions if a.field_name == instantel_pdf.GEOPHONE_HEADER_FIELD]
    assert len(headers) == 2 and {h.value_normalized for h in headers} == {"Tran|Vert|Long"}
    assert len({h.locator for h in headers}) == 2                            # both occurrences kept, distinguishable
    assert len([a for a in ex.assertions if a.field_name == "repeated_identical_row.ppv"]) == 1
    assert len(maxima(compare.build(ingest(cfg, raw, data)))) == 1


def test_contradictory_ppv_rows_are_all_preserved_and_none_is_selected(tmp_path, cfg, raw):
    data = report("Peak Particle Velocity 0.0900 in/s 0.0100 in/s 0.0200 in/s")
    ex = extract(tmp_path, data)
    assert ppv_values(ex) == {} and codes(ex) == ["PPV_ROW_CONFLICTING"]
    kept = [a.value_original for a in ex.assertions if a.field_name == instantel_pdf.UNASSIGNED_PPV_FIELD]
    assert len(kept) == 2 and any("0.0500" in k for k in kept) and any("0.0900" in k for k in kept)
    assert maxima(compare.build(ingest(cfg, raw, data))) == []


def test_contradictory_geophone_headers_document_no_component_set(tmp_path, cfg, raw):
    data = report("ISEE Triaxial Geophone Tran Vert Radial USBM")
    ex = extract(tmp_path, data)
    assert ppv_values(ex) == {} and "GEOPHONE_HEADER_CONFLICTING" in codes(ex)
    assert len([a for a in ex.assertions if a.field_name == instantel_pdf.GEOPHONE_HEADER_FIELD]) == 2
    assert len([a for a in ex.assertions if a.field_name == instantel_pdf.UNASSIGNED_PPV_FIELD]) == 1   # PPV text kept
    d = ingest(cfg, raw, data)
    assert maxima(compare.build(d)) == []
    assert not [m for m in d["deployment_measurements"] if m["metric"] == "ppv"]


def test_another_geophone_row_that_repeats_with_different_content_is_not_used(tmp_path):
    ex = extract(tmp_path, report("Zero Crossing Frequency 7.1 Hz 7.8 Hz 16.3 Hz", "Zero Crossing Frequency 9.9 Hz 9.9 Hz 9.9 Hz"))
    assert not [m for m in ex.measurements if m.metric == "zero_crossing_frequency" and m.channel_native in ("Tran", "Vert", "Long")]
    assert codes(ex) == ["GEOPHONE_ROW_CONFLICTING"] and ppv_values(ex) == {"Tran": 0.05, "Vert": 0.04, "Long": 0.03}
    same = extract(tmp_path, report("Zero Crossing Frequency 7.1 Hz 7.8 Hz 16.3 Hz", "Zero Crossing Frequency 7.1 Hz 7.8 Hz 16.3 Hz"))
    assert len([m for m in same.measurements if m.metric == "zero_crossing_frequency"]) == 3 and same.diagnostics == []


# ------------------------------------------------------------------ IR4-03 Sensor Check positional slots
def sensor(ex):
    return {a.field_name: a.value_original for a in ex.assertions if a.field_name.startswith("sensor_check")}


def test_an_unavailable_sensor_check_slot_keeps_its_position(tmp_path):
    ex = extract(tmp_path, report("Sensor Check N/A Failed Passed"))
    assert sensor(ex) == {"sensor_check_not_available.Tran": "N/A", "sensor_check_result.Vert": "Failed",
                          "sensor_check_result.Long": "Passed"}
    assert ex.diagnostics == []


@pytest.mark.parametrize("row,expected", [
    ("Sensor Check Passed Passed Passed", {"Tran": "Passed", "Vert": "Passed", "Long": "Passed"}),
    ("Sensor Check Failed Passed Passed", {"Tran": "Failed", "Vert": "Passed", "Long": "Passed"}),
    ("Sensor Check Passed Passed N/A", {"Tran": "Passed", "Vert": "Passed", "Long": None}),
    ("Sensor Check N/A N/A N/A", {"Tran": None, "Vert": None, "Long": None})])
def test_every_valid_sensor_check_row_maps_slot_by_slot(tmp_path, row, expected):
    s = sensor(extract(tmp_path, report(row)))
    for ch, result in expected.items():
        assert s.get(f"sensor_check_result.{ch}" if result else f"sensor_check_not_available.{ch}") == (result or "N/A")
        assert (f"sensor_check_result.{ch}" in s) == (result is not None)


@pytest.mark.parametrize("row", ["Sensor Check Passed Failed", "Sensor Check Passed Passed Passed Passed",
                                 "Sensor Check Passed ??? Passed", "Sensor Check Passed N/A", "Sensor Check"])
def test_a_malformed_sensor_check_row_maps_nothing_and_is_kept_verbatim(tmp_path, row):
    ex = extract(tmp_path, report(row))
    assert not [k for k in sensor(ex) if k.startswith(("sensor_check_result.", "sensor_check_not_available."))]   # nothing mapped
    assert [a for a in ex.assertions if a.field_name == "unassigned_row.sensor_check"]
    assert codes(ex) == ["SENSOR_CHECK_ROW_MALFORMED"]


def test_a_partial_sensor_check_does_not_prevent_the_derivation_documented_by_the_printed_header(tmp_path, cfg, raw):
    d = ingest(cfg, raw, report("Sensor Check N/A Failed Passed"))
    [mx] = maxima(compare.build(d))
    assert mx["value_canonical_text"] == "0.05" and "printed geophone section header" in mx["quantity_qualifier_text"]


def test_unavailable_slots_that_disagree_with_the_printed_header_derive_nothing(tmp_path, cfg, raw):
    d = ingest(cfg, raw, report("Sensor Check N/A Failed Passed"))
    for a in d["field_assertions"]:
        if a["field_name"] == "sensor_check_not_available.Tran":
            a["field_name"] = "sensor_check_not_available.Radial"
    assert maxima(compare.build(d)) == []


def test_unavailable_sensor_check_frequency_and_overswing_slots_keep_their_position(tmp_path):
    ex = extract(tmp_path, report("Frequency N/A 7.2 Hz 7.3 Hz 5", "Overswing Ratio 4.3 N/A 4.4"))
    fields = {a.field_name: a.value_original for a in ex.assertions}
    assert fields["sensor_check_frequency_not_available.Tran"] == "N/A"
    assert fields["sensor_check_frequency.Vert"] == "7.2 Hz" and fields["sensor_check_frequency.Long"] == "7.3 Hz"
    assert fields["sensor_check_overswing_ratio.Tran"] == "4.3"
    assert fields["sensor_check_overswing_ratio_not_available.Vert"] == "N/A"
    assert fields["sensor_check_overswing_ratio.Long"] == "4.4"


# ------------------------------------------------------------------ IR4-04 dimensional and numerical validation
def test_a_ppv_row_in_pressure_units_is_preserved_and_never_becomes_a_velocity(tmp_path, cfg, raw):
    data = report(ppv="Peak Particle Velocity 0.0500 psi 0.0400 psi 0.0300 psi")
    ex = extract(tmp_path, data)
    assert ppv_values(ex) == {} and set(codes(ex)) == {"PPV_UNIT_DIMENSION_MISMATCH"} and len(ex.diagnostics) == 3
    raw_assertions = {a.field_name: (a.value_original, a.unit_original) for a in ex.assertions
                      if a.field_name.startswith(instantel_pdf.UNVERIFIED_PPV_FIELD)}
    assert raw_assertions["reported_unverified.ppv.Tran"] == ("0.0500 psi", "psi")      # original evidence preserved
    d = ingest(cfg, raw, data)
    assert maxima(compare.build(d)) == [] and [f for f in d["review_flags"] if f["code"] == "PARTIAL_EXTRACTION"]


def test_one_pressure_value_among_velocities_blocks_the_whole_row(tmp_path):
    ex = extract(tmp_path, report(ppv="Peak Particle Velocity 0.0500 in/s 0.0400 psi 0.0300 in/s"))
    assert ppv_values(ex) == {} and codes(ex) == ["PPV_UNIT_DIMENSION_MISMATCH"]


def negative(data_tmp, cfg, raw):
    return ingest(cfg, raw, report("Sensor Check Passed Passed Passed",
                                   ppv="Peak Particle Velocity -0.0500 in/s 0.0400 in/s 0.0300 in/s"))


def test_the_sensor_check_basis_also_requires_finite_non_negative_components_under_cm5(tmp_path, cfg, raw):
    d = negative(tmp_path, cfg, raw)
    assert maxima(compare.build(d)) == []                                    # cm5: no derivation from a negative component
    legacy = maxima(compare.build(d, "cm4"))                                 # frozen method sets keep their behaviour
    assert len(legacy) == 1 and legacy[0]["method_set"] == "cm3"


def test_the_cm5_definition_states_the_numerical_validity_requirement():
    import json
    row = next(r for r in compare.method_rows("cm5") if r["method_id"] == "cm5")
    definition = json.loads(row["definition_json"])
    assert "finite, non-negative" in definition["numerical_validity"] and "frozen" in definition["numerical_validity"]
    assert "unavailable" in definition["instantel_component_evidence"]
    assert compare.method_set_sha256("cm4") == next(r for r in compare.method_rows("cm4") if r["method_id"] == "cm4")[
        "definition_sha256"]
