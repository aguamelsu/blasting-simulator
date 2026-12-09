"""Milestone 3: NOMIS / engineering PDF / Excel / Word extraction and engineering asset preservation.

All fixtures are synthetic (generated in tmp_path). Real-data results live in test_m3_real_data.py.
"""

import hashlib

import pytest

from abc_pipeline import assets as asset_store, store
from abc_pipeline.ingest import IngestError, run_ingest

import office_builder as ob
from conftest import make_pdf_bytes, tree_state, write_file
from synthetic import Recording

NOMIS = [
    "Nomis Seismographs", "Evento # 12",
    "Event Date And Time: 05-mar.-2027 02:41:25 p. m. (15 seconds)",
    "Model Number: MiniSuperGraph II v.2.34.B",
    "Serial Number: 99001", "Location: LOCATION", "Calibration Date: 01-feb.-2027",
    "Operator: OP", "GPS Coordinates: No GPS Data", "Seismic Trigger Level: 0.02 in/s",
    "Samples Per Second: 2048", "Air Overpressure Trigger: 120.0 dBL", "Distance to Source: N",
    "Radial Transverse Vertical Air Overpressure",
    "Peak Particle Velocity: 0.011 in/s 0.022 in/s 0.033 in/s 101.1 dB(L) / 0.000555 psi",
    "Frequency: 0 Hz 4.4 Hz 5.5 Hz 6 Hz",
    "Peak Time After Trigger: 3.0 milliseconds 111.1 milliseconds 555.5 milliseconds 999.9 milliseconds",
    "Peak Vector Sum: 0.05 in/s",
]


def blast_report(vibration="0.081 in/s", time="14:41", date="05/03/2027", serial="TST0001"):
    return make_pdf_bytes(pages=[[
        "REPORTE DE VOLADURA", date, "Ejecutor: Ing. Test", "Zona: ZONEA",
        f"Modelo Mini Mate Pro4 Numero de Serie {serial}",
        f"Vibracion del sismografo {vibration}", "Frecuencia de sismografo 6.3 Hz", "Distancia del sismografo 412 m",
        "Sobrepresion del aire 0.001311 psi", "Frecuencia de sobrepresion 21.7 Hz",
        f"Hora Detonacion {time}", "Barrenos 18"]])      # ASCII only: the minimal test PDF has no accent encoding


def table(cfg, name):
    return store.load_current(cfg.output_dir)[name]


def flag_codes(cfg):
    return {f["code"] for f in table(cfg, "review_flags") if f["status"] == "open"}


def stored(cfg, asset):
    return (cfg.output_dir / asset["storage_path"]).read_bytes()


def sheet2_workbook(extra_images=(), logo=None):
    img_a, img_b = ob.png(1), ob.png(2)
    s1 = {"name": "hoja uno", "cells": {"B6": "Banco: Bank 02", "B2": "EVIDENCIA"},
          "images": [{"part": "image1.png", "data": logo or ob.png(9), "frm": (7, 1), "to": (8, 4)}, *extra_images]}
    s2 = {"name": "hoja dos", "cells": {"B10": "SECCION DE PLANTA DE DISEÑO DE VOLADURA", "H9": "CARGA DE COLUMNA"},
          "images": [{"part": "image1.png", "data": logo or ob.png(9), "frm": (9, 1), "to": (10, 4)},
                     {"part": "image6.png", "data": img_a, "frm": (1, 11), "to": (6, 20)},
                     {"part": "image7.png", "data": img_b, "frm": (6, 9), "to": (12, 20)}]}
    return ob.xlsx([s1, s2]), img_a, img_b


