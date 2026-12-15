"""Ingestion orchestration (Milestone 1: discovery, identity, checksums, source registry; M5: shared build step).

``build_dataset`` is the single place where a scan becomes a validated schema-3 dataset (registry merge, cached/
incremental extraction, deterministic derivation, curation, flags, reference checks). The production path
(:func:`run_ingest`, publishes a schema-3 snapshot) and the development path (``devingest``, publishes a development
snapshot) both use it, so there is exactly one ingestion pipeline.
"""

from __future__ import annotations

import datetime as dt
import logging
import time
from dataclasses import asdict, dataclass, field, replace
from typing import Any

from pathlib import Path

from . import __version__, curate, derive, extract, flags, historical, registry, store
from . import schema_history as sh
from .config import Config
from .discovery import FileObservation, ScanResult, scan_raw_root
from .filechecks import FileChecks
from .logging_setup import setup_logging
from .runlog import RunLock, append_run, new_run_id
from .schemas import validate_dataset

log = logging.getLogger("abc_pipeline.ingest")


class IngestError(RuntimeError):
    """The run was aborted before publishing; the published dataset is unchanged."""


@dataclass
class RunSummary:
    run_id: str
    snapshot_id: str
    changed: bool
    stats: dict[str, Any]
    row_counts: dict[str, int]


@dataclass
class Built:
    """A validated dataset ready to publish, with what produced it."""
    tables: dict[str, list[dict[str, Any]]]
    merge: registry.MergeStats
    extraction: dict[str, Any]
    failures: list[extract.Failure]
    timings: dict[str, float] = field(default_factory=dict)


def check_scan_is_plausible(cfg: Config, prior: dict[str, Any] | None, scan: ScanResult) -> None:
    """Refuse to continue when the raw directory looks unsynchronised (nothing found, yet data were processed)."""
    had_present = bool(prior) and any(p["path_status"] == "present" and p["event_id"] is not None
                                      for p in prior["source_paths"])
    if not scan.event_ids_on_disk and had_present and not cfg.allow_empty_root:
        raise IngestError(
            "The raw directory contains no event folders but processed records exist. "
            "Refusing to continue (possible unsynchronised OneDrive folder). "
            "Use --allow-empty-root to override."
        )


def require_raw_dir(cfg: Config) -> None:
    if not cfg.raw_dir.is_dir():
        raise IngestError(
            f"Raw data directory is not available: {cfg.raw_dir}. Nothing was changed "
            "(is the OneDrive folder synchronised / the drive connected?)."
        )


def defer_changed(scan: ScanResult, changed: set[str]) -> ScanResult:
    """The scan with the files that changed after discovery treated like any other file that changed while being read:
    deferred, so that nothing is recorded about them this run and they are retried on the next."""
    def observe(f: FileObservation) -> FileObservation:
        if f.abs_path not in changed:
            return f
        return FileObservation(f.relative_path, f.event_id, "deferred", "read", "CHANGED_DURING_READ", f.size_bytes)
    return replace(scan, events=[replace(ev, files=[observe(f) for f in ev.files]) for ev in scan.events])


def require_established_evidence(tables: dict[str, list[dict[str, Any]]], previous: dict[str, dict[str, Any]],
                                 entries: dict[str, extract.Entry], failures: list[extract.Failure]) -> None:
    """Refuse to publish when evidence established earlier cannot be read this run (M5-05): a source that was parsed
    must still have an actual extraction (a registered-only entry is not one), and a damaged stored file must be
    repairable."""
    failed = {f.source_id: f"{f.code}: {f.detail}" for f in failures}
    lost = {sid for sid, row in previous.items()
            if row["parse_status"] == "parsed" and (sid not in entries or entries[sid].extraction is None)}
    lost |= {f.source_id for f in failures if f.code == "STORED_FILE_INVALID"}
    if not lost:
        return
    where = {p["source_id"]: p["relative_path"] for p in tables["source_paths"]}
    lines = [f"source {sid[:12]} ({where.get(sid, 'path unknown')}): "
             + failed.get(sid, "its stored extraction is missing or damaged and the source file is not available")
             for sid in sorted(lost)]
    raise IngestError(
        "Previously established evidence cannot be read; nothing was published and the current snapshot is unchanged:\n  "
        + "\n  ".join(lines[:20])
        + "\nRestore the source file (anywhere under the raw directory) or the stored extraction / waveform / asset "
          "file it needs, then run again. If the source is present and reports EXTRACTION_LOST, the installed classifier "
          "or extractor no longer reads it: correct the software, not the file.")


