"""Unit tests: classification, extractors, fingerprints, units (synthetic data only)."""

import numpy as np
import pytest

from abc_pipeline import units, waveforms
from abc_pipeline.classify import classify
from abc_pipeline.errors import ExtractionError
from abc_pipeline.extractors import instantel_csv, instantel_pdf
from abc_pipeline.extractors.common import decimals, parse_english_datetime, stem_timestamp

from conftest import make_pdf_bytes, make_zip_bytes, write_file
from synthetic import Recording


# ----------------------------- units --------------------------------------------------------
def test_unit_standardisation_documents_every_conversion():
    assert units.standardize(0.0701, "in/s") == (0.0701, "in/s", "none (identity)")
    v, u, note = units.standardize(25.4, "mm/s")
    assert (round(v, 12), u) == (1.0, "in/s") and "25.4" in note
    v, u, note = units.standardize(1000.0, "f")
    assert (round(v, 6), u) == (304.8, "m") and "0.3048" in note
    assert units.standardize(2048.0, "sps")[1] == "Hz" and units.standardize(0.25, "sec")[1] == "s"
    assert units.standardize(0.016, "g")[1] == "g"                         # preserved, no project standard
    assert units.standardize(1.0, "furlongs") == (None, None, "unit 'furlongs' not recognised; value preserved, not standardised")
    assert units.standardize(None, "in/s")[0] is None


def test_decimals_and_date_helpers():
    assert (decimals("0.0960"), decimals("2048"), decimals("2.5E-05"), decimals("0.00290")) == (4, 0, 1, 5)
    assert parse_english_datetime("March 5, 2027 14:41:03").isoformat() == "2027-03-05T14:41:03"
    assert parse_english_datetime("October 7, 2026 by Instantel").date().isoformat() == "2026-10-07"
    assert parse_english_datetime("garbage") is None
    assert stem_timestamp("TST0001_20270305154103").isoformat() == "2027-03-05T15:41:03"
    assert stem_timestamp("nostamp") is None


# ----------------------------- fingerprint ---------------------------------------------------
def test_fingerprint_is_numerical_identity():
    a = np.array([[0.1, -0.0], [0.2, 0.3]])
    assert waveforms.fingerprint(a) == waveforms.fingerprint(np.array([[0.1, 0.0], [0.2, 0.3]]))   # -0.0 == 0.0
    assert waveforms.fingerprint(a) != waveforms.fingerprint(a.T.copy())                           # shape/order matter
    assert waveforms.fingerprint(a) != waveforms.fingerprint(a + 1e-9)


# ----------------------------- classification (by content, not by name) ----------------------------
def test_classification_uses_content_not_file_names(tmp_path):
    rec = Recording()
    cases = {
        "full.pdf": (rec.csv_full(), "instantel_csv_full_header"),         # PDF name, CSV content
        "stripped.docx": (rec.csv_stripped(), "instantel_csv_stripped"),
        "report.csv": (rec.pdf(), "instantel_event_report_pdf"),
        "x.dat": (make_pdf_bytes("hello"), "pdf_other"),
        "y.bin": (make_zip_bytes("xl/workbook.xml", "<x/>"), "spreadsheet_xlsx"),
        "z.bin": (make_zip_bytes("word/document.xml", "<x/>"), "word_docx"),
        "w.bin": (make_zip_bytes("other.xml", "<x/>"), "zip_other"),
        "notes.txt": ("just some notes\nnot data\n", "text_other"),
        "other.csv": ("a,b\n1,2\n", "csv_other"),                          # numeric table but not Instantel channels
    }
    for name, (content, expected) in cases.items():
        assert classify(write_file(tmp_path / name, content)).doc_type == expected, name


def test_nomis_and_blast_report_signatures_are_recognised_and_have_extractors(tmp_path):
    assert classify(write_file(tmp_path / "a", make_pdf_bytes(pages=[["Nomis Seismographs", "Evento 1"]]))).doc_type == "nomis_event_report_pdf"
    assert classify(write_file(tmp_path / "b", make_pdf_bytes(pages=[["REPORTE DE VOLADURA", "x"]]))).doc_type == "blast_report_pdf"
    from abc_pipeline.extractors import EXTRACTORS
    assert "nomis_event_report_pdf" in EXTRACTORS and "blast_report_pdf" in EXTRACTORS   # Milestone 3


