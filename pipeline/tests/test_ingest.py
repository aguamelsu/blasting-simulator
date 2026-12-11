import datetime as dt
import hashlib
import shutil
from dataclasses import replace

import pytest

from abc_pipeline import store
from abc_pipeline.ingest import IngestError, run_ingest
from abc_pipeline.schemas import validate_dataset

from conftest import make_pdf_bytes, make_zip_bytes, tree_state, write_file


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def table(cfg, name):
    return store.load_current(cfg.output_dir)[name]


def flags(cfg, status="open"):
    return {(f["event_id"], f["code"]) for f in table(cfg, "review_flags") if f["status"] == status}


def populate(raw):
    write_file(raw / "VX9-01-11" / "report.pdf", make_pdf_bytes("one"))
    write_file(raw / "VX9-01-11" / "form.docx", make_zip_bytes())
    write_file(raw / "VX9-01-11" / "wave.CSV", "Tran,Vert\n1,2\n")


def test_first_run_registers_events_sources_paths_and_associations(cfg, raw):
    populate(raw)
    s = run_ingest(cfg)
    assert s.changed
    assert [e["event_id"] for e in table(cfg, "events")] == ["VX9-01-11"]
    ev = table(cfg, "events")[0]
    assert ev["event_id_origin"] == "user_assigned_folder_name" and ev["raw_folder_status"] == "present"
    assert ev["event_date"] is None and ev["bank"] is None  # nothing fabricated
    sources = {r["source_id"]: r for r in table(cfg, "source_registry")}
    assert sha(make_pdf_bytes("one")) in sources and len(sources) == 3
    # Milestone 2: every readable source is classified by content (unknown/unsupported types are registered_only)
    assert {r["doc_type"] for r in sources.values()} == {"pdf_other", "zip_other", "instantel_csv_stripped"}
    assert {r["parse_status"] for r in sources.values()} == {"registered_only", "parsed"}
    paths = table(cfg, "source_paths")
    assert {p["relative_path"] for p in paths} == {
        "VX9-01-11/report.pdf", "VX9-01-11/form.docx", "VX9-01-11/wave.CSV"}
    assocs = table(cfg, "source_event_associations")
    assert len(assocs) == 3
    assert {(a["association_basis"], a["corroboration_status"]) for a in assocs} == {
        ("user_assigned_folder", "not_assessed")}
    assert validate_dataset(store.load_current(cfg.output_dir)) == []


def test_rerun_is_idempotent_and_publishes_nothing(cfg, raw):
    populate(raw)
    first = run_ingest(cfg)
    pointer = (cfg.output_dir / "CURRENT.json").read_text()
    snap = store.load_current(cfg.output_dir)
    second = run_ingest(cfg)
    third = run_ingest(cfg)
    assert not second.changed and not third.changed
    assert second.snapshot_id == third.snapshot_id == first.snapshot_id
    assert (cfg.output_dir / "CURRENT.json").read_text() == pointer
    assert store.load_current(cfg.output_dir) == snap  # identical, row for row
    assert second.row_counts == first.row_counts
    # ...while the operational run log legitimately grows
    lines = (cfg.output_dir / "logs" / "runs.jsonl").read_text().splitlines()
    assert len(lines) == 3 and len({__import__("json").loads(l)["run_id"] for l in lines}) == 3


def test_adding_a_document_adds_only_that_document(cfg, raw):
    populate(raw)
    run_ingest(cfg)
    before = {r["source_id"]: r for r in table(cfg, "source_registry")}
    write_file(raw / "VX9-01-11" / "new_report.xlsx", make_zip_bytes("x.xml", "<new/>"))
    s = run_ingest(cfg)
    assert s.changed and s.stats["sources_new"] == 1 and s.stats["paths_new"] == 1
    after = {r["source_id"]: r for r in table(cfg, "source_registry")}
    assert len(after) == 4
    for sid, row in before.items():
        assert after[sid] == row  # earlier records untouched (incl. first_seen_utc)
    assert len(table(cfg, "events")) == 1


def test_new_event_folder_picked_up_incrementally(cfg, raw):
    populate(raw)
    run_ingest(cfg)
    write_file(raw / "VX9-02-11" / "a.pdf", make_pdf_bytes("two"))
    s = run_ingest(cfg)
    assert s.stats["events_new"] == 1
    assert {e["event_id"] for e in table(cfg, "events")} == {"VX9-01-11", "VX9-02-11"}


def test_duplicate_file_in_event_one_source_two_paths_and_flag(cfg, raw):
    write_file(raw / "EV" / "voladura.CSV", "same,bytes\n1,2\n")
    write_file(raw / "EV" / "EV.CSV", "same,bytes\n1,2\n")
    run_ingest(cfg)
    assert len(table(cfg, "source_registry")) == 1
    assert len(table(cfg, "source_paths")) == 2
    assert len(table(cfg, "source_event_associations")) == 1
    assert ("EV", "DUPLICATE_SOURCE_WITHIN_EVENT") in flags(cfg)


