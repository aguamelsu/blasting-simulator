"""M5: incremental ingestion, controlled reprocessing, synchronisation and recovery, end to end.

Every test drives the REAL operational pipeline (``devingest.run``: discovery -> plan -> extraction -> derivation ->
M4C/M4D/M4E -> validated atomic development snapshot) on invented documents, with an isolated SYNTHETIC governance store.
"""

from __future__ import annotations

import hashlib
import json
import socket
import subprocess
import sys

import pytest

from abc_pipeline import devingest, devstore, extract, store
from abc_pipeline.equivalence import present_evidence_view, scientific_view
from abc_pipeline.errors import ExtractionError
from abc_pipeline.extractors import EXTRACTORS
from abc_pipeline.governance import GovernanceStore
from abc_pipeline.governance.fingerprint import measurement_key
from abc_pipeline.ingest import IngestError
from abc_pipeline.syncplan import Selection, SelectionError
from conftest import write_file
from governance_fixtures import with_engineer
from m4e_fixtures import UNIT, put
from m5_fixtures import Env, legacy_nomis, nomis_pdf, standard_event
from synthetic import Recording


@pytest.fixture
def env(tmp_path, raw) -> Env:
    return Env(tmp_path, raw)


def digest_tree(root) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def sid(env: Env, name: str) -> str:
    return next(p["source_id"] for p in env.state()["source_paths"] if p["relative_path"].endswith(name)
                and p["path_status"] == "present")


# ------------------------------------------------------------------------------------------- initial / unchanged
def test_initial_ingestion_publishes_a_verified_development_snapshot(env):
    standard_event(env)
    env.put("EV1/nomis.pdf", nomis_pdf())
    rep = env.ingest()
    assert rep.occurrences["new"] == 4 and rep.occurrences_discovered == 4 and rep.distinct_contents == 4
    assert rep.publication["outcome"] == "published" and rep.publication["schema"] == devstore.DEV_SCHEMA_ID
    assert rep.execution["extracted_new"] == 4 and rep.execution["from_cache"] == 0 and not rep.failures
    assert rep.waveforms == {"written": 1, "reused": 1}                  # full export written, identical stripped copy reused
    assert devingest.verify(env.dev, all_snapshots=True)[0]
    assert env.state()["eligibility_results"]                           # eligibility was (re)evaluated and published
    assert all(r["parse_status"] == "parsed" for r in env.state()["source_registry"])
    assert (env.dev / "logs" / "runs.jsonl").is_file()


def test_second_ingestion_with_unchanged_inputs_extracts_nothing_and_publishes_nothing(env):
    standard_event(env)
    first = env.ingest()
    second = env.ingest()
    assert second.publication["outcome"].startswith("unchanged") and second.publication["snapshot_id"] == first.publication["snapshot_id"]
    assert second.occurrences["unchanged"] == 3 and second.occurrences["new"] == 0
    assert second.execution["extracted_new"] == 0 and second.execution["from_cache"] == 3          # extractions avoided
    assert second.source_plan["reuse"] == 3 and second.evidence_changes == {} and second.stale_decisions == []
    assert env.pointer()["snapshot_id"] == first.publication["snapshot_id"]


def test_adding_one_source_extracts_only_that_source(env):
    standard_event(env)
    env.ingest()
    env.put("EV2/nomis.pdf", nomis_pdf(event_no=13))
    rep = env.ingest()
    assert rep.occurrences["new"] == 1 and rep.occurrences["unchanged"] == 3
    assert rep.execution["extracted_new"] == 1 and rep.execution["from_cache"] == 3
    assert {"source_registry", "source_paths", "deployments", "deployment_measurements"} <= set(rep.evidence_changes)
    assert rep.evidence_changes["source_registry"] == {"added": 1, "removed": 0, "changed": 0}


