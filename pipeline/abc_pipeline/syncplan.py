"""Incremental change detection and the extraction plan (M5). Pure planning: nothing here writes anything.

Two grains are kept apart everywhere in the report:

* **source occurrence** = one file at one path in one event folder (``source_paths`` row; what discovery sees);
* **source content** = one distinct SHA-256 (``source_registry`` row; what extraction and evidence are keyed by).

Identical content in two occurrences is ONE source content and two occurrences. It is never taken as proof that the two
files are one physical recording (that is the identity layer, M4D); occurrences and their provenance are preserved.

Occurrence classification (against the previously published ``source_paths`` / ``source_registry``)
* ``unchanged``  - the same path with the same content was present before.
* ``restored``   - the same path and content were registered earlier but marked missing; now present again.
* ``modified``   - a path that held other content before (the old row is kept as ``superseded``).
* ``renamed``    - new path, known content, in the same folder as a previously present path of that content that is
                   no longer observed (one-to-one, deterministic).
* ``relocated``  - the same, but the vanished path was in another folder or event.
* ``duplicate``  - new path whose content is already present at another observed path (or occurs several times in
                   this scan); the first occurrence in path order is the ``new`` one.
* ``new``        - content never registered before.
Previously present paths that are neither observed nor deferred are ``missing``; they are only ever MARKED, never
deleted, and their extracted evidence stays in the dataset.

Content identity is always the SHA-256 computed from the file bytes during discovery. Paths, sizes and modification
times are never used to decide that content is unchanged.

Source (content) disposition
* ``reuse``                - a valid stored extraction exists (source identity, classifier, extractor version, extraction
                             profile and stored-result integrity all verified).
* ``extract``              - never extracted.
* ``reprocess``            - stored extraction unusable or explicitly selected; the reasons are listed.
* ``retry_failed``         - failed on a previous attempt (failures are never cached).
* ``retained``             - source currently unavailable: its stored evidence is kept (never deleted).
* ``blocked``              - previously established evidence cannot be read and the source is unavailable: a real run
                             refuses to publish until the source or the stored file is restored.
"""

from __future__ import annotations

import posixpath
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from . import extract
from .discovery import ScanResult
from .filechecks import FileChecks

MIN_PREFIX = 8


class SelectionError(ValueError):
    """A reprocessing selection that cannot be resolved (actionable message)."""


@dataclass(frozen=True)
class Selection:
    """Explicit controlled-reprocessing scope. Empty = reprocess only what is stale, failed or new."""
    sources: tuple[str, ...] = ()        # SHA-256 prefixes (>= 8 hex characters)
    doc_types: tuple[str, ...] = ()
    everything: bool = False

    @property
    def active(self) -> bool:
        return bool(self.sources or self.doc_types or self.everything)


def resolve_selection(sel: Selection, registry: list[dict[str, Any]]) -> set[str]:
    """Source ids selected for reprocessing (validated against the registry)."""
    ids = {r["source_id"] for r in registry}
    out: set[str] = set()
    if sel.everything:
        out |= ids
    for prefix in sel.sources:
        p = prefix.strip().lower()
        if len(p) < MIN_PREFIX or any(c not in "0123456789abcdef" for c in p):
            raise SelectionError(f"--reprocess source:{prefix!r}: give at least {MIN_PREFIX} hexadecimal characters "
                                 "of the source SHA-256 (see `status` or the ingestion report)")
        hits = sorted(i for i in ids if i.startswith(p))
        if not hits:
            raise SelectionError(f"--reprocess source:{prefix}: no registered source starts with that prefix")
        if len(hits) > 1:
            raise SelectionError(f"--reprocess source:{prefix}: the prefix is ambiguous ({len(hits)} sources); "
                                 "give more characters")
        out.add(hits[0])
    for dt_ in sel.doc_types:
        hits = {r["source_id"] for r in registry if r.get("doc_type") == dt_}
        if not hits and dt_ not in {r.get("doc_type") for r in registry}:
            known = sorted({str(r.get("doc_type")) for r in registry if r.get("doc_type")})
            raise SelectionError(f"--reprocess doc-type:{dt_}: no registered source has that document type "
                                 f"(registered: {', '.join(known) or 'none'})")
        out |= hits
    return out


@dataclass
class Occurrence:
    event_id: str
    relative_path: str
    source_id: str
    change: str                     # unchanged | restored | modified | renamed | relocated | duplicate | new
    moved_from: str | None = None   # for renamed / relocated: the vanished path
    previous_source_id: str | None = None   # for modified


