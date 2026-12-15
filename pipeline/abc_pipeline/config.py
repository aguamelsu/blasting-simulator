"""Configuration: defaults < config file < environment variables < command line.

The raw data directory may be the default ``pipeline/raw_data``, any external
directory, or a locally synchronised OneDrive folder. Paths may contain spaces
and accented characters. The pipeline never writes to the raw directory, so the
output directory must live elsewhere.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Mapping

PIPELINE_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RAW_DIR = PIPELINE_ROOT / "raw_data"
DEFAULT_OUTPUT_DIR = PIPELINE_ROOT / "data"
DEFAULT_CONFIG_FILE = PIPELINE_ROOT / "pipeline.toml"
DEFAULT_DECISIONS_DIR = PIPELINE_ROOT / "decisions"
DEFAULT_GOVERNANCE_DIR = PIPELINE_ROOT / "governance"
# Environment variables naming locally synchronised cloud folders: the operational ledger must not live there
# (a sync client may create conflict copies or partial files). Backups MAY target such a folder later.
SYNC_ROOT_ENV = ("OneDrive", "OneDriveCommercial", "OneDriveConsumer")
ENV_PREFIX = "ABC_PIPELINE_"

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}


class ConfigError(ValueError):
    """Invalid or inconsistent configuration."""


# Initial defaults per deployment profile. A profile only sets starting values: any explicit option
# (file, environment, command line) overrides it. Neither value proves that OneDrive synchronisation is
# complete - integrity probes (size/hash stability, truncation checks) always run regardless.
PROFILES: dict[str, dict[str, Any]] = {
    "local": {"settle_seconds": 5.0, "require_ready_marker": False},
    "shared_onedrive": {"settle_seconds": 30.0, "require_ready_marker": True},
}


@dataclass(frozen=True)
class Config:
    profile: str = "local"
    raw_dir: Path = DEFAULT_RAW_DIR
    output_dir: Path = DEFAULT_OUTPUT_DIR
    # If True an event folder is ingested only once it contains the marker file.
    require_ready_marker: bool = False
    ready_marker_name: str = "READY.txt"
    # Files modified less than this many seconds ago are deferred (sync in progress).
    settle_seconds: float = 5.0
    # Safety guard: abort if the raw root is empty but processed data exist.
    allow_empty_root: bool = False
    log_level: str = "INFO"
    # Governance (M4B): operational decision ledger and authority registry. Outside the output directory, so
    # rebuilding or deleting the database can never destroy governance records.
    decisions_dir: Path = DEFAULT_DECISIONS_DIR
    governance_dir: Path = DEFAULT_GOVERNANCE_DIR
    # Development databases and backup targets that witness committed governance states (restoration must contain
    # every head they reference; initialisation refuses when they show a previous state).
    governance_witness_dirs: tuple[Path, ...] = ()
    # M5: isolated DEVELOPMENT database (devstore) that `ingest --dev-dir` publishes to. None = not configured.
    dev_dir: Path | None = None
    # M7: the governed database (proposed production schema) that operational commands use when no --dev-dir is given. Setting it
    # is the publication step of the migration and removing it is the rollback. None = not configured.
    database_dir: Path | None = None
    # M6: historical multi-event sources (vibration registers and documents that belong to no event folder). Read-only;
    # read by development ingestion only, never by production ingestion. None = not configured.
    register_dir: Path | None = None


def _expand(value: Any, base: Path | None = None) -> Path:
    path = Path(os.path.expandvars(os.path.expanduser(str(value))))
    if not path.is_absolute():
        path = (base or Path.cwd()) / path
    return Path(os.path.normpath(path))


def _to_bool(value: Any, name: str) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in _TRUE:
        return True
    if text in _FALSE:
        return False
    raise ConfigError(f"{name}: cannot interpret {value!r} as a boolean")


def _to_float(value: Any, name: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{name}: {value!r} is not a number") from exc
    if number < 0:
        raise ConfigError(f"{name}: must be >= 0")
    return number


def _apply(cfg: Config, values: Mapping[str, Any], base: Path | None) -> Config:
    updates: dict[str, Any] = {}
    for key, value in values.items():
        if value is None:
            continue
        if key in ("raw_dir", "output_dir", "decisions_dir", "governance_dir", "dev_dir", "register_dir",
                   "database_dir"):
            updates[key] = _expand(value, base)
        elif key == "governance_witness_dirs":
            items = value.split(os.pathsep) if isinstance(value, str) else value
            if not isinstance(items, (list, tuple)):
                raise ConfigError("governance_witness_dirs: expected a list of directories")
            updates[key] = tuple(_expand(v, base) for v in items if str(v).strip())
        elif key in ("require_ready_marker", "allow_empty_root"):
            updates[key] = _to_bool(value, key)
        elif key == "settle_seconds":
            updates[key] = _to_float(value, key)
        elif key in ("ready_marker_name", "log_level"):
            updates[key] = str(value)
        elif key == "profile":
            if str(value) not in PROFILES:
                raise ConfigError(f"profile: {value!r} is not one of {sorted(PROFILES)}")
            updates[key] = str(value)
        else:
            raise ConfigError(f"Unknown configuration option: {key!r}")
    return replace(cfg, **updates)


def _nested(a: Path, b: Path) -> bool:
    return a == b or a in b.parents or b in a.parents


def governance_location_problems(cfg: Config, env: Mapping[str, str] | None = None) -> list[str]:
    """The operational ledger/registry must not live in or around the output or raw directory, nor inside a
    synchronised cloud folder."""
    env = os.environ if env is None else env
    problems = []
    for name in ("decisions_dir", "governance_dir"):
        path = getattr(cfg, name)
        for other in ("output_dir", "raw_dir", "dev_dir", "register_dir", "database_dir"):
            if getattr(cfg, other) is not None and _nested(path, getattr(cfg, other)):
                problems.append(f"{name} ({path}) must not be the same as or nested with {other} "
                                f"({getattr(cfg, other)}): rebuilding the database must never touch governance records")
        for var in SYNC_ROOT_ENV:
            root = env.get(var)
            if root and _nested(path, Path(os.path.normpath(root))):
                problems.append(f"{name} ({path}) is inside the synchronised folder {root} (env {var}); the "
                                "operational ledger must be on a local, unsynchronised disk (backups may go there)")
    return problems


def _validate(cfg: Config) -> Config:
    raw, out = cfg.raw_dir, cfg.output_dir
    if raw == out or raw in out.parents or out in raw.parents:
        raise ConfigError(
            "output_dir and raw_dir must not be the same or nested "
            f"(raw_dir={raw}, output_dir={out}); the raw directory is read-only."
        )
    if cfg.dev_dir is not None and (_nested(cfg.dev_dir, raw) or _nested(cfg.dev_dir, out)):
        raise ConfigError(f"dev_dir ({cfg.dev_dir}) must not be the same as or nested with raw_dir ({raw}) or "
                          f"output_dir ({out}): the raw directory is read-only and a development database is "
                          "separate from the production output directory")
    if cfg.database_dir is not None and (_nested(cfg.database_dir, raw) or _nested(cfg.database_dir, out)):
        raise ConfigError(f"database_dir ({cfg.database_dir}) must not be the same as or nested with raw_dir ({raw}) or "
                          f"output_dir ({out}): the schema-3 database is never written by the governed pipeline")
    if cfg.register_dir is not None:
        for name, other in (("raw_dir", raw), ("output_dir", out), ("dev_dir", cfg.dev_dir),
                            ("database_dir", cfg.database_dir)):
            if other is not None and _nested(cfg.register_dir, other):
                raise ConfigError(f"register_dir ({cfg.register_dir}) must not be the same as or nested with {name} "
                                  f"({other}): historical sources are read-only and separate")
    governance_problems = governance_location_problems(cfg)
    if governance_problems:
        raise ConfigError("; ".join(governance_problems))
    if not cfg.ready_marker_name or any(c in cfg.ready_marker_name for c in "/\\"):
        raise ConfigError("ready_marker_name must be a plain file name")
    if cfg.log_level.upper() not in ("DEBUG", "INFO", "WARNING", "ERROR"):
        raise ConfigError(f"Invalid log_level {cfg.log_level!r}")
    return replace(cfg, log_level=cfg.log_level.upper())


def load_config(
    cli: Mapping[str, Any] | None = None,
    env: Mapping[str, str] | None = None,
    config_file: Path | str | None = None,
) -> Config:
    """Build the effective configuration. ``env`` defaults to ``os.environ``."""
    env = os.environ if env is None else env
    cfg = Config()
    file_data: dict[str, Any] = {}

    file_path = Path(config_file) if config_file else env.get(ENV_PREFIX + "CONFIG")
    explicit = file_path is not None
    file_path = Path(file_path) if file_path else DEFAULT_CONFIG_FILE
    if file_path.is_file():
        try:
            data = tomllib.loads(file_path.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError) as exc:
            raise ConfigError(f"Cannot read config file {file_path}: {exc}") from exc
        file_data = data
    elif explicit:
        raise ConfigError(f"Config file not found: {file_path}")

    env_values = {
        name: env.get(ENV_PREFIX + name.upper())
        for name in (
            "raw_dir", "output_dir", "require_ready_marker",
            "ready_marker_name", "settle_seconds", "allow_empty_root", "log_level",
            "decisions_dir", "governance_dir", "governance_witness_dirs", "dev_dir", "register_dir", "database_dir",
        )
    }
    env_values["profile"] = env.get(ENV_PREFIX + "PROFILE")
    cli = dict(cli or {})
    # 1) the profile (cli > env > file) supplies initial values; 2) explicit options override them.
    profile = cli.get("profile") or env_values["profile"] or file_data.get("profile") or "local"
    if profile not in PROFILES:
        raise ConfigError(f"profile: {profile!r} is not one of {sorted(PROFILES)}")
    cfg = replace(cfg, profile=profile, **PROFILES[profile])
    cfg = _apply(cfg, file_data, file_path.parent if file_path.is_file() else None)
    cfg = _apply(cfg, env_values, None)
    cfg = _apply(cfg, cli, None)
    return _validate(cfg)
