"""Run classification + extraction for registered sources and cache the results.

For every source in the registry:
* a valid cache entry (same classifier + extractor version) is reused. This is
  what preserves extracted facts when the original file is temporarily
  unavailable (OneDrive offline, folder moved, ...);
* otherwise, if the file is currently available, it is classified and
  extracted; raw waveform samples are written to content-addressed Parquet
  *before* the cache entry, and both before any snapshot is published;
* extraction failures are returned (never cached) and retried on every run.

The cache is operational state under ``data/cache/extractions``. Entries are pure
functions of (file content, extractor version) and are written atomically.
"""

from __future__ import annotations

import json
import logging
import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import assets as asset_store
from . import waveforms
from .classify import classify
from .errors import ExtractionError
from .extractors import EXTRACTORS
from .extractors import ooxml
from .extractors.common import Extraction

log = logging.getLogger("abc_pipeline.extract")

CLASSIFIER_VERSION = "1"
CACHE_DIR = "cache/extractions"


@dataclass
class Entry:
    doc_type: str
    vendor: str | None
    extractor: str | None             # version string, None when registered_only
    extraction: Extraction | None     # None when registered_only

    @property
    def status(self) -> str:
        return "parsed" if self.extraction is not None else "registered_only"


@dataclass
class Failure:
    source_id: str
    code: str
    detail: str
    doc_type: str | None = None


def _cache_file(output_dir: Path, source_id: str) -> Path:
    return Path(output_dir) / CACHE_DIR / f"{source_id}.json"


def _current_version(doc_type: str) -> str | None:
    spec = EXTRACTORS.get(doc_type)
    return spec[0] if spec else None


def load_cache(output_dir: Path, source_id: str) -> Entry | None:
    path = _cache_file(output_dir, source_id)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if data.get("classifier") != CLASSIFIER_VERSION or data.get("extractor") != _current_version(data["doc_type"]):
        return None  # stale: the extractor or classifier changed
    ex = Extraction.from_json(data["extraction"]) if data.get("extraction") else None
    if ex and ex.waveform and waveforms.verify_file(
            output_dir, ex.waveform["path"], ex.waveform["fingerprint"], ex.waveform["n_samples"], deep=False):
        return None  # waveform file lost/invalid: re-extract if the source is available
    if ex and any(asset_store.verify_file(output_dir, a["path"], a["sha256"], a["size_bytes"], deep=False)
                  for a in ex.assets if a.get("path")):
        return None  # stored asset lost/invalid: re-extract if the source is available
    return Entry(data["doc_type"], data.get("vendor"), data.get("extractor"), ex)


def _write_cache(output_dir: Path, source_id: str, entry: Entry) -> None:
    path = _cache_file(output_dir, source_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".tmp-{uuid.uuid4().hex[:8]}")
    payload: dict[str, Any] = {
        "classifier": CLASSIFIER_VERSION, "doc_type": entry.doc_type, "vendor": entry.vendor,
        "extractor": entry.extractor,
        "extraction": entry.extraction.to_json() if entry.extraction else None,
    }
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def extract_source(output_dir: Path, source_id: str, path: Path) -> Entry:
    """Classify and extract one available file. Raises ExtractionError or other exceptions on failure."""
    c = classify(path)
    spec = EXTRACTORS.get(c.doc_type)
    if spec is None:
        entry = Entry(c.doc_type, c.vendor, None, None)
    else:
        version, fn = spec
        ex, parsed = fn(path, c)
        if parsed is not None and ex.waveform is not None:
            ex.waveform["path"] = waveforms.store_waveform(
                output_dir, parsed.columns, parsed.samples, ex.waveform["fingerprint"])
        if ex.assets:
            ooxml.store_assets(output_dir, path, ex)   # original bytes -> content-addressed storage, before the cache
        entry = Entry(c.doc_type, c.vendor, version, ex)
    _write_cache(output_dir, source_id, entry)
    return entry


def run_extraction(output_dir: Path, source_ids: list[str], available: dict[str, Path]
                   ) -> tuple[dict[str, Entry], list[Failure], dict[str, int]]:
    """Return ({source_id: Entry}, failures, stats) for all sources with a cache entry or an available file."""
    waveforms.cleanup_tmp(output_dir)
    asset_store.cleanup_tmp(output_dir)
    entries: dict[str, Entry] = {}
    failures: list[Failure] = []
    stats = {"extracted_new": 0, "from_cache": 0, "unavailable_unextracted": 0}
    for sid in sorted(source_ids):
        cached = load_cache(output_dir, sid)
        if cached is not None:
            entries[sid] = cached
            stats["from_cache"] += 1
            continue
        path = available.get(sid)
        if path is None:
            if _cache_file(output_dir, sid).is_file():
                stats["cache_unusable_source_unavailable"] = stats.get("cache_unusable_source_unavailable", 0) + 1
                failures.append(Failure(sid, "STORED_FILE_INVALID",
                                        "a stored waveform/asset file is missing or corrupt and the source file is unavailable"))
            stats["unavailable_unextracted"] += 1
            continue  # never extracted and currently unavailable: nothing to do yet
        try:
            entries[sid] = extract_source(output_dir, sid, path)
            stats["extracted_new"] += 1
            log.info("Extracted %s as %s", path.name, entries[sid].doc_type)
        except ExtractionError as exc:
            log.warning("Extraction failed for %s: %s", path.name, exc)
            failures.append(Failure(sid, exc.code, exc.detail))
        except Exception as exc:  # noqa: BLE001 - unreadable/unsupported content must not stop the run
            if isinstance(exc, (MemoryError, KeyboardInterrupt)):
                raise
            log.warning("Extraction failed for %s: %s: %s", path.name, type(exc).__name__, exc)
            failures.append(Failure(sid, "PARSE_ERROR", f"{type(exc).__name__}: {str(exc)[:200]}"))
    return entries, failures, stats
