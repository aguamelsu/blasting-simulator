"""M7 R4 - acceptance coverage that a smoke manifest does not give (supplemental, separately versioned synthetic cases).

The independent corpus and its manifests are never modified; these cases are small generated fixtures with expectations
written from the scenario, not from pipeline output.

  * C11 / C12-like: supplier predictions read from a REAL transcription file by the real extractor stay unresolved;
  * the ``changes`` manifest kind with expectations defined independently of the pipeline, and a wrong expectation fails;
  * incremental runs: replacement, missing evidence, restoration, idempotency, governance staleness;
  * consequences of a parser version change and of the rule-set change from er4 to er5."""

from __future__ import annotations

import hashlib
import json

import pytest

from abc_pipeline import acceptance, devstore, syncplan
from abc_pipeline.extractors import EXTRACTORS
from governance_fixtures import with_engineer
from m4e_fixtures import verify_primary
from m5_fixtures import Env, standard_event
from m6_fixtures import RegisterEnv
from synthetic import Recording, make_pdf_bytes

MEMO = make_pdf_bytes(pages=[["SYNTHETIC SUPPLIER MEMO"], ["SYNTHETIC PAGE WITH A PICTURE OF A TABLE"]])


def transcription(provider, location):
    return json.dumps({
        "abc_prediction_transcription": 1, "document_sha256": hashlib.sha256(MEMO).hexdigest(),
        "provider_label": provider, "transcribed_by": "synthetic.person", "transcribed_on": "2026-12-14",
        "values": [{"page": 2, "image": "table picture 1", "value": "0.42", "unit": "in/s", "quantity_label": "PPV",
                    "component_label": "Vert", "location_label": location, "note": None}]})


def supplier_results(t):
    return [r for r in t["eligibility_results"] if r["rule_id"] == "supplier_benchmarking" and r["target_kind"] == "prediction"]


# ------------------------------------------------------------------ C11 / C12 through the real extractor
@pytest.mark.parametrize("provider, location, why", [
    (None, "temporary station A", "unidentified provider (C11)"),
    ("SYN-SUPPLIER", None, "no receiver stated (C12)"),
    ("SYN-SUPPLIER", "station A or station B", "ambiguous receiver (C12)")])
def test_a_transcribed_prediction_without_provider_or_receiver_identity_is_never_a_benchmark(tmp_path, provider, location, why):
    env = RegisterEnv(tmp_path)
    standard_event(env)                                       # receivers exist; none is named by the transcription
    (env.registers / "memo.pdf").write_bytes(MEMO)
    (env.registers / "memo.transcription.json").write_text(transcription(provider, location), encoding="utf-8")
    env.ingest()
    t = env.state()
    [row] = t["prediction_transcriptions"]
    assert row["verification_status"] == "unverified" and row["location_label"] == location       # kept as transcribed
    [p] = t["predictions"]
    assert p["event_id"] is None and p["quantity_id"] is None                       # no association is manufactured
    assert t["prediction_pairings"] == []                                           # nothing paired by position or number
    assert {r["status"] for r in supplier_results(t)} == {"unresolved"}, why
    if provider is None:
        assert p["prediction_origin"] == "unidentified"
        assert "prediction_origin_unidentified" in {z["reason_code"] for z in t["eligibility_reasons"]
                                                    if z["result_id"] in {r["result_id"] for r in supplier_results(t)}}


# ------------------------------------------------------------------ the `changes` manifest kind
def manifest(tmp_path, **expect):
    path = tmp_path / "changes.json"
    path.write_text(json.dumps({"abc_acceptance_manifest": 1, "checks": [
        {"id": "events_since_previous", "check": "changes", "table": "events", "key": ["event_id"],
         "ignore": ["first_run_id"], **expect}]}), encoding="utf-8")
    return path


