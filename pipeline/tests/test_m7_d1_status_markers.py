"""M7 D-1 (instantel_pdf-5): graphical status marks in the Sensor Check row, through REAL PDF text-layer extraction.

The genuine Instantel report prints ``Sensor Check <check> Passed <check> Passed <check> Passed``. ``instantel_pdf-4``
counted the glyphs as extra tokens and dropped the three results. The marks are formatting only when they are in the closed
list, directly before a status word and consistent with it; everything else stays discoverable as a verbatim row.
The fixture (``marked_pdf``) reproduces the mechanism with fictional content."""

from __future__ import annotations

import re

import pytest

from abc_pipeline import devstore, store
from abc_pipeline.extractors import EXTRACTORS, instantel_pdf
from abc_pipeline.ingest import run_ingest
from abc_pipeline.measurement import compare
from conftest import make_pdf_bytes, write_file
from m5_fixtures import Env
from marked_pdf import make_marked_pdf_bytes
from test_m7_r4_addendum import HEADER, PPV, TOP

CHECK, CROSS = "✔", "✘"


def report(*body: str) -> bytes:
    return make_marked_pdf_bytes([[*TOP, HEADER, PPV, *body]])


def extract(tmp_path, data: bytes):
    return instantel_pdf.extract(write_file(tmp_path / "r.pdf", data))


def sensor(ex) -> dict[str, str]:
    return {a.field_name: a.value_original for a in ex.assertions
            if a.field_name.startswith(("sensor_check_result.", "sensor_check_not_available."))}


def codes(ex) -> list[str]:
    return sorted(d["code"] for d in ex.diagnostics)


def verbatim(ex, field: str) -> list[str]:
    return [a.value_original for a in ex.assertions if a.field_name == field]


def test_the_version_is_incremented():
    assert instantel_pdf.VERSION == "instantel_pdf-5" and EXTRACTORS["instantel_event_report_pdf"][0] == "instantel_pdf-5"


# ------------------------------------------------------------------ the genuine layout
def test_the_text_layer_of_the_fixture_has_the_genuine_layout(tmp_path):
    path = write_file(tmp_path / "r.pdf", report(f"Sensor Check {CHECK} Passed {CHECK} Passed {CHECK} Passed"))
    assert f"Sensor Check {CHECK} Passed {CHECK} Passed {CHECK} Passed" in instantel_pdf.page_texts(path)[0].splitlines()


def test_the_genuine_check_mark_row_maps_tran_vert_long_passed_and_keeps_the_printed_row(tmp_path):
    row = f"{CHECK} Passed {CHECK} Passed {CHECK} Passed"
    ex = extract(tmp_path, report("Sensor Check " + row))
    assert sensor(ex) == {"sensor_check_result.Tran": "Passed", "sensor_check_result.Vert": "Passed",
                          "sensor_check_result.Long": "Passed"}
    assert ex.diagnostics == []                                                   # no PARTIAL_EXTRACTION cause
    assert verbatim(ex, instantel_pdf.DECORATED_ROW_FIELD) == [row]               # the row as printed, with its provenance
    [a] = [a for a in ex.assertions if a.field_name == instantel_pdf.DECORATED_ROW_FIELD]
    assert a.locator == "pdf:p1:Sensor Check"
    assert not verbatim(ex, "unassigned_row.sensor_check")


def test_the_three_original_assertions_keep_their_identity(tmp_path):
    """Same field, value and locator as instantel_pdf-2 gave for the same report (the rehearsal's D-1 evidence)."""
    ex = extract(tmp_path, report(f"Sensor Check {CHECK} Passed {CHECK} Passed {CHECK} Passed"))
    got = {(a.field_name, a.value_original, a.locator) for a in ex.assertions if a.field_name.startswith("sensor_check_result.")}
    assert got == {(f"sensor_check_result.{ch}", "Passed", "pdf:p1:Sensor Check") for ch in ("Tran", "Vert", "Long")}


# ------------------------------------------------------------------ mixed results, spacing
@pytest.mark.parametrize("row,expected", [
    (f"{CHECK} Passed {CROSS} Failed N/A", {"Tran": "Passed", "Vert": "Failed", "Long": None}),
    (f"N/A {CROSS} Failed {CHECK} Passed", {"Tran": None, "Vert": "Failed", "Long": "Passed"}),
    (f"{CHECK} Passed N/A {CROSS} Failed", {"Tran": "Passed", "Vert": None, "Long": "Failed"}),
    (f"{CROSS} Failed {CROSS} Failed {CROSS} Failed", {"Tran": "Failed", "Vert": "Failed", "Long": "Failed"}),
    ("N/A N/A N/A", {"Tran": None, "Vert": None, "Long": None}),
    (f"{CHECK}Passed {CROSS}Failed N/A", {"Tran": "Passed", "Vert": "Failed", "Long": None}),          # attached
    (f"{CHECK}  Passed   {CROSS}   Failed N/A", {"Tran": "Passed", "Vert": "Failed", "Long": None}),    # separated
    (f"Passed {CROSS} Failed {CHECK}Passed", {"Tran": "Passed", "Vert": "Failed", "Long": "Passed"}),     # partly decorated
])
def test_mixed_results_keep_their_channel_position(tmp_path, row, expected):
    ex = extract(tmp_path, report("Sensor Check " + row))
    for ch, result in expected.items():
        s = sensor(ex)
        assert s.get(f"sensor_check_result.{ch}") == result
        assert (f"sensor_check_not_available.{ch}" in s) == (result is None)
    assert ex.diagnostics == []


