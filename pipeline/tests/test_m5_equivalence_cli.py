"""M5: incremental ingestion versus complete rebuild (documented equivalence criteria), and the operator CLI."""

from __future__ import annotations

import hashlib
import pytest

from abc_pipeline import devingest, extract
from abc_pipeline.cli import main
from abc_pipeline.equivalence import differences, present_evidence_view, scientific_view, table_changes
from abc_pipeline.extractors import EXTRACTORS
from abc_pipeline.syncplan import Selection
from m5_fixtures import Env, legacy_nomis, nomis_pdf, standard_event
from synthetic import Recording

OTHER = dict(peaks={"Tran": (80, 0.0801), "Vert": (90, 0.0642), "Long": (70, -0.0583)})


def fresh(env: Env, name: str) -> Env:
    (env.tmp / name).mkdir()
    return Env(env.tmp / name, env.raw, gov=env.gov)


def rebuilt(env: Env) -> dict:
    """A complete rebuild: an empty development database ingesting the documents that are available now."""
    clean = fresh(env, f"rebuild{len(list(env.tmp.glob('rebuild*')))}")
    clean.ingest()
    return clean.state()


def tables(env: Env) -> dict:
    return env.state()


@pytest.fixture
def env(tmp_path, raw):
    return Env(tmp_path, raw)


def test_incremental_history_equals_a_complete_rebuild_for_additive_changes(env):
    """First ingest, unchanged re-run, dry runs, new events, an identical copy, a forced reprocessing: every history that
    only ADDS documents ends exactly where a rebuild from scratch ends (all tables, administrative columns excluded)."""
    standard_event(env)
    env.ingest()
    env.ingest(dry_run=True)
    env.ingest()
    env.put("EV2/nomis.pdf", nomis_pdf(ppv="N/A 0.022 in/s 0.033 in/s", event_no=13))
    env.ingest()
    env.put("EV3/report.pdf", Recording(serial="ZZZ001", stem="ZZZ001_20260101120000", **OTHER).pdf())
    env.put("EV3/full.csv", Recording(serial="ZZZ001", stem="ZZZ001_20260101120000", **OTHER).csv_full())
    env.ingest()
    env.put("EV1/backup/full copy.csv", (env.raw / "EV1" / "full.csv").read_bytes())
    env.ingest()
    env.ingest(reprocess=Selection(everything=True))
    incremental = env.state()
    assert differences(scientific_view(incremental), scientific_view(rebuilt(env))) == {}
    assert len(incremental["source_registry"]) == 6 and len(incremental["eligibility_results"]) > 0


def test_equivalence_after_extractor_correction_through_controlled_reprocessing(env, monkeypatch):
    """The data were ingested with the earlier (shifting) NOMIS extractor; after the corrected extractor is installed,
    reprocessing the unchanged bytes yields what a rebuild with the corrected extractor yields."""
    monkeypatch.setitem(EXTRACTORS, "nomis_event_report_pdf", ("nomis_pdf-1", legacy_nomis))
    env.put("EV1/shifted.pdf", nomis_pdf(ppv="0.011 in/s N/A 0.033 in/s"))
    env.put("EV2/complete.pdf", nomis_pdf(event_no=13))
    env.ingest()
    wrong = {m["channel_native"] for m in env.state()["deployment_measurements"]
             if m["deployment_id"].startswith("EV1") and m["metric"] == "ppv"}
    assert wrong == {"Radial", "Transverse"}                                    # the documented defect: 0.033 -> Transverse
    monkeypatch.undo()
    env.ingest(reprocess=Selection(everything=True))
    assert differences(scientific_view(env.state()), scientific_view(rebuilt(env))) == {}
    assert {m["channel_native"] for m in env.state()["deployment_measurements"]
            if m["deployment_id"].startswith("EV1") and m["metric"] == "ppv"} == {"Radial", "Vertical"}


def test_equivalence_for_renamed_modified_and_removed_documents_uses_the_present_evidence_view(env):
    """Nothing is deleted when a document changes or disappears, so the history keeps rows a rebuild never saw. The
    comparison that must still hold is on the evidence of the documents that are present now."""
    rec = standard_event(env)
    env.put("EV2/nomis.pdf", nomis_pdf(event_no=13))
    env.ingest()
    env.move("EV1/report.pdf", "EV1/report renamed.pdf")
    env.ingest()
    env.put("EV1/full.csv", Recording(**OTHER).csv_full())                                  # modified content
    env.ingest()
    env.remove("EV2/nomis.pdf")                                                             # removed document
    env.ingest()
    inc = env.state()
    reb = rebuilt(env)
    names = [n for n in inc if n in reb and n not in ("ingestion_failures",)]
    evidence = [n for n in names if n in ("source_registry", "source_paths", "field_assertions", "deployment_measurements")]
    assert len(evidence) == 4
    assert differences(present_evidence_view(inc, evidence), present_evidence_view(reb, evidence)) == {}
    # the waveform registry attributes a content to the first source that carries it (possibly retained earlier content),
    # so it is compared by content: everything a rebuild holds is also held by the incremental history
    assert {w["content_fingerprint"] for w in reb["waveform_registry"]} <= {w["content_fingerprint"] for w in inc["waveform_registry"]}
    assert len(inc["source_registry"]) > len(reb["source_registry"])           # earlier content retained by design
    assert {r["path_status"] for r in inc["source_paths"]} >= {"present", "missing", "superseded"}