# ------------------------------------------------------------------------------------------- dry run
def test_dry_run_writes_nothing_anywhere(env):
    standard_event(env)
    plan = env.ingest(dry_run=True)                                        # before any ingestion: nothing is created
    assert plan.mode == "dry-run" and plan.occurrences["new"] == 3 and plan.source_plan["extract"] == 3
    assert not env.dev.exists() and not (env.tmp / "out").exists()
    env.ingest()
    env.put("EV1/new.pdf", Recording(serial="OTHER1", stem="OTHER1_20260101120000").pdf())
    raw_before, dev_before = digest_tree(env.raw), digest_tree(env.dev)
    plan = env.ingest(dry_run=True, reprocess=Selection(everything=True))
    assert plan.occurrences["new"] == 1 and plan.source_plan["reprocess"] == 3 and plan.source_plan["extract"] == 1
    assert plan.publication["outcome"].startswith("not published") and plan.execution == {}
    assert digest_tree(env.raw) == raw_before and digest_tree(env.dev) == dev_before     # bytes identical, no log, no cache
    assert not (env.dev / ".ingest.lock").exists()


# ------------------------------------------------------------------------------------------- occurrences
def test_modified_source_keeps_the_earlier_content_and_its_evidence(env):
    rec = standard_event(env)
    env.ingest()
    old_sid = sid(env, "report.pdf")
    env.put("EV1/report.pdf", rec.pdf(ppv_scale=1.5))
    plan = env.ingest(dry_run=True)
    assert plan.occurrences["modified"] == 1 and plan.source_plan["extract"] == 1
    rep = env.ingest()
    assert rep.occurrences["modified"] == 1 and rep.execution["extracted_new"] == 1
    t = env.state()
    rows = [p for p in t["source_paths"] if p["relative_path"] == "EV1/report.pdf"]
    assert sorted(p["path_status"] for p in rows) == ["present", "superseded"]          # history kept, not overwritten
    assert old_sid in {s["source_id"] for s in t["source_registry"]}                    # the old content stays registered
    assert any(m["source_id"] == old_sid for m in t["deployment_measurements"])         # and so does its evidence


def test_renamed_and_relocated_sources_are_recognised_without_reextraction(env):
    standard_event(env)
    before = env.ingest()
    keep = env.state()
    env.move("EV1/report.pdf", "EV1/report renamed.pdf")                     # same folder -> renamed
    env.move("EV1/full.csv", "EV1/archive/full.csv")                         # another folder -> relocated
    plan = env.ingest(dry_run=True)
    assert (plan.occurrences["renamed"], plan.occurrences["relocated"], plan.occurrences["missing"]) == (1, 1, 0)
    rep = env.ingest()
    assert rep.occurrences["renamed"] == 1 and rep.occurrences["relocated"] == 1 and rep.occurrences["new"] == 0
    assert rep.execution["extracted_new"] == 0 and rep.execution["from_cache"] == 3
    after = env.state()
    assert set(rep.evidence_changes) == {"source_paths"}                      # only where the files are changed
    names = [n for n in after if n not in ("source_paths", "governance_log_lines", "decision_effects")]
    a = scientific_view(after, [n for n in names if n in keep and n != "review_flags"])
    b = scientific_view(keep, [n for n in names if n in keep and n != "review_flags"])
    assert a == b                                                             # identical scientific interpretation
    old = [p for p in after["source_paths"] if p["relative_path"] == "EV1/report.pdf"]
    assert [p["path_status"] for p in old] == ["missing"]                     # the old occurrence is marked, not deleted
    del before


def test_identical_content_in_two_occurrences_is_one_content_and_two_provenance_records(env):
    standard_event(env)
    env.ingest()
    env.put("EV1/backup/full copy.csv", (env.raw / "EV1" / "full.csv").read_bytes())
    rep = env.ingest()
    assert rep.occurrences["duplicate"] == 1 and rep.occurrences["new"] == 0
    assert rep.source_plan["reuse"] == 3 and rep.execution["extracted_new"] == 0
    t = env.state()
    full = sid(env, "full.csv")
    assert sorted(p["relative_path"] for p in t["source_paths"] if p["source_id"] == full and p["path_status"] == "present") == \
        ["EV1/backup/full copy.csv", "EV1/full.csv"]                           # both occurrences preserved
    assert len(t["source_registry"]) == 3                                      # one content
    assert len({r["recording_id"] for r in t["recordings"] if r["record_scope"] == "candidate_group"}) == 1  # nothing merged by the copy


