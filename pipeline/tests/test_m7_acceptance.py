"""M7 §14 - the generic acceptance harness (ordinary synthetic data, not the independent acceptance corpus)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from abc_pipeline import acceptance, devingest, research
from abc_pipeline.classify import classify
from abc_pipeline.config import load_config
from abc_pipeline.extractors import EXTRACTORS
from office_builder import docx, png, xlsx
from synthetic import make_pdf_bytes
from m5_fixtures import Env, standard_event
from m7_fixtures import qualified_database

PRIMARY = research.SPECS["primary_ppv"]


def manifest(tmp_path, *checks):
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps({"abc_acceptance_manifest": 1, "checks": list(checks)}), encoding="utf-8")
    return path


def test_matching_expectations_pass_and_differences_are_reported(tmp_path):
    db, store, _b, dep = qualified_database(tmp_path, PRIMARY)
    good = [
        {"id": "sources", "check": "count", "table": "source_registry", "count": 1},
        {"id": "value", "check": "values", "table": "measurement_characteristics",
         "where": {"quantity_id": "max_component_ppv"}, "expect": {"value_canonical": 0.2, "canonical_unit": "in/s"}},
        {"id": "primary", "check": "eligibility", "rule_id": "primary_event_receiver_ppv",
         "statuses": {"eligible": 1}},
        {"id": "dataset", "check": "dataset", "spec": "primary_ppv", "status": "ok",
         "rows": [{"key": dep, "value_in_s": 0.2}]},
        {"id": "unapproved", "check": "dataset", "spec": "distance_vibration", "refused": "ApprovalMissing"}]
    report = acceptance.run(manifest(tmp_path, *good), db, governance=store)
    assert report == {"snapshot_id": report["snapshot_id"], "passed": 5, "failed": 0, "failures": []}

    bad = [
        {"id": "n", "check": "count", "table": "source_registry", "count": 2},
        {"id": "v", "check": "values", "table": "measurement_characteristics",
         "where": {"quantity_id": "max_component_ppv"}, "expect": {"value_canonical": 0.3}},
        {"id": "e", "check": "eligibility", "rule_id": "primary_event_receiver_ppv", "statuses": {"ineligible": 1},
         "reasons_include": ["target_value_invalid"]},
        {"id": "d", "check": "dataset", "spec": "primary_ppv", "rows": []}]
    report = acceptance.run(manifest(tmp_path, *bad), db, governance=store)
    assert [f["id"] for f in report["failures"]] == ["n", "v", "e", "d"] and report["passed"] == 0


def test_incremental_behaviour_is_compared_with_the_previous_snapshot(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    env = Env(tmp_path, raw)
    standard_event(env)
    env.ingest()
    standard_event(env, "EV2")
    env.ingest()
    checks = [{"id": "new-event", "check": "changes", "table": "events", "key": ["event_id"], "added": 1,
               "removed": 0, "changed": 0},
              {"id": "evidence-kept", "check": "changes", "table": "field_assertions", "key": ["assertion_id"],
               "removed": 0, "changed": 0}]
    assert acceptance.run(manifest(tmp_path, *checks), env.dev, governance=env.gov)["failed"] == 0


@pytest.mark.parametrize("checks", [
    [], [{"check": "count"}], [{"id": "x", "check": "unknown"}],
    [{"id": "x", "check": "count", "table": "no_such_table", "count": 0}],
    [{"id": "x", "check": "count", "table": "events", "where": {"no_column": 1}, "count": 0}],
])
def test_a_malformed_manifest_is_an_error_not_a_pass(tmp_path, checks):
    db, store, _b, _dep = qualified_database(tmp_path)
    with pytest.raises(acceptance.ManifestError):
        acceptance.run(manifest(tmp_path, *checks), db, governance=store)


# ---------------- the examples of docs/M7_SYNTHETIC_ACCEPTANCE_SPEC.md are run against the parsers ----------------
SPEC = Path(__file__).resolve().parent.parent / "docs" / "M7_SYNTHETIC_ACCEPTANCE_SPEC.md"
EXAMPLES = dict(re.findall(r"<!-- example: (\w+) -->\n```\w*\n(.*?)```", SPEC.read_text(encoding="utf-8"), re.S))


def read(tmp_path, data, name: str = "f.bin"):
    """(document type, extraction, parsed waveform) of one file built from a documented example."""
    path = tmp_path / name
    path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
    kind = classify(path)
    ex, waveform = EXTRACTORS[kind.doc_type][1](path, kind)
    return kind.doc_type, ex, waveform


def pdf(name: str) -> bytes:
    return make_pdf_bytes(pages=[EXAMPLES[name].splitlines()])


def test_the_pdf_examples_are_recognised_and_read_without_warnings_about_the_values(tmp_path):
    kind, ex, _ = read(tmp_path, pdf("instantel_report_page_1"), "a.pdf")
    assert kind == "instantel_event_report_pdf" and ex.instrument["serial"] == "SY90001"
    assert [(m.channel_native, m.value) for m in ex.measurements if m.metric == "ppv"] == [
        ("Tran", 0.12), ("Vert", 0.34), ("Long", 0.21)]
    kind, ex, _ = read(tmp_path, pdf("nomis_report_page_1"), "b.pdf")
    assert kind == "nomis_event_report_pdf" and len([m for m in ex.measurements if m.metric == "ppv"]) == 3
    kind, ex, _ = read(tmp_path, pdf("blast_report_page_1"), "c.pdf")
    values = {a.field_name: a.value_normalized for a in ex.assertions}
    assert kind == "blast_report_pdf" and values["report.vibration_reading"] == "0.34"
    assert ex.instrument_mention["serial"] == "SY90001"


def test_the_waveform_examples_are_read(tmp_path):
    kind, ex, wave = read(tmp_path, EXAMPLES["full_csv"], "a.csv")
    assert kind == "instantel_csv_full_header" and wave.samples.shape == (8, 4)
    assert ex.waveform["expected_n_samples"] == 8 and ex.recording_ref == "FICT_20270105144103"
    kind, _ex, wave = read(tmp_path, EXAMPLES["stripped_csv"], "b.csv")
    assert kind == "instantel_csv_stripped" and wave.samples.min() < 0


def test_the_office_native_and_transcription_examples_are_read(tmp_path):
    paragraphs = [("p", t) for t in json.loads(EXAMPLES["docx_paragraphs"])] + [("img", png(1), "placeholder")]
    kind, ex, _ = read(tmp_path, docx(paragraphs), "a.docx")
    assert kind == "word_docx" and {"event_date", "material_type", "blast_area_vertex_1"} <= {
        a.field_name for a in ex.assertions} and len(ex.assets) == 1
    cells = json.loads(EXAMPLES["xlsx_cells"])
    kind, ex, _ = read(tmp_path, xlsx([{"name": cells["sheet"], "cells": cells["cells"]}]), "b.xlsx")
    assert kind == "spreadsheet_xlsx"
    assert {a.field_name: a.value_normalized for a in ex.assertions}["report.vibration_reading"] == "0.34"
    kind, ex, _ = read(tmp_path, EXAMPLES["dxf_placeholder"], "c.dxf")
    assert kind == "native_engineering_file" and len(ex.assets) == 1
    kind, ex, _ = read(tmp_path, EXAMPLES["transcription"], "d.json")
    assert kind == "prediction_transcription" and ex.records[0]["value"] == "0.42"


def test_the_register_example_is_a_register(tmp_path):
    spec = json.loads(EXAMPLES["register_rows"])
    cells = {f"{chr(65 + c)}3": text for c, text in enumerate(spec["header"])}
    for r, row in enumerate(spec["rows"], start=4):
        cells.update({f"{chr(65 + c)}{r}": v for c, v in enumerate(row) if v is not None})
    kind, ex, _ = read(tmp_path, xlsx([{"name": spec["sheet"], "cells": cells}]), "r.xlsx")
    assert kind == "historical_register_xlsx" and len(ex.records) == 3
    assert [r["vibration"]["status"] for r in ex.records] == ["numeric", "zero_placeholder", "marker"]
    assert ex.records[0]["vibration"]["quantity"] == "max_component_ppv"


def test_the_documented_environment_and_governance_work_end_to_end(tmp_path):
    accept = tmp_path / "ACCEPT"
    for folder in ("raw/FICT-EVENT-01", "registers"):
        (accept / folder).mkdir(parents=True)
    (accept / "raw/FICT-EVENT-01/report.pdf").write_bytes(pdf("instantel_report_page_1"))
    (accept / "raw/FICT-EVENT-01/wave.csv").write_text(EXAMPLES["full_csv"], encoding="utf-8")
    (accept / "raw/SYNTHETIC_DATA.txt").write_text("fictional", encoding="utf-8")
    [toml] = re.findall(r"```toml\n(.*?)```", SPEC.read_text(encoding="utf-8"), re.S)
    (accept / "acceptance.toml").write_text(toml, encoding="utf-8")

    scope = {"ACCEPT": str(accept)}
    exec(EXAMPLES["governance_setup"], scope)
    cfg = load_config(env={}, config_file=accept / "acceptance.toml")
    devingest.run(cfg, dev_dir=cfg.dev_dir, governance_store=scope["store"])
    manifest_path = accept / "manifest.json"
    manifest_path.write_text(EXAMPLES["manifest"], encoding="utf-8")
    report = acceptance.run(manifest_path, cfg.dev_dir, governance=scope["store"])
    assert report["failures"] == []
    exec(EXAMPLES["approve_analysis"], scope)
    devingest.run(cfg, dev_dir=cfg.dev_dir, governance_store=scope["store"])
    ds = research.validated(cfg.dev_dir, "primary_ppv", governance=scope["store"])
    assert ds.rows == [] and ds.status != "ok"
