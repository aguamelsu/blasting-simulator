"""Merge a raw-directory scan into the previously published dataset.

Pure functions (no I/O): ``apply_scan(prior, scan, run_id, now) -> (tables, stats)``.

Invariants
* Nothing is ever deleted. Vanished files become ``missing``; changed files
  leave their old row as ``superseded``.
* Rows already in the dataset keep their ``first_run_id`` / ``first_seen_utc``,
  so re-running on unchanged input reproduces identical tables.
* A deferred (partially synced / unreadable) file never causes its previous
  record to be marked missing - its state is simply "not observed".
* The same file content in several paths/events yields ONE source row and
  several path/association rows.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any

from .discovery import ScanResult
from .schemas import empty_dataset
from .store import Dataset

AWAITING = "AWAITING_READY_MARKER"


@dataclass
class MergeStats:
    events_total: int = 0
    events_new: int = 0
    events_awaiting_ready: int = 0
    events_missing: int = 0
    files_seen_ok: int = 0
    sources_new: int = 0
    paths_new: int = 0
    paths_missing: int = 0
    paths_superseded: int = 0
    deferred_files: int = 0
    ignored_files: int = 0
    failures_open: int = 0
    failures_resolved: int = 0
    deferred_detail: list[tuple[str, str, str]] = field(default_factory=list)  # (event, path, code)


def apply_extraction(tables: Dataset, scan: ScanResult, entries: dict, failures: list, run_id: str) -> None:
    """Record extraction outcomes: source_registry status columns and 'parse' failures (in place).

    Failures are retried on every run; a parse failure row is resolved when the path is read
    successfully again. Failures of paths that are not observable this run are left untouched.
    """
    failed = {f.source_id: f for f in failures}
    for row in tables["source_registry"]:
        sid = row["source_id"]
        if sid in entries:
            e = entries[sid]
            row.update(doc_type=e.doc_type, parse_status=e.status, parser_version=e.extractor)
        elif sid in failed:
            row["parse_status"] = "parse_failed"

    observed = [(ev.event_id, f) for ev in scan.scanned() for f in ev.files if f.status == "ok"]
    existing = {(r["event_id"], r["relative_path"], r["stage"]): r for r in tables["ingestion_failures"]}
    current: set[tuple[str, str, str]] = set()
    for event_id, f in observed:
        if f.sha256 in failed:
            key = (event_id, f.relative_path, "parse")
            current.add(key)
            fl = failed[f.sha256]
            row = existing.get(key)
            if row is None:
                tables["ingestion_failures"].append({
                    "event_id": event_id, "relative_path": f.relative_path, "stage": "parse", "code": fl.code,
                    "detail": fl.detail, "status": "open", "first_run_id": run_id, "resolved_run_id": None})
            else:
                row.update(code=fl.code, detail=fl.detail, status="open", resolved_run_id=None)
        elif f.sha256 in entries:
            row = existing.get((event_id, f.relative_path, "parse"))
            if row is not None and row["status"] == "open":
                row.update(status="resolved", resolved_run_id=run_id)


def _new_event(event_id: str, ready: bool, run_id: str) -> dict[str, Any]:
    return {
        "event_id": event_id, "event_id_origin": "user_assigned_folder_name",
        "raw_folder_status": "present", "ready_marker_present": ready,
        "review_status": "unreviewed", "first_run_id": run_id,
    }


def apply_scan(prior: Dataset | None, scan: ScanResult, run_id: str, now: dt.datetime) -> tuple[Dataset, MergeStats]:
    prior = prior or empty_dataset()
    stats = MergeStats()
    events = {r["event_id"]: dict(r) for r in prior["events"]}
    sources = {r["source_id"]: dict(r) for r in prior["source_registry"]}
    paths = {(r["relative_path"], r["source_id"]): dict(r) for r in prior["source_paths"]}
    assocs = {(r["event_id"], r["source_id"]): dict(r) for r in prior["source_event_associations"]}
    failures = {(r["event_id"], r["relative_path"], r["stage"]): dict(r) for r in prior["ingestion_failures"]}

    on_disk = scan.event_ids_on_disk
    observed_ok: set[tuple[str, str]] = set()
    unobserved_paths: set[str] = set()  # paths deferred this run: leave their state untouched
    current_failures: dict[tuple[str, str, str], tuple[str, str]] = {}

    for ev in scan.events:
        if ev.status == "id_collision":
            # Ambiguous folder name: never merge. No event row is touched; flags.py reports it.
            continue
        if ev.event_id is not None:                  # historical sources belong to no event
            row = events.get(ev.event_id)
            if row is None:
                row = events[ev.event_id] = _new_event(ev.event_id, ev.ready_marker_present, run_id)
                stats.events_new += 1
            row["raw_folder_status"] = "present"
            row["ready_marker_present"] = ev.ready_marker_present
        if ev.status == "awaiting_ready":
            stats.events_awaiting_ready += 1
            current_failures[(ev.event_id, ev.folder_name, "discovery")] = (
                AWAITING, "Event folder has no READY marker yet; contents not ingested")
            # Do not touch any previously registered path of this event.
            for key, prow in paths.items():
                if prow["event_id"] == ev.event_id:
                    unobserved_paths.add(prow["relative_path"])
            continue

        for f in ev.files:
            if f.status == "ignored":
                stats.ignored_files += 1
            elif f.status == "deferred":
                stats.deferred_files += 1
                unobserved_paths.add(f.relative_path)
                current_failures[(ev.event_id, f.relative_path, f.stage or "discovery")] = (
                    f.code or "UNKNOWN", f"File not ingested yet: {f.code}")
                stats.deferred_detail.append((ev.event_id, f.relative_path, f.code or ""))
            else:
                stats.files_seen_ok += 1
                sid = f.sha256
                if sid not in sources:
                    name = f.relative_path.rsplit("/", 1)[-1]
                    ext = "." + name.rsplit(".", 1)[-1].lower() if "." in name else None
                    sources[sid] = {
                        "source_id": sid, "size_bytes": f.size_bytes, "file_extension": ext,
                        "first_file_name": name, "doc_type": None, "parse_status": "registered",
                        "first_run_id": run_id, "first_seen_utc": now,
                    }
                    stats.sources_new += 1
                key = (f.relative_path, sid)
                observed_ok.add(key)
                if key not in paths:
                    paths[key] = {
                        "relative_path": f.relative_path, "source_id": sid, "event_id": ev.event_id,
                        "file_name": f.relative_path.rsplit("/", 1)[-1],
                        "path_status": "present", "first_run_id": run_id,
                    }
                    stats.paths_new += 1
                else:
                    paths[key]["path_status"] = "present"
                akey = (ev.event_id, sid)
                if ev.event_id is not None and akey not in assocs:
                    assocs[akey] = {
                        "event_id": ev.event_id, "source_id": sid,
                        "association_basis": "user_assigned_folder",
                        "corroboration_status": "not_assessed", "corroboration_evidence": None,
                        "first_run_id": run_id,
                    }

    # Paths whose content changed: older rows of the same path are superseded.
    current_by_path: dict[str, set[str]] = {}
    for rel, sid in observed_ok:
        current_by_path.setdefault(rel, set()).add(sid)
    for (rel, sid), prow in paths.items():
        if rel in current_by_path and sid not in current_by_path[rel] and prow["path_status"] != "superseded":
            prow["path_status"] = "superseded"
            stats.paths_superseded += 1

    # Vanished files / folders -> missing (kept, never deleted).
    for event_id, erow in events.items():
        folder_gone = event_id not in on_disk
        if folder_gone and erow["raw_folder_status"] != "missing":
            erow["raw_folder_status"] = "missing"
        if folder_gone:
            stats.events_missing += 1
    scanned_ids = {e.event_id for e in scan.scanned()}
    for (rel, sid), prow in paths.items():
        if prow["path_status"] != "present" or (rel, sid) in observed_ok or rel in unobserved_paths:
            continue
        if prow["event_id"] in scanned_ids or prow["event_id"] not in on_disk:
            prow["path_status"] = "missing"
            stats.paths_missing += 1

    # Failures: open the current ones, resolve the ones that no longer occur.
    for key, (code, detail) in current_failures.items():
        event_id, rel, stage = key
        existing = failures.get(key)
        if existing is None:
            failures[key] = {"event_id": event_id, "relative_path": rel, "stage": stage, "code": code,
                             "detail": detail, "status": "open", "first_run_id": run_id,
                             "resolved_run_id": None}
        else:
            existing.update(code=code, detail=detail, status="open", resolved_run_id=None)
    for key, frow in failures.items():
        if key not in current_failures and frow["status"] == "open":
            if frow["stage"] in ("discovery", "integrity", "read"):
                frow["status"] = "resolved"
                frow["resolved_run_id"] = run_id
                stats.failures_resolved += 1
    stats.failures_open = sum(1 for r in failures.values() if r["status"] == "open")

    stats.events_total = len(events)
    # Tables owned by later milestones (and review_flags, rebuilt by flags.py) pass through untouched.
    tables: Dataset = {name: list(rows) for name, rows in prior.items()}
    tables.update({
        "events": list(events.values()), "source_registry": list(sources.values()),
        "source_paths": list(paths.values()), "source_event_associations": list(assocs.values()),
        "ingestion_failures": list(failures.values()),
    })
    return tables, stats