def test_missing_source_is_marked_and_its_evidence_is_kept(env):
    standard_event(env)
    env.ingest()
    report = sid(env, "report.pdf")
    env.remove("EV1/report.pdf")
    rep = env.ingest()
    assert rep.occurrences["missing"] == 1 and rep.source_plan["retained"] == 1
    t = env.state()
    assert [p["path_status"] for p in t["source_paths"] if p["source_id"] == report] == ["missing"]
    assert any(m["source_id"] == report for m in t["deployment_measurements"])          # nothing silently deleted
    assert any(l.startswith("stored extractions") and "valid" in l for l in devingest.status(env.dev))
    env.put("EV1/report.pdf", Recording().pdf())                                         # the file returns
    back = env.ingest()
    assert back.occurrences["restored"] == 1 and back.execution["extracted_new"] == 0


def test_whole_raw_directory_empty_is_refused_not_treated_as_mass_deletion(env):
    standard_event(env)
    env.ingest()
    for p in list(env.raw.iterdir()):
        __import__("shutil").rmtree(p)
    with pytest.raises(IngestError, match="no event folders"):
        env.ingest()
    assert devingest.verify(env.dev)[0]


# ------------------------------------------------------------------------------------------- unsupported / failures
def test_unsupported_and_malformed_sources_do_not_block_the_rest(env):
    standard_event(env)
    env.put("EV1/notes.txt", "just notes\n")                                           # recognised type without an extractor
    good = Recording().csv_stripped().splitlines()
    env.put("EV1/broken.csv", "\r\n".join(good[:50]) + "\r\n0.01,abc,0.02,0.0\r\n")    # malformed waveform
    rep = env.ingest()
    assert rep.publication["outcome"] == "published"
    assert rep.registry_status["registered_only"] == 1 and rep.registry_status["parse_failed"] == 1
    assert [f["code"] for f in rep.failures] == ["WAVEFORM_INVALID_ROW"]
    assert "failed [WAVEFORM_INVALID_ROW]" in "\n".join(rep.lines())
    t = env.state()
    assert [f["status"] for f in t["ingestion_failures"] if f["stage"] == "parse"] == ["open"]
    assert devingest.verify(env.dev)[0]
    assert any("failed [WAVEFORM_INVALID_ROW]" not in l and "parse_failed 1" in l for l in devingest.status(env.dev))


def test_failed_source_is_retried_safely_and_the_failure_resolves(env, monkeypatch):
    standard_event(env)
    env.put("EV1/extra.csv", Recording(peaks={"Tran": (80, 0.0801), "Vert": (90, 0.0642), "Long": (70, -0.0583)}).csv_stripped())
    real = EXTRACTORS["instantel_csv_stripped"]
    state = {"fail": True}

    def flaky(path, classified):
        if state["fail"] and path.name == "extra.csv":
            raise ExtractionError("TRANSIENT_TEST", "simulated temporary read problem")
        return real[1](path, classified)
    monkeypatch.setitem(EXTRACTORS, "instantel_csv_stripped", (real[0], flaky))
    first = env.ingest()
    assert [f["code"] for f in first.failures] == ["TRANSIENT_TEST"]
    n_rows = {n: len(r) for n, r in env.state().items() if n in ("source_registry", "deployment_measurements", "field_assertions")}
    plan = env.ingest(dry_run=True)
    assert plan.source_plan["retry_failed"] == 1                                       # failures are retried, never cached
    state["fail"] = False
    second = env.ingest()
    assert second.failures == [] and second.execution["extracted_new"] == 1 and second.execution["from_cache"] == 3
    t = env.state()
    assert [f["status"] for f in t["ingestion_failures"] if f["stage"] == "parse"] == ["resolved"]
    assert {n: len(t[n]) for n in n_rows}["source_registry"] == n_rows["source_registry"]      # no duplicated evidence
    assert env.ingest().publication["outcome"].startswith("unchanged")


