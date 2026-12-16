"""M5: NOMIS positional channel assignment and expected-versus-observed component schemes (synthetic documents only).

The REAL extractors are exercised (``nomis_pdf.extract``, ``instantel_csv.extract_full``, ``instantel_pdf.extract``) and
then the real ingestion, M4C comparison and M4E eligibility on top of their output."""

from __future__ import annotations

import pytest

from abc_pipeline import store
from abc_pipeline.errors import ExtractionError
from abc_pipeline.extractors import instantel_csv, instantel_pdf, nomis_pdf
from abc_pipeline.ingest import run_ingest
from abc_pipeline.measurement import compare
from conftest import make_pdf_bytes, write_file
from m4e_fixtures import run as run_m4e
from synthetic import Recording

HEADER = "Radial Transverse Vertical Air Overpressure"
HEAD = ["Nomis Seismographs", "Evento # 12", "Serial Number: 99001", "Samples Per Second: 2048"]
MIC = "101.1 dB(L) / 0.000555 psi"


def extract(tmp_path, ppv: str, header: str = HEADER, rows: tuple[str, ...] = ()):
    text = "\n".join(HEAD + [header, f"Peak Particle Velocity: {ppv}", *rows])
    return nomis_pdf.extract(tmp_path / "x.pdf", pages=[text])


def ppv(ex):
    return {m.channel_native: m.value for m in ex.measurements if m.metric == "ppv"}


def assertions(ex, prefix):
    return {a.field_name: a for a in ex.assertions if a.field_name.startswith(prefix)}


# ------------------------------------------------------------------------------ NOMIS positional assignment
@pytest.mark.parametrize("values,expected,missing", [
    ("N/A 0.022 in/s 0.033 in/s", {"Transverse": 0.022, "Vertical": 0.033}, "Radial"),         # first missing
    ("0.011 in/s N/A 0.033 in/s", {"Radial": 0.011, "Vertical": 0.033}, "Transverse"),         # middle missing
    ("0.011 in/s 0.022 in/s N/A", {"Radial": 0.011, "Transverse": 0.022}, "Vertical"),         # final missing
])
def test_missing_value_never_shifts_a_later_channel(tmp_path, values, expected, missing):
    ex = extract(tmp_path, f"{values} {MIC}")
    assert ppv(ex) == expected                                              # every number stays with ITS channel
    assert list(assertions(ex, "not_available.ppv.")) == [f"not_available.ppv.{missing}"]      # explicit, preserved
    a = assertions(ex, "not_available.ppv.")[f"not_available.ppv.{missing}"]
    assert (a.value_original, a.value_normalized, a.locator) == ("N/A", None, "pdf:p1:Peak Particle Velocity")
    assert ex.acquisition["component_scheme"] == "Radial|Transverse|Vertical"      # expected: the printed header
    assert ex.acquisition["components_observed"] == "|".join(c for c in ("Radial", "Transverse", "Vertical") if c != missing)
    assert any(missing in w for w in ex.warnings)
    ch = assertions(ex, "channel_names")["channel_names"]
    assert ch.value_original == HEADER and ch.value_normalized == "Radial|Transverse|Vertical|Air Overpressure"
    assert {m.channel_native: m.value for m in ex.measurements if m.metric == "peak_pressure"} == {"Air Overpressure": 0.000555}


def test_two_missing_values_and_all_missing(tmp_path):
    assert ppv(extract(tmp_path, f"N/A N/A 0.033 in/s {MIC}")) == {"Vertical": 0.033}
    ex = extract(tmp_path, f"N/A N/A N/A {MIC}")
    assert ppv(ex) == {} and len(assertions(ex, "not_available.ppv.")) == 3
    assert ex.acquisition["component_scheme"] == "Radial|Transverse|Vertical" and ex.acquisition["components_observed"] == ""


def test_complete_report_is_unchanged_and_has_no_extra_evidence(tmp_path):
    ex = extract(tmp_path, f"0.011 in/s 0.022 in/s 0.033 in/s {MIC}")
    assert ppv(ex) == {"Radial": 0.011, "Transverse": 0.022, "Vertical": 0.033}
    assert not assertions(ex, "not_available.") and not assertions(ex, "unassigned_row.")
    assert not [w for w in ex.warnings if "component" in w or "position" in w]
    assert ex.extractor == nomis_pdf.VERSION == "nomis_pdf-2"


