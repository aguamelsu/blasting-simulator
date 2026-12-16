"""M7 R4 - component evidence and the maximum component PPV (findings F-01, F-02), end to end on synthetic documents.

The REAL extractors, ingestion and comparison are exercised. A maximum component PPV is derived only from a complete
component set that the source documents independently of its values; a report-local derivation never identifies a
recording, and a peak vector sum never stands in for a maximum component."""

from __future__ import annotations

import json

import pytest

from abc_pipeline import store
from abc_pipeline.extractors import instantel_pdf
from abc_pipeline.ingest import run_ingest
from abc_pipeline.measurement import compare
from conftest import make_pdf_bytes, write_file
from synthetic import Recording

NOMIS_NO_REF = ["Nomis Seismographs", "Event Date And Time: 05-mar.-2027 02:41:25 p. m. (15 seconds)",
                "Serial Number: 99001", "Samples Per Second: 2048"]
NOMIS_REF = NOMIS_NO_REF[:1] + ["Evento # 12"] + NOMIS_NO_REF[1:]
HEADER = "Radial Transverse Vertical Air Overpressure"
MIC = "101.1 dB(L) / 0.000555 psi"


def ingest(cfg, raw, files):
    for name, data in files.items():
        write_file(raw / "EV1" / name, data)
    run_ingest(cfg)
    return store.load_current(cfg.output_dir)


def nomis(ppv: str, head=NOMIS_NO_REF, header: str = HEADER) -> bytes:
    return make_pdf_bytes(pages=[head + [header, f"Peak Particle Velocity: {ppv}"]])


def maxima(t):
    return [i for i in t["measurement_characteristics"] if i["quantity_id"] == "max_component_ppv"]


def instantel(tmp_path, rows: list[str]):
    pages = [["Event Report", "Waveform Trigger Source Long at January 1, 2026 12:00:00 Serial Number S1", *rows]]
    return instantel_pdf.extract(write_file(tmp_path / "x.pdf", make_pdf_bytes(pages=pages)))


# ------------------------------------------------------------------ NOMIS: report-local derivation (F-02)
def test_a_nomis_report_without_a_recording_reference_yields_a_report_local_maximum(cfg, raw):
    d = ingest(cfg, raw, {"nomis.pdf": nomis(f"0.011 in/s 0.022 in/s 0.033 in/s {MIC}")})
    t = compare.build(d)
    [mx] = maxima(t)
    assert mx["value_canonical_text"] == "0.033" and mx["item_kind"] == "derived"
    assert mx["method_set"] == compare.COMPONENT_METHOD_SET
    assert "REPORT-LOCAL" in mx["quantity_qualifier_text"] and "no recording" in mx["quantity_qualifier_text"]
    assert len(json.loads(mx["derived_from_json"])) == 3                      # the three component items it came from
    assert t["comparison_methods"] and {r["method_set"] for r in t["comparison_methods"]} >= {"cm5"}
    # nothing identifies a recording: no group, no acquisition key, no promotion to an event-receiver observation
    assert mx["acquisition_status"] == "recording_unidentified" and not mx["acquisition_key"]


def test_the_report_local_maximum_passes_the_identity_layer_attributed_to_no_recording(cfg, raw):
    from m4d_fixtures import identity
    d = ingest(cfg, raw, {"nomis.pdf": nomis(f"0.011 in/s 0.022 in/s 0.033 in/s {MIC}")})
    t = identity(d)                                   # checks every invariant of the identity layer, never raises here
    [mx] = maxima(compare.build(d))
    link = next(lk for lk in t["recording_evidence_links"] if lk["evidence_key"] == mx["item_id"])
    assert (link["evidence_kind"], link["link_status"], link["recording_id"]) == ("derived_value", "recording_not_stated", None)
    assert "report-local" in link["link_basis"]


def test_the_same_report_with_a_recording_reference_keeps_the_recording_level_derivation(cfg, raw):
    d = ingest(cfg, raw, {"nomis.pdf": nomis(f"0.011 in/s 0.022 in/s 0.033 in/s {MIC}", head=NOMIS_REF)})
    [mx] = maxima(compare.build(d))
    assert mx["value_canonical_text"] == "0.033" and "REPORT-LOCAL" not in mx["quantity_qualifier_text"]


@pytest.mark.parametrize("ppv", [
    f"0.011 in/s 0.022 in/s N/A {MIC}",                       # incomplete
    f"0.011 in/s N/A 0.033 in/s {MIC}",                       # incomplete (middle)
    f"0.011 in/s 0.022 in/s {MIC}",                           # fewer values than the header names
    f"0.011 in/s -0.022 in/s 0.033 in/s {MIC}",               # negative
    f"0.011 in/s 0.022 mm/s 0.033 in/s {MIC}",                # unit-incompatible with the others
])
def test_an_incomplete_or_invalid_component_set_derives_no_report_local_maximum(cfg, raw, ppv):
    d = ingest(cfg, raw, {"nomis.pdf": nomis(ppv)})
    assert maxima(compare.build(d)) == []


def test_a_nomis_header_with_a_repeated_component_derives_nothing(cfg, raw):
    d = ingest(cfg, raw, {"nomis.pdf": nomis(f"0.011 in/s 0.022 in/s 0.033 in/s {MIC}",
                                            header="Radial Radial Vertical Air Overpressure")})
    assert maxima(compare.build(d)) == []


def test_a_peak_vector_sum_never_substitutes_the_maximum_component(cfg, raw):
    text = [*NOMIS_NO_REF, HEADER, f"Peak Particle Velocity: 0.011 in/s 0.022 in/s N/A {MIC}",
            "Peak Vector Sum: 0.040 in/s"]
    d = ingest(cfg, raw, {"nomis.pdf": make_pdf_bytes(pages=[text])})
    assert maxima(compare.build(d)) == []