# ------------------------------------------------------------------------------------------- reuse validity / reprocessing
def test_changed_extractor_version_reprocesses_unchanged_bytes(env, monkeypatch):
    standard_event(env)
    env.ingest()
    version, fn = EXTRACTORS["instantel_event_report_pdf"]
    monkeypatch.setitem(EXTRACTORS, "instantel_event_report_pdf", ("instantel_pdf-99", fn))
    plan = env.ingest(dry_run=True)
    assert plan.source_plan["reprocess"] == 1 and plan.source_plan["reuse"] == 2
    assert plan.reprocess_reasons == {f"extractor changed: {version} -> instantel_pdf-99": 1}
    rep = env.ingest()
    assert rep.execution["reprocessed"] == 1 and rep.execution["reprocessed_identical"] == 1      # same facts, new label
    assert rep.execution["extracted_new"] == 0 and rep.stale_decisions == []
    assert [r["parser_version"] for r in env.state()["source_registry"] if r["doc_type"] == "instantel_event_report_pdf"] == ["instantel_pdf-99"]
    assert env.ingest().source_plan["reuse"] == 3                                                  # and now it is reusable


@pytest.mark.parametrize("what,reason", [
    ("setting", "configuration numeric_date_order changed: day_first -> month_first"),
    ("dependency", "dependency pdfplumber changed:")])
def test_relevant_configuration_or_dependency_change_reprocesses(env, monkeypatch, what, reason):
    standard_event(env)
    env.ingest()
    if what == "setting":
        monkeypatch.setitem(extract.SETTINGS, "numeric_date_order", "month_first")
    else:
        real = extract._dependency_version
        monkeypatch.setattr(extract, "_dependency_version", lambda n: "99.0" if n == "pdfplumber" else real(n))
    plan = env.ingest(dry_run=True)
    assert plan.source_plan["reprocess"] >= 1 and any(r.startswith(reason) for r in plan.reprocess_reasons)
    rep = env.ingest()
    assert rep.execution["reprocessed"] == plan.source_plan["reprocess"] and rep.execution["reprocessed_changed"] == 0
    assert env.ingest().source_plan["reprocess"] == 0


def test_a_damaged_or_incompatible_stored_extraction_is_never_reused(env):
    standard_event(env)
    env.ingest()
    files = sorted((env.dev / "cache" / "extractions").glob("*.json"))
    # (1) altered content with valid JSON: its recorded SHA-256 no longer matches
    pdf_sid = sid(env, "report.pdf")
    p = env.dev / "cache" / "extractions" / f"{pdf_sid}.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    data["extraction"]["measurements"][0]["value"] = 9.99
    p.write_text(json.dumps(data), encoding="utf-8")
    # (2) a stored waveform file that vanished
    wf = next((env.dev / "waveforms").rglob("*.parquet"))
    wf.unlink()
    # (3) an entry that predates profile recording
    old = json.loads(files[0].read_text(encoding="utf-8")) if files[0] != p else None
    plan = env.ingest(dry_run=True)
    reasons = " | ".join(plan.reprocess_reasons)
    assert "does not match its recorded SHA-256" in reasons and "waveform file missing" in reasons
    rep = env.ingest()
    assert rep.execution["reprocessed"] >= 2 and not rep.failures
    assert not [m for m in env.state()["deployment_measurements"] if m["value"] == 9.99]      # the altered value never entered
    assert next((env.dev / "waveforms").rglob("*.parquet")).is_file()                          # regenerated from the source
    legacy = env.dev / "cache" / "extractions" / f"{sid(env, 'full.csv')}.json"
    d = json.loads(legacy.read_text(encoding="utf-8"))
    del d["profile"], d["extraction_sha256"]
    legacy.write_text(json.dumps(d), encoding="utf-8")
    assert "predates M5" in " ".join(env.ingest(dry_run=True).reprocess_reasons)
    del old


def test_outdated_extraction_of_an_unavailable_source_is_retained_and_reported(env, monkeypatch):
    env.put("EV1/nomis.pdf", nomis_pdf())
    env.put("EV2/nomis.pdf", nomis_pdf(event_no=13))
    env.ingest()
    version, fn = EXTRACTORS["nomis_event_report_pdf"]
    monkeypatch.setitem(EXTRACTORS, "nomis_event_report_pdf", ("nomis_pdf-99", fn))
    env.remove("EV2/nomis.pdf")
    before = {k: v for k, v in scientific_view(env.state(), ["deployment_measurements"]).items()}
    rep = env.ingest()
    assert rep.execution["retained_outdated_unavailable"] == 1 and rep.execution["reprocessed"] == 1
    assert any("older interpretation is retained" in w for w in rep.warnings)
    assert scientific_view(env.state(), ["deployment_measurements"]) == before            # the evidence was not dropped
    assert any("outdated" in l or "stale" in l for l in devingest.status(env.dev))


