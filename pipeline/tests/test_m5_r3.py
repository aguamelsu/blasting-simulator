"""M5 R3: the waveform sample index (M5-06) and the completed evidence-preservation guard (M5-05). Invented data only."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from abc_pipeline import devingest, extract, waveforms
from abc_pipeline.classify import Classified
from abc_pipeline.discovery import scan_raw_root
from abc_pipeline.hashing import sha256_file
from abc_pipeline.ingest import IngestError, build_dataset, require_established_evidence, run_ingest
from abc_pipeline.runlog import new_run_id
from abc_pipeline.syncplan import Selection
from conftest import write_file
from m5_fixtures import Env, nomis_pdf, standard_event
from synthetic import Recording


@pytest.fixture
def env(tmp_path, raw) -> Env:
    return Env(tmp_path, raw)


def cache_file(root: Path, source_id: str) -> Path:
    return root / extract.CACHE_DIR / f"{source_id}.json"


# =========================================================================== M5-06: the stored sample index
N = 40


def stored(tmp_path) -> tuple[Path, str, str]:
    """A waveform stored by the real writer: (output dir, relative path, fingerprint)."""
    samples = np.arange(2 * N, dtype=np.float64).reshape(N, 2) / 7
    fp = waveforms.fingerprint(samples)
    out = tmp_path / "out"
    return out, waveforms.store_waveform(out, ["Tran", "Vert"], samples, fp), fp


def with_index(path: Path, values, type_=pa.int32()) -> None:
    """The same file with the same numbers; only ``sample_index`` is replaced."""
    table = pq.read_table(path)
    pq.write_table(table.set_column(0, "sample_index", pa.array(values, type=type_)), path)


BASE = list(range(N))
BAD_INDICES = {
    "scaled": ([10 * i for i in BASE], pa.int32()),                # the reviewer's ten-fold time span
    "reversed": (BASE[::-1], pa.int32()),                          # the reviewer's [2, 1, 0]
    "swapped": ([1, 0] + BASE[2:], pa.int32()),
    "duplicated": ([0, 0] + BASE[2:], pa.int32()),
    "noncontiguous": (BASE[:-1] + [N + 5], pa.int32()),
    "one_based": ([i + 1 for i in BASE], pa.int32()),
    "negative": ([i - 1 for i in BASE], pa.int32()),
    "null": ([None] + BASE[1:], pa.int32()),
    "floating": ([float(i) for i in BASE], pa.float64()),
    "noninteger": ([i + 0.5 for i in BASE], pa.float64()),
    "other_width": (BASE, pa.int64()),
}


def test_m506_the_stored_file_as_written_verifies(tmp_path):
    out, rel, fp = stored(tmp_path)
    assert waveforms.verify_file(out, rel, fp, N) is None


@pytest.mark.parametrize("case", sorted(BAD_INDICES))
def test_m506_a_wrong_sample_index_is_detected_although_the_numbers_are_unchanged(tmp_path, case):
    out, rel, fp = stored(tmp_path)
    with_index(out / rel, *BAD_INDICES[case])
    assert waveforms.fingerprint(waveforms.read_samples(out, rel)[1]) == fp      # the fingerprint cannot see it
    assert "sample_index" in (waveforms.verify_file(out, rel, fp, N) or "")


@pytest.mark.parametrize("damage", ["no_index", "index_not_first", "extra_column", "narrower_type"])
def test_m506_a_wrong_storage_structure_is_detected(tmp_path, damage):
    out, rel, fp = stored(tmp_path)
    table = pq.read_table(out / rel)
    if damage == "no_index":
        table = table.remove_column(0)
    elif damage == "index_not_first":
        table = table.select(["Tran", "Vert", "sample_index"])
    elif damage == "extra_column":
        table = table.append_column("Long", table["Tran"])
    else:
        table = table.set_column(1, "Tran", table["Tran"].cast(pa.float32(), safe=False))
    pq.write_table(table, out / rel)
    assert waveforms.verify_file(out, rel, fp, N) is not None


def test_m506_native_channel_names_of_the_shared_file_are_not_part_of_the_check(tmp_path):
    out, rel, fp = stored(tmp_path)
    table = pq.read_table(out / rel)
    pq.write_table(table.rename_columns(["sample_index", "Radial", "Vertical"]), out / rel)
    assert waveforms.verify_file(out, rel, fp, N) is None


def test_m506_stored_waveform_reuse_rewrites_a_file_with_a_wrong_index(tmp_path):
    out, rel, fp = stored(tmp_path)
    with_index(out / rel, *BAD_INDICES["scaled"])
    samples = waveforms.read_samples(out, rel)[1]
    waveforms.store_waveform(out, ["Tran", "Vert"], samples, fp)
    assert pq.read_table(out / rel)["sample_index"].to_pylist() == BASE


def stored_file(env: Env) -> Path:
    return next((env.dev / "waveforms").rglob("*.parquet"))


def scale_index(path: Path) -> None:
    with_index(path, [10 * i for i in range(pq.read_metadata(path).num_rows)])


def test_m506_development_ingestion_repairs_from_the_source(env):
    standard_event(env)
    env.ingest()
    pointer = env.pointer()["snapshot_id"]
    wf = stored_file(env)
    scale_index(wf)
    ok, lines = devingest.verify(env.dev, all_snapshots=True)
    assert not ok and any("sample_index" in l for l in lines)
    plan = env.ingest(dry_run=True)
    assert any("waveform" in r for r in plan.reprocess_reasons)
    env.ingest()
    index = pq.read_table(wf)["sample_index"].to_pylist()
    assert index == list(range(len(index))) and env.pointer()["snapshot_id"] == pointer
    assert devingest.verify(env.dev, all_snapshots=True)[0]


def test_m506_publication_is_refused_when_no_source_can_repair_it(env):
    standard_event(env)
    env.ingest()
    before = (env.dev / "CURRENT.json").read_bytes()
    env.remove("EV1/full.csv")
    env.remove("EV1/copy/stripped.csv")
    scale_index(stored_file(env))
    with pytest.raises(IngestError, match="nothing was published"):
        env.ingest()
    assert (env.dev / "CURRENT.json").read_bytes() == before


def test_m506_production_ingestion_and_verification(cfg, raw, capsys):
    from abc_pipeline import cli
    write_file(raw / "EV1" / "full.csv", Recording().csv_full())
    run_ingest(cfg)
    args = ["verify", "--raw-dir", str(cfg.raw_dir), "--output-dir", str(cfg.output_dir)]
    assert cli.main(args) == 0
    wf = next((cfg.output_dir / "waveforms").rglob("*.parquet"))
    scale_index(wf)
    capsys.readouterr()
    assert cli.main(args) == 3 and "sample_index" in capsys.readouterr().out
    run_ingest(cfg)                                                # repaired from the available source
    assert cli.main(args) == 0
    before = (cfg.output_dir / "CURRENT.json").read_bytes()
    scale_index(wf)
    (raw / "EV1" / "full.csv").unlink()
    with pytest.raises(IngestError, match="nothing was published"):
        run_ingest(cfg)
    assert (cfg.output_dir / "CURRENT.json").read_bytes() == before


# =========================================================================== M5-05: an entry is not an extraction
def misclassify(monkeypatch) -> None:
    """The reviewer's deliberate classifier regression."""
    monkeypatch.setattr(extract, "classify", lambda path: Classified("pdf_other", None, ["x"]))