def test_same_file_in_two_events_is_one_source_two_associations_and_flagged(cfg, raw):
    write_file(raw / "EV-A" / "r.pdf", make_pdf_bytes("shared"))
    write_file(raw / "EV-B" / "copy of r.pdf", make_pdf_bytes("shared"))
    run_ingest(cfg)
    assert len(table(cfg, "source_registry")) == 1
    assert {(a["event_id"]) for a in table(cfg, "source_event_associations")} == {"EV-A", "EV-B"}
    assert {("EV-A", "SOURCE_SHARED_ACROSS_EVENTS"), ("EV-B", "SOURCE_SHARED_ACROSS_EVENTS")} <= flags(cfg)


def test_rename_keeps_source_identity_and_marks_old_path_missing(cfg, raw):
    p = write_file(raw / "EV" / "old.pdf", make_pdf_bytes("r"))
    run_ingest(cfg)
    sid = table(cfg, "source_registry")[0]["source_id"]
    p.rename(raw / "EV" / "new name.pdf")
    run_ingest(cfg)
    assert [r["source_id"] for r in table(cfg, "source_registry")] == [sid]
    status = {r["relative_path"]: r["path_status"] for r in table(cfg, "source_paths")}
    assert status == {"EV/old.pdf": "missing", "EV/new name.pdf": "present"}
    assert len(table(cfg, "source_event_associations")) == 1
    assert ("EV", "SOURCE_PATH_MISSING") in flags(cfg)


def test_changed_content_supersedes_old_row_and_flags(cfg, raw):
    write_file(raw / "EV" / "r.pdf", make_pdf_bytes("v1"))
    run_ingest(cfg)
    write_file(raw / "EV" / "r.pdf", make_pdf_bytes("v2"))
    run_ingest(cfg)
    assert len(table(cfg, "source_registry")) == 2
    status = {r["source_id"]: r["path_status"] for r in table(cfg, "source_paths")}
    assert status[sha(make_pdf_bytes("v1"))] == "superseded" and status[sha(make_pdf_bytes("v2"))] == "present"
    assert ("EV", "SOURCE_CONTENT_CHANGED") in flags(cfg)


def test_vanished_file_and_folder_are_preserved_never_deleted(cfg, raw):
    populate(raw)
    write_file(raw / "OTHER" / "x.pdf", make_pdf_bytes("x"))
    run_ingest(cfg)
    counts = {n: len(table(cfg, n)) for n in ("events", "source_registry", "source_paths", "source_event_associations")}
    shutil.rmtree(raw / "VX9-01-11")
    run_ingest(cfg)
    assert {n: len(table(cfg, n)) for n in counts} == counts
    ev = {e["event_id"]: e for e in table(cfg, "events")}
    assert ev["VX9-01-11"]["raw_folder_status"] == "missing" and ev["OTHER"]["raw_folder_status"] == "present"
    assert {p["path_status"] for p in table(cfg, "source_paths") if p["event_id"] == "VX9-01-11"} == {"missing"}
    assert ("VX9-01-11", "EVENT_FOLDER_MISSING") in flags(cfg)
    # reappears -> everything is present again, flags auto-cleared
    populate(raw)
    run_ingest(cfg)
    assert {p["path_status"] for p in table(cfg, "source_paths")} == {"present"}
    assert ("VX9-01-11", "EVENT_FOLDER_MISSING") in flags(cfg, "auto_cleared")
    assert ("VX9-01-11", "EVENT_FOLDER_MISSING") not in flags(cfg)


def test_raw_root_unavailable_aborts_and_preserves_dataset(cfg, raw):
    populate(raw)
    run_ingest(cfg)
    pointer = (cfg.output_dir / "CURRENT.json").read_text()
    shutil.rmtree(raw)
    with pytest.raises(IngestError, match="not available"):
        run_ingest(cfg)
    assert (cfg.output_dir / "CURRENT.json").read_text() == pointer
    assert {p["path_status"] for p in table(cfg, "source_paths")} == {"present"}


def test_empty_root_guard(cfg, raw):
    populate(raw)
    run_ingest(cfg)
    shutil.rmtree(raw / "VX9-01-11")
    with pytest.raises(IngestError, match="no event folders"):
        run_ingest(cfg)
    run_ingest(replace(cfg, allow_empty_root=True))
    assert {p["path_status"] for p in table(cfg, "source_paths")} == {"missing"}


