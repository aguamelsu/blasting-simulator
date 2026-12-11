"""M5 / D08: bounded retry of transient Windows file-sharing failures during publication; failed publication never
advances CURRENT and leaves no partial or temporary files. Synthetic data only; failures are injected (the real cause of
the earlier WinError 32 was never established, and nothing here claims one)."""

from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pytest

from abc_pipeline import devstore, fsretry, store, waveforms
from abc_pipeline.fsretry import PublicationError, RetryPolicy, is_transient, replace_with_retry
from governance_fixtures import dataset
from m5_fixtures import Env, standard_event
from governance_fixtures import Clock, new_store


def violation(winerror: int = 32) -> OSError:
    e = PermissionError(13, "The process cannot access the file because it is being used by another process")
    e.winerror = winerror
    return e


class Flaky:
    """os.replace that fails ``times`` times for destinations accepted by ``match``, then works (times=None: forever)."""

    def __init__(self, real, match, times, exc=violation):
        self.real, self.match, self.times, self.exc, self.calls = real, match, times, exc, 0

    def __call__(self, src, dst):
        if self.match(Path(dst)) and (self.times is None or self.calls < self.times):
            self.calls += 1
            raise self.exc()
        return self.real(src, dst)


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(fsretry.time, "sleep", lambda s: None)
    fsretry.COUNTERS.reset()


# --------------------------------------------------------------------------------------------- policy
def test_only_classified_transient_errors_are_retried():
    assert is_transient(violation(32)) and is_transient(violation(33))
    assert not is_transient(violation(5))                         # access denied is NOT assumed transient
    assert not is_transient(FileNotFoundError(2, "gone")) and not is_transient(OSError(28, "disk full"))
    assert not is_transient(ValueError("x"))


def test_retry_succeeds_after_transient_failures_with_bounded_growing_delays(tmp_path):
    src, dst = tmp_path / "a", tmp_path / "b"
    src.write_text("x")
    delays, calls = [], []
    state = {"n": 0}

    def replace(s, d):
        calls.append(1)
        state["n"] += 1
        if state["n"] <= 3:
            raise violation()
        os.replace(s, d)

    replace_with_retry(src, dst, replace=replace, sleep=delays.append)
    assert dst.read_text() == "x" and not src.exists() and len(calls) == 4
    assert delays == [0.05, 0.1, 0.2]
    assert fsretry.COUNTERS.snapshot() == {"operations_retried": 1, "retries": 3, "exhausted": 0}


def test_exhausted_retries_raise_with_every_attempt_and_the_original_error(tmp_path):
    src, dst = tmp_path / "a", tmp_path / "b"
    src.write_text("x")
    dst.write_text("old")
    calls = []
    with pytest.raises(PublicationError) as info:
        replace_with_retry(src, dst, policy=RetryPolicy(attempts=4), diagnostics_dir=tmp_path / "logs",
                           replace=lambda s, d: (calls.append(1), (_ for _ in ()).throw(violation()))[0])
    err = info.value
    assert len(calls) == 4 == len(err.attempts)                    # bounded: exactly the allowed attempts
    assert [a["attempt"] for a in err.attempts] == [1, 2, 3, 4]
    assert all(a["winerror"] == 32 and a["error_class"] == "PermissionError" for a in err.attempts)
    assert isinstance(err.__cause__, PermissionError) and err.__cause__.winerror == 32        # original preserved
    assert "winerror=32" in str(err) and str(dst) in str(err) and "No snapshot pointer was advanced" in str(err)
    assert dst.read_text() == "old" and src.read_text() == "x"      # destination untouched, source intact
    line = json.loads((tmp_path / "logs" / fsretry.DIAGNOSTICS_FILE).read_text().splitlines()[0])
    assert line["destination"] == str(dst) and len(line["attempts"]) == 4
    assert fsretry.COUNTERS.exhausted == 1