def test_a_row_without_marks_is_unchanged_and_adds_no_decorated_row(tmp_path):
    ex = extract(tmp_path, report("Sensor Check N/A Failed Passed"))
    assert sensor(ex) == {"sensor_check_not_available.Tran": "N/A", "sensor_check_result.Vert": "Failed",
                          "sensor_check_result.Long": "Passed"}
    assert not verbatim(ex, instantel_pdf.DECORATED_ROW_FIELD)


# ------------------------------------------------------------------ missing, additional, unknown content
@pytest.mark.parametrize("row", [
    f"{CHECK} Passed {CHECK} Passed",                                            # a status is missing
    f"{CHECK} Passed {CHECK} Passed {CHECK} Passed {CHECK} Passed",              # an additional status
    f"{CHECK} {CHECK} Passed Passed",                                            # a mark without a word
    f"{CHECK} {CHECK} Passed Passed Passed",                                     # two marks before one word
    f"{CHECK} Passed {CHECK} Passed {CHECK} Passed {CHECK}",                     # a trailing mark
    f"Passed {CHECK} Passed Passed {CHECK}",
    "★ Passed Passed Passed",                                               # a symbol that is not a status mark
    f"{CHECK} Passed ??? Passed Passed",                                         # unknown token between statuses
    f"{CHECK} Passed Passed Passed unknown",
    f"{CHECK}",
])
def test_unknown_missing_or_additional_content_is_kept_verbatim_and_maps_nothing(tmp_path, row):
    ex = extract(tmp_path, report("Sensor Check " + row))
    assert sensor(ex) == {}
    assert verbatim(ex, "unassigned_row.sensor_check") == [row]
    assert codes(ex) == ["SENSOR_CHECK_ROW_MALFORMED"]
    assert not verbatim(ex, instantel_pdf.DECORATED_ROW_FIELD)


@pytest.mark.parametrize("row", [
    f"{CHECK} Failed {CHECK} Passed {CHECK} Passed",                             # a check mark on a failed result
    f"{CHECK} Passed {CROSS} Passed {CHECK} Passed",                             # a cross on a passed result
    f"{CHECK} Passed {CHECK} Passed {CHECK} N/A",                                # a mark on an unavailable result
    f"{CROSS} N/A {CHECK} Passed {CHECK} Passed",
])
def test_a_mark_that_contradicts_its_status_word_is_never_trusted(tmp_path, row):
    ex = extract(tmp_path, report("Sensor Check " + row))
    assert sensor(ex) == {}
    assert verbatim(ex, "unassigned_row.sensor_check") == [row]
    assert codes(ex) == ["SENSOR_CHECK_MARKER_CONTRADICTORY"]


def test_the_positional_shift_of_ir4_03_does_not_return(tmp_path):
    """A mark never moves a result to another channel: two statuses plus decoration are still two statuses."""
    ex = extract(tmp_path, report(f"Sensor Check {CHECK} Passed {CROSS} Failed"))
    assert sensor(ex) == {} and codes(ex) == ["SENSOR_CHECK_ROW_MALFORMED"]
    ex = extract(tmp_path, report("Sensor Check N/A Failed Passed"))                      # IR4-03 itself
    assert sensor(ex)["sensor_check_not_available.Tran"] == "N/A" and sensor(ex)["sensor_check_result.Vert"] == "Failed"


def test_frequency_and_overswing_rows_are_not_normalised(tmp_path):
    """The genuine report prints no mark there: a mark in those rows stays unexplained evidence (verbatim, flagged)."""
    ex = extract(tmp_path, report("Frequency 7.4 Hz 7.2 Hz 7.3 Hz", "Overswing Ratio 4.3 4.5 4.4"))
    assert {a.field_name for a in ex.assertions if a.field_name.startswith("sensor_check_f")} == {
        f"sensor_check_frequency.{c}" for c in ("Tran", "Vert", "Long")}
    ex = extract(tmp_path, report(f"Frequency {CHECK} 7.4 Hz 7.2 Hz 7.3 Hz", f"Overswing Ratio {CHECK} 4.3 4.5 4.4"))
    assert not [a for a in ex.assertions if a.field_name.startswith(("sensor_check_frequency", "sensor_check_overswing"))]
    assert len(verbatim(ex, "unassigned_row.frequency")) == 1 and len(verbatim(ex, "unassigned_row.overswing_ratio")) == 1
    assert codes(ex) == ["SENSOR_CHECK_ROW_MALFORMED", "SENSOR_CHECK_ROW_MALFORMED"]