def counts(tables) -> dict[str, int]:
    return {n: len(tables[n]) for n in ("field_assertions", "deployment_measurements", "deployments")}


def build(cfg, prior, force=frozenset()):
    now = dt.datetime.now(dt.timezone.utc)
    return build_dataset(cfg, cfg.output_dir, prior, scan_raw_root(cfg, now.timestamp()), new_run_id(now), now, force)


def cached_extraction(root: Path, sid: str):
    return json.loads(cache_file(root, sid).read_text(encoding="utf-8"))["extraction"]


def test_m505_reviewer_reproduction_forced_reprocessing_that_loses_the_extraction(cfg, raw, monkeypatch):
    path = write_file(raw / "EV1" / "nomis.pdf", nomis_pdf())
    sid = sha256_file(path)
    first = build(cfg, None)
    before = counts(first.tables)
    assert before["deployment_measurements"] == 5 and before["deployments"] == 1
    misclassify(monkeypatch)
    for force, prior in (({sid}, first.tables), (frozenset(), None)):      # the request, then an ordinary run
        built = build(cfg, prior or first.tables, force)
        assert counts(built.tables) == before
        assert [r["parse_status"] for r in built.tables["source_registry"]] == ["parsed"]
        assert [f.code for f in built.failures] == ["REPROCESS_FAILED"] and "pdf_other" in built.failures[0].detail
        assert cached_extraction(cfg.output_dir, sid)                      # the intact extraction was not replaced
    monkeypatch.undo()
    built = build(cfg, first.tables)
    assert built.failures == [] and counts(built.tables) == before and built.extraction["reprocessed"] == 1


