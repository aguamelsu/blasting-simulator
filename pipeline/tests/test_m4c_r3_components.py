"""M4C R3 - expected component completeness from source evidence independent of PPV availability.

End-to-end where possible: synthetic raw trees in tmp_path -> the real extractors and run_ingest -> load_current ->
measurement.compare. All values are synthetic.
"""

from __future__ import annotations

import json

from abc_pipeline import store
from abc_pipeline.extractors import nomis_pdf
from abc_pipeline.ingest import run_ingest
from abc_pipeline.measurement import compare
from conftest import make_pdf_bytes, write_file
from governance_fixtures import _src
from m4c_fixtures import S_CSV, build, channel_header, reported, sensor_check
from synthetic import Recording

NOMIS_HEAD = ["Nomis Seismographs", "Evento # 12", "Event Date And Time: 05-mar.-2027 02:41:25 p. m. (15 seconds)",
              "Serial Number: 99001", "Samples Per Second: 2048"]
REVIEWER_TEXT = ["Nomis Seismographs", "Evento # 12", "Serial Number: 99001",
                 "Radial Transverse Vertical Air Overpressure",
                 "Peak Particle Velocity: 0.011 in/s 0.022 in/s N/A 101.1 dB(L) / 0.000555 psi"]


def ingest(cfg, raw, files: dict[str, bytes | str]):
    for name, data in files.items():
        write_file(raw / "EV1" / name, data)
    run_ingest(cfg)
    return store.load_current(cfg.output_dir)


def nomis(header: str, ppv: str) -> bytes:
    return make_pdf_bytes(pages=[NOMIS_HEAD + [header, f"Peak Particle Velocity: {ppv}"]])


def maxima(t, **kw):
    return [i for i in t["measurement_characteristics"] if i["quantity_id"] == "max_component_ppv"
            and all(i[k] == v for k, v in kw.items())]


def ppv_items(t, dep_prefix):
    return [i for i in t["measurement_characteristics"] if i["item_kind"] == "measurement"
            and i["quantity_id"] == "component_ppv" and i["deployment_id"].startswith(dep_prefix)]


# ------------------------------------------------------------------ NOMIS
def test_reviewer_nomis_example_scheme_is_the_documented_header_not_the_available_values(tmp_path):
    """M5 (nomis_pdf-2): the expected scheme is the printed header; the missing component is explicit, not dropped."""
    ex = nomis_pdf.extract(tmp_path / "x.pdf", pages=["\n".join(REVIEWER_TEXT)])
    assert ex.acquisition["component_scheme"] == "Radial|Transverse|Vertical"       # expected (documented)
    assert ex.acquisition["components_observed"] == "Radial|Transverse"             # observed, kept apart
    assert {(m.channel_native, m.value) for m in ex.measurements if m.metric == "ppv"} == {("Radial", 0.011),
                                                                                  ("Transverse", 0.022)}
    assert [a.field_name for a in ex.assertions if a.field_name.startswith("not_available.ppv.")] == \
        ["not_available.ppv.Vertical"]


def test_reviewer_nomis_example_end_to_end_derives_no_maximum(cfg, raw):
    d = ingest(cfg, raw, {"nomis.pdf": make_pdf_bytes(pages=[REVIEWER_TEXT])})
    assert d["deployments"][0]["component_scheme"] == "Radial|Transverse|Vertical"     # documented, not value-derived
    t = compare.build(d)
    assert maxima(t) == []
    items = ppv_items(t, "EV1__nomis")
    assert sorted(i["channel_native"] for i in items) == ["Radial", "Transverse"]     # originals kept
    assert sorted(i["value_text"] for i in items) == ["0.011", "0.022"]
    for i in items:
        assert i["quantity_status"] == "undocumented"
        assert "Radial|Transverse|Vertical" in i["quantity_qualifier_text"]
    assert len(d["deployment_measurements"]) == len([i for i in t["measurement_characteristics"]
                                                     if i["item_kind"] == "measurement"])


def test_nomis_missing_middle_component_keeps_positions_and_no_conclusion_is_drawn(cfg, raw):
    d = ingest(cfg, raw, {"nomis.pdf": nomis("Radial Transverse Vertical Air Overpressure",
                                            "0.011 in/s N/A 0.033 in/s 101.1 dB(L) / 0.000555 psi")})
    labelled = {(m["channel_native"], m["value"]) for m in d["deployment_measurements"] if m["metric"] == "ppv"}
    assert labelled == {("Radial", 0.011), ("Vertical", 0.033)}          # M5: 0.033 is in the Vertical position
    t = compare.build(d)
    assert maxima(t) == []
    assert all(i["quantity_status"] == "undocumented" for i in t["measurement_characteristics"]
               if i["item_kind"] == "measurement" and i["deployment_id"].startswith("EV1__nomis"))


def test_complete_nomis_report_derives_the_maximum(cfg, raw):
    d = ingest(cfg, raw, {"nomis.pdf": nomis("Radial Transverse Vertical Air Overpressure",
                                            "0.011 in/s 0.022 in/s 0.033 in/s 101.1 dB(L) / 0.000555 psi")})
    t = compare.build(d)
    [mx] = maxima(t)
    assert mx["value_canonical_text"] == "0.033" and "printed NOMIS channel header line" in mx["quantity_qualifier_text"]
    assert all(i["quantity_status"] == "defined_by_source_label" for i in ppv_items(t, "EV1__nomis"))


