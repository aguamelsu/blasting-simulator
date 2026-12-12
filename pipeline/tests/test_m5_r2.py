"""M5 R2: targeted ingestion integrity and recovery corrections (M5-01 .. M5-05). Invented documents only.

Each block starts from the independent reviewer's reproduction of the defect."""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import abc_pipeline
from abc_pipeline import devingest, extract, runlog, store
from abc_pipeline.errors import ExtractionError
from abc_pipeline.extractors import EXTRACTORS, ooxml
from abc_pipeline.hashing import sha256_file
from abc_pipeline.ingest import IngestError, run_ingest
from abc_pipeline.runlog import RunLock
from abc_pipeline.syncplan import Selection
from conftest import write_file
from m5_fixtures import Env, nomis_pdf, standard_event
from synthetic import Recording

CHANGED_PPV = "0.099 in/s 0.022 in/s 0.033 in/s"
DWG = b"AC1027" + b"abcd"


@pytest.fixture
def env(tmp_path, raw) -> Env:
    return Env(tmp_path, raw)


def cache_file(root: Path, source_id: str) -> Path:
    return root / extract.CACHE_DIR / f"{source_id}.json"


def staged_files(root: Path) -> list[Path]:
    return [p for p in (root / extract.STAGING_DIR).rglob("*") if p.is_file()]


def sid_of(env: Env, rel: str) -> str:
    return sha256_file(env.raw / rel)


def radial(tables) -> list[float]:
    return sorted(m["value"] for m in tables["deployment_measurements"]
                  if m["metric"] == "ppv" and m["channel_native"] == "Radial")


def parse_rows(tables, status=None) -> list[dict]:
    return [f for f in tables["ingestion_failures"] if status is None or f["status"] == status]


def failing(code="TRANSIENT_TEST", calls=None):
    """An extractor that fails, recording its calls."""
    def fn(path, classified):
        if calls is not None:
            calls.append(path.name)
        raise ExtractionError(code, "simulated temporary problem")
    return fn


def break_extractor(monkeypatch, doc_type="nomis_event_report_pdf", calls=None):
    monkeypatch.setitem(EXTRACTORS, doc_type, (EXTRACTORS[doc_type][0], failing(calls=calls)))


# =========================================================================== M5-01: verified source bytes
def test_m501_a_file_replaced_after_discovery_is_never_cached_under_the_old_identity(tmp_path):
    path = write_file(tmp_path / "report.pdf", nomis_pdf())
    original = sha256_file(path)
    write_file(path, nomis_pdf(ppv=CHANGED_PPV))
    with pytest.raises(ExtractionError, match="SOURCE_CHANGED"):
        extract.extract_source(tmp_path / "out", original, path)
    assert not cache_file(tmp_path / "out", original).exists()
    assert extract.cache_status(tmp_path / "out", original).state == "absent"
    assert staged_files(tmp_path / "out") == []


def test_m501_a_change_during_processing_does_not_reach_the_extracted_evidence(tmp_path, monkeypatch):
    path = write_file(tmp_path / "report.pdf", nomis_pdf())
    original = sha256_file(path)
    version, real = EXTRACTORS["nomis_event_report_pdf"]
    seen = {}

    def change_then_extract(staged, classified):
        write_file(path, nomis_pdf(ppv=CHANGED_PPV))              # the original changes while it is being processed
        seen["name"], seen["path"] = staged.name, staged
        return real(staged, classified)
    monkeypatch.setitem(EXTRACTORS, "nomis_event_report_pdf", (version, change_then_extract))
    entry = extract.extract_source(tmp_path / "out", original, path)
    assert [m.value for m in entry.extraction.measurements if m.channel_native == "Radial" and m.metric == "ppv"] == [0.011]
    assert seen["name"] == "report.pdf" and seen["path"] != path            # a private copy under the same file name
    assert staged_files(tmp_path / "out") == []
    assert path.read_bytes() == nomis_pdf(ppv=CHANGED_PPV)                  # the original is never written


