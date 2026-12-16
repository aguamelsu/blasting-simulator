"""M7 R4 - partial Instantel extraction (F-07): a recognisable report whose PPV row is malformed or incomplete keeps its
identity and acquisition metadata and every readable raw value with its locator; it creates no measurement, no
maximum and no qualified value, and it is explicit about what is missing. A report with no PPV row at all is still
unreadable. Synthetic only."""

from __future__ import annotations

import pytest

from abc_pipeline import store
from abc_pipeline.errors import ExtractionError
from abc_pipeline.extractors import instantel_pdf
from abc_pipeline.ingest import run_ingest
from abc_pipeline.measurement import compare
from conftest import make_pdf_bytes, write_file

HEAD = ["Event Report", "Waveform Trigger Source Long at January 1, 2026 12:00:00 Serial Number S1",
        "Trigger Level(s) Geo 0.0100 in/s Model Number Minimate Pro 4 10.75",
        "Sample Rate 1024 sps Geophone Calibration SE1, October 7, 2026 by Instantel",
        "Operator Op Event File Name S1_20260101.IDFW", "ISEE Triaxial Geophone Tran Vert Long USBM"]


def pdf(ppv: str | None, *extra: str) -> bytes:
    rows = list(HEAD)
    if ppv is not None:
        rows.append(f"Peak Particle Velocity {ppv} Velocity versus Frequency (Zero Crossing)")
    return make_pdf_bytes(pages=[rows + list(extra)])


def extract(tmp_path, ppv, *extra):
    return instantel_pdf.extract(write_file(tmp_path / "x.pdf", pdf(ppv, *extra)))


def raw(ex):
    return {a.field_name: a for a in ex.assertions if a.field_name.startswith(("reported_unverified.", "unassigned_row."))}


def ppv_measurements(ex):
    return [m for m in ex.measurements if m.metric == "ppv"]


@pytest.mark.parametrize("row, codes, kept", [
    ("0.0500 0.0400 0.0300", ["PPV_UNIT_MISSING"] * 3, {"Tran": "0.0500", "Vert": "0.0400", "Long": "0.0300"}),
    ("0.0500 in/s 0.0400 0.0300 in/s", ["PPV_UNIT_MISSING"], {"Tran": "0.0500 in/s", "Vert": "0.0400", "Long": "0.0300 in/s"}),
    ("0.0500 zz 0.0400 zz 0.0300 zz", ["PPV_UNIT_UNRECOGNISED"] * 3, {"Tran": "0.0500 zz", "Vert": "0.0400 zz", "Long": "0.0300 zz"}),
])
def test_missing_or_unknown_units_keep_every_raw_value_and_create_no_measurement(tmp_path, row, codes, kept):
    ex = extract(tmp_path, row)
    assert ppv_measurements(ex) == []                                           # nothing is canonical, nothing assumed
    got = raw(ex)
    for channel, text in kept.items():
        a = got[instantel_pdf.UNVERIFIED_PPV_FIELD + channel]
        assert a.value_original == text and a.locator == "pdf:p1:Peak Particle Velocity"
    assert sorted(d["code"] for d in ex.diagnostics) == sorted(codes)
    assert ex.recording_ref and ex.instrument and ex.acquisition["sample_rate_hz"] == 1024.0     # identity kept
    assert ex.acquisition["component_scheme"] == "Tran|Vert|Long"


def test_unknown_units_are_stated_as_unit_unrecognised_not_converted(tmp_path):
    ex = extract(tmp_path, "0.0500 zz 0.0400 zz 0.0300 zz")
    a = raw(ex)[instantel_pdf.UNVERIFIED_PPV_FIELD + "Tran"]
    assert a.unit_original == "zz" and a.value_normalized == "0.0500"