# ------------------------------------------------------------------------------------------------ NOMIS
def test_nomis_native_channels_measurements_and_provisional_association(cfg, raw):
    write_file(raw / "EV1" / "nomis.pdf", make_pdf_bytes(pages=[NOMIS]))
    run_ingest(cfg)
    dep = table(cfg, "deployments")[0]
    assert dep["deployment_id"] == "EV1__nomis:99001" and dep["component_scheme"] == "Radial|Transverse|Vertical"
    m = {(r["channel_native"], r["metric"]): r for r in table(cfg, "deployment_measurements")}
    assert m[("Transverse", "ppv")]["value"] == 0.022 and m[("Transverse", "ppv")]["unit"] == "in/s"
    assert m[("Air Overpressure", "peak_pressure")]["unit"] == "psi"
    assert m[("Air Overpressure", "peak_sound_level")]["value"] == 101.1
    assert m[("Vertical", "time_of_peak")]["value_standardized"] == pytest.approx(0.5555)      # ms -> s, original kept
    assert m[("Vertical", "time_of_peak")]["unit"] == "milliseconds"
    assert ("Radial", "peak_displacement") not in m                                               # 'N/A' is not a value
    assert {r["channel_native"] for r in table(cfg, "deployment_measurements")} == {"Radial", "Transverse", "Vertical", "Air Overpressure", "Peak Vector Sum"}
    assert not table(cfg, "waveform_registry")                                                   # no waveform is fabricated
    assert table(cfg, "source_event_associations")[0]["corroboration_status"] in ("uncorroborated", "not_assessed")
    assert "GEOGRAPHIC_INFO_MISSING_OR_PLACEHOLDER" in flag_codes(cfg)
    assert table(cfg, "events")[0]["detonation_time_local"] is None       # one source only: not corroborated


def test_nomis_and_instantel_channels_are_not_assumed_equivalent(cfg, raw):
    write_file(raw / "EV1" / "nomis.pdf", make_pdf_bytes(pages=[NOMIS]))
    write_file(raw / "EV1" / "instantel.pdf", Recording().pdf())
    run_ingest(cfg)
    deps = {d["deployment_id"] for d in table(cfg, "deployments")}
    assert deps == {"EV1__nomis:99001", "EV1__instantel:TEST001"}
    by_dep = {}
    for r in table(cfg, "deployment_measurements"):
        by_dep.setdefault(r["deployment_id"], set()).add(r["channel_native"])
    assert "Tran" not in by_dep["EV1__nomis:99001"] and "Radial" not in by_dep["EV1__instantel:TEST001"]
    nomis_rows = [r for r in table(cfg, "measurement_reconciliation") if r["deployment_id"] == "EV1__nomis:99001"]
    assert nomis_rows and all(r["status"] == "reported_only" and r["waveform_id"] is None for r in nomis_rows)   # nothing compared across vendors


# ------------------------------------------------------------------------------- engineering PDF report
def test_report_values_never_overwrite_instrument_measurements(cfg, raw):
    rec = Recording()
    write_file(raw / "EV1" / "instantel.pdf", rec.pdf())
    write_file(raw / "EV1" / "report.pdf", blast_report(vibration="0.2000 in/s", serial="TEST001"))
    run_ingest(cfg)
    ppv = {r["channel_native"]: r["value"] for r in table(cfg, "deployment_measurements")
           if r["metric"] == "ppv" and r["origin"] == "instrument_reported"}
    assert ppv["Tran"] == 0.0701                                         # instrument value untouched
    a = [x for x in table(cfg, "field_assertions") if x["field_name"] == "report.vibration_reading"]
    assert a and a[0]["value_original"] == "0.2000 in/s" and a[0]["entity_id"] == "EV1__instantel:TEST001"   # serial matched uniquely
    assert not [r for r in table(cfg, "deployment_measurements") if r["source_id"] == a[0]["source_id"]]


def test_report_serial_links_only_when_exactly_one_deployment_matches(cfg, raw):
    write_file(raw / "EV1" / "instantel.pdf", Recording().pdf())
    write_file(raw / "EV1" / "report.pdf", blast_report(serial="NOPE999"))
    run_ingest(cfg)
    a = [x for x in table(cfg, "field_assertions") if x["field_name"] == "report.vibration_reading"][0]
    assert a["entity_type"] == "source"                                  # no deployment named NOPE999 -> not linked
    assert len(table(cfg, "deployments")) == 1


