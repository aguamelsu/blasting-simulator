from pathlib import Path

import pytest

from abc_pipeline.config import (DEFAULT_OUTPUT_DIR, DEFAULT_RAW_DIR, ConfigError, load_config)


def test_defaults_point_inside_pipeline_dir(tmp_path):
    cfg = load_config(env={}, config_file=None)
    assert cfg.raw_dir == DEFAULT_RAW_DIR and cfg.output_dir == DEFAULT_OUTPUT_DIR
    assert DEFAULT_RAW_DIR.name == "raw_data" and DEFAULT_RAW_DIR.parent.name == "pipeline"
    assert cfg.require_ready_marker is False


def test_precedence_file_env_cli(tmp_path):
    f = tmp_path / "p.toml"
    f.write_text('raw_dir = "from_file"\nsettle_seconds = 1\nlog_level = "debug"\n', encoding="utf-8")
    cfg = load_config(env={}, config_file=f)
    assert cfg.raw_dir == tmp_path / "from_file"          # relative to the config file
    assert cfg.settle_seconds == 1 and cfg.log_level == "DEBUG"
    env = {"ABC_PIPELINE_RAW_DIR": str(tmp_path / "env_raw"), "ABC_PIPELINE_REQUIRE_READY_MARKER": "true"}
    cfg = load_config(env=env, config_file=f)
    assert cfg.raw_dir == tmp_path / "env_raw" and cfg.require_ready_marker is True
    cfg = load_config(cli={"raw_dir": str(tmp_path / "cli_raw")}, env=env, config_file=f)
    assert cfg.raw_dir == tmp_path / "cli_raw"


def test_paths_with_spaces_accents_and_env_vars(tmp_path, monkeypatch):
    monkeypatch.setenv("MY_SYNC", str(tmp_path))
    cfg = load_config(cli={"raw_dir": "$MY_SYNC/Vibraciones ñandú/Eventos"}, env={}, config_file=None)
    assert cfg.raw_dir == tmp_path / "Vibraciones ñandú" / "Eventos"


def test_output_must_not_overlap_raw(tmp_path):
    with pytest.raises(ConfigError, match="read-only"):
        load_config(cli={"raw_dir": str(tmp_path / "r"), "output_dir": str(tmp_path / "r" / "out")}, env={})
    with pytest.raises(ConfigError):
        load_config(cli={"raw_dir": str(tmp_path / "r"), "output_dir": str(tmp_path / "r")}, env={})


@pytest.mark.parametrize("bad", [{"settle_seconds": "abc"}, {"require_ready_marker": "maybe"},
                                 {"ready_marker_name": "a/b"}, {"log_level": "LOUD"}, {"nope": 1}])
def test_invalid_values_rejected(bad):
    with pytest.raises(ConfigError):
        load_config(cli=bad, env={})


def test_missing_explicit_config_file_is_an_error(tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        load_config(env={}, config_file=tmp_path / "missing.toml")


# ----------------------------- deployment profiles (OneDrive defaults) -----------------------------
def test_profiles_set_initial_defaults_and_explicit_options_override(tmp_path, raw=None):
    from abc_pipeline.config import load_config
    base = {"raw_dir": str(tmp_path / "r"), "output_dir": str(tmp_path / "o")}
    local = load_config(dict(base), env={}, config_file=None)
    assert (local.profile, local.settle_seconds, local.require_ready_marker) == ("local", 5.0, False)
    shared = load_config({**base, "profile": "shared_onedrive"}, env={})
    assert (shared.profile, shared.settle_seconds, shared.require_ready_marker) == ("shared_onedrive", 30.0, True)
    over = load_config({**base, "profile": "shared_onedrive", "settle_seconds": 12.0, "require_ready_marker": False}, env={})
    assert (over.settle_seconds, over.require_ready_marker) == (12.0, False)           # explicit beats profile
    from_env = load_config(dict(base), env={"ABC_PIPELINE_PROFILE": "shared_onedrive", "ABC_PIPELINE_SETTLE_SECONDS": "45"})
    assert (from_env.settle_seconds, from_env.require_ready_marker) == (45.0, True)


def test_profile_from_file_and_invalid_profile(tmp_path):
    import pytest
    from abc_pipeline.config import ConfigError, load_config
    toml = tmp_path / "c.toml"
    toml.write_text(f'profile = "shared_onedrive"\nraw_dir = "{(tmp_path / "r").as_posix()}"\noutput_dir = "{(tmp_path / "o").as_posix()}"\n',
                    encoding="utf-8")
    cfg = load_config({}, env={}, config_file=toml)
    assert cfg.settle_seconds == 30.0 and cfg.require_ready_marker is True
    with pytest.raises(ConfigError):
        load_config({"profile": "weird", "raw_dir": str(tmp_path / "r"), "output_dir": str(tmp_path / "o")}, env={})


def test_shared_profile_defers_event_folders_without_ready_marker(tmp_path):
    from abc_pipeline.config import load_config
    from abc_pipeline.ingest import run_ingest
    from abc_pipeline.discovery import scan_raw_root  # noqa: F401  (import check)
    from abc_pipeline import store
    from conftest import make_pdf_bytes, write_file
    raw = tmp_path / "raw"
    write_file(raw / "EV1" / "r.pdf", make_pdf_bytes("x"))
    cfg = load_config({"raw_dir": str(raw), "output_dir": str(tmp_path / "o"), "profile": "shared_onedrive",
                       "settle_seconds": 0.0}, env={})
    run_ingest(cfg)
    assert store.load_current(cfg.output_dir)["source_registry"] == []                  # awaiting READY.txt
    write_file(raw / "EV1" / "READY.txt", "ok")
    run_ingest(cfg)
    assert len(store.load_current(cfg.output_dir)["source_registry"]) == 1
