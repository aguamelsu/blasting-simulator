from abc_pipeline.cli import main
from abc_pipeline.schemas import TABLES

from conftest import make_pdf_bytes, write_file


def test_cli_ingest_and_inspect_with_env_vars(tmp_path, raw, monkeypatch, capsys):
    write_file(raw / "Evento ñ-1" / "r.pdf", make_pdf_bytes("a"))
    monkeypatch.setenv("ABC_PIPELINE_RAW_DIR", str(raw))
    monkeypatch.setenv("ABC_PIPELINE_OUTPUT_DIR", str(tmp_path / "o"))
    monkeypatch.setenv("ABC_PIPELINE_SETTLE_SECONDS", "0")
    assert main(["ingest"]) == 0
    out = capsys.readouterr().out
    assert "published" in out and "events            : 1" in out
    assert main(["ingest"]) == 0
    assert "unchanged" in capsys.readouterr().out
    assert main(["inspect", "--table", "events"]) == 0
    assert "Evento ñ-1" in capsys.readouterr().out


def test_cli_arguments_override_environment(tmp_path, raw, monkeypatch, capsys):
    write_file(raw / "E" / "r.pdf", make_pdf_bytes("a"))
    monkeypatch.setenv("ABC_PIPELINE_RAW_DIR", str(tmp_path / "does-not-exist"))
    assert main(["ingest", "--raw-dir", str(raw), "--output-dir", str(tmp_path / "o"), "--settle-seconds", "0"]) == 0


def test_cli_reports_configuration_and_unavailable_root_errors(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("ABC_PIPELINE_RAW_DIR", raising=False)
    assert main(["ingest", "--raw-dir", str(tmp_path / "r"), "--output-dir", str(tmp_path / "r" / "o")]) == 2
    assert main(["ingest", "--raw-dir", str(tmp_path / "missing"), "--output-dir", str(tmp_path / "o")]) == 3
    assert "not available" in capsys.readouterr().err


def test_cli_schema_prints_every_table(capsys):
    assert main(["schema"]) == 0
    out = capsys.readouterr().out
    assert all(f"## `{n}`" in out for n in TABLES)