def test_non_transient_errors_are_raised_at_once_unchanged(tmp_path):
    for exc in (violation(5), FileNotFoundError(2, "gone"), OSError(28, "no space")):
        calls = []

        def replace(s, d, exc=exc):
            calls.append(1)
            raise exc
        with pytest.raises(type(exc)) as info:
            replace_with_retry(tmp_path / "a", tmp_path / "b", replace=replace)
        assert info.value is exc and len(calls) == 1                # no retry, no wrapping


def test_total_time_budget_bounds_the_wait(tmp_path):
    t = {"now": 0.0}
    calls = []

    def sleep(s):
        t["now"] += s

    with pytest.raises(PublicationError) as info:
        replace_with_retry(tmp_path / "a", tmp_path / "b", policy=RetryPolicy(attempts=50, base_delay_s=1.0, max_delay_s=1.0,
                                                                            budget_s=3.0),
                           replace=lambda s, d: (calls.append(1), (_ for _ in ()).throw(violation()))[0],
                           sleep=sleep, clock=lambda: t["now"])
    assert len(calls) < 50 and t["now"] <= 3.0                     # the budget stops it long before 50 attempts


# --------------------------------------------------------------------------------------------- waveform publication
def samples():
    return ["Tran", "Vert"], np.arange(20, dtype=float).reshape(10, 2) / 7


def tmp_leftovers(root: Path) -> list[Path]:
    return [p for p in (root / waveforms.WAVEFORM_DIR).glob(f"{waveforms.TMP_PREFIX}*")]


def test_waveform_publication_recovers_from_transient_sharing_violations(tmp_path, monkeypatch):
    cols, arr = samples()
    fp = waveforms.fingerprint(arr)
    flaky = Flaky(os.replace, lambda d: d.suffix == ".parquet", 2)
    monkeypatch.setattr(os, "replace", flaky)
    rel = waveforms.store_waveform(tmp_path, cols, arr, fp)
    assert flaky.calls == 2 and fsretry.COUNTERS.retries == 2
    assert waveforms.verify_file(tmp_path, rel, fp, 10, deep=True) is None      # complete and correct
    assert not tmp_leftovers(tmp_path)


def test_persistent_failure_publishes_nothing_and_cleans_up(tmp_path, monkeypatch):
    cols, arr = samples()
    fp = waveforms.fingerprint(arr)
    monkeypatch.setattr(os, "replace", Flaky(os.replace, lambda d: d.suffix == ".parquet", None))
    with pytest.raises(PublicationError, match="waveform publication"):
        waveforms.store_waveform(tmp_path, cols, arr, fp)
    assert not (tmp_path / waveforms.relative_path(fp)).exists()                 # nothing half-published
    assert not tmp_leftovers(tmp_path)
    monkeypatch.undo()
    assert waveforms.store_waveform(tmp_path, cols, arr, fp) == waveforms.relative_path(fp)    # a later retry works


def test_exhausted_retries_reuse_an_identical_destination_only_after_verification(tmp_path, monkeypatch):
    import shutil
    cols, arr = samples()
    fp = waveforms.fingerprint(arr)
    good = tmp_path / "elsewhere" / "good.parquet"
    good.parent.mkdir()
    waveforms.store_waveform(tmp_path / "other", cols, arr, fp)
    shutil.copy(tmp_path / "other" / waveforms.relative_path(fp), good)
    out = tmp_path / "out"

    def other_writer_wins(src, dst):                    # an identical file appears, and our own replace still fails
        if str(dst).endswith(".parquet"):
            Path(dst).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(good, dst)
            raise violation()
        return os.replace(src, dst)
    monkeypatch.setattr(os, "replace", other_writer_wins)
    assert waveforms.store_waveform(out, cols, arr, fp) == waveforms.relative_path(fp)     # verified, then reused
    assert waveforms.COUNTERS["reused"] >= 1
    monkeypatch.undo()

    out2 = tmp_path / "out2"
    final = out2 / waveforms.relative_path(fp)
    final.parent.mkdir(parents=True)
    final.write_bytes(b"corrupt")                       # a damaged file at the destination is never trusted
    monkeypatch.setattr(os, "replace", Flaky(os.replace, lambda d: d.suffix == ".parquet", None))
    with pytest.raises(PublicationError):
        waveforms.store_waveform(out2, cols, arr, fp)
    assert final.read_bytes() == b"corrupt"             # and not silently overwritten when the move keeps failing