def test_m501_embedded_assets_come_from_the_same_verified_bytes(tmp_path, monkeypatch):
    path = write_file(tmp_path / "plan.dwg", DWG)
    original = sha256_file(path)
    real = ooxml.store_assets

    def change_then_store(output_dir, staged, ex):
        write_file(path, b"AC1027" + b"wxyz")
        return real(output_dir, staged, ex)
    monkeypatch.setattr(ooxml, "store_assets", change_then_store)
    entry = extract.extract_source(tmp_path / "out", original, path)
    [asset] = entry.extraction.assets
    assert (tmp_path / "out" / asset["path"]).read_bytes() == DWG


def test_m501_input_changed_between_discovery_and_extraction_is_deferred_then_ingested(env, monkeypatch):
    env.put("EV1/nomis.pdf", nomis_pdf())
    original = sid_of(env, "EV1/nomis.pdf")
    real = extract.run_extraction

    def change_first(*args, **kwargs):
        env.put("EV1/nomis.pdf", nomis_pdf(ppv=CHANGED_PPV))
        return real(*args, **kwargs)
    monkeypatch.setattr(extract, "run_extraction", change_first)
    rep = env.ingest()
    assert [f["code"] for f in rep.failures] == ["SOURCE_CHANGED"]
    t = env.state()
    assert t["source_registry"] == [] and t["deployment_measurements"] == []
    assert [(f["stage"], f["code"], f["status"]) for f in t["ingestion_failures"]] == [("read", "CHANGED_DURING_READ", "open")]
    assert not cache_file(env.dev, original).exists()
    monkeypatch.undo()
    env.ingest()
    t = env.state()
    assert radial(t) == [0.099] and [r["source_id"] for r in t["source_registry"]] == [sid_of(env, "EV1/nomis.pdf")]
    assert parse_rows(t, "open") == []


def test_m501_an_intact_second_copy_is_used_when_the_first_changes(env, monkeypatch):
    env.put("EV1/a.pdf", nomis_pdf())
    env.put("EV1/b.pdf", nomis_pdf())
    real = extract.run_extraction

    def change_one_copy(*args, **kwargs):
        env.put("EV1/a.pdf", nomis_pdf(ppv=CHANGED_PPV))                # the copy that would be read first
        return real(*args, **kwargs)
    monkeypatch.setattr(extract, "run_extraction", change_one_copy)
    rep = env.ingest()
    assert radial(env.state()) == [0.011] and [f["code"] for f in rep.failures] == []
    assert [p["relative_path"] for p in env.state()["source_paths"]] == ["EV1/b.pdf"]     # the changed copy is deferred


# =========================================================================== M5-02: stored file content
def make_asset_entry(tmp_path):
    out = tmp_path / "out"
    path = write_file(tmp_path / "plan.dwg", DWG)
    sid = sha256_file(path)
    entry = extract.extract_source(out, sid, path)
    return out, sid, path, out / entry.extraction.assets[0]["path"]


def alter_waveform(path: Path) -> None:
    """Structurally valid Parquet with the same columns and row count, one sample changed."""
    table = pq.read_table(path)
    name = [c for c in table.column_names if c != "sample_index"][0]
    values = table[name].to_pylist()
    values[3] += 0.5
    pq.write_table(table.set_column(table.column_names.index(name), name, pa.array(values, type=pa.float64())), path)


def test_m502_same_size_asset_corruption_invalidates_the_stored_extraction_and_is_repaired(tmp_path):
    out, sid, path, asset = make_asset_entry(tmp_path)
    asset.write_bytes(b"AC1027" + b"wxyz")
    status = extract.cache_status(out, sid)
    assert status.state == "invalid" and "asset" in " ".join(status.reasons)
    entries, failures, stats = extract.run_extraction(out, [sid], {sid: path})
    assert failures == [] and stats["reprocessed"] == 1 and asset.read_bytes() == DWG
    assert extract.cache_status(out, sid).state == "valid"


def test_m502_altered_waveform_samples_are_detected_and_repaired_from_the_source(env):
    standard_event(env)
    env.ingest()
    before = env.pointer()["snapshot_id"]
    wf = next((env.dev / "waveforms").rglob("*.parquet"))
    rows = pq.read_metadata(wf).num_rows
    alter_waveform(wf)
    assert pq.read_metadata(wf).num_rows == rows
    plan = env.ingest(dry_run=True)
    assert plan.source_plan["reprocess"] >= 1 and any("waveform" in r for r in plan.reprocess_reasons)
    env.ingest()
    assert env.pointer()["snapshot_id"] == before and devingest.verify(env.dev)[0]