def test_selected_reprocessing_scopes(env):
    standard_event(env)
    env.put("EV1/nomis.pdf", nomis_pdf())
    env.ingest()
    one = sid(env, "report.pdf")
    rep = env.ingest(reprocess=Selection(sources=(one[:10],)))
    assert rep.execution["reprocessed"] == 1 and rep.execution["reprocessed_identical"] == 1
    assert rep.publication["outcome"].startswith("unchanged") and rep.stale_decisions == []      # no artificial change
    assert env.ingest(reprocess=Selection(doc_types=("nomis_event_report_pdf",))).execution["reprocessed"] == 1
    assert env.ingest(reprocess=Selection(everything=True)).execution["reprocessed"] == 4
    for bad, msg in ((Selection(sources=("abc",)), "at least 8"), (Selection(sources=("00000000",)), "no registered source"),
                     (Selection(doc_types=("nope",)), "no registered source has that document type")):
        with pytest.raises(SelectionError, match=msg):
            env.ingest(reprocess=bad)
    before = digest_tree(env.dev)
    env.remove("EV1/report.pdf")
    rep = env.ingest(dry_run=True, reprocess=Selection(sources=(one[:10],)))
    assert any("not available" in w for w in rep.warnings) and digest_tree(env.dev) == before


# ------------------------------------------------------------------------------------------- decisions and eligibility
def test_reprocessing_with_a_changed_interpretation_stales_only_the_affected_decision(tmp_path, raw, monkeypatch):
    env = Env(tmp_path, raw)
    with_engineer(env.gov)
    monkeypatch.setitem(EXTRACTORS, "nomis_event_report_pdf", ("nomis_pdf-1", legacy_nomis))     # the M3 defect
    env.put("EV1/shifted.pdf", nomis_pdf(ppv="0.011 in/s N/A 0.033 in/s", event_no=12))
    env.put("EV2/complete.pdf", nomis_pdf(event_no=13))
    env.ingest()
    d = env.state()

    def key(event, channel):
        m = next(m for m in d["deployment_measurements"] if m["deployment_id"].startswith(event) and m["metric"] == "ppv"
                 and m["channel_native"] == channel)
        return measurement_key(m)
    shifted_key, complete_key = key("EV1", "Transverse"), key("EV2", "Transverse")
    for k in (shifted_key, complete_key):
        put(env.gov, d, "measurement", k, UNIT, evidence_type="instrument_report")
    env.ingest()
    status = {e["target_key"]: e["effective_status"] for e in env.state()["decision_effects"]}
    assert status == {shifted_key: "active", complete_key: "active"}
    elig_before = {(r["rule_id"], r["target_key"]): r["inputs_sha256"] for r in env.state()["eligibility_results"]}

    monkeypatch.undo()                                                       # the corrected extractor is now current
    plan = env.ingest(dry_run=True)
    assert plan.reprocess_reasons == {"extractor changed: nomis_pdf-1 -> nomis_pdf-2": 2}
    rep = env.ingest()
    assert (rep.execution["reprocessed"], rep.execution["reprocessed_identical"], rep.execution["reprocessed_changed"]) == (2, 1, 1)
    assert len(rep.stale_decisions) == 1 and rep.decisions_total == 2           # only the changed interpretation
    after = {e["target_key"]: e["effective_status"] for e in env.state()["decision_effects"]}
    assert after == {shifted_key: "stale", complete_key: "active"}
    assert any("became stale" in l for l in rep.lines())
    labelled = {m["channel_native"] for m in env.state()["deployment_measurements"]
                if m["deployment_id"].startswith("EV1") and m["metric"] == "ppv"}
    assert labelled == {"Radial", "Vertical"}                                  # 0.033 is no longer Transverse
    elig_after = {(r["rule_id"], r["target_key"]): r["inputs_sha256"] for r in env.state()["eligibility_results"]}
    assert elig_after != elig_before and rep.eligibility_changes["results"] > 0       # eligibility was re-evaluated
    assert env.ingest().stale_decisions == []                                    # reported once, not repeatedly


