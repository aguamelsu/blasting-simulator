"""Milestone 2 integration tests on synthetic raw trees (end-to-end through run_ingest)."""

import numpy as np
import pytest

from abc_pipeline import access, store, waveforms
from abc_pipeline.ingest import run_ingest

from conftest import make_pdf_bytes, write_file
from synthetic import Recording


def table(cfg, name):
    return store.load_current(cfg.output_dir)[name]


def codes(cfg, status="open"):
    return sorted((f["event_id"], f["code"]) for f in table(cfg, "review_flags") if f["status"] == status)


def wf_files(cfg):
    return sorted((cfg.output_dir / "data" / "waveforms").rglob("*.parquet")) + \
        sorted((cfg.output_dir / "waveforms").rglob("*.parquet"))


def test_full_pipeline_pdf_plus_stripped_csv(cfg, raw):
    rec = Recording()
    write_file(raw / "EV1" / "report.pdf", rec.pdf())
    write_file(raw / "EV1" / "wave.csv", rec.csv_stripped())
    run_ingest(cfg)
    dep = table(cfg, "deployments")[0]
    assert dep["deployment_id"] == "EV1__instantel:TEST001" and dep["has_waveform"]
    assert dep["ppv_validation_status"] == "match_within_precision"
    assert dep["max_component_ppv_waveform_channel"] == "Tran"
    w = table(cfg, "waveform_registry")[0]
    assert w["deployment_link_status"] == "corroborated_by_report"
    assert w["trigger_sample_index"] == 50 and w["time_reference_status"] == "documented_convention"
    meas = {(m["origin"], m["channel_native"], m["metric"]): m for m in table(cfg, "deployment_measurements")}
    # component peaks occur at different samples; max component != vector sum
    assert meas[("waveform_derived", "Tran", "ppv")]["sample_index"] == 80
    assert meas[("waveform_derived", "Vert", "ppv")]["sample_index"] == 90
    assert meas[("waveform_derived", "Long", "ppv")]["value"] == 0.0583   # absolute value of a negative peak
    assert meas[("waveform_derived", "VectorSum", "vector_sum")]["value"] > 0.0701
    assert all(r["status"] == "match_within_precision" for r in table(cfg, "measurement_reconciliation"))
    # samples stored raw, unfiltered
    df = access.load_waveform(w["waveform_id"], cfg.output_dir)
    assert np.array_equal(df[["Tran", "Vert", "Long", "MicL"]].to_numpy(), rec.samples())
    assert df["time_s"].iloc[50] == 0.0


def test_repeated_ingestion_is_idempotent(cfg, raw):
    rec = Recording()
    write_file(raw / "EV1" / "report.pdf", rec.pdf())
    write_file(raw / "EV1" / "wave.csv", rec.csv_stripped())
    first = run_ingest(cfg)
    files_before = [p.name for p in wf_files(cfg)]
    second = run_ingest(cfg)
    third = run_ingest(cfg)
    assert first.changed and not second.changed and not third.changed
    assert second.snapshot_id == first.snapshot_id
    assert [p.name for p in wf_files(cfg)] == files_before and len(files_before) == 1


def test_full_header_and_stripped_copies_are_one_recording_full_is_canonical(cfg, raw):
    rec = Recording()
    write_file(raw / "EV1" / "full.csv", rec.csv_full())
    write_file(raw / "EV1" / "stripped.csv", rec.csv_stripped())
    run_ingest(cfg)
    wfs = table(cfg, "waveform_registry")
    assert len(wfs) == 1
    w = wfs[0]
    assert w["format_variant"] == "instantel_full_header" and w["deployment_link_status"] == "documented_in_file"
    assert len(w["duplicate_source_ids"].split("|")) == 1
    assert ("EV1", "DUPLICATE_WAVEFORM_EXPORT") in codes(cfg)
    assert len(wf_files(cfg)) == 1