# --------------------------------------------------------------------------------------------- snapshots / CURRENT
def snapshot_dirs(root: Path):
    return sorted(p.name for p in (root / "snapshots").iterdir())


def test_failed_snapshot_publication_cannot_advance_current(tmp_path, raw, monkeypatch):
    env = Env(tmp_path, raw)
    standard_event(env)
    env.ingest()
    before_pointer = (env.dev / "CURRENT.json").read_bytes()
    before_dirs = snapshot_dirs(env.dev)
    env.put("EV1/another.pdf", b"%PDF-1.4 not really")                             # evidence changes -> new snapshot needed
    monkeypatch.setattr(os, "replace", Flaky(os.replace, lambda d: d.parent.name == "snapshots", None))
    with pytest.raises(PublicationError, match="snapshot publication"):
        env.ingest()
    monkeypatch.undo()
    assert (env.dev / "CURRENT.json").read_bytes() == before_pointer             # CURRENT did not move
    assert snapshot_dirs(env.dev) == before_dirs                                  # no partial / temporary snapshot left
    assert devstore.validate_snapshot(devstore.snapshot_path(env.dev, env.pointer()["snapshot_id"]),
                                      env.pointer()["snapshot_id"])["schema_version"]
    assert (env.dev / "logs" / fsretry.DIAGNOSTICS_FILE).is_file()                # diagnostics for the persistent failure
    rep = env.ingest()                                                             # simply running it again completes
    assert rep.publication["outcome"] == "published" and env.pointer()["snapshot_id"] != json.loads(before_pointer)["snapshot_id"]


def test_failed_pointer_swap_keeps_the_previous_snapshot_current(tmp_path, raw, monkeypatch):
    env = Env(tmp_path, raw)
    standard_event(env)
    env.ingest()
    before = (env.dev / "CURRENT.json").read_bytes()
    env.put("EV1/another.pdf", b"%PDF-1.4 not really")
    monkeypatch.setattr(os, "replace", Flaky(os.replace, lambda d: d.name == "CURRENT.json", None))
    with pytest.raises(PublicationError, match="pointer"):
        env.ingest()
    monkeypatch.undo()
    assert (env.dev / "CURRENT.json").read_bytes() == before
    assert not list(env.dev.glob("CURRENT.json.*"))                               # the temporary pointer was removed
    assert env.ingest().publication["outcome"] == "published"                     # the complete orphan snapshot is reused


def test_transient_failures_during_a_full_ingestion_are_absorbed_and_reported(tmp_path, raw, monkeypatch):
    env = Env(tmp_path, raw)
    standard_event(env)
    monkeypatch.setattr(os, "replace", Flaky(os.replace, lambda d: d.suffix == ".parquet" and "waveforms" in d.parts, 2))
    rep = env.ingest()
    assert rep.publication["outcome"] == "published" and rep.publication_retries["retries"] == 2
    assert any("transient retries" in line for line in rep.lines())
    monkeypatch.undo()
    from abc_pipeline import devingest
    assert devingest.verify(env.dev)[0]


def test_production_store_uses_the_same_bounded_retry(tmp_path, monkeypatch):
    from abc_pipeline.schemas import empty_dataset
    monkeypatch.setattr(os, "replace", Flaky(os.replace, lambda d: d.name == "CURRENT.json", 2))
    res = store.publish(tmp_path, empty_dataset(), "r1")
    assert res.changed and fsretry.COUNTERS.retries == 2
    assert store.validate_current(tmp_path)["snapshot_id"] == res.snapshot_id