def test_a_value_left_out_without_a_marker_is_not_assigned_to_any_channel(tmp_path):
    ex = extract(tmp_path, f"0.011 in/s 0.033 in/s {MIC}")                   # two values for three positions, no 'N/A'
    assert ppv(ex) == {}                                                      # unresolved: no guess which one is missing
    raw = assertions(ex, "unassigned_row.ppv")["unassigned_row.ppv"]
    assert raw.value_original == f"0.011 in/s 0.033 in/s {MIC}"               # the printed text is preserved
    assert any("positional channel assignment not established" in w for w in ex.warnings)
    assert {m.channel_native: m.value for m in ex.measurements if m.metric == "peak_pressure"} == {"Air Overpressure": 0.000555}
    with pytest.raises(ExtractionError, match="positional channel assignment not established"):
        extract(tmp_path, "0.011 in/s 0.033 in/s")                            # nothing usable at all: actionable failure


def test_geophone_only_rows_and_microphone_rows_keep_positions(tmp_path):
    ex = extract(tmp_path, f"0.011 in/s 0.022 in/s 0.033 in/s {MIC}", rows=(
        "Peak Displacement: N/A 0.0002 in 0.0003 in",                          # no microphone slot: geophone positions only
        "Frequency: 0 Hz 4.4 Hz 5.5 Hz 6 Hz"))
    by = {(m.channel_native, m.metric): m.value for m in ex.measurements}
    assert ("Radial", "peak_displacement") not in by and by[("Transverse", "peak_displacement")] == 0.0002
    assert by[("Vertical", "peak_displacement")] == 0.0003 and by[("Air Overpressure", "reported_frequency")] == 6.0
    assert "not_available.peak_displacement.Radial" in assertions(ex, "not_available.")


def test_unreadable_value_is_not_missing_and_not_invented(tmp_path):
    ex = extract(tmp_path, f"0.011 in/s 0.022 0.033 in/s {MIC}")             # the middle value has no unit
    assert ppv(ex) == {"Radial": 0.011, "Vertical": 0.033}
    assert assertions(ex, "unreadable.ppv.")["unreadable.ppv.Transverse"].value_original == "0.022"


def test_header_without_the_microphone_label_leaves_the_assignment_unresolved(tmp_path):
    with pytest.raises(ExtractionError, match="PDF_NO_PPV"):                  # nothing can be assigned: no usable measurement
        extract(tmp_path, f"0.011 in/s 0.022 in/s 0.033 in/s {MIC}", header="Radial Transverse Vertical Mic")


def test_header_of_a_geophone_only_report_is_taken_as_documented(tmp_path):
    ex = extract(tmp_path, "0.011 in/s N/A", header="Radial Transverse")
    assert ex.acquisition["component_scheme"] == "Radial|Transverse" and ppv(ex) == {"Radial": 0.011}


# ------------------------------------------------------------------------------ Instantel CSV
def csv(tmp_path, **kw):
    return instantel_csv.extract_full(write_file(tmp_path / "f.csv", Recording().csv_full(**kw)))[0]


def test_instantel_csv_scheme_comes_from_the_header_channels_not_the_ppv_keys(tmp_path):
    ex = csv(tmp_path, drop=("TranPPV",))
    assert ex.acquisition["component_scheme"] == "Tran|Vert|Long"             # expected: header 'Channel' entries
    assert ex.acquisition["components_observed"] == "Vert|Long"
    assert {m.channel_native for m in ex.measurements if m.metric == "ppv"} == {"Vert", "Long"}
    a = assertions(ex, "not_reported.ppv.")["not_reported.ppv.Tran"]
    assert (a.value_original, a.locator) == (None, "csv:header:TranPPV")
    assert any("without a PPV header key: Tran" in w for w in ex.warnings)
    assert ex.extractor == instantel_csv.FULL_VERSION == "instantel_csv_full_header-2"


def test_instantel_csv_unreadable_ppv_value_is_distinguished_from_absent(tmp_path):
    ex = csv(tmp_path, drop=("VertPPV",), extra=[("VertPPV", "n/a")])
    assert "unreadable.ppv.Vert" in assertions(ex, "unreadable.") and not assertions(ex, "not_reported.")
    assert ex.acquisition["component_scheme"] == "Tran|Vert|Long"             # expected: unchanged
    assert ex.acquisition["components_observed"] == "Tran|Long"               # observed means a readable value (as NOMIS)
    assert "Vert" not in {m.channel_native for m in ex.measurements if m.metric == "ppv"}


def test_instantel_csv_complete_report_unchanged(tmp_path):
    ex = csv(tmp_path)
    assert ex.acquisition["component_scheme"] == "Tran|Vert|Long" and not assertions(ex, "not_reported.")
    assert not ex.warnings