def test_m502_damaged_evidence_without_its_source_aborts_publication(env):
    env.put("EV1/plan.dwg", DWG)
    env.ingest()
    before = (env.dev / "CURRENT.json").read_bytes()
    env.remove("EV1/plan.dwg")
    next((env.dev / "assets").rglob("*.dwg")).write_bytes(b"AC1027" + b"wxyz")
    with pytest.raises(IngestError, match="nothing was published"):
        env.ingest()
    assert (env.dev / "CURRENT.json").read_bytes() == before


def test_m502_a_shared_waveform_is_repaired_by_whichever_source_is_available(env):
    standard_event(env)
    env.ingest()
    env.remove("EV1/full.csv")                                     # the stripped copy holds the same numbers
    alter_waveform(next((env.dev / "waveforms").rglob("*.parquet")))
    env.ingest()
    assert devingest.verify(env.dev)[0]


def test_m502_verify_all_snapshots_checks_the_files_each_snapshot_references(env):
    standard_event(env)
    env.ingest()
    env.put("EV2/nomis.pdf", nomis_pdf(event_no=13))
    env.ingest()
    ok, lines = devingest.verify(env.dev, all_snapshots=True)
    history = [l for l in lines if l.startswith("snapshot ")]
    assert ok and history and all("tables verified" in l and "referenced files" in l for l in history)
    next((env.dev / "waveforms").rglob("*.parquet")).unlink()
    ok, lines = devingest.verify(env.dev, all_snapshots=True)
    assert not ok and any(l.startswith("snapshot ") and "referenced files FAILED" in l for l in lines)
    ok, lines = devingest.verify(env.dev, all_snapshots=True, deep=False)
    assert all("not checked" in l for l in lines if l.startswith("snapshot "))


def test_m502_production_verify_reports_referenced_files(cfg, raw, capsys):
    from abc_pipeline import cli
    write_file(raw / "EV1" / "plan.dwg", DWG)
    run_ingest(cfg)
    args = ["verify", "--all-snapshots", "--raw-dir", str(cfg.raw_dir), "--output-dir", str(cfg.output_dir)]
    assert cli.main(args) == 0
    assert "referenced files: 0 waveform and 1 asset file(s) present and intact" in capsys.readouterr().out
    next((cfg.output_dir / "assets").rglob("*.dwg")).write_bytes(b"AC1027" + b"wxyz")
    assert cli.main(args) == 3
    assert "checksum mismatch" in capsys.readouterr().out


def test_m502_one_run_verifies_each_stored_file_once(env, monkeypatch):
    from abc_pipeline import waveforms
    standard_event(env)
    env.ingest()
    calls = []
    real = waveforms.verify_file

    def counting(output_dir, rel, expected_fp=None, expected_rows=None, deep=True):
        if deep:
            calls.append(rel)
        return real(output_dir, rel, expected_fp, expected_rows, deep)
    monkeypatch.setattr(waveforms, "verify_file", counting)
    env.ingest()
    assert len(calls) == len(set(calls)) == 1


# =========================================================================== M5-03: run lock
def dead_pid() -> int:
    return int(subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"], capture_output=True,
                              text=True).stdout)