# ----------------------------- Instantel PDF ---------------------------------------------------------
def test_instantel_pdf_extraction_values_units_and_provenance(tmp_path):
    rec = Recording()
    p = write_file(tmp_path / "r.pdf", rec.pdf())
    ex = instantel_pdf.extract(p)
    assert ex.instrument == {"vendor": "instantel", "serial": "TEST001", "version_text": "Minimate Pro 4 10.75"}
    assert ex.recording_ref == "TEST001_20260101120000"
    acq = ex.acquisition
    assert (acq["sample_rate_hz"], acq["pretrigger_s"], acq["record_time_s"]) == (100.0, 0.5, 2.0)
    assert acq["component_scheme"] == "Tran|Vert|Long" and acq["calibration_date"] == "2026-10-07"
    assert acq["trigger_level_geo_in_s"] == 0.01 and acq["trigger_level_mic_psi"] == 0.0029
    by = {(m.channel_native, m.metric): m for m in ex.measurements}
    assert by[("Tran", "ppv")].value == 0.0701 and by[("Tran", "ppv")].unit == "in/s" and by[("Tran", "ppv")].decimals == 4
    assert by[("Long", "ppv")].value == 0.0583
    assert by[("VectorSum", "vector_sum")].unit == "in/s"
    assert by[("MicL", "peak_pressure")].unit == "psi" and by[("MicL", "dominant_frequency")].value == 3.9
    assert all(m.locator.startswith("pdf:p") for m in ex.measurements)
    a = {x.field_name: x for x in ex.assertions}
    assert a["instrument_event_datetime"].value_normalized == "2026-01-01T12:00:00"
    assert a["gps_distance"].value_original == "0.0 f" and a["gps_distance"].unit_original == "f"
    assert ex.warnings == []


def test_instantel_pdf_missing_fields_become_warnings_not_guesses(tmp_path):
    rec = Recording()
    pdf = make_pdf_bytes(pages=[["Event Report", "Waveform Trigger Source Long at January 1, 2026 12:00:00 Serial Number S1",
                                 "ISEE Triaxial Geophone Tran Vert Long USBM",
                                 "Peak Particle Velocity 0.0500 in/s 0.0400 in/s 0.0300 in/s"]])
    ex = instantel_pdf.extract(write_file(tmp_path / "x.pdf", pdf))
    assert "sample_rate_hz" not in ex.acquisition and "calibration_date" not in ex.acquisition
    assert any("sample rate" in w for w in ex.warnings) and any("event file name" in w for w in ex.warnings)
    assert ex.recording_ref is None
    assert {(m.channel_native, m.metric) for m in ex.measurements} == {("Tran", "ppv"), ("Vert", "ppv"), ("Long", "ppv")}


def test_instantel_pdf_without_serial_or_ppv_is_a_parse_failure(tmp_path):
    with pytest.raises(ExtractionError, match="PDF_NO_SERIAL"):
        instantel_pdf.extract(write_file(tmp_path / "a.pdf", make_pdf_bytes(pages=[["Event Report", "nothing useful"]])))
    with pytest.raises(ExtractionError, match="PDF_NO_PPV"):
        instantel_pdf.extract(write_file(tmp_path / "b.pdf", make_pdf_bytes(pages=[[
            "Waveform Trigger Source Long at January 1, 2026 12:00:00 Serial Number S1",
            "ISEE Triaxial Geophone Tran Vert Long"]])))