def test_instantel_csv_header_and_columns_disagreeing_leave_the_scheme_unestablished(tmp_path):
    rec = Recording()
    text = rec.csv_full().replace('"Channel","Long"', '"Channel","Radial"')
    ex, parsed = instantel_csv.extract_full(write_file(tmp_path / "d.csv", text))
    assert "component_scheme" not in ex.acquisition
    assert any("disagree" in w for w in ex.warnings)
    assert {m.channel_native for m in ex.measurements if m.metric == "ppv"} == {"Tran", "Vert", "Long"}   # values untouched
    assert parsed.columns == ["Tran", "Vert", "Long", "MicL"]


# ------------------------------------------------------------------------------ Instantel PDF (already header based)
def test_instantel_pdf_scheme_is_the_printed_geophone_header_even_with_a_row_value_missing(tmp_path):
    def pdf(ppv_row, zcf_row):
        return write_file(tmp_path / "x.pdf", make_pdf_bytes(pages=[[
            "Event Report", "Waveform Trigger Source Long at January 1, 2026 12:00:00 Serial Number S1",
            "ISEE Triaxial Geophone Tran Vert Long USBM", ppv_row, zcf_row]]))
    ex = instantel_pdf.extract(pdf("Peak Particle Velocity 0.0500 in/s 0.0400 in/s 0.0300 in/s",
                                   "Zero Crossing Frequency 7.1 Hz 16.3 Hz"))
    assert ex.acquisition["component_scheme"] == "Tran|Vert|Long"            # printed header; never the values
    assert {m.channel_native: m.value for m in ex.measurements if m.metric == "ppv"} == {"Tran": 0.05, "Vert": 0.04, "Long": 0.03}
    assert not [m for m in ex.measurements if m.metric == "zero_crossing_frequency"]       # two values, three positions: none assigned
    assert any("expected 3 values, found 2" in w for w in ex.warnings)
    # M7 R4 (F-07): a short PPV row is still never shifted onto channels, but it no longer discards the report: the row is
    # kept verbatim as an unassigned assertion, no measurement is created and the problem is a structured diagnostic
    short = instantel_pdf.extract(pdf("Peak Particle Velocity 0.0500 in/s 0.0300 in/s", "Zero Crossing Frequency 7.1 Hz"))
    assert not [m for m in short.measurements if m.metric == "ppv"]
    assert [a.value_original for a in short.assertions if a.field_name == instantel_pdf.UNASSIGNED_PPV_FIELD] == \
        ["0.0500 in/s 0.0300 in/s"]
    assert [d["code"] for d in short.diagnostics] == ["PPV_ROW_INCOMPLETE"]


# ------------------------------------------------------------------------------ end to end: M4C and M4E downstream
def ingest(cfg, raw, files):
    for name, data in files.items():
        write_file(raw / "EV1" / name, data)
    run_ingest(cfg)
    return store.load_current(cfg.output_dir)


def nomis_doc(values: str) -> bytes:
    return make_pdf_bytes(pages=[HEAD + [HEADER, f"Peak Particle Velocity: {values} {MIC}"]])


def test_incomplete_nomis_report_end_to_end_keeps_labels_and_blocks_the_maximum_and_eligibility(cfg, raw):
    d = ingest(cfg, raw, {"nomis.pdf": nomis_doc("0.011 in/s N/A 0.033 in/s")})
    assert d["deployments"][0]["component_scheme"] == "Radial|Transverse|Vertical"
    labelled = {m["channel_native"]: m["value"] for m in d["deployment_measurements"] if m["metric"] == "ppv"}
    assert labelled == {"Radial": 0.011, "Vertical": 0.033}                      # 0.033 is NOT labelled Transverse
    assert any(a["field_name"] == "not_available.ppv.Transverse" for a in d["field_assertions"])
    t = compare.build(d)
    assert [i for i in t["measurement_characteristics"] if i["quantity_id"] == "max_component_ppv"] == []   # cm3 protection kept
    r = run_m4e(d)
    primary = [x for x in r["eligibility_results"] if x["rule_id"] == "primary_event_receiver_ppv"]
    assert primary and all(x["status"] != "eligible" for x in primary)
    codes = {z["reason_code"] for z in r["eligibility_reasons"] if z["result_id"] in {x["result_id"] for x in primary}}
    assert "component_set_incomplete_or_ambiguous" in codes


def test_complete_nomis_report_still_derives_the_maximum_and_is_unchanged(cfg, raw):
    d = ingest(cfg, raw, {"nomis.pdf": nomis_doc("0.011 in/s 0.022 in/s 0.033 in/s")})
    t = compare.build(d)
    [mx] = [i for i in t["measurement_characteristics"] if i["quantity_id"] == "max_component_ppv"]
    assert mx["value_canonical_text"] == "0.033"
    assert not [a for a in d["field_assertions"] if a["field_name"].startswith(("not_available.", "unreadable."))]
