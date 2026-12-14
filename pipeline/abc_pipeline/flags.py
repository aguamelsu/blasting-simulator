"""Deterministic data-quality flag detectors (Milestone 1: source/identity level).

Detectors are pure functions of the dataset (plus the scan for folder-name
collisions). ``update_flags`` merges detections into the existing flag table:
still-detected flags keep their identity and history, vanished ones become
``auto_cleared``, and manual resolutions are never overwritten.

Flags are advisory: they never change any data value.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict
from typing import Any

from .discovery import ScanResult
from .store import Dataset

Detection = dict[str, Any]


def flag_id(event_id: str | None, code: str, subject: str) -> str:
    return hashlib.sha1(f"{event_id or ''}|{code}|{subject}".encode("utf-8")).hexdigest()


def _d(event_id: str | None, severity: str, code: str, subject: str, message: str) -> Detection:
    return {"flag_id": flag_id(event_id, code, subject), "event_id": event_id, "severity": severity,
            "code": code, "subject": subject, "message": message}


def detect(tables: Dataset, scan: ScanResult | None = None) -> list[Detection]:
    out: list[Detection] = []
    events = {e["event_id"]: e for e in tables["events"]}
    paths = tables["source_paths"]

    present_by_event: dict[str, list[dict]] = defaultdict(list)
    present_by_source_event: dict[tuple[str, str], list[str]] = defaultdict(list)
    versions_by_path: dict[str, set[str]] = defaultdict(set)
    for p in paths:
        versions_by_path[p["relative_path"]].add(p["source_id"])
        if p["path_status"] == "present":
            present_by_event[p["event_id"]].append(p)
            present_by_source_event[(p["event_id"], p["source_id"])].append(p["relative_path"])

    for event_id, ev in events.items():
        if ev["raw_folder_status"] == "missing":
            out.append(_d(event_id, "warning", "EVENT_FOLDER_MISSING", event_id,
                          "Event folder is no longer visible in the raw directory; "
                          "processed records are preserved."))
        elif not present_by_event.get(event_id):
            out.append(_d(event_id, "warning", "EVENT_FOLDER_HAS_NO_DOCUMENTS", event_id,
                          "Event folder contains no registered documents."))

    for p in paths:
        if p["path_status"] == "missing" and (p["event_id"] is None
                                              or events[p["event_id"]]["raw_folder_status"] == "present"):
            out.append(_d(p["event_id"], "warning", "SOURCE_PATH_MISSING", p["relative_path"],
                          f"Previously registered file is no longer present: {p['relative_path']} "
                          "(record preserved; may have been renamed or moved)."))
    for rel, sids in versions_by_path.items():
        if len(sids) > 1:
            event_id = next(p["event_id"] for p in paths if p["relative_path"] == rel)
            out.append(_d(event_id, "warning", "SOURCE_CONTENT_CHANGED", rel,
                          f"File content at {rel} changed between runs; earlier version retained as superseded."))

    for (event_id, sid), rels in present_by_source_event.items():
        if len(rels) > 1:
            code = "DUPLICATE_SOURCE_WITHIN_EVENT" if event_id is not None else "DUPLICATE_HISTORICAL_SOURCE"
            out.append(_d(event_id, "info", code, sid,
                          "Identical file content present at several paths: " + "; ".join(sorted(rels))))

    events_by_source: dict[str, set[str]] = defaultdict(set)
    for a in tables["source_event_associations"]:
        events_by_source[a["source_id"]].add(a["event_id"])
    for sid, evs in events_by_source.items():
        if len(evs) > 1:
            for event_id in sorted(evs):
                out.append(_d(event_id, "warning", "SOURCE_SHARED_ACROSS_EVENTS", sid,
                              "Identical file content is associated with several events ("
                              + ", ".join(sorted(evs)) + "); verify the association manually."))

    by_fold: dict[str, list[str]] = defaultdict(list)
    for event_id in events:
        by_fold[event_id.casefold()].append(event_id)
    for ids in by_fold.values():
        if len(ids) > 1:
            for event_id in ids:
                out.append(_d(event_id, "warning", "EVENT_ID_CASE_COLLISION", event_id.casefold(),
                              "Event ids differ only by letter case (" + ", ".join(sorted(ids))
                              + "); they are kept separate - verify they are different events."))

    if scan is not None:
        for ev in scan.events:
            if ev.status == "id_collision":
                out.append(_d(None, "error", "EVENT_ID_COLLISION", ev.event_id,
                              f"Several folders normalise to the event_id {ev.event_id!r}; none was ingested."))
    return out


def update_flags(existing: list[dict[str, Any]], detections: list[Detection], run_id: str) -> list[dict[str, Any]]:
    """Merge fresh detections into the stored flags (history-preserving)."""
    current = {r["flag_id"]: dict(r) for r in existing}
    detected = {d["flag_id"]: d for d in detections}
    for fid, d in detected.items():
        row = current.get(fid)
        if row is None:
            current[fid] = {**d, "status": "open", "first_run_id": run_id,
                            "cleared_run_id": None, "resolution_note": None}
        else:
            row.update(severity=d["severity"], message=d["message"])
            if row["status"] == "auto_cleared":
                row.update(status="open", cleared_run_id=None)
    for fid, row in current.items():
        if fid not in detected and row["status"] == "open":
            row.update(status="auto_cleared", cleared_run_id=run_id)
    return list(current.values())