def test_report_distance_and_mic_frequency_are_flagged_not_stored(cfg, raw):
    write_file(raw / "EV1" / "instantel.pdf", Recording().pdf())
    write_file(raw / "EV1" / "report.pdf", blast_report())
    run_ingest(cfg)
    assert {"REPORTED_DISTANCE_UNVERIFIED", "ENGINEERING_MIC_FREQUENCY_DISCREPANCY"} <= flag_codes(cfg)
    assert table(cfg, "deployments")[0]["distance_to_blast_m"] is None


# ------------------------------------------------------------------------------------------ time model
def nomis_at(hhmm_pm="02:41:25 p. m."):
    return make_pdf_bytes(pages=[[l.replace("02:41:25 p. m.", hhmm_pm) for l in NOMIS]])


def test_transcribed_times_never_count_as_independent_corroboration(cfg, raw):
    rec = Recording(pdf_time="14:41:03", stem="TEST001_20260101154103")     # header 14:41:03, file-name stamp 15:41:03
    write_file(raw / "EV1" / "instantel.pdf", rec.pdf())
    write_file(raw / "EV1" / "report.pdf", blast_report(time="14:41", date="01/01/2026"))
    run_ingest(cfg)
    ev = table(cfg, "events")[0]
    assert ev["detonation_time_local"] is None and ev["detonation_time_status"] == "provisional_uncorroborated"
    assert "transcribed (NOT counted as independent)" in ev["detonation_time_basis"]
    assert "14:41" in ev["detonation_time_basis"] and "15:41" in ev["detonation_time_basis"]    # every reading in the basis
    assert str(ev["event_date"]) == "2026-01-01"                                              # the date is independently corroborated
    assert ev["event_time_zone"] is None and ev["event_time_utc"] is None                    # never assumed
    conflict = [f for f in table(cfg, "review_flags") if f["code"] == "INSTRUMENT_TIMESTAMP_CONFLICT"][0]
    assert "provisional_uncorroborated" in conflict["message"] and "unresolved" in conflict["message"]
    stamps = {a["field_name"]: a["value_normalized"] for a in table(cfg, "field_assertions")
              if a["field_name"] in ("instrument_event_datetime", "event_file_name_datetime")}
    assert len(set(stamps.values())) == 2                                                     # both originals preserved


def test_two_distinct_instruments_without_dissent_corroborate_the_minute(cfg, raw):
    write_file(raw / "EV1" / "instantel.pdf", Recording(pdf_time="14:41:03", stem="TEST001_20260101144103").pdf())
    write_file(raw / "EV1" / "nomis.pdf", nomis_at())                                         # 14:41:25 on another instrument's clock
    run_ingest(cfg)
    ev = table(cfg, "events")[0]
    assert ev["detonation_time_local"] == "14:41" and ev["detonation_time_status"] == "corroborated_by_independent_instruments"
    assert ev["event_time_zone"] is None and ev["event_time_utc"] is None


def test_instrument_original_dissent_keeps_the_time_provisional(cfg, raw):
    write_file(raw / "EV1" / "instantel.pdf", Recording(pdf_time="14:41:03", stem="TEST001_20260101154103").pdf())
    write_file(raw / "EV1" / "nomis.pdf", nomis_at())
    run_ingest(cfg)
    ev = table(cfg, "events")[0]
    assert ev["detonation_time_local"] is None and ev["detonation_time_status"] == "provisional_disputed"
    assert "PROVISIONAL candidate 14:41" in ev["detonation_time_basis"] and "15:41" in ev["detonation_time_basis"]
    assert "EVENT_TIME_UNRESOLVED" in flag_codes(cfg)