def build_dataset(cfg: Config, output_dir: Path, prior: dict[str, Any] | None, scan: ScanResult, run_id: str,
                  now: dt.datetime, force: frozenset[str] | set[str] = frozenset(),
                  checks: FileChecks | None = None, schema_id: str | None = None) -> Built:
    """Scan -> registry merge -> extraction (cache-backed) -> derivation -> validation. Writes only content-addressed
    waveform/asset files and extraction cache entries (all idempotent and written before any snapshot).
    ``schema_id``: the development schema the dataset is for (it can hold historical, event-less evidence); None =
    production schema 3."""
    timings: dict[str, float] = {}
    checks = checks or FileChecks(output_dir)
    previous = {r["source_id"]: r for r in (prior or {}).get("source_registry", [])}
    t = time.monotonic()
    tables, stats = registry.apply_scan(prior, scan, run_id, now)
    timings["registry_merge"] = time.monotonic() - t

    # --- classify + extract (cache-backed), then derive the dependent tables ---
    t = time.monotonic()
    available: dict[str, list[Path]] = {}
    for ev in scan.scanned():
        for f in ev.files:
            if f.status == "ok":
                available.setdefault(f.sha256, []).append(Path(f.abs_path))
    entries, failures, ex_stats = extract.run_extraction(
        output_dir, [r["source_id"] for r in tables["source_registry"]], available, force,
        previous=previous, checks=checks)
    timings["extraction"] = time.monotonic() - t
    require_established_evidence(tables, previous, entries, failures)
    changed = set(ex_stats.pop("changed_paths"))
    ex_stats["changed_during_run"] = len(changed)
    if changed:
        scan = defer_changed(scan, changed)
        tables, stats = registry.apply_scan(prior, scan, run_id, now)
    registry.apply_extraction(tables, scan, entries, failures, run_id)
    t = time.monotonic()
    derived = derive.build(tables, entries, output_dir, run_id, with_history=schema_id is not None)
    tables.update({name: derived.tables[name] for name in derive.DERIVED_TABLES})
    if schema_id is not None:     # register and transcribed predictions are rebuilt; other prediction inputs are kept
        rebuilt = (historical.PREDICTION_PREFIX, historical.transcription.PREDICTION_PREFIX)
        kept = [p for p in tables.get("predictions", []) if not p["prediction_id"].startswith(rebuilt)]
        tables["predictions"] = kept + derived.tables["predictions"]
        tables["prediction_transcriptions"] = derived.tables["prediction_transcriptions"]
    # curated event columns and association corroboration are recomputed from scratch each run
    for row in tables["events"]:
        for col in curate.CURATED_COLUMNS:
            row[col] = None
        row.update(derived.event_updates.get(row["event_id"], {}))
    for row in tables["source_event_associations"]:
        row["corroboration_status"], row["corroboration_evidence"] = "not_assessed", None
        row.update(derived.assoc_updates.get((row["event_id"], row["source_id"]), {}))
    tables["review_flags"] = flags.update_flags(
        tables["review_flags"], flags.detect(tables, scan) + derived.detections, run_id)
    timings["derivation"] = time.monotonic() - t

    t = time.monotonic()
    if schema_id is None:
        errors = validate_dataset(tables)
    else:
        defn = sh.definition(schema_id)
        errors = [e for name, rows in tables.items() if name in defn.tables
                  for e in sh.validate_rows(defn.tables[name], rows)]
        errors += sh.validate_foreign_keys(defn, tables)
    for w in tables["waveform_registry"]:  # the registry must never point at missing/invalid files
        problem = checks.waveform(w["waveform_path"], w["content_fingerprint"], w["n_samples"])
        if problem:
            errors.append(f"waveform_registry {w['waveform_id']}: {problem}")
    for a in tables["engineering_assets"]:  # the registry must never point at missing/invalid asset files
        problem = checks.asset(a["storage_path"], a["asset_id"], a["size_bytes"])
        if problem:
            errors.append(f"engineering_assets {a['asset_id'][:12]}: {problem}")
    timings["dataset_validation"] = time.monotonic() - t
    if errors:
        raise IngestError("Dataset validation failed; nothing was published:\n  " + "\n  ".join(errors[:20]))
    return Built(tables, stats, ex_stats, failures, timings)


def run_ingest(cfg: Config, now: dt.datetime | None = None, force: frozenset[str] | set[str] = frozenset()
               ) -> RunSummary:
    now = now or dt.datetime.now(dt.timezone.utc)
    run_id = new_run_id(now)
    cfg.output_dir.mkdir(parents=True, exist_ok=True)
    setup_logging(cfg.log_level, cfg.output_dir / "logs")
    started = time.monotonic()
    record: dict[str, Any] = {"run_id": run_id, "started_utc": now.isoformat(), "pipeline_version": __version__,
                              "raw_dir": str(cfg.raw_dir), "status": "failed"}
    try:
        with RunLock(cfg.output_dir):
            summary = _run(cfg, now, run_id, force)
        record.update(status="ok", snapshot_id=summary.snapshot_id, changed=summary.changed,
                      stats=summary.stats, row_counts=summary.row_counts)
        return summary
    except BaseException as exc:
        record["error"] = f"{type(exc).__name__}: {exc}"
        log.error("Run %s aborted: %s", run_id, exc)
        raise
    finally:
        record["duration_s"] = round(time.monotonic() - started, 3)
        try:
            append_run(cfg.output_dir, record)
        except OSError:
            log.exception("Could not write run log")


def _run(cfg: Config, now: dt.datetime, run_id: str, force: frozenset[str] | set[str] = frozenset()) -> RunSummary:
    raw = cfg.raw_dir
    require_raw_dir(cfg)
    log.info("Run %s: scanning %s", run_id, raw)
    prior = store.load_current(cfg.output_dir)
    scan = scan_raw_root(cfg, now.timestamp())
    check_scan_is_plausible(cfg, prior, scan)
    built = build_dataset(cfg, cfg.output_dir, prior, scan, run_id, now, force)
    tables = built.tables
    result = store.publish(cfg.output_dir, tables, run_id)
    row_counts = {name: len(rows) for name, rows in tables.items()}
    stats_dict = asdict(built.merge)
    stats_dict.update(built.extraction)
    stats_dict["parse_failures_this_run"] = len(built.failures)
    stats_dict["flags_open"] = sum(1 for f in tables["review_flags"] if f["status"] == "open")
    log.info("Run %s done: %s", run_id, {k: v for k, v in stats_dict.items() if k != "deferred_detail"})
    return RunSummary(run_id, result.snapshot_id, result.changed, stats_dict, row_counts)