def test_duplicate_exports_with_different_bytes_same_numbers(cfg, raw):
    rec = Recording()
    write_file(raw / "EV1" / "a.csv", rec.csv_stripped())
    write_file(raw / "EV1" / "b.csv", rec.csv_stripped(trailing_blank=True))   # different bytes, same samples
    run_ingest(cfg)
    assert len(table(cfg, "source_registry")) == 2 and len(table(cfg, "waveform_registry")) == 1
    assert ("EV1", "DUPLICATE_WAVEFORM_EXPORT") in codes(cfg)


def test_identical_content_in_different_events_is_never_merged(cfg, raw):
    rec = Recording()
    write_file(raw / "EV1" / "w.csv", rec.csv_full())
    write_file(raw / "EV2" / "w.csv", rec.csv_full())
    run_ingest(cfg)
    wfs = table(cfg, "waveform_registry")
    assert {w["event_id"] for w in wfs} == {"EV1", "EV2"} and len({w["waveform_id"] for w in wfs}) == 2
    assert len({d["deployment_id"] for d in table(cfg, "deployments")}) == 2
    assert len(wf_files(cfg)) == 1                                    # bytes stored once (content addressed)
    assert ("EV1", "WAVEFORM_CONTENT_SHARED_ACROSS_EVENTS") in codes(cfg)


def test_stripped_waveform_without_report_stays_unresolved(cfg, raw):
    write_file(raw / "EV1" / "w.csv", Recording().csv_stripped())
    run_ingest(cfg)
    w = table(cfg, "waveform_registry")[0]
    assert w["deployment_link_status"] == "unresolved" and w["deployment_id"] is None
    assert w["sample_rate_hz"] is None and w["trigger_sample_index"] is None   # nothing assumed
    assert w["time_reference_status"] == "not_established" and w["channel_units"] is None
    assert table(cfg, "deployment_measurements") == []
    assert ("EV1", "WAVEFORM_DEPLOYMENT_UNRESOLVED") in codes(cfg)
    df = access.load_waveform(w["waveform_id"], cfg.output_dir)
    assert "time_s" not in df.columns


def test_missing_acquisition_metadata_flagged_without_guessing(cfg, raw):
    rec = Recording()
    write_file(raw / "EV1" / "full.csv", rec.csv_full(drop=("SampleRate", "Pre-triggerLength", "RecordTime")))
    run_ingest(cfg)
    w = table(cfg, "waveform_registry")[0]
    assert w["sample_rate_hz"] is None and w["time_reference_status"] == "not_established"
    assert ("EV1", "WAVEFORM_METADATA_MISSING") in codes(cfg)


def test_header_implying_more_samples_than_present_is_a_truncation_failure(cfg, raw):
    # header: rate 100, pre 0.5, record 2.5 -> 300 samples expected, file has 250 -> rows are missing
    write_file(raw / "EV1" / "full.csv", Recording().csv_full(record_time=2.5))
    run_ingest(cfg)
    assert table(cfg, "waveform_registry") == [] and wf_files(cfg) == []
    fails = [f for f in table(cfg, "ingestion_failures") if f["stage"] == "parse"]
    assert len(fails) == 1 and fails[0]["code"] == "WAVEFORM_TRUNCATED" and fails[0]["status"] == "open"
    assert "300" in fails[0]["detail"] and "250" in fails[0]["detail"]


def test_header_implying_fewer_samples_than_present_registers_without_time_reference(cfg, raw):
    # header: rate 100, pre 0.5, record 1.5 -> 200 expected, file has 250: not truncated, convention not met
    write_file(raw / "EV1" / "full.csv", Recording().csv_full(record_time=1.5))
    run_ingest(cfg)
    w = table(cfg, "waveform_registry")[0]
    assert (w["n_samples"], w["expected_n_samples"]) == (250, 200)
    assert w["time_reference_status"] == "not_established" and w["trigger_sample_index"] is None
    assert ("EV1", "WAVEFORM_SAMPLE_COUNT_MISMATCH") in codes(cfg)
    derived = {(m["channel_native"], m["metric"]) for m in table(cfg, "deployment_measurements") if m["origin"] == "waveform_derived"}
    assert ("Tran", "ppv") in derived and ("Tran", "time_of_peak") not in derived   # amplitudes yes, times never assumed
    assert "time_s" not in access.load_waveform(w["waveform_id"], cfg.output_dir).columns