# ----------------------------- Instantel CSV ------------------------------------------------------------
def test_full_header_csv_extraction(tmp_path):
    rec = Recording()
    ex, parsed = instantel_csv.extract_full(write_file(tmp_path / "f.csv", rec.csv_full()))
    assert ex.instrument["serial"] == "TEST001" and ex.recording_ref == "TEST001_20260101120000"
    assert ex.acquisition["sample_rate_hz"] == 100.0 and ex.acquisition["component_scheme"] == "Tran|Vert|Long"
    assert parsed.columns == ["Tran", "Vert", "Long", "MicL"] and parsed.samples.shape == (250, 4)
    assert parsed.decimals == [4, 4, 4, 5]
    roles = ex.waveform["channel_roles"]
    assert roles["Tran"] == {"role": "velocity", "unit": "in/s", "basis": "header key TranPPV"}
    assert roles["MicL"]["role"] == "pressure" and roles["MicL"]["unit"] == "psi"
    assert ex.waveform["units_original"] == "in/s and psi" and ex.waveform["expected_n_samples"] == 250
    names = {x.field_name for x in ex.assertions}
    assert {"event_file_name_datetime", "instrument_event_datetime", "gps_distance"} <= names


def test_stripped_csv_carries_no_metadata_and_same_fingerprint_as_full(tmp_path):
    rec = Recording()
    ex_s, ps = instantel_csv.extract_stripped(write_file(tmp_path / "s.csv", rec.csv_stripped()))
    ex_f, pf = instantel_csv.extract_full(write_file(tmp_path / "f.csv", rec.csv_full()))
    assert ex_s.instrument is None and ex_s.acquisition == {} and ex_s.measurements == []
    assert ex_s.waveform["units_original"] is None and ex_s.waveform["channel_roles"] == {}
    assert ex_s.waveform["fingerprint"] == ex_f.waveform["fingerprint"]      # same recording, different export


def test_two_column_stripped_csv_is_not_mistaken_for_a_header(tmp_path):
    p = write_file(tmp_path / "t.csv", "Tran,Vert\n0.1,0.2\n0.3,0.4\n")
    assert classify(p).doc_type == "instantel_csv_stripped"
    ex, parsed = instantel_csv.extract_stripped(p)
    assert parsed.samples.shape == (2, 2) and parsed.header == []


def test_trailing_blank_lines_are_harmless(tmp_path):
    ex, parsed = instantel_csv.extract_stripped(write_file(tmp_path / "s.csv", Recording().csv_stripped(trailing_blank=True)))
    assert parsed.samples.shape[0] == 250


def test_invalid_and_truncated_waveform_files_fail_explicitly(tmp_path):
    good = Recording().csv_stripped().splitlines()
    cases = {
        "cut mid-row": "\r\n".join(good[:100]) + "\r\n0.0100,0.02",                     # last row truncated
        "bad token": "\r\n".join(good[:10]) + "\r\n0.01,abc,0.02,0.0\r\n" + "\r\n".join(good[10:20]),
        "nan": "\r\n".join(good[:10]) + "\r\n0.01,nan,0.02,0.0\r\n",
        "no samples": "Tran,Vert,Long,MicL\r\n",
    }
    for label, text in cases.items():
        with pytest.raises(ExtractionError):
            instantel_csv.extract_stripped(write_file(tmp_path / f"{label}.csv", text))


def test_full_header_shorter_than_its_own_header_implies_is_truncated(tmp_path):
    rec = Recording()
    lines = rec.csv_full().splitlines()
    cut = "\r\n".join(lines[:-20]) + "\r\n"                                          # whole rows missing at the end
    with pytest.raises(ExtractionError, match="WAVEFORM_TRUNCATED"):
        instantel_csv.extract_full(write_file(tmp_path / "c.csv", cut))


def test_full_header_without_serial_fails(tmp_path):
    with pytest.raises(ExtractionError, match="CSV_NO_SERIAL"):
        instantel_csv.extract_full(write_file(tmp_path / "n.csv", Recording().csv_full(drop=("SerialNumber",))))


def test_raw_samples_preserved_exactly(tmp_path):
    rec = Recording()
    _, parsed = instantel_csv.extract_stripped(write_file(tmp_path / "s.csv", rec.csv_stripped()))
    assert np.array_equal(parsed.samples, rec.samples())                                # no scaling/filtering/baseline
    rel = waveforms.store_waveform(tmp_path, parsed.columns, parsed.samples, waveforms.fingerprint(parsed.samples))
    cols, back = waveforms.read_samples(tmp_path, rel)
    assert cols == parsed.columns and np.array_equal(back, parsed.samples)