def test_administrative_changes_keep_decisions_active(tmp_path, raw):
    env = Env(tmp_path, raw)
    with_engineer(env.gov)
    standard_event(env)
    env.ingest()
    d = env.state()
    m = next(m for m in d["deployment_measurements"] if m["origin"] == "instrument_reported" and m["metric"] == "ppv")
    put(env.gov, d, "measurement", measurement_key(m), UNIT, evidence_type="instrument_report")
    env.ingest()
    key = measurement_key(m)
    assert {e["target_key"]: e["effective_status"] for e in env.state()["decision_effects"]} == {key: "active"}
    env.move("EV1/report.pdf", "EV1/renamed report.pdf")                      # rename
    env.put("EV3/other.pdf", Recording(serial="ZZZ001", stem="ZZZ001_20260101120000").pdf())   # unrelated new event
    env.put("EV1/backup/full.csv", (env.raw / "EV1" / "full.csv").read_bytes())                # duplicate occurrence
    rep = env.ingest()
    assert rep.stale_decisions == []
    assert {e["target_key"]: e["effective_status"] for e in env.state()["decision_effects"]} == {key: "active"}
    again = env.ingest(reprocess=Selection(everything=True))                    # reprocessing without a relevant change
    assert again.stale_decisions == [] and again.execution["reprocessed_changed"] == 0
    assert {e["target_key"]: e["effective_status"] for e in env.state()["decision_effects"]} == {key: "active"}


# ------------------------------------------------------------------------------------------- interruption / locks
def test_interrupted_ingestion_leaves_the_previous_snapshot_and_a_retry_completes(env, monkeypatch):
    standard_event(env)
    first = env.ingest()
    env.put("EV2/nomis.pdf", nomis_pdf(event_no=13))
    env.put("EV3/other.pdf", Recording(serial="ZZZ001", stem="ZZZ001_20260101120000").pdf())
    real = extract.extract_source
    calls = {"n": 0}

    def interrupted(output_dir, source_id, path):
        calls["n"] += 1
        if calls["n"] == 2:
            raise KeyboardInterrupt()                                           # the operator stops the run mid-extraction
        return real(output_dir, source_id, path)
    monkeypatch.setattr(extract, "extract_source", interrupted)
    with pytest.raises(KeyboardInterrupt):
        env.ingest()
    monkeypatch.undo()
    assert env.pointer()["snapshot_id"] == first.publication["snapshot_id"]            # previous snapshot untouched
    assert not (env.dev / ".ingest.lock").exists()                                     # lock released
    assert devingest.verify(env.dev)[0]
    assert "KeyboardInterrupt" in (env.dev / "logs" / "runs.jsonl").read_text(encoding="utf-8")
    retry = env.ingest()                                                                # safe to simply run again
    assert retry.publication["outcome"] == "published"
    assert retry.execution["from_cache"] == 4 and retry.execution["extracted_new"] == 1       # one source was already done
    (env.tmp / "clean").mkdir()
    clean = Env(env.tmp / "clean", raw=env.raw, gov=env.gov)
    clean.ingest()
    assert scientific_view(clean.state(), ["source_registry", "deployment_measurements", "field_assertions", "recordings"]) == \
        scientific_view(env.state(), ["source_registry", "deployment_measurements", "field_assertions", "recordings"])


def test_leftovers_of_a_crashed_run_are_removed_under_the_lock(env):
    standard_event(env)
    env.ingest()
    (env.dev / "snapshots" / ".tmp-crashed-1").mkdir()
    (env.dev / "snapshots" / ".tmp-crashed-1" / "x").write_text("partial")
    (env.dev / "CURRENT.json..tmp-abc").write_text("{}")
    (env.dev / "waveforms" / ".tmp-deadbeef").mkdir()
    env.ingest()
    assert not list((env.dev / "snapshots").glob(".tmp-*")) and not list(env.dev.glob("CURRENT.json.*"))
    assert not list((env.dev / "waveforms").glob(".tmp-*"))