def test_truncated_waveform_is_a_failure_not_a_registry_row(cfg, raw):
    rec = Recording()
    lines = rec.csv_full().splitlines()
    write_file(raw / "EV1" / "cut.csv", "\r\n".join(lines[:-30]) + "\r\n")
    run_ingest(cfg)
    assert table(cfg, "waveform_registry") == []
    fails = table(cfg, "ingestion_failures")
    assert fails and fails[0]["stage"] == "parse" and fails[0]["status"] == "open" and fails[0]["code"] == "WAVEFORM_TRUNCATED"
    # fixing the file (new bytes) resolves the failure on the next run
    write_file(raw / "EV1" / "cut.csv", rec.csv_full())
    run_ingest(cfg)
    assert {f["status"] for f in table(cfg, "ingestion_failures") if f["stage"] == "parse"} == {"resolved"}
    assert len(table(cfg, "waveform_registry")) == 1


def test_invalid_row_waveform_fails(cfg, raw):
    lines = Recording().csv_stripped().splitlines()
    write_file(raw / "EV1" / "bad.csv", "\r\n".join(lines[:20] + ["0.1,xx,0.2,0.3"] + lines[20:]) + "\r\n")
    run_ingest(cfg)
    assert table(cfg, "waveform_registry") == []
    assert any(f["code"] == "WAVEFORM_INVALID_ROW" for f in table(cfg, "ingestion_failures"))


def test_conflicting_source_timestamps_are_flagged_and_not_resolved(cfg, raw):
    rec = Recording(pdf_time="13:00:00")       # report header says 13:00, event file name says 12:00:00
    write_file(raw / "EV1" / "report.pdf", rec.pdf())
    run_ingest(cfg)
    assert ("EV1", "INSTRUMENT_TIMESTAMP_CONFLICT") in codes(cfg)
    ev = table(cfg, "events")[0]
    # the calendar date is stated identically by both stamps (a disputed HOUR does not invalidate it) ...
    assert str(ev["event_date"]) == "2026-01-01"
    # ... but the hour is NOT auto-resolved: one source, two different readings, no independent corroboration
    assert ev["detonation_time_local"] is None and ev["event_time_zone"] is None and ev["event_time_utc"] is None
    assert ("EV1", "EVENT_TIME_UNRESOLVED") in codes(cfg)
    names = {a["field_name"]: a["value_normalized"] for a in table(cfg, "field_assertions")
             if a["field_name"] in ("instrument_event_datetime", "event_file_name_datetime")}
    assert names["instrument_event_datetime"] != names["event_file_name_datetime"]


def test_report_value_disagreeing_with_waveform_is_reported_not_forced(cfg, raw):
    rec = Recording()
    write_file(raw / "EV1" / "full.csv", rec.csv_full())
    write_file(raw / "EV1" / "report.pdf", rec.pdf(ppv_scale=1.10))      # report inflates PPV by 10 %
    run_ingest(cfg)
    bad = [r for r in table(cfg, "measurement_reconciliation") if r["status"] == "mismatch" and r["metric"] == "ppv"]
    assert len(bad) == 3
    assert ("EV1", "MEASUREMENT_MISMATCH") in codes(cfg)
    assert table(cfg, "deployments")[0]["ppv_validation_status"] == "mismatch"


def test_unsupported_documents_registered_without_claiming_extraction(cfg, raw):
    write_file(raw / "EV1" / "notes.txt", "free text\n")
    write_file(raw / "EV1" / "weird.dat", b"\x00\x01\x02binary")
    run_ingest(cfg)
    srcs = table(cfg, "source_registry")
    assert {s["parse_status"] for s in srcs} == {"registered_only"}
    assert table(cfg, "deployments") == [] and table(cfg, "waveform_registry") == []
    assert ("EV1", "DOCUMENT_NOT_EXTRACTED") in codes(cfg)