@dataclass
class SourceAction:
    source_id: str
    action: str                     # reuse|extract|reprocess|retry_failed|retained|pending_unavailable|blocked
    reasons: list[str] = field(default_factory=list)
    doc_type: str | None = None
    available: bool = True


@dataclass
class Plan:
    occurrences: list[Occurrence] = field(default_factory=list)
    missing: list[tuple[str, str, str]] = field(default_factory=list)        # (event_id, path, source_id)
    deferred: list[tuple[str, str, str]] = field(default_factory=list)       # (event_id, path, code)
    ignored: int = 0
    events_awaiting_ready: int = 0
    events_collision: int = 0
    sources: dict[str, SourceAction] = field(default_factory=dict)
    forced: set[str] = field(default_factory=set)
    warnings: list[str] = field(default_factory=list)

    # ---- counts (each states its grain) -------------------------------------------------------------------------
    def occurrence_counts(self) -> dict[str, int]:
        c = Counter(o.change for o in self.occurrences)
        return {k: c.get(k, 0) for k in ("new", "unchanged", "restored", "modified", "renamed", "relocated",
                                         "duplicate")} | {"missing": len(self.missing), "deferred": len(self.deferred)}

    def source_counts(self) -> dict[str, int]:
        c = Counter(a.action for a in self.sources.values())
        return {k: c.get(k, 0) for k in ("reuse", "extract", "reprocess", "retry_failed", "retained",
                                         "pending_unavailable", "blocked")}

    @property
    def to_process(self) -> list[str]:
        return sorted(s for s, a in self.sources.items() if a.action in ("extract", "reprocess", "retry_failed"))

    def reprocess_reasons(self) -> dict[str, int]:
        c: Counter[str] = Counter()
        for a in self.sources.values():
            if a.action == "reprocess":
                c.update(a.reasons or ["unspecified"])
        return dict(sorted(c.items()))

    @property
    def has_scientific_change(self) -> bool:
        occ = self.occurrence_counts()
        return bool(occ["new"] or occ["modified"] or occ["restored"] or occ["missing"] or self.to_process)


def _parent(path: str) -> str:
    return posixpath.dirname(path)