def test_concurrent_writer_is_refused_and_a_crashed_writers_lock_is_taken_over(env):
    standard_event(env)
    env.ingest()
    lock = env.dev / ".ingest.lock"
    lock.write_text(json.dumps({"pid": __import__("os").getpid(), "host": socket.gethostname()}))     # a live holder
    def evidence(root):                                         # the refused runs may only append to the operational logs
        return {k: v for k, v in digest_tree(root).items() if not k.startswith("logs/") and k != ".ingest.lock"}
    before = evidence(env.dev)
    with pytest.raises(RuntimeError, match="active"):
        env.ingest()
    lock.write_text(json.dumps({"pid": 4, "host": "ANOTHER-COMPUTER"}))                                # cannot be checked
    with pytest.raises(RuntimeError, match="cannot be checked"):
        env.ingest()
    assert evidence(env.dev) == before and json.loads(lock.read_text())["host"] == "ANOTHER-COMPUTER"   # nothing changed
    dead = subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"], capture_output=True, text=True)
    lock.write_text(json.dumps({"pid": int(dead.stdout), "host": socket.gethostname()}))               # holder has exited
    rep = env.ingest()
    assert rep.publication["outcome"].startswith("unchanged") and not lock.exists()
    assert list(env.dev.glob(".ingest.lock.stale-*"))                                                  # the old lock is kept


# ------------------------------------------------------------------------------------------- integrity / compatibility
def test_source_and_waveform_integrity_is_verified_and_damage_is_repaired_from_the_source(env):
    standard_event(env)
    env.ingest()
    wf = next((env.dev / "waveforms").rglob("*.parquet"))
    wf.write_bytes(wf.read_bytes()[:40])                                                               # truncated file
    ok, lines = devingest.verify(env.dev)
    assert not ok and any("waveform" in l for l in lines)
    rep = env.ingest()                                                                                 # reprocesses from the source
    assert rep.execution["reprocessed"] >= 1 and devingest.verify(env.dev)[0]


def test_snapshots_of_older_development_schemas_stay_readable_and_can_be_built_upon(env):
    standard_event(env)
    env.ingest()
    t = env.state()
    old = devstore.publish(env.dev, {n: t[n] for n in devingest._base_input_names() if n in t}, env.gov.read_state(), "old",
                           schema_id="4.dev-m4d.2")
    assert env.pointer()["schema_version"] == "4.dev-m4d.2"
    env.put("EV2/nomis.pdf", nomis_pdf(event_no=13))
    rep = env.ingest()                                                                                 # builds on the older snapshot
    assert rep.publication["schema"] == devstore.DEV_SCHEMA_ID and rep.execution["extracted_new"] == 1
    ok, lines = devingest.verify(env.dev, all_snapshots=True)
    assert ok and sum(l.startswith("snapshot") for l in lines) >= 2
    assert old.snapshot_id in " ".join(lines)


def test_ingestion_needs_an_initialised_governance_and_does_nothing_without_it(tmp_path, raw):
    env = Env(tmp_path, raw)
    standard_event(env)
    bare = GovernanceStore(tmp_path / "g1", tmp_path / "g2")
    with pytest.raises(IngestError, match="Governance is uninitialized"):
        devingest.run(env.cfg, dev_dir=env.dev, governance_store=bare)
    assert not env.dev.exists()
    assert devingest.run(env.cfg, dev_dir=env.dev, dry_run=True).occurrences["new"] == 3        # a preview needs none


def test_production_style_directory_is_refused_as_a_development_database(env):
    env.cfg.output_dir.mkdir(parents=True)
    (env.cfg.output_dir / "something.txt").write_text("x")
    import dataclasses
    cfg = dataclasses.replace(env.cfg, dev_dir=env.cfg.output_dir)
    with pytest.raises(Exception):                                                                      # config / devstore refuse it
        devingest.run(cfg, dev_dir=cfg.output_dir, governance_store=env.gov)
    assert (env.cfg.output_dir / "something.txt").read_text() == "x"


def test_deterministic_results_for_the_same_documents(tmp_path, raw):
    first = Env(tmp_path / "a", raw)
    standard_event(first)
    first.put("EV2/nomis.pdf", nomis_pdf(ppv="N/A 0.022 in/s 0.033 in/s", event_no=13))
    first.ingest()
    (tmp_path / "b").mkdir()
    second = Env(tmp_path / "b", raw, gov=first.gov)
    second.ingest()
    assert scientific_view(first.state()) == scientific_view(second.state())