def stale_lock(directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    lock = directory / ".ingest.lock"
    lock.write_text(json.dumps({"pid": dead_pid(), "host": socket.gethostname()}))
    return lock


def test_m503_a_contender_interleaved_with_stale_lock_recovery_cannot_also_acquire(tmp_path, monkeypatch):
    lock = stale_lock(tmp_path / "db")
    real = os.replace
    outcome = {}

    def paused_before_replace(src, dst):
        if Path(src) == lock and not outcome:                      # writer B has judged the holder dead: pause it here
            outcome["contender"] = "pending"
            try:
                RunLock(tmp_path / "db").__enter__()               # writer A recovers the same stale lock meanwhile
                outcome["contender"] = "acquired"
            except RuntimeError:
                outcome["contender"] = "refused"
        return real(src, dst)
    monkeypatch.setattr(os, "replace", paused_before_replace)
    with RunLock(tmp_path / "db"):
        assert outcome["contender"] == "refused"
        assert json.loads(lock.read_text())["pid"] == os.getpid()
    assert not lock.exists()


def test_m503_release_removes_only_its_own_record(tmp_path):
    held = RunLock(tmp_path)
    held.__enter__()
    (tmp_path / ".ingest.lock").write_text(json.dumps({"pid": os.getpid(), "host": socket.gethostname(), "token": "other"}))
    held.__exit__(None, None, None)
    assert json.loads((tmp_path / ".ingest.lock").read_text())["token"] == "other"


HOLD = "import os, sys, time; from abc_pipeline.runlog import RunLock; RunLock(sys.argv[1]).__enter__(); " \
       "print(os.getpid(), flush=True); time.sleep(120)"


def acquire_after_death(directory: Path) -> None:
    """Windows frees a dead process's file locks shortly after it ends, not necessarily at once."""
    for _ in range(100):
        try:
            with RunLock(directory):
                return
        except RuntimeError:
            time.sleep(0.1)
    with RunLock(directory):
        pass


def test_m503_another_process_is_excluded_until_it_dies_even_if_its_record_is_lost(tmp_path):
    env_ = os.environ | {"PYTHONPATH": str(Path(abc_pipeline.__file__).parents[1])}
    holder = subprocess.Popen([sys.executable, "-c", HOLD, str(tmp_path)], stdout=subprocess.PIPE, text=True, env=env_)
    try:
        pid = int(holder.stdout.readline())     # the interpreter holding the lock (a venv python.exe is only a launcher)
        with pytest.raises(RuntimeError, match="active"):
            RunLock(tmp_path).__enter__()
        (tmp_path / ".ingest.lock").unlink()                       # deleting the record does not admit a second writer
        with pytest.raises(RuntimeError, match="active"):
            RunLock(tmp_path).__enter__()
        os.kill(pid, signal.SIGTERM)                               # the run dies without releasing anything itself
    finally:
        holder.kill()
        holder.wait(timeout=30)
    acquire_after_death(tmp_path)                                  # the operating system released the killed run's lock


def test_m503_a_refused_or_failed_acquisition_leaves_nothing_held(tmp_path, monkeypatch):
    lock = tmp_path / ".ingest.lock"
    lock.write_text("not a lock record")
    with pytest.raises(RuntimeError, match="cannot be checked"):
        RunLock(tmp_path).__enter__()
    lock.unlink()

    def no_space(*a, **k):
        raise OSError(28, "no space")
    monkeypatch.setattr(runlog.json, "dumps", no_space)
    with pytest.raises(OSError, match="no space"):
        RunLock(tmp_path).__enter__()
    assert not lock.exists()
    monkeypatch.undo()
    with RunLock(tmp_path):
        pass


@pytest.mark.parametrize("pid", [0, -1])
def test_m503_an_impossible_process_id_is_unclassifiable_and_not_taken_over(tmp_path, pid):
    (tmp_path / ".ingest.lock").write_text(json.dumps({"pid": pid, "host": socket.gethostname()}))
    with pytest.raises(RuntimeError, match="cannot be checked"):
        RunLock(tmp_path).__enter__()


class FakeKernel32:
    def __init__(self, handle, query_ok=True, exit_code=259):
        self.handle, self.query_ok, self.exit_code, self.closed = handle, query_ok, exit_code, 0

    def OpenProcess(self, access, inherit, pid):
        return self.handle

    def GetExitCodeProcess(self, handle, ref):
        ref._obj.value = self.exit_code
        return self.query_ok

    def CloseHandle(self, handle):
        self.closed += 1


@pytest.mark.parametrize("kernel,error,expected", [
    (FakeKernel32(0), 87, "absent"),                               # ERROR_INVALID_PARAMETER: no such process
    (FakeKernel32(0), 5, "running"),                               # access denied: it exists
    (FakeKernel32(0), 1450, "unknown"),                            # any other API error proves nothing
    (FakeKernel32(7, query_ok=False), 0, "unknown"),
    (FakeKernel32(7, exit_code=259), 0, "running"),
    (FakeKernel32(7, exit_code=0), 0, "absent"),
])
def test_m503_windows_liveness_only_reports_absence_when_it_is_confirmed(kernel, error, expected):
    assert runlog._windows_process_state(1234, kernel, lambda: error) == expected


def test_m503_real_process_states():
    assert runlog.process_state(os.getpid()) == "running"
    assert runlog.process_state(dead_pid()) == "absent"


# =========================================================================== M5-04: failed reprocessing stays pending
def test_m504_a_failed_forced_extraction_is_attempted_again_by_an_ordinary_run(tmp_path, monkeypatch):
    out = tmp_path / "out"
    path = write_file(tmp_path / "report.pdf", nomis_pdf())
    sid = sha256_file(path)
    extract.extract_source(out, sid, path)
    calls: list[str] = []
    break_extractor(monkeypatch, calls=calls)
    for force in ({sid}, frozenset()):                             # the request, then an ordinary run
        entries, failures, stats = extract.run_extraction(out, [sid], {sid: path}, force)
        assert [f.code for f in failures] == ["REPROCESS_FAILED"] and "TRANSIENT_TEST" in failures[0].detail
        assert entries[sid].extraction is not None and stats["reprocess_failed_kept_previous"] == 1
        assert stats["from_cache"] == 0 and stats["reprocessed"] == 0
    assert len(calls) == 2
    monkeypatch.undo()
    entries, failures, stats = extract.run_extraction(out, [sid], {sid: path})
    assert failures == [] and stats["reprocessed"] == 1
    assert extract.run_extraction(out, [sid], {sid: path})[2]["from_cache"] == 1


def test_m504_plan_status_report_and_execution_agree_until_it_really_succeeds(env, monkeypatch):
    env.put("EV1/nomis.pdf", nomis_pdf())
    env.ingest()
    sid = sid_of(env, "EV1/nomis.pdf")
    measured = env.state()["deployment_measurements"]
    break_extractor(monkeypatch)
    first = env.ingest(reprocess=Selection(sources=(sid,)))
    assert [f["code"] for f in first.failures] == ["REPROCESS_FAILED"]
    for _ in range(2):
        t = env.state()
        assert t["deployment_measurements"] == measured                        # earlier interpretation preserved
        [row] = parse_rows(t)
        assert (row["stage"], row["code"], row["status"]) == ("parse", "REPROCESS_FAILED", "open")
        assert "retained" in row["detail"]
        assert any(l.startswith("reprocessing pending") and l.endswith(": 1") for l in devingest.status(env.dev))
        plan = env.ingest(dry_run=True)
        assert plan.source_plan["reprocess"] == 1 and plan.source_plan["reuse"] == 0
        assert any("pending" in r for r in plan.reprocess_reasons)
        rep = env.ingest()                                                     # ordinary run: a real new attempt
        assert [f["code"] for f in rep.failures] == ["REPROCESS_FAILED"]
    monkeypatch.undo()
    rep = env.ingest()
    assert rep.failures == [] and rep.execution["reprocessed"] == 1
    assert [f["status"] for f in parse_rows(env.state())] == ["resolved"]
    assert env.ingest(dry_run=True).source_plan["reuse"] == 1
    assert not any(l.startswith("reprocessing pending") for l in devingest.status(env.dev))


def test_m504_an_interrupted_reprocessing_request_stays_pending(env, monkeypatch):
    standard_event(env)
    env.ingest()

    def stop(output_dir, source_id, path):
        raise KeyboardInterrupt()
    monkeypatch.setattr(extract, "extract_source", stop)
    with pytest.raises(KeyboardInterrupt):
        env.ingest(reprocess=Selection(everything=True))
    monkeypatch.undo()
    assert env.ingest(dry_run=True).source_plan["reprocess"] == 3
    assert env.ingest().execution["reprocessed"] == 3
    assert env.ingest(dry_run=True).source_plan["reuse"] == 3


# =========================================================================== M5-05: established evidence never vanishes
def established(env: Env, rel="EV1/nomis.pdf", data: bytes | None = None):
    env.put(rel, data or nomis_pdf())
    env.ingest()
    sid = sid_of(env, rel)
    return sid, (env.dev / "CURRENT.json").read_bytes()


def assert_refused(env: Env, pointer_before: bytes, sid: str):
    with pytest.raises(IngestError, match="nothing was published") as info:
        env.ingest()
    assert sid[:12] in str(info.value) and "Restore" in str(info.value)
    assert (env.dev / "CURRENT.json").read_bytes() == pointer_before
    assert devingest.verify(env.dev)[0]
    assert radial(env.state()) == [0.011]


@pytest.mark.parametrize("damage", ["missing", "unreadable"])
def test_m505_parsed_source_unavailable_without_a_usable_cache_is_refused(env, damage):
    sid, pointer = established(env)
    env.remove("EV1/nomis.pdf")
    cached = cache_file(env.dev, sid)
    cached.unlink() if damage == "missing" else cached.write_text("{not json")
    plan = env.ingest(dry_run=True)
    assert plan.source_plan["blocked"] == 1 and any("refused" in w for w in plan.warnings)
    assert any("publication blocked" in l for l in devingest.status(env.dev))
    assert_refused(env, pointer, sid)


def test_m505_recovery_by_restoring_the_source_or_the_cache(env):
    sid, pointer = established(env)
    saved = cache_file(env.dev, sid).read_bytes()
    env.remove("EV1/nomis.pdf")
    cache_file(env.dev, sid).unlink()
    assert_refused(env, pointer, sid)
    cache_file(env.dev, sid).write_bytes(saved)                    # (1) the stored extraction is restored
    env.ingest()
    assert radial(env.state()) == [0.011]
    cache_file(env.dev, sid).unlink()
    env.put("EV1/nomis.pdf", nomis_pdf())                          # (2) the source is restored
    env.ingest()
    assert radial(env.state()) == [0.011] and cache_file(env.dev, sid).is_file()


def test_m505_available_source_without_a_cache_is_read_again(env):
    sid, _pointer = established(env)
    cache_file(env.dev, sid).unlink()
    plan = env.ingest(dry_run=True)
    assert plan.source_plan["reprocess"] == 1 and any("missing" in r for r in plan.reprocess_reasons)
    rep = env.ingest()
    assert rep.execution["reprocessed"] == 1 and not rep.failures and radial(env.state()) == [0.011]


def test_m505_available_source_that_cannot_be_read_again_is_refused(env, monkeypatch):
    sid, pointer = established(env)
    cache_file(env.dev, sid).unlink()
    break_extractor(monkeypatch)
    assert_refused(env, pointer, sid)


def test_m505_never_extracted_content_may_be_unavailable(env):
    good = Recording().csv_stripped().splitlines()
    env.put("EV1/broken.csv", "\r\n".join(good[:50]) + "\r\n0.01,abc,0.02,0.0\r\n")     # fails on its first attempt
    env.ingest()
    env.remove("EV1/broken.csv")
    rep = env.ingest()
    assert not rep.failures and [r["parse_status"] for r in env.state()["source_registry"]] == ["parse_failed"]


def test_m505_registered_only_content_may_be_unavailable_without_its_cache(env):
    sid, _pointer = established(env, "EV1/notes.txt", b"just notes\n")
    env.remove("EV1/notes.txt")
    cache_file(env.dev, sid).unlink()
    env.ingest()
    t = env.state()
    assert [r["parse_status"] for r in t["source_registry"]] == ["registered_only"]
    assert [f["status"] for f in t["review_flags"] if f["code"] == "DOCUMENT_NOT_EXTRACTED"] == ["open"]  # not auto-cleared


def test_m505_reviewer_reproduction_on_the_production_path(cfg, raw):
    path = write_file(raw / "EV1" / "nomis.pdf", nomis_pdf())
    sid = sha256_file(path)
    run_ingest(cfg)
    rows = {n: len(r) for n, r in store.load_current(cfg.output_dir).items()}
    assert rows["field_assertions"] and rows["deployment_measurements"] == 5 and rows["deployments"] == 1
    pointer = (cfg.output_dir / "CURRENT.json").read_bytes()
    path.unlink()
    cache_file(cfg.output_dir, sid).unlink()
    with pytest.raises(IngestError, match="nothing was published"):
        run_ingest(cfg)
    assert (cfg.output_dir / "CURRENT.json").read_bytes() == pointer
    assert {n: len(r) for n, r in store.load_current(cfg.output_dir).items()} == rows
