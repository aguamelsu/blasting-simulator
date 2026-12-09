"""Integration test against the real event folders in pipeline/raw_data.

Generic by design: it iterates over whatever event folders exist. The first test
needs only the raw folders; the second (PRIVATE) also needs the git-ignored
tests/private/real_expectations.json (see private_fixture.py). Writes only to tmp_path;
the raw data are opened read-only and verified unchanged. Each is skipped with an
explicit reason when its inputs are absent (e.g. a fresh clone).
"""

import hashlib
from dataclasses import replace

import pytest

from abc_pipeline import store
from abc_pipeline.config import DEFAULT_RAW_DIR, Config
from abc_pipeline.ingest import run_ingest
from abc_pipeline.schemas import validate_dataset

from conftest import tree_state
from private_fixture import EXPECT, requires_private_real_data

pytestmark = pytest.mark.integration

REAL_EVENTS = (sorted(p for p in DEFAULT_RAW_DIR.iterdir() if p.is_dir() and not p.name.startswith("."))
               if DEFAULT_RAW_DIR.is_dir() else [])


@pytest.mark.skipif(not REAL_EVENTS, reason="no real event folders in pipeline/raw_data")
def test_real_event_folders_ingest_idempotently(tmp_path):
    cfg = Config(raw_dir=DEFAULT_RAW_DIR, output_dir=tmp_path / "out", settle_seconds=0)
    before = tree_state(DEFAULT_RAW_DIR)

    first = run_ingest(cfg)
    second = run_ingest(cfg)
    assert first.changed and not second.changed
    assert tree_state(DEFAULT_RAW_DIR) == before  # originals untouched

    data = store.load_current(cfg.output_dir)
    assert validate_dataset(data) == []
    assert {e["event_id"] for e in data["events"]} == {p.name for p in REAL_EVENTS}

    # every real file is registered with an independently computed checksum
    expected = {}
    for folder in REAL_EVENTS:
        for f in folder.rglob("*"):
            if f.is_file() and f.name.lower() != "ready.txt" and not f.name.startswith(("~$", ".")):
                expected[f.relative_to(DEFAULT_RAW_DIR).as_posix()] = hashlib.sha256(f.read_bytes()).hexdigest()
    registered = {p["relative_path"]: p["source_id"] for p in data["source_paths"] if p["path_status"] == "present"}
    deferred = {r["relative_path"] for r in data["ingestion_failures"] if r["status"] == "open"}
    assert {k: v for k, v in expected.items() if k not in deferred} == registered
    # nothing invented: no time zone is documented anywhere, so none is assigned and no UTC instant is derived
    assert all(e["event_time_zone"] is None and e["event_time_utc"] is None for e in data["events"])


@requires_private_real_data
def test_validation_event_measurements_independently_derived(tmp_path):
    """PRIVATE: acceptance values come from the git-ignored tests/private/real_expectations.json only.

    Values are the figures printed on the instrument report; the pipeline must reproduce them
    from the waveform (within one printed unit) - discrepancies would be reported, not forced.
    """
    cfg = Config(raw_dir=DEFAULT_RAW_DIR, output_dir=tmp_path / "out", settle_seconds=0)
    run_ingest(cfg)
    data = store.load_current(cfg.output_dir)
    ev = EXPECT["event_id"]
    w = [r for r in data["waveform_registry"] if r["event_id"] == ev]
    assert len(w) == 1
    w = w[0]
    exp_w = EXPECT["waveform"]
    assert (w["n_samples"], w["sample_rate_hz"], w["pretrigger_s"], w["record_time_s"]) == (
        exp_w["n_samples"], exp_w["sample_rate_hz"], exp_w["pretrigger_s"], exp_w["record_time_s"])
    assert w["deployment_link_status"] == "corroborated_by_report"
    derived = {(m["channel_native"], m["metric"]): m["value"] for m in data["deployment_measurements"]
               if m["origin"] == "waveform_derived" and m["deployment_id"].startswith(ev)}
    for ch, expected in EXPECT["ppv_waveform_derived"].items():
        assert derived[(ch, "ppv")] == pytest.approx(expected, abs=1e-4)
    assert derived[("VectorSum", "vector_sum")] == pytest.approx(EXPECT["vector_sum"], abs=EXPECT["vector_sum_abs_tol"])
    dep = [d for d in data["deployments"] if d["event_id"] == ev][0]
    assert dep["max_component_ppv_waveform_in_s"] == pytest.approx(max(EXPECT["ppv_waveform_derived"].values()), abs=1e-4)
    assert dep["max_component_ppv_waveform_in_s"] < derived[("VectorSum", "vector_sum")]   # distinct quantities
    waveform_file = cfg.output_dir / w["waveform_path"]
    assert waveform_file.is_file()