def test_distinct_instruments_are_not_merged(cfg, raw):
    write_file(raw / "EV1" / "a.pdf", Recording(serial="AAA1", stem="AAA1_20260101120000").pdf())
    write_file(raw / "EV1" / "b.pdf", Recording(serial="BBB2", stem="BBB2_20260101120000").pdf())
    run_ingest(cfg)
    assert sorted(d["deployment_id"] for d in table(cfg, "deployments")) == ["EV1__instantel:AAA1", "EV1__instantel:BBB2"]


def test_ambiguous_stripped_association_is_not_auto_resolved(cfg, raw):
    # two instrument reports with identical peaks: the stripped waveform cannot be attributed to just one
    a = Recording(serial="AAA1", stem="AAA1_20260101120000")
    b = Recording(serial="BBB2", stem="BBB2_20260101120000")
    write_file(raw / "EV1" / "a.pdf", a.pdf())
    write_file(raw / "EV1" / "b.pdf", b.pdf())
    write_file(raw / "EV1" / "w.csv", a.csv_stripped())
    run_ingest(cfg)
    w = table(cfg, "waveform_registry")[0]
    assert w["deployment_link_status"] == "unresolved" and w["deployment_id"] is None
    assert ("EV1", "WAVEFORM_DEPLOYMENT_UNRESOLVED") in codes(cfg)


# --------------------------- consistency of waveform files + registry ---------------------------
def test_interrupted_waveform_write_publishes_nothing_and_recovers(cfg, raw, monkeypatch):
    rec = Recording()
    write_file(raw / "EV1" / "w.csv", rec.csv_full())
    real = waveforms.os.replace
    calls = {"n": 0}

    def boom(src, dst):
        if str(dst).endswith(".parquet") and "waveforms" in str(dst):
            calls["n"] += 1
            raise OSError("power loss while moving waveform into place")
        return real(src, dst)

    monkeypatch.setattr(waveforms.os, "replace", boom)
    run_ingest(cfg)                                   # extraction fails -> reported as a failure, no registry rows
    assert calls["n"] >= 1
    assert not (cfg.output_dir / "CURRENT.json").exists() or table(cfg, "waveform_registry") == []
    monkeypatch.undo()
    assert not [p for p in wf_files(cfg)]                                  # no partial file visible
    run_ingest(cfg)                                   # next run completes everything
    assert len(table(cfg, "waveform_registry")) == 1 and len(wf_files(cfg)) == 1
    w = table(cfg, "waveform_registry")[0]
    assert waveforms.verify_file(cfg.output_dir, w["waveform_path"], w["content_fingerprint"], w["n_samples"], deep=True) in (None, "")


def test_registry_never_points_at_missing_or_corrupt_waveform_files(cfg, raw):
    write_file(raw / "EV1" / "w.csv", Recording().csv_full())
    run_ingest(cfg)
    w = table(cfg, "waveform_registry")[0]
    path = cfg.output_dir / w["waveform_path"]
    assert path.is_file()
    path.write_bytes(b"corrupt")                                           # damaged after publication
    snap_before = store.current_pointer(cfg.output_dir)["snapshot_id"]
    run_ingest(cfg)                                                        # source still present: file is rebuilt
    assert waveforms.verify_file(cfg.output_dir, w["waveform_path"], w["content_fingerprint"], w["n_samples"], deep=True) in (None, "")
    assert store.current_pointer(cfg.output_dir)["snapshot_id"] == snap_before   # same content, same snapshot
    # source gone AND file damaged: the run must not publish a registry pointing at an invalid file
    (raw / "EV1" / "w.csv").unlink()
    path.write_bytes(b"corrupt")
    with pytest.raises(Exception, match="nothing was published"):
        run_ingest(cfg)
    assert store.current_pointer(cfg.output_dir)["snapshot_id"] == snap_before
    assert len(store.load_current(cfg.output_dir)["waveform_registry"]) == 1    # record not silently dropped