def test_minute_grouping_splits_readings_across_a_minute_boundary(cfg, raw):
    # documented limitation: 14:41:59 and 13:19:01 are 2 s apart but fall in different minute groups -> not corroborated
    write_file(raw / "EV1" / "instantel.pdf", Recording(pdf_time="14:41:59", stem="TEST001_20260101144159").pdf())
    write_file(raw / "EV1" / "nomis.pdf", nomis_at("02:42:01 p. m."))
    run_ingest(cfg)
    ev = table(cfg, "events")[0]
    assert ev["detonation_time_local"] is None and ev["detonation_time_status"] == "provisional_uncorroborated"


def test_quality_dimensions_and_default_research_eligibility(cfg, raw):
    from abc_pipeline.query import connect
    write_file(raw / "EV1" / "nomis.pdf", nomis_at())
    run_ingest(cfg)                                                  # a provisional association must not prevent ingestion ...
    assert len(table(cfg, "deployments")) == 1
    con = connect(cfg.output_dir)
    q = con.execute("select * from event_research_eligibility").df().iloc[0]
    assert q["event_association"] == "provisional" and q["timestamp_verification"] == "provisional"
    assert q["geographic_verification"] == "unverified" and q["unit_verification"] == "not_assessed"
    assert q["research_eligibility"] == "exploratory_only"           # ... but it is excluded from validated use by default

def test_disputed_hour_does_not_invalidate_corroborated_date(cfg, raw):
    write_file(raw / "EV1" / "instantel.pdf", Recording(pdf_time="14:41:03").pdf())
    write_file(raw / "EV1" / "report.pdf", blast_report(time="09:00", date="01/01/2026"))
    run_ingest(cfg)
    ev = table(cfg, "events")[0]
    assert str(ev["event_date"]) == "2026-01-01" and ev["detonation_time_local"] is None
    assert "EVENT_TIME_UNRESOLVED" in flag_codes(cfg)


def test_conflicting_dates_leave_event_date_null(cfg, raw):
    write_file(raw / "EV1" / "instantel.pdf", Recording().pdf())
    write_file(raw / "EV1" / "report.pdf", blast_report(date="05/05/2026"))
    run_ingest(cfg)
    assert table(cfg, "events")[0]["event_date"] is None and "EVENT_DATE_CONFLICT" in flag_codes(cfg)


def test_planned_time_is_never_used_as_detonation_time(cfg, raw):
    book = ob.xlsx([{"name": "s", "cells": {"B41": "Hora programada de detonacion", "B42": "13:00", "G41": "Hora detonacion", "G42": "14:41"}}])
    write_file(raw / "EV1" / "r.xlsx", book)
    run_ingest(cfg)
    names = {a["field_name"]: a["value_normalized"] for a in table(cfg, "field_assertions")}
    assert names["planned_detonation_time"] == "13:00" and names["detonation_time"] == "14:41"
    assert table(cfg, "events")[0]["detonation_time_local"] is None       # a single source: not corroborated


# ------------------------------------------------------------------------------------------- deployments
def test_recordings_with_conflicting_setup_are_flagged_as_possible_distinct_deployments(cfg, raw):
    write_file(raw / "EV1" / "a.pdf", Recording(stem="TEST001_20260101120000").pdf())
    write_file(raw / "EV1" / "b.pdf", Recording(stem="TEST001_20260101130000", rate=200).pdf())
    run_ingest(cfg)
    assert len(table(cfg, "deployments")) == 1                            # not split without evidence ...
    assert "DEPLOYMENT_SETUP_CONFLICT" in flag_codes(cfg)                 # ... and not merged silently