def test_the_changes_check_follows_an_incremental_run_with_independently_written_expectations(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    env = Env(tmp_path, raw)
    standard_event(env, "EV1")
    env.ingest()
    standard_event(env, "EV2")                                   # one new event folder: exactly one event row is added
    env.ingest()
    ok = acceptance.run(manifest(tmp_path, added=1, removed=0), env.dev, governance=env.gov)
    assert ok["failed"] == 0 and ok["passed"] == 1
    wrong = acceptance.run(manifest(tmp_path, added=2), env.dev, governance=env.gov)        # not a tautology: it can fail
    assert wrong["failed"] == 1 and "expected 2" in json.dumps(wrong["failures"])


def test_a_changes_check_needs_a_previous_snapshot(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    env = Env(tmp_path, raw)
    standard_event(env)
    env.ingest()
    report = acceptance.run(manifest(tmp_path, added=1), env.dev, governance=env.gov)
    assert report["failed"] == 1 and "no previous snapshot" in json.dumps(report["failures"])


# ------------------------------------------------------------------ incremental scenarios
def test_replacement_missing_restoration_and_idempotency_follow_the_evidence(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    env = Env(tmp_path, raw)
    rec = Recording()
    env.put("EV1/report.pdf", rec.pdf())
    env.put("EV1/full.csv", rec.csv_full())
    env.ingest()
    status = lambda: {p["path_status"] for p in env.state()["source_paths"]}                   # noqa: E731
    assert status() == {"present"}
    env.put("EV1/report.pdf", rec.pdf(ppv_scale=1.1))                                         # replacement
    env.ingest()
    assert status() == {"present", "superseded"}
    env.remove("EV1/full.csv")                                                                  # missing evidence
    env.ingest()
    assert "missing" in status()
    env.put("EV1/full.csv", rec.csv_full())                                                     # restoration
    env.ingest()
    assert status() <= {"present", "superseded"}
    pointer = env.pointer()
    assert env.ingest().publication["outcome"].startswith("unchanged") and env.pointer() == pointer     # idempotency


def test_a_verification_goes_stale_when_the_evidence_it_covers_is_replaced(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    env = Env(tmp_path, raw)
    with_engineer(env.gov)
    rec = Recording()
    env.put("EV1/report.pdf", rec.pdf())
    env.put("EV1/full.csv", rec.csv_full())
    env.ingest()
    tables = env.state()
    verify_primary(env.gov, tables, tables["deployments"][0]["deployment_id"])
    env.ingest()
    stale = lambda: [d for d in env.state()["decision_effects"] if d["effective_status"] == "stale"]   # noqa: E731
    assert [d for d in env.state()["decision_effects"] if d["effective_status"] == "active"]
    assert stale() == []
    env.put("EV1/report.pdf", rec.pdf(ppv_scale=1.1))                                         # the evidence changes
    env.ingest()
    assert stale(), "the verification of the replaced value must be stale"


# ------------------------------------------------------------------ version changes
def test_a_parser_version_change_reprocesses_and_keeps_the_earlier_evidence_available(tmp_path, monkeypatch):
    raw = tmp_path / "raw"
    raw.mkdir()
    env = Env(tmp_path, raw)
    standard_event(env)
    env.ingest()
    version, function = EXTRACTORS["instantel_event_report_pdf"]
    monkeypatch.setitem(EXTRACTORS, "instantel_event_report_pdf", (version + "-next", function))
    report = env.ingest()
    assert report.execution["reprocessed"] >= 1                                                 # the parser changed
    assert report.execution["reprocessed_identical"] >= 1                                       # the same interpretation


def test_the_rule_set_change_alters_only_the_circular_waveform_profiles(tmp_path):
    from abc_pipeline.governance import GovernanceStore  # noqa: F401
    raw = tmp_path / "raw"
    raw.mkdir()
    env = Env(tmp_path, raw)
    rec = Recording()
    env.put("EV1/report.pdf", rec.pdf())
    env.put("EV1/stripped.csv", rec.csv_stripped())          # metadata inherited through the amplitude match
    env.ingest()
    tables = env.state()
    base = {n: tables[n] for n in tables if n in {"events", "source_registry", "source_paths", "source_event_associations",
                                                  "instruments", "deployments", "deployment_measurements",
                                                  "measurement_reconciliation", "waveform_registry", "field_assertions",
                                                  "event_geometry", "historical_measurements", "predictions",
                                                  "prediction_pairings", "engineering_assets", "engineering_asset_occurrences",
                                                  "source_documents", "review_flags", "ingestion_runs"}}
    old = devstore.publish(env.dev, tables, env.gov.read_state(lock=True), "syn-er4", schema_id="4.dev-m7.2")
    new = devstore.publish(env.dev, tables, env.gov.read_state(lock=True), "syn-er5")
    verdict = lambda t: {(r["rule_id"], r["target_key"]): r["status"] for r in t["eligibility_results"]}      # noqa: E731
    before, after = verdict(old.tables), verdict(new.tables)
    assert set(before) == set(after) and base
    changed = {k for k in before if before[k] != after[k]}
    assert changed and all(k[0] in ("waveform_signal/sampled_signal", "waveform_signal/physical_amplitude") for k in changed)
    assert {(before[k], after[k]) for k in changed} == {("eligible", "unresolved")}