def test_m505_without_a_cache_the_loss_is_refused_and_recovery_needs_no_manual_step(env, monkeypatch):
    env.put("EV1/nomis.pdf", nomis_pdf())
    env.ingest()
    sid = sha256_file(env.raw / "EV1" / "nomis.pdf")
    before = (env.dev / "CURRENT.json").read_bytes()
    cache_file(env.dev, sid).unlink()
    misclassify(monkeypatch)
    for _ in range(2):
        with pytest.raises(IngestError, match="nothing was published") as info:
            env.ingest()
        assert sid[:12] in str(info.value) and "pdf_other" in str(info.value)
    assert (env.dev / "CURRENT.json").read_bytes() == before
    monkeypatch.undo()                                             # the reader is correct again
    assert env.ingest().failures == []
    assert cached_extraction(env.dev, sid) and counts(env.state())["deployment_measurements"] == 5


def test_m505_a_registered_only_entry_is_never_accepted_as_the_evidence_of_a_parsed_source(env, monkeypatch):
    env.put("EV1/nomis.pdf", nomis_pdf())
    env.ingest()
    sid = sha256_file(env.raw / "EV1" / "nomis.pdf")
    cache_file(env.dev, sid).unlink()
    misclassify(monkeypatch)
    extract.extract_source(env.dev, sid, env.raw / "EV1" / "nomis.pdf")    # leaves a registered-only entry behind
    monkeypatch.undo()
    env.remove("EV1/nomis.pdf")
    assert env.ingest(dry_run=True).source_plan["blocked"] == 1
    assert any("lost or damaged" in l for l in devingest.status(env.dev))
    with pytest.raises(IngestError, match="nothing was published"):
        env.ingest()
    env.put("EV1/nomis.pdf", nomis_pdf())
    assert env.ingest(dry_run=True).source_plan["reprocess"] == 1
    env.ingest()
    assert counts(env.state())["deployment_measurements"] == 5


def test_m505_the_guard_requires_an_extraction_not_just_an_entry():
    previous = {"a" * 64: {"source_id": "a" * 64, "parse_status": "parsed"}}
    entries = {"a" * 64: extract.Entry("pdf_other", None, None, None)}
    with pytest.raises(IngestError, match="nothing was published"):
        require_established_evidence({"source_paths": []}, previous, entries, [])


def test_m505_registered_only_content_can_still_be_reprocessed(env):
    env.put("EV1/notes.txt", "just notes\n")
    env.ingest()
    rep = env.ingest(reprocess=Selection(everything=True))
    assert rep.failures == [] and rep.execution["reprocessed"] == 1
    assert [r["parse_status"] for r in env.state()["source_registry"]] == ["registered_only"]


# =========================================================================== Instantel entries written before R2
def test_an_instantel_csv_entry_without_the_observed_component_convention_is_outdated(tmp_path):
    out = tmp_path / "out"
    full = write_file(tmp_path / "full.csv", Recording().csv_full())
    other = write_file(tmp_path / "n.pdf", nomis_pdf())
    for path in (full, other):
        extract.extract_source(out, sha256_file(path), path)
    for path in (full, other):                                     # as R1 wrote them: no such setting recorded
        cached = cache_file(out, sha256_file(path))
        data = json.loads(cached.read_text(encoding="utf-8"))
        data["profile"]["settings"].pop("instantel_components_observed", None)
        cached.write_text(json.dumps(data), encoding="utf-8")
    state = extract.cache_status(out, sha256_file(full))
    assert state.state == "stale" and any("instantel_components_observed" in r for r in state.reasons)
    assert extract.cache_status(out, sha256_file(other)).state == "valid"          # no other document type is affected