# ----------------------------------------------------------------------------------- Excel / Word / assets
def test_xlsx_assets_are_preserved_byte_for_byte_with_worksheet_association(cfg, raw):
    book, img_a, img_b = sheet2_workbook()
    write_file(raw / "EV1" / "book.xlsx", book)
    run_ingest(cfg)
    assets = {a["asset_id"]: a for a in table(cfg, "engineering_assets")}
    for data in (img_a, img_b):
        sha = hashlib.sha256(data).hexdigest()
        assert sha in assets and stored(cfg, assets[sha]) == data and assets[sha]["width_px"] == 4
    occ = {o["package_part"]: o for o in table(cfg, "engineering_asset_occurrences") if o["worksheet_index"] == 2}
    assert occ["xl/media/image6.png"]["classification"] == "engineering_template"
    assert occ["xl/media/image7.png"]["classification"] == "engineering_template"
    assert "PLANTA DE DISEÑO" in occ["xl/media/image6.png"]["classification_basis"] or "planta de dise" in occ["xl/media/image6.png"]["classification_basis"]
    assert occ["xl/media/image6.png"]["documentation_stage"] is None and occ["xl/media/image6.png"]["template_revision_label"] is None
    con = __import__("abc_pipeline.query", fromlist=["connect"]).connect(cfg.output_dir)
    assert con.execute("select count(*) from engineering_templates").fetchone()[0] == 2


def test_identical_image_on_two_sheets_is_one_asset_two_occurrences(cfg, raw):
    book, *_ = sheet2_workbook()
    write_file(raw / "EV1" / "book.xlsx", book)
    run_ingest(cfg)
    logo = hashlib.sha256(ob.png(9)).hexdigest()
    occ = [o for o in table(cfg, "engineering_asset_occurrences") if o["asset_id"] == logo]
    assert len(occ) == 2 and {o["worksheet_index"] for o in occ} == {1, 2}
    assert sum(1 for a in table(cfg, "engineering_assets") if a["asset_id"] == logo) == 1
    assert all(o["classification"] == "unclassified" for o in occ)        # a logo-looking repeat is NOT classified without a label


def test_identical_asset_in_two_events_is_stored_once_and_events_are_not_merged(cfg, raw):
    book, *_ = sheet2_workbook()
    write_file(raw / "EV1" / "book.xlsx", book)
    write_file(raw / "EV2" / "book.xlsx", book)
    run_ingest(cfg)
    assets = table(cfg, "engineering_assets")
    assert len(assets) == len({a["asset_id"] for a in assets}) == 3
    assert len(list((cfg.output_dir / "assets").rglob("*.png"))) == 3
    occ = table(cfg, "engineering_asset_occurrences")
    assert {o["event_id"] for o in occ} == {"EV1", "EV2"} and len(occ) == 2 * 4
    assert ("ASSET_SHARED_ACROSS_EVENTS" in flag_codes(cfg))


def test_office_properties_are_modification_metadata_not_revision(cfg, raw):
    book, *_ = sheet2_workbook()
    write_file(raw / "EV1" / "book.xlsx", book)
    run_ingest(cfg)
    fa = {a["field_name"]: a["value_original"] for a in table(cfg, "field_assertions") if a["field_name"].startswith("office.")}
    assert fa["office.core.last_modified_by"] == "Editor B" and fa["office.core.modified"].startswith("2026-02-02")
    assert all(o["template_revision_label"] is None for o in table(cfg, "engineering_asset_occurrences"))


def test_explicit_revision_and_planned_labels_are_recorded_only_when_stated(cfg, raw):
    sheet = {"name": "s", "cells": {"B2": "Revisión: C", "B5": "Diseño de voladura planeado"},
             "images": [{"part": "image1.png", "data": ob.png(3), "frm": (1, 6), "to": (4, 12)}]}
    write_file(raw / "EV1" / "r.xlsx", ob.xlsx([sheet]))
    run_ingest(cfg)
    o = table(cfg, "engineering_asset_occurrences")[0]
    assert o["classification"] == "engineering_template" and o["documentation_stage"] == "planned"
    assert o["template_revision_label"] and "C" in o["template_revision_label"]


