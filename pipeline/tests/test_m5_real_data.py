"""PRIVATE M5 checks on the local real event folders (skipped when they are absent).

Read-only on pipeline/raw_data and pipeline/data. Real documents are COPIED into a temporary directory together with an
isolated development database and a SYNTHETIC governance store; the whole working area (copies, caches, waveforms) is
removed afterwards. Only structural invariants and aggregate counts are asserted - no private value appears here.
Run with ``--tb=no`` (or ``--tb=line``) so a failure never prints real values.
"""

from __future__ import annotations

import hashlib
import shutil
import tempfile
from pathlib import Path

import pytest

from abc_pipeline import devingest
from abc_pipeline.config import DEFAULT_OUTPUT_DIR, DEFAULT_RAW_DIR
from abc_pipeline.equivalence import differences, scientific_view
from abc_pipeline.syncplan import Selection
from governance_fixtures import Clock, new_store
from m5_fixtures import Env

pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(not DEFAULT_RAW_DIR.is_dir() or not any(DEFAULT_RAW_DIR.rglob("*.*")),
                                 reason="no local real event folders (pipeline/raw_data)")]


def digest_tree(root: Path) -> dict[str, tuple[str, int]]:
    return {p.relative_to(root).as_posix(): (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
            for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.fixture(scope="module")
def area():
    """Temporary working area outside pytest's retained directories; always deleted."""
    before = {"raw": digest_tree(DEFAULT_RAW_DIR),
              "data": digest_tree(DEFAULT_OUTPUT_DIR) if DEFAULT_OUTPUT_DIR.exists() else {}}
    root = Path(tempfile.mkdtemp(prefix="abc-m5-private-"))
    try:
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)
    assert digest_tree(DEFAULT_RAW_DIR) == before["raw"]                                   # originals untouched
    assert (digest_tree(DEFAULT_OUTPUT_DIR) if DEFAULT_OUTPUT_DIR.exists() else {}) == before["data"]


def copy_files(names: list[str], dst: Path) -> None:
    for rel in names:
        target = dst / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(DEFAULT_RAW_DIR / rel, target)


def make_env(area: Path, name: str, raw: Path, gov=None) -> Env:
    work = area / name
    work.mkdir()
    return Env(work, raw, gov=gov)


def test_real_documents_ingest_incrementally_and_equal_a_complete_rebuild(area):
    files = sorted(p.relative_to(DEFAULT_RAW_DIR).as_posix() for p in DEFAULT_RAW_DIR.rglob("*") if p.is_file())
    raw = area / "raw"
    gov = new_store(area / "gov", Clock()) if (area / "gov").mkdir() is None else None

    inc = make_env(area, "inc", raw, gov)
    totals = {"extracted": 0, "reused": 0}
    for n, rel in enumerate(files, start=1):                         # one document at a time, in a fixed order
        copy_files([rel], raw)
        rep = inc.ingest()
        assert rep.occurrences["new"] >= 1 and not rep.failures
        totals["extracted"] += rep.execution["extracted_new"]
        totals["reused"] += rep.execution["from_cache"]
        assert rep.execution["from_cache"] == rep.source_plan["reuse"]
    assert totals["extracted"] == len(files) and totals["reused"] == sum(range(len(files)))   # nothing extracted twice

    again = inc.ingest()                                              # nothing changed
    assert again.publication["outcome"].startswith("unchanged") and again.execution["extracted_new"] == 0
    assert again.occurrences["unchanged"] == len(files)
    assert devingest.verify(inc.dev, all_snapshots=True)[0]

    plan_before = digest_tree(inc.dev)
    preview = inc.ingest(dry_run=True, reprocess=Selection(everything=True))
    assert preview.source_plan["reprocess"] == len(files) and digest_tree(inc.dev) == plan_before

    full = make_env(area, "full", raw, gov)
    full.ingest()
    assert differences(scientific_view(inc.state()), scientific_view(full.state())) == {}
    assert len(full.state()["source_registry"]) == len(files)

    redo = inc.ingest(reprocess=Selection(everything=True))           # controlled reprocessing of everything
    assert redo.execution["reprocessed"] == len(files) and redo.execution["reprocessed_changed"] == 0
    assert redo.publication["outcome"].startswith("unchanged") and redo.stale_decisions == []
    assert differences(scientific_view(inc.state()), scientific_view(full.state())) == {}


def test_real_documents_relocated_are_recognised_without_reextraction(area):
    files = sorted(p.relative_to(DEFAULT_RAW_DIR).as_posix() for p in DEFAULT_RAW_DIR.rglob("*") if p.is_file())
    raw = area / "raw-moved"
    copy_files(files, raw)
    env = make_env(area, "moved", raw, new_store(area / "gov-moved", Clock()) if (area / "gov-moved").mkdir() is None else None)
    env.ingest()
    before = env.state()
    victim = files[0]
    folder = Path(victim).parent                                       # same event folder, another sub-folder
    env.move(victim, (folder / "relocated" / Path(victim).name).as_posix())
    rep = env.ingest()
    assert rep.occurrences["relocated"] + rep.occurrences["renamed"] == 1 and rep.execution["extracted_new"] == 0
    after = env.state()
    names = ("source_registry", "field_assertions", "deployment_measurements", "recordings", "eligibility_results")
    assert differences(scientific_view(before, names), scientific_view(after, names)) == {}