def test_documented_two_component_nomis_instrument(cfg, raw):
    d = ingest(cfg, raw, {"nomis.pdf": nomis("Radial Transverse Air Overpressure",
                                            "0.011 in/s 0.022 in/s 101.1 dB(L) / 0.000555 psi")})
    [mx] = maxima(compare.build(d))
    assert mx["value_canonical_text"] == "0.022" and "Radial|Transverse" in mx["quantity_qualifier_text"]


# ------------------------------------------------------------------ Instantel
def test_instantel_csv_with_expected_channel_but_absent_ppv_metadata(cfg, raw):
    d = ingest(cfg, raw, {"full.csv": Recording().csv_full(drop=("LongPPV",))})
    assert d["deployments"][0]["component_scheme"] == "Tran|Vert|Long"       # documented by header + columns (M5)
    assert any(a["field_name"] == "not_reported.ppv.Long" for a in d["field_assertions"])
    t = compare.build(d)
    assert maxima(t) == []
    assert sorted(i["channel_native"] for i in ppv_items(t, "EV1__instantel")
                  if i["evidence_role"] == "instrument_report") == ["Tran", "Vert"]     # originals kept


def test_complete_instantel_triaxial_report_and_export(cfg, raw):
    rec = Recording()
    d = ingest(cfg, raw, {"report.pdf": rec.pdf(), "full.csv": rec.csv_full()})
    t = compare.build(d)
    docs = {s["source_id"]: s["doc_type"] for s in d["source_registry"]}
    got = {docs[m["source_id"]]: m for m in maxima(t)}
    assert set(got) == {"instantel_event_report_pdf", "instantel_csv_full_header"}
    assert "Sensor Check" in got["instantel_event_report_pdf"]["quantity_qualifier_text"]       # unchanged by M7 R4
    assert "waveform file" in got["instantel_csv_full_header"]["quantity_qualifier_text"]
    assert all(len(json.loads(m["derived_from_json"])) == 3 for m in got.values())


# ------------------------------------------------------------------ dataset-level cases
def _csv_waveform(d, channels):
    w = dict(d["waveform_registry"][0], waveform_id=d["waveform_registry"][0]["waveform_id"] + "c", source_id=S_CSV,
             channel_names=channels, duplicate_source_ids=None)
    d["waveform_registry"].append(w)


def triax(**kw):
    return [reported(c, "ppv", v, "in/s", **kw) for c, v in (("Tran", "0.125"), ("Vert", "0.250"), ("Long", "0.050"))]


def test_conflicting_source_specific_component_schemes():
    d = build(measurements=triax() + triax(src=S_CSV))
    _csv_waveform(d, "Tran|Vert|Long|MicL")
    assert len(maxima(compare.build(d))) == 2                                     # agreeing evidence
    d = build(measurements=triax() + triax(src=S_CSV))
    _csv_waveform(d, "Tran|Vert|MicL")                                            # the export documents two
    assert maxima(compare.build(d)) == []                                         # conflict: none derived


def test_multiple_recordings_with_different_documented_schemes_are_not_inherited():
    s2, s3 = "7" * 64, "8" * 64
    d = build(measurements=triax() + [reported("Tran", "ppv", "0.300", "in/s", src=s2, ref="R2"),
                                      reported("Vert", "ppv", "0.100", "in/s", src=s2, ref="R2"),
                                      reported("Tran", "ppv", "0.400", "in/s", src=s3, ref="R3"),
                                      reported("Vert", "ppv", "0.200", "in/s", src=s3, ref="R3")])
    d["source_registry"] += [_src(s2, "r2.pdf", "instantel_event_report_pdf"),
                             _src(s3, "r3.pdf", "instantel_event_report_pdf")]
    d["field_assertions"] += [sensor_check("Tran", src=s2), sensor_check("Vert", src=s2)]   # R2 documents two
    t = compare.build(d)
    got = {m["recording_ref"]: m["value_canonical_text"] for m in maxima(t)}
    assert got == {"R1": "0.25", "R2": "0.3"}           # R3 has no evidence of its own: nothing inherited from R1/R2


def test_insufficient_independent_component_evidence():
    d = build(measurements=triax(), scheme=None)
    d["deployments"][0]["component_scheme"] = "Tran|Vert|Long"                  # deployment-level only: not used
    assert maxima(compare.build(d)) == []
    d = build(measurements=triax(src=S_CSV))                                      # export without a waveform file
    assert maxima(compare.build(d)) == []
    d = build(measurements=triax())
    d["source_registry"] = [dict(s, doc_type="unknown_type") if s["doc_type"] == "instantel_event_report_pdf" else s
                            for s in d["source_registry"]]
    assert maxima(compare.build(d)) == []
    items = compare.characteristics(d)
    assert len([i for i in items if i["quantity_id"] == "component_ppv"]) == 3   # originals kept


def test_unreadable_nomis_header_blocks_the_maximum_and_flags_assignment():
    s4 = "9" * 64
    d = build(measurements=[reported(c, "ppv", v, "in/s", src=s4) for c, v in (("Radial", "0.1"), ("Transverse", "0.2"))],
              assertions=[channel_header("Radial Transverse", src=s4)], scheme=None)
    d["source_registry"].append(_src(s4, "n.pdf", "nomis_event_report_pdf"))
    t = compare.build(d)
    assert maxima(t) == [] and all(i["quantity_status"] == "undocumented" for i in t["measurement_characteristics"]
                                   if i["source_id"] == s4)