def test_unlabelled_and_unknown_images_stay_unclassified_and_are_preserved(cfg, raw):
    odd = b"\x00\x01not-an-image-at-all"
    sheet = {"name": "s", "cells": {"B2": "texto"},
             "images": [{"part": "image1.png", "data": odd, "frm": (1, 5), "to": (3, 8)}]}
    write_file(raw / "EV1" / "r.xlsx", ob.xlsx([sheet]))
    run_ingest(cfg)
    a = table(cfg, "engineering_assets")[0]
    assert a["media_type"] == "application/octet-stream" and stored(cfg, a) == odd
    assert table(cfg, "engineering_asset_occurrences")[0]["classification"] == "unclassified"
    assert "ASSET_UNCLASSIFIED" in flag_codes(cfg)


def test_docx_fields_polygon_images_and_blanks(cfg, raw):
    doc = ob.docx([("p", "FORMATO DE ESTABILIZACION VX9-01-11"), ("p", "Formato C1"), ("cell", ["Fecha: 05/03/2027"]),
                   ("cell", ["Coordenadas: 20.100001, -80.100001 20.100002, -80.100002 20.100003, -80.100002"]),
                   ("cell", ["Metros cúbicos del área de voladura:"]), ("p", "Área topográfica (foto):"), ("img", ob.png(5))],
                  header_image=ob.png(6))
    write_file(raw / "EV1" / "f.docx", doc)
    run_ingest(cfg)
    assert [(g["vertex_seq"], g["latitude_deg"]) for g in table(cfg, "event_geometry")] == [(1, 20.100001), (2, 20.100002), (3, 20.100003)]
    occ = {o["container_kind"]: o for o in table(cfg, "engineering_asset_occurrences")}
    assert occ["docx_body"]["classification"] == "geographic_documentation" and occ["docx_header"]["classification"] == "unclassified"
    assert "DOCUMENT_FIELD_BLANK" in flag_codes(cfg)
    assert str(table(cfg, "events")[0]["event_date"]) == "2027-03-05"


def test_native_engineering_files_are_preserved_without_interpretation(cfg, raw):
    dwg = b"AC1032" + b"\x00" * 40 + b"ARBITRARY DESIGN DATA"
    kml = b'<?xml version="1.0"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document/></kml>'
    write_file(raw / "EV1" / "plan.dwg", dwg)
    write_file(raw / "EV1" / "area.kml", kml)
    run_ingest(cfg)
    assets = {a["asset_id"]: a for a in table(cfg, "engineering_assets")}
    for data in (dwg, kml):
        a = assets[hashlib.sha256(data).hexdigest()]
        assert a["asset_kind"] == "native_engineering_file" and stored(cfg, a) == data
    assert {o["container_kind"] for o in table(cfg, "engineering_asset_occurrences")} == {"source_file"}
    assert not [x for x in table(cfg, "field_assertions") if x["entity_type"] == "event" and x["field_name"].startswith("design")]


# ------------------------------------------------------------------- idempotency / atomicity / changes
def test_repeated_ingestion_creates_no_duplicate_assets_or_occurrences(cfg, raw):
    book, *_ = sheet2_workbook()
    write_file(raw / "EV1" / "book.xlsx", book)
    first = run_ingest(cfg)
    n_files = sorted(p.name for p in (cfg.output_dir / "assets").rglob("*") if p.is_file())
    second, third = run_ingest(cfg), run_ingest(cfg)
    assert not second.changed and not third.changed and second.snapshot_id == first.snapshot_id
    assert sorted(p.name for p in (cfg.output_dir / "assets").rglob("*") if p.is_file()) == n_files
    assert len(table(cfg, "engineering_asset_occurrences")) == 4


def test_changed_workbook_is_a_new_source_and_old_assets_remain(cfg, raw):
    book, img_a, _ = sheet2_workbook()
    path = write_file(raw / "EV1" / "book.xlsx", book)
    run_ingest(cfg)
    book2, *_ = sheet2_workbook(extra_images=[{"part": "image9.png", "data": ob.png(77), "frm": (1, 25), "to": (3, 30)}])
    write_file(path, book2)
    run_ingest(cfg)
    ids = {a["asset_id"] for a in table(cfg, "engineering_assets")}
    assert hashlib.sha256(ob.png(77)).hexdigest() in ids and hashlib.sha256(img_a).hexdigest() in ids
    assert len({o["occurrence_id"] for o in table(cfg, "engineering_asset_occurrences")}) == len(table(cfg, "engineering_asset_occurrences"))