def test_marks_do_not_affect_the_ppv_row_or_the_header(tmp_path):
    ex = extract(tmp_path, report(f"Sensor Check {CHECK} Passed {CHECK} Passed {CHECK} Passed"))
    assert {m.channel_native: m.value for m in ex.measurements if m.metric == "ppv"} == {"Tran": 0.05, "Vert": 0.04, "Long": 0.03}


# ------------------------------------------------------------------ ingest path, versions and the extraction cache
def test_ingesting_the_genuine_layout_preserves_the_results_and_raises_no_partial_flag(tmp_path, cfg, raw):
    write_file(raw / "EV1" / "r.pdf", report(f"Sensor Check {CHECK} Passed {CHECK} Passed {CHECK} Passed"))
    run_ingest(cfg)
    d = store.load_current(cfg.output_dir)
    got = {a["field_name"]: (a["value_original"], a["parser_version"]) for a in d["field_assertions"]
           if a["field_name"].startswith("sensor_check_result.")}
    assert got == {f"sensor_check_result.{ch}": ("Passed", "instantel_pdf-5") for ch in ("Tran", "Vert", "Long")}
    assert not [f for f in d["review_flags"] if f["code"] == "PARTIAL_EXTRACTION"]
    [mx] = [i for i in compare.build(d)["measurement_characteristics"] if i["quantity_id"] == "max_component_ppv"]
    assert mx["value_canonical_text"] == "0.05"                                    # the derived maximum is unchanged


def _strict_instantel(monkeypatch):
    """The extractor as it was in instantel_pdf-4: no status mark is formatting."""
    strict = re.compile(r"\s*(?P<mark>(?!))?(?P<word>Passed|Failed|N/A)(?=\s|$)")

    current = EXTRACTORS["instantel_event_report_pdf"][1]

    def legacy(*args, **kwargs):
        saved = instantel_pdf.STATUS_SLOT
        instantel_pdf.STATUS_SLOT = strict
        try:
            ex, extra = current(*args, **kwargs)
            ex.extractor = "instantel_pdf-4"
            return ex, extra
        finally:
            instantel_pdf.STATUS_SLOT = saved
    return legacy


def test_a_changed_extractor_version_invalidates_the_cache_and_keeps_the_earlier_evidence(tmp_path, raw, monkeypatch):
    env = Env(tmp_path, raw)
    env.put("EV1/report.pdf", report(f"Sensor Check {CHECK} Passed {CHECK} Passed {CHECK} Passed"))
    real = EXTRACTORS["instantel_event_report_pdf"]
    monkeypatch.setitem(EXTRACTORS, "instantel_event_report_pdf", ("instantel_pdf-4", _strict_instantel(monkeypatch)))
    env.ingest()
    old = env.state()
    old_snapshot = devstore.inspect(env.dev)["snapshot_id"]
    assert not [a for a in old["field_assertions"] if a["field_name"].startswith("sensor_check_result.")]     # the D-1 state
    assert [a for a in old["field_assertions"] if a["field_name"] == "unassigned_row.sensor_check"]
    monkeypatch.setitem(EXTRACTORS, "instantel_event_report_pdf", real)
    out = env.ingest()                                                               # unchanged bytes, newer extractor
    new = env.state()
    assert {a["field_name"] for a in new["field_assertions"] if a["field_name"].startswith("sensor_check_result.")} == {
        f"sensor_check_result.{ch}" for ch in ("Tran", "Vert", "Long")}
    assert {a["parser_version"] for a in new["field_assertions"] if a["field_name"].startswith("sensor_check_result.")} == {
        "instantel_pdf-5"}
    # the evidence written under the earlier parser version stays in its snapshot, readable and unchanged
    before = devstore.inspect(env.dev, old_snapshot)
    assert before["snapshot_id"] == old_snapshot
    assert [a for a in before["tables"]["field_assertions"]
            if a["field_name"] == "unassigned_row.sensor_check" and a["parser_version"] == "instantel_pdf-4"]
    assert before["tables"]["field_assertions"] == old["field_assertions"]
    # every original measurement is the same in both
    assert [m for m in before["tables"]["deployment_measurements"]] == new["deployment_measurements"]
    published = devstore.inspect(env.dev)["snapshot_id"]
    assert published != old_snapshot and out is not None
    env.ingest()                                                                     # and then nothing is published
    assert devstore.inspect(env.dev)["snapshot_id"] == published
    assert env.state()["field_assertions"] == new["field_assertions"]


def test_plain_text_pdfs_of_earlier_fixtures_are_unaffected(tmp_path):
    """The earlier synthetic layout (no marks) gives exactly the earlier results."""
    ex = extract(tmp_path, make_pdf_bytes(pages=[[*TOP, HEADER, PPV, "Sensor Check Passed Passed Passed"]]))
    assert sensor(ex) == {f"sensor_check_result.{ch}": "Passed" for ch in ("Tran", "Vert", "Long")} and ex.diagnostics == []