def test_a_snapshot_computed_with_an_earlier_method_set_is_rebuilt_without_the_r4_derivation(cfg, raw):
    d = ingest(cfg, raw, {"nomis.pdf": nomis(f"0.011 in/s 0.022 in/s 0.033 in/s {MIC}")})
    assert maxima(compare.build(d, "cm4")) == []                              # cm4 never derived it
    assert [i["method_set"] for i in maxima(compare.build(d, "cm5"))] == ["cm5"]
    assert compare.method_set_sha256("cm5") != compare.method_set_sha256("cm4")


# ------------------------------------------------------------------ Instantel: printed geophone header (F-01)
def test_the_instantel_header_assertion_is_recorded_verbatim(tmp_path):
    ex = instantel(tmp_path, ["ISEE Triaxial Geophone Tran Vert Long USBM",
                              "Peak Particle Velocity 0.0500 in/s 0.0400 in/s 0.0300 in/s"])
    [h] = [a for a in ex.assertions if a.field_name == instantel_pdf.GEOPHONE_HEADER_FIELD]
    assert h.value_normalized == "Tran|Vert|Long" and "ISEE Triaxial Geophone" in h.value_original
    assert ex.extractor == "instantel_pdf-5"


def _instantel_report(sensor_check: bool, header="ISEE Triaxial Geophone Tran Vert Long USBM", ppv="0.0500 in/s 0.0400 in/s 0.0300 in/s"):
    rows = ["Event Report", "Waveform Trigger Source Long at January 1, 2026 12:00:00 Serial Number S1",
            "Trigger Level(s) Geo 0.0100 in/s Model Number Minimate Pro 4 10.75",
            "Sample Rate 1024 sps Geophone Calibration SE1, October 7, 2026 by Instantel",
            "Operator Op Event File Name S1_20260101.IDFW", header,
            f"Peak Particle Velocity {ppv} Velocity versus Frequency (Zero Crossing)",
            "Zero Crossing Frequency 7.1 Hz 7.8 Hz 16.3 Hz"]
    if sensor_check:
        rows += ["Sensor Check Passed Passed Passed"]
    return make_pdf_bytes(pages=[rows])


def test_a_report_without_sensor_check_rows_derives_the_maximum_from_the_printed_header(cfg, raw):
    d = ingest(cfg, raw, {"report.pdf": _instantel_report(sensor_check=False)})
    assert not [a for a in d["field_assertions"] if a["field_name"].startswith("sensor_check_result.")]
    [mx] = maxima(compare.build(d))
    assert mx["value_canonical_text"] == "0.05" and mx["method_set"] == "cm5"
    assert "printed geophone section header" in mx["quantity_qualifier_text"]
    assert mx["quantity_status"] == "derived_by_rule" and mx["unit_status"] == "documented"
    # the same data under the earlier method set derive nothing: that behaviour is preserved for old snapshots
    assert maxima(compare.build(d, "cm4")) == []


def test_sensor_check_stays_separate_quality_evidence(cfg, raw):
    d = ingest(cfg, raw, {"report.pdf": _instantel_report(sensor_check=True)})
    assert sorted(a["field_name"] for a in d["field_assertions"] if a["field_name"].startswith("sensor_check_result.")) \
        == ["sensor_check_result.Long", "sensor_check_result.Tran", "sensor_check_result.Vert"]
    [mx] = maxima(compare.build(d))
    # the Sensor Check rows and the printed header agree: the evidence description is exactly that of earlier snapshots
    assert "Sensor Check" in mx["quantity_qualifier_text"] and mx["method_set"] == "cm3"
    assert maxima(compare.build(d, "cm4"))[0]["quantity_qualifier_text"] == mx["quantity_qualifier_text"]


def test_a_header_that_contradicts_the_sensor_check_names_derives_nothing(cfg, raw):
    d = ingest(cfg, raw, {"report.pdf": _instantel_report(sensor_check=True)})
    for a in d["field_assertions"]:
        if a["field_name"] == "sensor_check_result.Long":
            a["field_name"] = "sensor_check_result.Radial"                          # tampered: different component named
    assert maxima(compare.build(d)) == []


def test_an_identical_repeated_header_is_one_component_set_a_contradictory_one_documents_nothing(cfg, raw):
    d = ingest(cfg, raw, {"report.pdf": _instantel_report(sensor_check=False)})
    header = next(a for a in d["field_assertions"] if a["field_name"] == instantel_pdf.GEOPHONE_HEADER_FIELD)
    d["field_assertions"].append({**header, "assertion_id": header["assertion_id"] + "x", "locator": "pdf:p1:x#2"})
    assert len(maxima(compare.build(d))) == 1                                    # identical repetition: harmless
    d["field_assertions"][-1]["value_normalized"] = "Tran|Vert|Radial"           # contradictory repetition
    assert maxima(compare.build(d)) == []


@pytest.mark.parametrize("header,ppv", [
    ("ISEE Triaxial Geophone Tran Vert USBM", "0.0500 in/s 0.0400 in/s 0.0300 in/s"),    # two names, three values
    ("ISEE Triaxial Geophone Tran Vert Long USBM", "0.0500 in/s 0.0400 in/s"),            # three names, two values
    ("ISEE Triaxial Geophone Tran Tran Long USBM", "0.0500 in/s 0.0400 in/s 0.0300 in/s"),  # a name twice
])
def test_an_unmappable_instantel_row_derives_no_maximum(cfg, raw, header, ppv):
    d = ingest(cfg, raw, {"report.pdf": _instantel_report(False, header, ppv)})
    assert maxima(compare.build(d)) == []