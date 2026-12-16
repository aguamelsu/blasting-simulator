"""M7 R4 - secondary findings: F-05 (schema documentation), F-08 (unresolved documentary comparison wording), F-12
(no unit on a text label), F-14 (what a successful command does and does not say). Synthetic only."""

from __future__ import annotations

import json
import re
from pathlib import Path

from abc_pipeline.extractors import blast_report_pdf
from abc_pipeline.measurement import compare
from m4d_fixtures import EV1, Builder, sid
from m4e_fixtures import one_deployment
from test_m4e_eligibility import with_transcription

ROOT = Path(__file__).resolve().parents[1]


# ------------------------------------------------------------------ F-08
def test_a_documentary_value_against_an_instrument_value_of_undocumented_quantity_is_unresolved_not_a_conflict():
    b, dep = one_deployment()
    with_transcription(b, dep, value="0.7777", unit="in/s")
    t = compare.build(b.d)
    rows = [c for c in t["comparisons"] if "transcription_of_report" in json.dumps(c) or c["outcome"] != "consistent"]
    unresolved = [c for c in t["comparisons"] if c["outcome"] == "quantity_definition_unresolved"]
    assert unresolved, "the documentary value is compared with the instrument value and left unresolved"
    for c in unresolved:
        assert c["requires_review"] and c["automated_status"] == "not_assessed"
        assert "quantity_undocumented" in " ".join(json.loads(c["reason_codes_json"]))
        if c["numerical_coincidence_json"]:                 # when numbers are set side by side, never as an equivalence
            assert "NOT a conclusion" in json.loads(c["numerical_coincidence_json"])["statement"]
        assert "conflict" not in json.dumps(c).lower() and c["outcome"] != "inconsistent"
    assert rows


# ------------------------------------------------------------------ F-12
def test_a_text_location_label_carries_no_angular_unit(tmp_path):
    text = ["REPORTE DE VOLADURA", "Ubicación del sismógrafo: SYN-001-RX-I", "Número de Serie: S1"]
    ex = blast_report_pdf.extract(tmp_path / "x.pdf", pages=["\n".join(text)])
    [a] = [a for a in ex.assertions if a.field_name == "report.seismograph_location"]
    assert a.value_original.endswith("SYN-001-RX-I") and a.unit_original is None and a.value_normalized is None
    assert ex.extractor == "blast_report_pdf-2"


def test_coordinates_keep_their_angular_unit(tmp_path):
    text = ["REPORTE DE VOLADURA", "Ubicación del sismógrafo: 12.3456, -45.6789", "Número de Serie: S1"]
    ex = blast_report_pdf.extract(tmp_path / "x.pdf", pages=["\n".join(text)])
    [a] = [a for a in ex.assertions if a.field_name == "report.seismograph_location"]
    assert a.unit_original == "deg" and a.value_normalized == "12.3456,-45.6789"


# ------------------------------------------------------------------ F-05
def test_the_specification_cites_only_documents_and_commands_that_exist():
    spec = (ROOT / "docs" / "M7_SYNTHETIC_ACCEPTANCE_SPEC.md").read_text(encoding="utf-8")
    for link in re.findall(r"\]\(([^)#]+)\)", spec):
        if link.startswith(("http", "mailto")):
            continue
        assert (ROOT / "docs" / link).exists() or (ROOT / link).exists(), f"dangling link {link}"
    assert "schema_reference.md" not in spec
    assert "python -m abc_pipeline schema" in spec
    from abc_pipeline import cli
    assert "schema" in cli.build_parser().format_help()


# ------------------------------------------------------------------ F-14
def test_the_documents_distinguish_command_success_from_database_integrity_and_acceptance():
    text = (ROOT / "docs" / "M7_R4_STATUS_SEMANTICS.md").read_text(encoding="utf-8")
    for phrase in ("command success", "database integrity", "open extraction failures", "acceptance success"):
        assert phrase in text


# ------------------------------------------------------------------ F-14 behaviour (exit codes are NOT changed)
def test_a_successful_command_does_not_mean_there_are_no_open_extraction_failures(tmp_path, monkeypatch, capsys):
    import pytest as _pytest  # noqa: F401
    from abc_pipeline import cli
    from conftest import make_pdf_bytes
    from m5_fixtures import Env, standard_event
    for name in ("RAW_DIR", "OUTPUT_DIR", "DEV_DIR", "DATABASE_DIR", "REGISTER_DIR", "CONFIG"):
        monkeypatch.delenv("ABC_PIPELINE_" + name, raising=False)
    raw = tmp_path / "raw"
    raw.mkdir()
    env = Env(tmp_path, raw)
    monkeypatch.setenv("ABC_PIPELINE_DECISIONS_DIR", str(env.cfg.decisions_dir))
    monkeypatch.setenv("ABC_PIPELINE_GOVERNANCE_DIR", str(env.cfg.governance_dir))
    standard_event(env)
    broken = make_pdf_bytes(pages=[["Event Report", "Waveform Trigger Source Long at January 1, 2026 12:00:00 Serial Number S1",
                                    "Trigger Level(s) Geo 0.0100 in/s Model Number Minimate Pro 4 10.75",
                                    "Operator Op Event File Name S1_20260101.IDFW",
                                    "ISEE Triaxial Geophone Tran Vert Long USBM"]])
    env.put("EV1/broken.pdf", broken)                       # a recognisable report without any PPV evidence at all
    common = ["--raw-dir", str(env.raw), "--output-dir", str(env.cfg.output_dir), "--dev-dir", str(env.dev)]
    assert cli.main(["ingest", *common, "--settle-seconds", "0"]) == 0          # command success
    out = capsys.readouterr().out
    assert "1 failed" in out and "[PDF_NO_PPV]" in out                          # the failure is stated, not hidden
    assert cli.main(["verify", *common]) == 0                                  # database integrity: intact
    capsys.readouterr()
    assert cli.main(["status", *common]) == 0                                  # status exits 0 as well ...
    status_out = capsys.readouterr().out
    assert "PDF_NO_PPV" in status_out or "failure" in status_out.lower()        # ... and still lists the open failure


# ------------------------------------------------------------------ F-15
def test_event_association_of_a_recording_needs_every_document_corroborated_not_only_the_report():
    """F-15 (cause, proven here): a recording's event association is 'corroborated' only when EVERY document of the
    recording is corroborated for the event by its own content. A stripped waveform export carries no date or time, so it
    has only the folder as evidence: its recording stays 'user_assigned_folder' and ``pop.event_association`` is
    'event_association_not_established' (unresolved) until the export is corroborated or an authorised human verifies the
    event association. Nothing about the report itself is wrong."""
    from m4d_fixtures import CSV, PDF, groups, identity

    def association(csv_status: str) -> str:
        b = Builder()
        dep = b.deployment(EV1, "S1")
        b.report(dep, "R1", b.source(sid(1), PDF, EV1, status="corroborated"), time="2026-01-15T10:30:00")
        s2 = b.source(sid(2), "instantel_csv_stripped", EV1, status=csv_status)
        w = b.waveform(EV1, dep, s2, "R1", "3" * 64, link="corroborated_by_report")
        b.derived(dep, "R1", w, s2)
        [g] = groups(identity(b.d))
        return g["event_association_status"]

    assert association("not_assessed") == "user_assigned_folder"
    assert association("corroborated") == "corroborated"
    assert association("uncorroborated") == "uncorroborated"