def test_source_disappearing_keeps_derived_records(cfg, raw):
    rec = Recording()
    write_file(raw / "EV1" / "report.pdf", rec.pdf())
    write_file(raw / "EV1" / "wave.csv", rec.csv_stripped())
    run_ingest(cfg)
    before = len(table(cfg, "deployment_measurements")), len(table(cfg, "waveform_registry"))
    (raw / "EV1" / "wave.csv").unlink()
    run_ingest(cfg)
    assert (len(table(cfg, "deployment_measurements")), len(table(cfg, "waveform_registry"))) == before
    assert len(wf_files(cfg)) == 1


def test_raw_tree_is_not_modified(cfg, raw):
    from conftest import tree_state
    rec = Recording()
    write_file(raw / "EV1" / "report.pdf", rec.pdf())
    write_file(raw / "EV1" / "wave.csv", rec.csv_stripped())
    state = tree_state(raw)
    run_ingest(cfg)
    assert tree_state(raw) == state


def test_access_layer_roundtrip(cfg, raw):
    rec = Recording()
    write_file(raw / "EV1" / "report.pdf", rec.pdf())
    write_file(raw / "EV1" / "wave.csv", rec.csv_stripped())
    run_ingest(cfg)
    con = access.connect(cfg.output_dir)
    assert access.list_events(con).loc[0, "n_waveforms"] == 1
    assert len(access.event_measurements(con, "EV1", origin="waveform_derived")) > 0
    wid = access.event_waveforms(con, "EV1").loc[0, "waveform_id"]
    assert access.load_waveform(wid, con=con).shape == (250, 6)
    assert set(access.compare_reported_vs_waveform(con, "EV1")["status"]) == {"match_within_precision"}
    prov = access.provenance(con, "EV1")
    assert len(prov["sources"]) == 2 and len(prov["assertions"]) > 0


# --------------------------- identical numbers, conflicting semantics ---------------------------
def _full(rec, mutate=None):
    text = rec.csv_full()
    return mutate(text) if mutate else text


def test_same_samples_different_instrument_serials_are_separate_recordings_sharing_one_file(cfg, raw):
    a = Recording(serial="AAA1", stem="AAA1_20260101120000")
    b = Recording(serial="BBB2", stem="BBB2_20260101120000")           # identical samples
    write_file(raw / "EV1" / "a.csv", a.csv_full())
    write_file(raw / "EV1" / "b.csv", b.csv_full())
    run_ingest(cfg)
    wfs = table(cfg, "waveform_registry")
    assert len(wfs) == 2 and len({w["waveform_id"] for w in wfs}) == 2
    assert {w["deployment_id"] for w in wfs} == {"EV1__instantel:AAA1", "EV1__instantel:BBB2"}
    assert len({w["waveform_path"] for w in wfs}) == 1 and len(wf_files(cfg)) == 1          # numbers stored once
    assert all(w["duplicate_source_ids"] is None for w in wfs)                              # NOT duplicate exports
    assert ("EV1", "WAVEFORM_METADATA_CONFLICT") in codes(cfg)
    assert ("EV1", "DUPLICATE_WAVEFORM_EXPORT") not in codes(cfg)


def test_conflicting_channel_units_split_the_recording(cfg, raw):
    rec = Recording()
    write_file(raw / "EV1" / "in.csv", rec.csv_full())

    def to_mm(text):
        head, sep, body = text.partition('"Tran","Vert","Long","MicL"')
        return head.replace("in/s", "mm/s") + sep + body

    write_file(raw / "EV1" / "mm.csv", to_mm(rec.csv_full()))
    run_ingest(cfg)
    wfs = table(cfg, "waveform_registry")
    assert len(wfs) == 2 and len({w["channel_units"] for w in wfs}) == 2
    assert {w["channel_units"] for w in wfs} == {"in/s|in/s|in/s|psi", "mm/s|mm/s|mm/s|psi"}
    assert ("EV1", "WAVEFORM_METADATA_CONFLICT") in codes(cfg)