def test_partial_sync_is_deferred_then_retried_successfully(cfg, raw):
    write_file(raw / "EV" / "ok.pdf", make_pdf_bytes("ok"))
    partial = make_pdf_bytes("big")
    write_file(raw / "EV" / "syncing.pdf", partial[:-20])  # download in progress
    s1 = run_ingest(cfg)
    assert s1.stats["deferred_files"] == 1 and s1.stats["files_seen_ok"] == 1
    assert len(table(cfg, "source_registry")) == 1  # partial file NOT registered under a transient checksum
    (fail,) = table(cfg, "ingestion_failures")
    assert (fail["code"], fail["status"], fail["relative_path"]) == ("PDF_MISSING_EOF", "open", "EV/syncing.pdf")
    # same failure again: the table row is unchanged (idempotent), file still retried
    snap = store.load_current(cfg.output_dir)
    assert not run_ingest(cfg).changed and store.load_current(cfg.output_dir) == snap
    # sync completes
    write_file(raw / "EV" / "syncing.pdf", partial)
    s3 = run_ingest(cfg)
    assert s3.stats["failures_resolved"] == 1 and len(table(cfg, "source_registry")) == 2
    (fail,) = table(cfg, "ingestion_failures")
    assert fail["status"] == "resolved" and fail["resolved_run_id"] == s3.run_id


def test_deferred_file_does_not_mark_its_earlier_record_missing(cfg, raw):
    write_file(raw / "EV" / "r.pdf", make_pdf_bytes("v1"))
    run_ingest(cfg)
    write_file(raw / "EV" / "r.pdf", make_pdf_bytes("v2")[:-20])  # being re-synced, incomplete
    run_ingest(cfg)
    (p,) = table(cfg, "source_paths")
    assert p["path_status"] == "present"  # not "missing": it was simply not observable
    assert ("EV", "SOURCE_PATH_MISSING") not in flags(cfg)


def test_ready_marker_gating_and_release(cfg, raw):
    cfg = replace(cfg, require_ready_marker=True)
    write_file(raw / "EV" / "a.pdf", make_pdf_bytes("a"))
    s = run_ingest(cfg)
    assert s.stats["events_awaiting_ready"] == 1 and table(cfg, "source_registry") == []
    assert table(cfg, "ingestion_failures")[0]["code"] == "AWAITING_READY_MARKER"
    write_file(raw / "EV" / "READY.txt", "")
    s = run_ingest(cfg)
    assert len(table(cfg, "source_registry")) == 1
    assert table(cfg, "ingestion_failures")[0]["status"] == "resolved"
    assert table(cfg, "events")[0]["ready_marker_present"] is True


def test_event_without_documents_is_allowed_and_flagged(cfg, raw):
    (raw / "EMPTY-EVENT").mkdir()
    run_ingest(cfg)
    assert [e["event_id"] for e in table(cfg, "events")] == ["EMPTY-EVENT"]
    assert ("EMPTY-EVENT", "EVENT_FOLDER_HAS_NO_DOCUMENTS") in flags(cfg)


def test_case_only_difference_in_ids_flagged_not_merged(cfg, raw):
    write_file(raw / "VX9-01-11" / "a.pdf", make_pdf_bytes("a"))
    run_ingest(cfg)
    # simulate a second sync location that differs only by case (separate prior event row)
    d = store.load_current(cfg.output_dir)
    d["events"].append({**d["events"][0], "event_id": "vx9-01-11"})
    store.publish(cfg.output_dir, d, "manual")
    run_ingest(cfg)
    assert ("VX9-01-11", "EVENT_ID_CASE_COLLISION") in flags(cfg)
    assert {e["event_id"] for e in table(cfg, "events")} == {"VX9-01-11", "vx9-01-11"}


def test_raw_directory_is_never_modified(cfg, raw):
    populate(raw)
    write_file(raw / "EV2" / "~$tmp.docx", "junk")
    before = tree_state(raw)
    run_ingest(cfg)
    run_ingest(cfg)
    assert tree_state(raw) == before


def test_failed_validation_publishes_nothing(cfg, raw, monkeypatch):
    populate(raw)
    run_ingest(cfg)
    pointer = (cfg.output_dir / "CURRENT.json").read_text()
    write_file(raw / "VX9-01-11" / "extra.pdf", make_pdf_bytes("extra"))
    import abc_pipeline.ingest as ing
    monkeypatch.setattr(ing, "validate_dataset", lambda t: ["synthetic violation"])
    with pytest.raises(IngestError, match="synthetic violation"):
        run_ingest(cfg)
    assert (cfg.output_dir / "CURRENT.json").read_text() == pointer


def test_concurrent_run_is_refused(cfg, raw):
    populate(raw)
    cfg.output_dir.mkdir(parents=True)
    import os
    (cfg.output_dir / ".ingest.lock").write_text(f"pid={os.getpid()}")      # a live holder (M5: dead holders are taken over)
    with pytest.raises(RuntimeError, match="active"):
        run_ingest(cfg)


def test_failed_run_is_logged(cfg, raw):
    import json
    shutil.rmtree(raw)
    with pytest.raises(IngestError):
        run_ingest(cfg)
    rec = json.loads((cfg.output_dir / "logs" / "runs.jsonl").read_text().splitlines()[-1])
    assert rec["status"] == "failed" and "not available" in rec["error"]
    assert not (cfg.output_dir / ".ingest.lock").exists()