@pytest.mark.parametrize("row, code", [
    ("0.0500 in/s 0.0400 in/s", "PPV_ROW_INCOMPLETE"),               # a short row is never shifted onto channels
    ("N/A N/A N/A", "PPV_ROW_UNREADABLE"),
    ("abc def ghi", "PPV_ROW_UNREADABLE"),
])
def test_a_partial_row_is_kept_verbatim_and_assigned_to_no_channel(tmp_path, row, code):
    ex = extract(tmp_path, row)
    assert ppv_measurements(ex) == []
    assert [d["code"] for d in ex.diagnostics] == [code]
    assert raw(ex)["unassigned_row.ppv"].value_original.startswith(row.split()[0])
    assert not [a for a in ex.assertions if a.field_name.startswith("reported_unverified.")]


def test_a_malformed_numeric_field_is_kept_as_text_not_repaired(tmp_path):
    ex = extract(tmp_path, "0.05.0 in/s 0.0400 in/s 0.0300 in/s")
    assert ppv_measurements(ex) == [] or all(m.channel_native != "Tran" for m in ppv_measurements(ex))
    assert ex.diagnostics, "the row is not complete evidence"


def test_a_report_with_no_ppv_row_at_all_is_unreadable(tmp_path):
    with pytest.raises(ExtractionError, match="PDF_NO_PPV"):
        extract(tmp_path, None)


def test_a_complete_row_is_unchanged(tmp_path):
    ex = extract(tmp_path, "0.0500 in/s 0.0400 in/s 0.0300 in/s")
    assert {m.channel_native: m.value for m in ppv_measurements(ex)} == {"Tran": 0.05, "Vert": 0.04, "Long": 0.03}
    assert ex.diagnostics == [] and not raw(ex)


# ------------------------------------------------------------------ the pipeline
def ingest(cfg, raw_dir, data: bytes):
    write_file(raw_dir / "EV1" / "report.pdf", data)
    run_ingest(cfg)
    return store.load_current(cfg.output_dir)


def flags(cfg, code="PARTIAL_EXTRACTION"):
    """Subjects (source ids) of the open flags of one code."""
    return {f["subject"] for f in store.load_current(cfg.output_dir)["review_flags"]
            if f["status"] == "open" and f["code"] == code}


def test_the_pipeline_keeps_the_report_flags_it_and_derives_nothing(cfg, raw):
    d = ingest(cfg, raw, pdf("0.0500 0.0400 0.0300"))
    assert [s["doc_type"] for s in d["source_registry"]] == ["instantel_event_report_pdf"]
    assert d["deployments"] and d["deployment_measurements"] == []                # identity kept, no measurement
    assert len(flags(cfg)) == 1                                                    # one partial document, named by its source
    assert not [f for f in store.load_current(cfg.output_dir)["review_flags"] if f["code"] == "EXTRACTION_FAILED"]
    t = compare.build(d)
    assert [i for i in t["measurement_characteristics"] if i["quantity_id"] in ("component_ppv", "max_component_ppv")] == []
    names = {a["field_name"] for a in d["field_assertions"]}
    assert {"reported_unverified.ppv.Tran", "geophone_channel_header", "serial_number"} <= names


def test_correcting_the_report_replaces_the_partial_evidence_incrementally(cfg, raw):
    ingest(cfg, raw, pdf("0.0500 0.0400 0.0300"))
    [old] = flags(cfg)
    d = ingest(cfg, raw, pdf("0.0500 in/s 0.0400 in/s 0.0300 in/s"))
    assert len([m for m in d["deployment_measurements"] if m["metric"] == "ppv"]) == 3
    current = {p["source_id"] for p in d["source_paths"] if p["path_status"] == "present"}
    assert old not in current and flags(cfg) <= {old}          # the flag belongs to the superseded content only
    assert not flags(cfg) & current                            # the complete version carries none
    t = compare.build(d)
    assert [i["value_canonical_text"] for i in t["measurement_characteristics"]
            if i["quantity_id"] == "max_component_ppv"] == ["0.05"]