def test_table_changes_reports_added_removed_and_changed_rows_per_key():
    old = {"source_registry": [{"source_id": "a", "x": 1}, {"source_id": "b", "x": 1}]}
    new = {"source_registry": [{"source_id": "a", "x": 2}, {"source_id": "c", "x": 1}]}
    assert table_changes(old, new, ["source_registry"]) == {"source_registry": {"added": 1, "removed": 1, "changed": 1}}
    assert table_changes(new, new, ["source_registry"]) == {}


# ------------------------------------------------------------------------------------------------------- CLI
def run(capsys, env: Env, *args: str):
    code = main([args[0], "--raw-dir", str(env.raw), "--output-dir", str(env.tmp / "out"), "--dev-dir", str(env.dev),
                 "--log-level", "ERROR", *args[1:]])
    out = capsys.readouterr()
    return code, out.out, out.err


@pytest.fixture
def cli_env(env, monkeypatch):
    """The CLI builds its own GovernanceStore from the configuration; point the configuration at the synthetic one."""
    monkeypatch.setenv("ABC_PIPELINE_DECISIONS_DIR", str(env.gov.decisions_dir))
    monkeypatch.setenv("ABC_PIPELINE_GOVERNANCE_DIR", str(env.gov.governance_dir))
    monkeypatch.setenv("ABC_PIPELINE_SETTLE_SECONDS", "0")
    return env


def tree(root) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()} if root.exists() else {}


def test_cli_dry_run_ingest_status_verify_workflow(cli_env, capsys):
    env = cli_env
    standard_event(env)
    raw_before = tree(env.raw)
    code, out, _ = run(capsys, env, "ingest", "--dry-run")
    assert code == 0 and "dry-run" in out and "new" in out and "not published" in out
    assert not env.dev.exists() and tree(env.raw) == raw_before                      # nothing written anywhere
    code, out, _ = run(capsys, env, "ingest")
    assert code == 0 and "published" in out and "occurrences" in out and "extracted" in out
    for label in ("distinct contents", "unchanged", "relocated", "duplicate", "reused", "reprocessed",
                  "stale", "total"):
        assert label in out, label                                                    # the documented report grains
    code, out, _ = run(capsys, env, "ingest")
    assert code == 0 and "unchanged - nothing published" in out
    code, out, _ = run(capsys, env, "status")
    assert code == 0 and "snapshot" in out and "stored extractions" in out
    code, out, _ = run(capsys, env, "verify", "--all-snapshots")
    assert code == 0 and "OK" in out
    code, out, _ = run(capsys, env, "ingest", "--reprocess", "doc-type:instantel_event_report_pdf")
    assert code == 0 and "reprocessed" in out
    assert tree(env.raw) == raw_before                                                # originals never touched


def test_cli_verify_reports_damage_with_a_failing_exit_code(cli_env, capsys):
    env = cli_env
    standard_event(env)
    run(capsys, env, "ingest")
    next((env.dev / "waveforms").rglob("*.parquet")).write_bytes(b"damaged")
    code, out, _ = run(capsys, env, "verify")
    assert code == 3 and "waveform" in out


@pytest.mark.parametrize("args,code,text", [
    (("ingest", "--reprocess", "bogus"), 2, "--reprocess 'bogus': use source:<sha256 prefix>"),
    (("ingest", "--reprocess", "source:abc"), 2, "at least 8"),
    (("ingest", "--reprocess", "source:deadbeef00"), 2, "no registered source"),
])
def test_cli_selector_errors_are_actionable_and_exit_2(cli_env, capsys, args, code, text):
    env = cli_env
    standard_event(env)
    run(capsys, env, "ingest")
    def evidence(root):                                                  # a refused run may only append to the operational logs
        return {k: v for k, v in tree(root).items() if not k.startswith("logs/")}
    before = evidence(env.dev)
    got, _, err = run(capsys, env, *args)
    assert got == code and text in err and evidence(env.dev) == before                # refused before anything changed


def test_cli_without_a_development_database_gives_clear_errors(env, capsys, monkeypatch):
    standard_event(env)
    monkeypatch.setenv("ABC_PIPELINE_SETTLE_SECONDS", "0")
    base = ["--raw-dir", str(env.raw), "--output-dir", str(env.tmp / "out"), "--log-level", "ERROR"]
    assert main(["ingest", *base, "--reprocess", "all"]) == 3
    assert "needs a development database" in capsys.readouterr().err
    assert main(["status", *base]) == 3 and "needs a development database" in capsys.readouterr().err
    assert main(["ingest", *base, "--dry-run"]) == 0                                  # a production-layout preview is allowed
    assert "dry-run" in capsys.readouterr().out and not (env.tmp / "out").exists()


def test_cli_status_of_an_uninitialised_database_is_reported_not_created(cli_env, capsys):
    env = cli_env
    code, out, _ = run(capsys, env, "status")
    assert code == 0 and "nothing ingested yet" in out
    assert not env.dev.exists()