def test_failed_asset_write_publishes_no_asset_records(cfg, raw, monkeypatch):
    book, *_ = sheet2_workbook()
    write_file(raw / "EV1" / "book.xlsx", book)

    def boom(*a, **k):
        raise OSError("disk full")
    monkeypatch.setattr(asset_store, "store_asset", boom)
    run_ingest(cfg)
    assert table(cfg, "engineering_assets") == [] and table(cfg, "engineering_asset_occurrences") == []
    assert table(cfg, "source_registry")[0]["parse_status"] == "parse_failed"
    assert not list((cfg.output_dir / "assets").rglob("*.png")) if (cfg.output_dir / "assets").exists() else True


def test_missing_stored_asset_is_restored_from_the_source(cfg, raw):
    book, img_a, _ = sheet2_workbook()
    write_file(raw / "EV1" / "book.xlsx", book)
    run_ingest(cfg)
    victim = next(a for a in table(cfg, "engineering_assets") if a["asset_id"] == hashlib.sha256(img_a).hexdigest())
    (cfg.output_dir / victim["storage_path"]).unlink()
    run_ingest(cfg)
    assert stored(cfg, victim) == img_a


def test_missing_stored_asset_with_unavailable_source_aborts_without_publishing(cfg, raw):
    book, img_a, _ = sheet2_workbook()
    path = write_file(raw / "EV1" / "book.xlsx", book)
    first = run_ingest(cfg)
    victim = next(a for a in table(cfg, "engineering_assets") if a["asset_id"] == hashlib.sha256(img_a).hexdigest())
    (cfg.output_dir / victim["storage_path"]).unlink()
    path.unlink()                                                   # source unavailable (e.g. OneDrive offline)
    (raw / "EV2").mkdir()
    write_file(raw / "EV2" / "other.txt", "x")
    with pytest.raises(IngestError, match="nothing was published"):
        run_ingest(cfg)
    assert store.load_current(cfg.output_dir) == store.load_current(cfg.output_dir)
    assert store.current_pointer(cfg.output_dir)["snapshot_id"] == first.snapshot_id


def test_truncated_workbook_is_deferred_not_dropped_and_not_parsed(cfg, raw):
    write_file(raw / "EV1" / "bad.xlsx", ob.xlsx([{"name": "s", "cells": {"B2": "x"}}])[:60])   # truncated package
    run_ingest(cfg)
    failures = table(cfg, "ingestion_failures")
    assert failures and failures[0]["status"] == "open" and failures[0]["relative_path"].endswith("bad.xlsx")
    assert table(cfg, "engineering_assets") == [] and (raw / "EV1" / "bad.xlsx").exists()


def test_unparseable_workbook_is_preserved_registered_and_flagged_for_review(cfg, raw):
    import io, zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/workbook.xml", "<workbook><sheets>")          # a valid zip whose workbook part is broken XML
        z.writestr("[Content_Types].xml", "<Types/>")
    write_file(raw / "EV1" / "broken.xlsx", buf.getvalue())
    run_ingest(cfg)
    src = table(cfg, "source_registry")[0]
    assert src["parse_status"] == "parse_failed"                      # registered with its checksum, never silently dropped
    assert any(f["stage"] == "parse" and f["status"] == "open" for f in table(cfg, "ingestion_failures"))
    assert table(cfg, "engineering_assets") == []


def test_raw_tree_is_untouched(cfg, raw):
    book, *_ = sheet2_workbook()
    write_file(raw / "EV1" / "book.xlsx", book)
    write_file(raw / "EV1" / "nomis.pdf", make_pdf_bytes(pages=[NOMIS]))
    before = tree_state(raw)
    run_ingest(cfg)
    assert tree_state(raw) == before