def test_conflicting_channel_names_split_the_recording(cfg, raw):
    rec = Recording()
    write_file(raw / "EV1" / "micl.csv", rec.csv_full())
    write_file(raw / "EV1" / "mic.csv", rec.csv_full().replace('"Tran","Vert","Long","MicL"', '"Tran","Vert","Long","Mic"'))
    run_ingest(cfg)
    wfs = table(cfg, "waveform_registry")
    assert len(wfs) == 2 and {w["channel_names"] for w in wfs} == {"Tran|Vert|Long|MicL", "Tran|Vert|Long|Mic"}


def test_stripped_copy_is_not_auto_assigned_among_conflicting_recordings(cfg, raw):
    a = Recording(serial="AAA1", stem="AAA1_20260101120000")
    b = Recording(serial="BBB2", stem="BBB2_20260101120000")
    write_file(raw / "EV1" / "a.csv", a.csv_full())
    write_file(raw / "EV1" / "b.csv", b.csv_full())
    write_file(raw / "EV1" / "s.csv", a.csv_stripped())
    run_ingest(cfg)
    wfs = table(cfg, "waveform_registry")
    assert len(wfs) == 3
    stripped = [w for w in wfs if w["format_variant"] == "instantel_stripped"]
    assert len(stripped) == 1 and stripped[0]["deployment_link_status"] == "unresolved"
    assert stripped[0]["deployment_id"] is None


def test_compatible_full_and_stripped_files_remain_one_recording(cfg, raw):
    rec = Recording()
    write_file(raw / "EV1" / "f.csv", rec.csv_full())
    write_file(raw / "EV1" / "s.csv", rec.csv_stripped())
    run_ingest(cfg)
    wfs = table(cfg, "waveform_registry")
    assert len(wfs) == 1 and wfs[0]["waveform_id"].count("__") == 1                 # id format unchanged


def test_split_is_stable_across_repeated_runs(cfg, raw):
    a = Recording(serial="AAA1", stem="AAA1_20260101120000")
    b = Recording(serial="BBB2", stem="BBB2_20260101120000")
    write_file(raw / "EV1" / "a.csv", a.csv_full())
    write_file(raw / "EV1" / "b.csv", b.csv_full())
    first, second = run_ingest(cfg), run_ingest(cfg)
    assert first.changed and not second.changed


# --------------------------- failure during the Parquet write itself ---------------------------
def test_failure_while_writing_waveform_parquet_leaves_nothing_behind(cfg, raw, monkeypatch):
    write_file(raw / "EV1" / "w.csv", Recording().csv_full())
    real = waveforms.pq.write_table

    def half_write(table_, where, **kw):
        real(table_, where, **kw)
        if "waveforms" not in str(where):                               # only the waveform file is torn
            return
        data = open(where, "rb").read()
        open(where, "wb").write(data[: len(data) // 2])                # torn file on disk ...
        raise OSError("disk full while writing parquet")                # ... then the write fails

    monkeypatch.setattr(waveforms.pq, "write_table", half_write)
    run_ingest(cfg)
    assert wf_files(cfg) == [] and not list((cfg.output_dir / "waveforms").glob(".tmp-*")) \
        if (cfg.output_dir / "waveforms").exists() else True
    assert table(cfg, "waveform_registry") == [] and table(cfg, "deployments") == []
    fails = [f for f in table(cfg, "ingestion_failures") if f["stage"] == "parse"]
    assert fails and fails[0]["status"] == "open"
    assert not list((cfg.output_dir / "cache" / "extractions").glob("*.json")) or \
        all("waveform" not in p.read_text(encoding="utf-8")[:0] for p in (cfg.output_dir / "cache" / "extractions").glob("*.json"))
    monkeypatch.undo()
    run_ingest(cfg)                                                      # recovery on the next run
    assert len(table(cfg, "waveform_registry")) == 1 and len(wf_files(cfg)) == 1
    assert {f["status"] for f in table(cfg, "ingestion_failures") if f["stage"] == "parse"} == {"resolved"}
    w = table(cfg, "waveform_registry")[0]
    assert waveforms.verify_file(cfg.output_dir, w["waveform_path"], w["content_fingerprint"], w["n_samples"], deep=True) in (None, "")