def build_plan(prior: dict[str, list[dict[str, Any]]] | None, scan: ScanResult, output_dir: Path,
               selection: Selection = Selection(), checks: FileChecks | None = None) -> Plan:
    """Classify the scan against the published state and decide what each source content needs."""
    prior = prior or {}
    registry = {r["source_id"]: r for r in prior.get("source_registry", [])}
    prior_paths = prior.get("source_paths", [])
    plan = Plan()
    plan.forced = resolve_selection(selection, list(registry.values())) if selection.active else set()

    # ---- observed files ----------------------------------------------------------------------------------------
    observed: list[tuple[str, str, str]] = []          # (event, path, sid) in deterministic order
    for ev in sorted(scan.events, key=lambda e: e.event_id or ""):
        if ev.status == "awaiting_ready":
            plan.events_awaiting_ready += 1
        elif ev.status == "id_collision":
            plan.events_collision += 1
        for f in sorted(ev.files, key=lambda f: f.relative_path):
            if f.status == "ok":
                observed.append((ev.event_id, f.relative_path, f.sha256))
            elif f.status == "deferred":
                plan.deferred.append((ev.event_id, f.relative_path, f.code or "UNKNOWN"))
            else:
                plan.ignored += 1
    observed_keys = {(p, s) for _e, p, s in observed}
    observed_paths = {p for _e, p, _s in observed}
    deferred_paths = {p for _e, p, _c in plan.deferred}
    awaiting = {e.event_id for e in scan.events if e.status == "awaiting_ready"}

    known: dict[tuple[str, str], dict[str, Any]] = {(r["relative_path"], r["source_id"]): r for r in prior_paths}
    present_known = {k: r for k, r in known.items() if r["path_status"] == "present"}
    held_by_path: dict[str, set[str]] = defaultdict(set)         # path -> contents it held (any status)
    for (p, s) in known:
        held_by_path[p].add(s)

    # paths that held content before and no longer do (candidates for rename / relocation)
    vanished: dict[str, list[tuple[str, str, str]]] = defaultdict(list)      # sid -> [(event, path, status)]
    for (p, s), r in sorted(present_known.items()):
        if (p, s) in observed_keys or p in deferred_paths or r["event_id"] in awaiting:
            continue
        if p in observed_paths:                      # the path now holds other content: modified, not vanished
            continue
        vanished[s].append((r["event_id"], p, r["path_status"]))

    first_seen_new: set[str] = set()
    consumed: set[tuple[str, str]] = set()
    observed_by_sid: dict[str, list[str]] = defaultdict(list)
    for _e, p, s in observed:
        observed_by_sid[s].append(p)

    for event_id, path, sid in observed:
        key = (path, sid)
        if key in present_known:
            plan.occurrences.append(Occurrence(event_id, path, sid, "unchanged"))
        elif key in known:
            plan.occurrences.append(Occurrence(event_id, path, sid, "restored"))
        elif path in held_by_path:
            others = sorted(held_by_path[path] - {sid})
            plan.occurrences.append(Occurrence(event_id, path, sid, "modified",
                                               previous_source_id=others[0] if others else None))
        elif sid in registry:
            moved = next((v for v in vanished.get(sid, []) if (v[1], sid) not in consumed), None)
            if moved is not None:
                consumed.add((moved[1], sid))
                kind = "renamed" if _parent(moved[1]) == _parent(path) else "relocated"
                plan.occurrences.append(Occurrence(event_id, path, sid, kind, moved_from=moved[1]))
            else:
                plan.occurrences.append(Occurrence(event_id, path, sid, "duplicate"))
        elif sid in first_seen_new:
            plan.occurrences.append(Occurrence(event_id, path, sid, "duplicate"))
        else:
            first_seen_new.add(sid)
            plan.occurrences.append(Occurrence(event_id, path, sid, "new"))

    # previously present, not observed, not deferred, not moved: missing (marked, never deleted)
    for (p, s), r in sorted(present_known.items()):
        if (p, s) in observed_keys or p in deferred_paths or r["event_id"] in awaiting or (p, s) in consumed:
            continue
        if p in observed_paths:                    # modified in place: superseded, not missing
            continue
        plan.missing.append((r["event_id"], p, s))

    # ---- per-content disposition --------------------------------------------------------------------------------
    checks = checks or FileChecks(output_dir)
    available = {s for _e, _p, s in observed}
    failed_before = {r["source_id"] for r in registry.values() if r.get("parse_status") == "parse_failed"}
    for sid in sorted(available | set(registry)):
        row = registry.get(sid)
        doc_type = row.get("doc_type") if row else None
        established = row.get("parse_status") if row else None
        st = extract.cache_status(output_dir, sid, checks, established)
        doc_type = doc_type or (st.entry.doc_type if st.entry else None)
        is_avail = sid in available
        act = SourceAction(sid, "reuse", [], doc_type, is_avail)
        pending = [f"reprocessing is pending: an earlier attempt has not succeeded ({st.pending['code']})"] \
            if st.pending else []
        if not is_avail:
            if st.state in ("valid", "stale"):
                act.action = "retained"
                act.reasons = ["source unavailable; stored evidence kept"] + pending + (
                    [f"stored extraction is outdated: {'; '.join(st.reasons)}"] if st.state == "stale" else [])
                if pending:
                    plan.warnings.append(f"source {sid[:12]} is unavailable and its {pending[0]}")
            elif established == "registered_only":
                act.action = "retained"
                act.reasons = ["source unavailable; registered only, nothing was ever read from it"]
            elif established == "parsed" or st.state == "invalid":
                act.action = "blocked"
                act.reasons = ["previously established evidence cannot be read (stored extraction or file missing or "
                               "damaged) and the source is unavailable"]
                plan.warnings.append(f"source {sid[:12]}: publication would be refused until the source or the stored "
                                     "file is restored")
            else:
                act.action = "pending_unavailable"
                act.reasons = ["never extracted and currently unavailable"]
        elif sid in plan.forced:
            act.action, act.reasons = "reprocess", ["explicitly requested"]
        elif pending:
            act.action, act.reasons = "reprocess", pending
        elif st.state == "valid":
            act.action = "reuse"
        elif st.state in ("stale", "invalid"):
            act.action, act.reasons = "reprocess", list(st.reasons)
        elif established in ("parsed", "registered_only"):
            act.action, act.reasons = "reprocess", ["stored extraction is missing for previously processed content"]
        elif sid in failed_before:
            act.action, act.reasons = "retry_failed", ["failed on a previous attempt"]
        else:
            act.action, act.reasons = "extract", ["not extracted yet"]
        plan.sources[sid] = act
    for sid in sorted(plan.forced - available):
        plan.warnings.append(f"source {sid[:12]} was selected for reprocessing but is not available in the "
                             "discovery location; its stored evidence is unchanged")
    return plan


def distinct_contents(plan: Plan) -> int:
    return len({o.source_id for o in plan.occurrences})
