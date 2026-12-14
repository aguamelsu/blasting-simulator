"""Run classification + extraction for registered sources and cache the results.

For every source in the registry:
* a valid cache entry is reused. This is what preserves extracted facts when the original file is temporarily
  unavailable (OneDrive offline, folder moved, ...);
* otherwise, if the file is currently available, it is classified and extracted; raw waveform samples are written to
  content-addressed Parquet *before* the cache entry, and both before any snapshot is published;
* extraction reads a private copy whose SHA-256 has been verified to be the source id, never the original in place
  (M5-01): a file that changed since discovery yields ``SOURCE_CHANGED`` and no evidence;
* extraction failures are returned (never cached) and retried on every run. A REPROCESSING that was requested, failed
  or was interrupted stays pending in the entry until an attempt succeeds (M5-04).

The cache is operational state under ``cache/extractions``. An entry is a pure function of (file content, extraction
profile) and is written atomically.

Validity of a stored extraction (M5). An entry may be reused only when ALL of the following are established; the first
failing group decides the state:

* **invalid** (damaged; never used when the source is available): unreadable JSON; the stored result does not match
  its recorded SHA-256 (``extraction_sha256``); a referenced waveform or asset file is missing or its CONTENT does not
  match (waveform fingerprint, asset SHA-256).
* **stale** (intact but made under another interpretation; re-extracted when the source is available, otherwise
  retained as the only evidence and reported): the classifier version, the extractor version, a relevant dependency
  version (``DEPENDENCIES``), a parsing convention (``SETTINGS``) differs from the recorded ``profile``, or the entry
  predates profile recording.

The extraction profile is recorded in every entry, so the reason for a re-extraction can always be stated. Identical
source bytes never justify reusing a result that was produced under a different profile.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.metadata as md
import json
import logging
import os
import shutil
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

from . import assets as asset_store
from . import fsretry
from . import hashing
from . import waveforms
from .classify import classify
from .errors import ExtractionError
from .filechecks import FileChecks
from .extractors import EXTRACTORS
from .extractors import ooxml
from .extractors.common import Extraction

log = logging.getLogger("abc_pipeline.extract")

CLASSIFIER_VERSION = "1"
CACHE_DIR = "cache/extractions"
STAGING_DIR = "cache/staging"          # private verified copies of the file being read; emptied after every extraction

# Parsing conventions that change what an extractor reads out of identical bytes. They are part of the profile, so a
# change forces re-extraction even if someone forgets to bump an extractor version.
SETTINGS: dict[str, str] = {
    "numeric_date_order": "day_first",                   # common.parse_es_datetime: dd/mm/yyyy
    "instantel_sample_count": "rate*(pretrigger+record)",  # instantel_csv.CONVENTION_NOTE
    "nomis_positional_channels": "header_slots_explicit_na",  # nomis_pdf-2: channel = documented header position
}
# Conventions of a single document type: a change outdates the entries of that type and no others.
TYPE_SETTINGS: dict[str, dict[str, str]] = {
    "instantel_csv_full_header": {"instantel_components_observed": "readable_ppv"},   # M5 R2; R1 listed every PPV key
    # M6: a workbook with a record table is a historical register; an earlier "spreadsheet" reading of it is obsolete
    "spreadsheet_xlsx": {"register_workbooks": "classified_separately"},
}
# Third-party libraries whose behaviour determines the text / cells an extractor sees.
_PDF = ("pdfplumber", "pdfminer.six")
DEPENDENCIES: dict[str, tuple[str, ...]] = {
    "instantel_event_report_pdf": _PDF, "nomis_event_report_pdf": _PDF, "blast_report_pdf": _PDF,
    "pdf_other": _PDF, "spreadsheet_xlsx": ("openpyxl",), "historical_register_xlsx": ("openpyxl",),
    "instantel_csv_full_header": ("numpy", "pyarrow"), "instantel_csv_stripped": ("numpy", "pyarrow"),
}


@dataclass
class Entry:
    doc_type: str
    vendor: str | None
    extractor: str | None             # version string, None when registered_only
    extraction: Extraction | None     # None when registered_only
    stale_reasons: list[str] = field(default_factory=list)   # set when an outdated entry is retained (source gone)

    @property
    def status(self) -> str:
        return "parsed" if self.extraction is not None else "registered_only"


@dataclass
class Failure:
    source_id: str
    code: str
    detail: str
    doc_type: str | None = None


@dataclass
class CacheStatus:
    state: str                         # valid | absent | stale | invalid
    reasons: list[str] = field(default_factory=list)
    entry: Entry | None = None         # present for valid and stale (intact) entries
    pending: dict[str, str] | None = None   # {code, detail} of a reprocessing that has not succeeded yet


def _cache_file(output_dir: Path, source_id: str) -> Path:
    return Path(output_dir) / CACHE_DIR / f"{source_id}.json"


def _current_version(doc_type: str) -> str | None:
    spec = EXTRACTORS.get(doc_type)
    return spec[0] if spec else None


def _dependency_version(name: str) -> str | None:
    try:
        return md.version(name)
    except md.PackageNotFoundError:
        return None


def profile(doc_type: str) -> dict[str, Any]:
    """The extraction profile that applies to ``doc_type`` now."""
    return {"classifier": CLASSIFIER_VERSION, "extractor": _current_version(doc_type),
            "dependencies": {n: _dependency_version(n) for n in DEPENDENCIES.get(doc_type, ())},
            "settings": {**SETTINGS, **TYPE_SETTINGS.get(doc_type, {})}}


def _canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def extraction_digest(extraction_json: Any) -> str:
    return hashlib.sha256(_canonical(extraction_json).encode("utf-8")).hexdigest()


def _profile_differences(then: dict[str, Any] | None, now: dict[str, Any]) -> list[str]:
    if not isinstance(then, dict):
        return ["extraction profile was not recorded (entry predates M5): dependencies and parsing conventions "
                "cannot be verified"]
    out: list[str] = []
    for key, label in (("classifier", "classifier"), ("extractor", "extractor")):
        if then.get(key) != now[key]:
            out.append(f"{label} changed: {then.get(key)} -> {now[key]}")
    for name in sorted(set(then.get("dependencies") or {}) | set(now["dependencies"])):
        a, b = (then.get("dependencies") or {}).get(name), now["dependencies"].get(name)
        if a != b:
            out.append(f"dependency {name} changed: {a} -> {b}")
    for name in sorted(set(then.get("settings") or {}) | set(now["settings"])):
        a, b = (then.get("settings") or {}).get(name), now["settings"].get(name)
        if a != b:
            out.append(f"configuration {name} changed: {a} -> {b}")
    return out


def cache_status(output_dir: Path, source_id: str, checks: FileChecks | None = None,
                 established: str | None = None) -> CacheStatus:
    """Classify the stored extraction of ``source_id`` (read-only; the files it refers to are verified by content).
    Pass one ``checks`` for a whole run to verify each stored file once, and as ``established`` the published
    ``parse_status``: an entry without an extraction is not the stored evidence of parsed content."""
    checks = checks or FileChecks(output_dir)
    path = _cache_file(output_dir, source_id)
    if not path.is_file():
        return CacheStatus("absent")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        doc_type = data["doc_type"]
        ex_json = data.get("extraction")
        ex = Extraction.from_json(ex_json) if ex_json else None
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return CacheStatus("invalid", [f"stored extraction unreadable ({type(exc).__name__})"])
    recorded = data.get("extraction_sha256")
    if recorded is not None and recorded != extraction_digest(ex_json):
        return CacheStatus("invalid", ["stored extraction does not match its recorded SHA-256 (altered or damaged)"])
    if ex is None and established == "parsed":
        return CacheStatus("invalid", ["stored entry holds no extraction although this content was parsed"])
    problems: list[str] = []
    if ex and ex.waveform and checks.waveform(
            ex.waveform["path"], ex.waveform["fingerprint"], ex.waveform["n_samples"]):
        problems.append("stored waveform file missing or damaged")
    if ex and any(checks.asset(a["path"], a["sha256"], a["size_bytes"]) for a in ex.assets if a.get("path")):
        problems.append("stored asset file missing or damaged")
    if problems:
        return CacheStatus("invalid", problems)
    entry = Entry(doc_type, data.get("vendor"), data.get("extractor"), ex)
    reasons = _profile_differences(data.get("profile"), profile(doc_type))
    if recorded is None:
        reasons.append("integrity digest was not recorded (entry predates M5)")
    pending = data.get("reprocess_pending")
    if reasons:
        entry.stale_reasons = reasons
        return CacheStatus("stale", reasons, entry, pending)
    return CacheStatus("valid", [], entry, pending)


def load_cache(output_dir: Path, source_id: str) -> Entry | None:
    """The reusable entry, or None (absent, stale or invalid)."""
    st = cache_status(output_dir, source_id)
    return st.entry if st.state == "valid" else None


def _write_cache(output_dir: Path, source_id: str, entry: Entry) -> None:
    ex_json = entry.extraction.to_json() if entry.extraction else None
    payload: dict[str, Any] = {
        "classifier": CLASSIFIER_VERSION, "doc_type": entry.doc_type, "vendor": entry.vendor,
        "extractor": entry.extractor, "profile": profile(entry.doc_type),
        "extraction_sha256": extraction_digest(ex_json), "extraction": ex_json,
    }
    _store_json(output_dir, _cache_file(output_dir, source_id), payload)


def _store_json(output_dir: Path, path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f".tmp-{uuid.uuid4().hex[:8]}")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    try:
        fsretry.replace_with_retry(tmp, path, operation="extraction cache entry",
                                   diagnostics_dir=Path(output_dir) / "logs")
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _mark_pending(output_dir: Path, source_id: str, code: str, detail: str) -> None:
    """Record in the stored entry that its reprocessing has not succeeded. A successful extraction rewrites the entry,
    which removes the mark."""
    path = _cache_file(output_dir, source_id)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return                                  # no readable entry: nothing is retained, so nothing is pending
    data["reprocess_pending"] = {"code": code, "detail": detail}
    _store_json(output_dir, path, data)


@contextlib.contextmanager
def verified_input(output_dir: Path, source_id: str, path: Path) -> Iterator[Path]:
    """A private copy of ``path``, under the same file name, whose bytes are verified to be the content ``source_id``.

    Everything that reads the document (classification, parsing, asset bytes) reads this copy, so a change of the
    original during processing cannot leak into evidence recorded under ``source_id``. The original is only read."""
    root = Path(output_dir) / STAGING_DIR
    area = root / source_id[:16]                                  # deterministic: error texts stay the same every run
    shutil.rmtree(area, ignore_errors=True)
    try:
        area.mkdir(parents=True)
        staged = area / Path(path).name
        digest = hashlib.sha256()
        try:
            source = open(path, "rb")
        except FileNotFoundError as exc:
            raise ExtractionError("SOURCE_CHANGED", "the file disappeared after it was discovered") from exc
        with source, open(staged, "wb") as copy:
            while chunk := source.read(hashing.CHUNK):
                digest.update(chunk)
                copy.write(chunk)
        if digest.hexdigest() != source_id:
            raise ExtractionError("SOURCE_CHANGED", "the file no longer holds the content that was discovered; nothing "
                                                    "was extracted from it")
        yield staged
    finally:
        shutil.rmtree(area, ignore_errors=True)
        with contextlib.suppress(OSError):
            root.rmdir()                                          # only when empty


def _holds_extraction(output_dir: Path, source_id: str) -> bool:
    try:
        return bool(json.loads(_cache_file(output_dir, source_id).read_text(encoding="utf-8")).get("extraction"))
    except (OSError, ValueError, AttributeError):
        return False


def _lost(doc_type: str) -> ExtractionError:
    return ExtractionError("EXTRACTION_LOST", f"now classified as {doc_type}, which has no extractor, although this "
                                              "content was extracted before; the earlier extraction is not replaced")


def extract_source(output_dir: Path, source_id: str, path: Path) -> Entry:
    """Classify and extract one available file. Raises ExtractionError or other exceptions on failure."""
    with verified_input(output_dir, source_id, path) as staged:
        c = classify(staged)
        spec = EXTRACTORS.get(c.doc_type)
        if spec is None:
            entry = Entry(c.doc_type, c.vendor, None, None)
        else:
            version, fn = spec
            ex, parsed = fn(staged, c)
            if parsed is not None and ex.waveform is not None:
                ex.waveform["path"] = waveforms.store_waveform(
                    output_dir, parsed.columns, parsed.samples, ex.waveform["fingerprint"])
            if ex.assets:
                ooxml.store_assets(output_dir, staged, ex)   # original bytes -> content-addressed storage, before cache
            entry = Entry(c.doc_type, c.vendor, version, ex)
    if entry.extraction is None and _holds_extraction(output_dir, source_id):
        raise _lost(entry.doc_type)                  # M5-05: never replace an extraction with a registered-only entry
    _write_cache(output_dir, source_id, entry)
    return entry


def _same_interpretation(old: Entry, new: Entry) -> bool:
    """True when two extractions state exactly the same facts (the extractor version label is not a fact)."""
    def facts(e: Entry) -> Any:
        if e.extraction is None:
            return (e.doc_type, e.vendor, None)
        j = e.extraction.to_json()
        j.pop("extractor", None)
        return (e.doc_type, e.vendor, j)
    return _canonical(facts(old)) == _canonical(facts(new))


def run_extraction(output_dir: Path, source_ids: list[str], available: dict[str, Any],
                   force: frozenset[str] | set[str] = frozenset(), *,
                   previous: dict[str, dict[str, Any]] | None = None, checks: FileChecks | None = None
                   ) -> tuple[dict[str, Entry], list[Failure], dict[str, Any]]:
    """Return ({source_id: Entry}, failures, stats) for all sources with a cache entry or an available file.

    ``available``: source id -> the path, or paths, at which its content was discovered.
    ``force``: source ids whose stored extraction must be redone although it is valid (controlled reprocessing). A
    previous intact extraction is NEVER dropped because a reprocessing attempt failed: it stays in ``entries`` (its older
    interpretation is retained), the failure is reported and the reprocessing stays pending.
    ``previous``: the published ``source_registry`` rows by source id; it tells never-processed content from content
    whose stored extraction has disappeared. The caller must refuse to publish if a previously parsed source has no
    entry here. ``stats["changed_paths"]`` lists files that no longer hold the content discovery identified; the caller
    must treat them as deferred."""
    previous = previous or {}
    checks = checks or FileChecks(output_dir)
    waveforms.cleanup_tmp(output_dir)
    asset_store.cleanup_tmp(output_dir)
    shutil.rmtree(Path(output_dir) / STAGING_DIR, ignore_errors=True)
    entries: dict[str, Entry] = {}
    failures: list[Failure] = []
    stats: dict[str, Any] = {"extracted_new": 0, "from_cache": 0, "unavailable_unextracted": 0, "reprocessed": 0,
                             "reprocessed_identical": 0, "reprocessed_changed": 0, "reprocessed_changed_ids": [],
                             "retained_outdated_unavailable": 0, "reprocess_failed_kept_previous": 0,
                             "changed_paths": [], "extraction_seconds": 0.0}
    for sid in sorted(set(force) & set(available)):      # pending BEFORE any attempt: an interrupted run keeps the request
        _mark_pending(output_dir, sid, "REQUESTED", "reprocessing was requested and has not completed")
    # Available sources first: re-reading them repairs stored files that unavailable sources share with them.
    for sid in sorted(source_ids, key=lambda s: (s not in available, s)):
        established = (previous.get(sid) or {}).get("parse_status")
        st = cache_status(output_dir, sid, checks, established)
        paths = available.get(sid) or []
        paths = [Path(paths)] if isinstance(paths, (str, Path)) else [Path(p) for p in paths]
        if st.state == "valid" and sid not in force and not st.pending:
            entries[sid] = st.entry
            stats["from_cache"] += 1
            continue
        if not paths:                                            # the source file is not available now
            if st.state in ("valid", "stale"):
                entries[sid] = st.entry
                if st.state == "stale":
                    stats["retained_outdated_unavailable"] += 1
                else:
                    stats["from_cache"] += 1
            elif established == "registered_only":               # nothing was ever read from it: nothing can be lost
                entries[sid] = Entry(previous[sid]["doc_type"], None, None, None)
                stats["from_cache"] += 1
            elif st.state == "invalid":
                stats["cache_unusable_source_unavailable"] = stats.get("cache_unusable_source_unavailable", 0) + 1
                failures.append(Failure(sid, "STORED_FILE_INVALID",
                                        "a stored waveform/asset file is missing or corrupt and the source file is unavailable"))
                stats["unavailable_unextracted"] += 1
            else:
                stats["unavailable_unextracted"] += 1            # never extracted and unavailable: nothing to do yet
            continue
        t0 = time.monotonic()
        new, error, path = None, None, paths[0]
        for path in paths:                                       # another copy may still hold the discovered content
            try:
                new, error = extract_source(output_dir, sid, path), None
                if new.extraction is None and established == "parsed":      # nothing stored, but it was parsed
                    _cache_file(output_dir, sid).unlink(missing_ok=True)     # the empty entry just written
                    doc_type, new = new.doc_type, None
                    raise _lost(doc_type)
            except Exception as exc:  # noqa: BLE001 - unreadable/unsupported content must not stop the run
                if isinstance(exc, (MemoryError, fsretry.PublicationError)):
                    raise                                        # a publication failure is not a document problem
                error = exc
                if isinstance(exc, ExtractionError) and exc.code == "SOURCE_CHANGED":
                    stats["changed_paths"].append(str(path))
                    continue
            break
        stats["extraction_seconds"] += time.monotonic() - t0
        if new is not None:
            entries[sid] = new
            if st.entry is not None:                             # an earlier extraction existed: reprocessing
                stats["reprocessed"] += 1
                if _same_interpretation(st.entry, new):
                    stats["reprocessed_identical"] += 1
                else:
                    stats["reprocessed_changed"] += 1
                    stats["reprocessed_changed_ids"].append(sid)
            elif st.state == "invalid" or established in ("parsed", "registered_only"):
                stats["reprocessed"] += 1                        # damaged or lost entry replaced from the source
            else:
                stats["extracted_new"] += 1
            log.info("Extracted %s as %s", path.name, new.doc_type)
            continue
        if isinstance(error, ExtractionError):
            code, detail = error.code, error.detail
        else:
            staged_at = str(Path(output_dir) / STAGING_DIR / sid[:16]) + os.sep
            code, detail = "PARSE_ERROR", f"{type(error).__name__}: {str(error).replace(staged_at, '')[:200]}"
        log.warning("Extraction failed for %s: %s: %s", path.name, code, detail)
        if st.entry is not None and st.state in ("valid", "stale"):
            entries[sid] = st.entry                              # keep the previous intact interpretation
            _mark_pending(output_dir, sid, code, detail)
            stats["reprocess_failed_kept_previous"] += 1
            code, detail = "REPROCESS_FAILED", (f"{code}: {detail}; the earlier interpretation is retained and the "
                                                "reprocessing is pending")
        failures.append(Failure(sid, code, detail))
    stats["extraction_seconds"] = round(stats["extraction_seconds"], 4)
    return entries, failures, stats
