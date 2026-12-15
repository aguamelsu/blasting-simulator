"""Operational ingestion into a DEVELOPMENT database (M5): preview, incremental ingest, controlled reprocessing, status
and verification. It reuses the existing pipeline - ``scan_raw_root`` (discovery), ``registry.apply_scan`` (source
registry), ``extract`` (cached extraction), ``derive`` (evidence tables), ``devstore.publish`` (reconciliation M4C,
identity M4D, eligibility M4E, governance lifecycle, validation, atomic publication) - and adds only planning, reporting
and safe sequencing.

What is incremental and what is rebuilt
* Incremental: discovery bookkeeping (the registry merges the scan into the previous state; nothing is deleted),
  extraction (a stored extraction is reused when source identity, extractor, dependencies, conventions and stored-result
  integrity are verified), waveform and asset files (content-addressed, written once, verified before reuse).
* Rebuilt deterministically on every ingestion that changes evidence: derived evidence tables (deployments, measurements,
  reconciliation, assertions), the M4C/M4D/M4E tables, and the governance lifecycle evaluation. They are pure functions
  of the evidence and the ledger, so a rebuild is both simpler and safer than a fine-grained update.

Sequence of a real ingestion (one writer; the commit point is the pointer swap of ``devstore.publish``)
lock -> remove interrupted leftovers -> load the published state (verified) -> discover -> plan -> extract -> derive ->
validate references -> publish (build all tables, validate the complete snapshot, atomic rename, atomic pointer) -> report.
A failure at any step leaves the previous snapshot current; running the same command again is safe because every write
before the commit point is idempotent and content-addressed.

A dry run reads the published state and the raw directory and writes nothing (no lock, no log, no cache, no snapshot).
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from . import __version__, devstore, extract, fsretry, schema_history as sh, store, syncplan, waveforms
from .config import Config
from .discovery import ScanResult, scan_raw_root
from .eligibility.tables import INPUT_TABLE_NAMES as M4E_INPUT
from .release import M7_INPUT_TABLE_NAMES, PRODUCTION_SCHEMA_ID
from .equivalence import table_changes
from .filechecks import FileChecks, snapshot_references
from .governance import GovernanceStore
from .ingest import IngestError, build_dataset, check_scan_is_plausible, require_raw_dir
from .logging_setup import setup_logging
from .runlog import RunLock, append_run, new_run_id
from .schemas import empty_dataset

log = logging.getLogger("abc_pipeline.devingest")

EVIDENCE_TABLES = ("source_registry", "source_paths", "field_assertions", "deployments", "deployment_measurements",
                   "waveform_registry", "measurement_reconciliation", "engineering_assets")


# --------------------------------------------------------------------------- #
# Report
# --------------------------------------------------------------------------- #
@dataclass
class IngestReport:
    mode: str                                   # dry-run | ingest
    run_id: str
    database: str                               # the development (or inspected production) database directory
    occurrences: dict[str, int] = field(default_factory=dict)      # grain: source occurrence (file path)
    occurrences_discovered: int = 0
    distinct_contents: int = 0                  # grain: source content (distinct SHA-256) among discovered files
    ignored_files: int = 0
    events_awaiting_ready: int = 0
    source_plan: dict[str, int] = field(default_factory=dict)      # grain: source content, what the plan requires
    reprocess_reasons: dict[str, int] = field(default_factory=dict)
    execution: dict[str, Any] = field(default_factory=dict)        # grain: source content, what was done
    waveforms: dict[str, int] = field(default_factory=dict)
    registry_status: dict[str, int] = field(default_factory=dict)  # grain: source content, in the registry afterwards
    failures: list[dict[str, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    publication: dict[str, Any] = field(default_factory=dict)
    evidence_changes: dict[str, dict[str, int]] = field(default_factory=dict)
    stale_decisions: list[dict[str, Any]] = field(default_factory=list)
    decisions_total: int = 0
    eligibility_changes: dict[str, int] = field(default_factory=dict)
    publication_retries: dict[str, int] = field(default_factory=dict)
    timings: dict[str, float] = field(default_factory=dict)
    elapsed_s: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def lines(self) -> list[str]:
        o, s = self.occurrences, self.source_plan
        out = [f"run_id            : {self.run_id}   mode: {self.mode}   database: {self.database}",
               "-- discovery: SOURCE OCCURRENCES (one per file path) --",
               f"discovered        : {self.occurrences_discovered} occurrences = "
               f"{o.get('new', 0)} new, {o.get('unchanged', 0)} unchanged, {o.get('modified', 0)} modified, "
               f"{o.get('renamed', 0)} renamed, {o.get('relocated', 0)} relocated, {o.get('duplicate', 0)} duplicate-content, "
               f"{o.get('restored', 0)} restored",
               f"not observed     : {o.get('missing', 0)} missing (marked, evidence kept), {o.get('deferred', 0)} deferred "
               f"(retried next run), {self.ignored_files} ignored; {self.events_awaiting_ready} event folder(s) awaiting READY",
               "-- SOURCE CONTENTS (distinct SHA-256) --",
               f"distinct contents : {self.distinct_contents} among the discovered occurrences",
               f"extraction plan   : {s.get('reuse', 0)} reuse, {s.get('extract', 0)} extract, {s.get('reprocess', 0)} reprocess, "
               f"{s.get('retry_failed', 0)} retry (failed before), {s.get('retained', 0)} retained (source unavailable), "
               f"{s.get('pending_unavailable', 0)} pending (unavailable)"
               + (f", {s['blocked']} BLOCKED (evidence cannot be read)" if s.get("blocked") else "")]
        if self.reprocess_reasons:
            out.append("reprocess reasons : " + "; ".join(f"{k} x{v}" for k, v in self.reprocess_reasons.items()))
        if self.execution:
            e = self.execution
            out.append(f"extraction done   : {e.get('extracted_new', 0)} extracted, {e.get('from_cache', 0)} reused "
                       f"(extractions avoided), {e.get('reprocessed', 0)} reprocessed "
                       f"({e.get('reprocessed_identical', 0)} identical, {e.get('reprocessed_changed', 0)} changed interpretation), "
                       f"{e.get('retained_outdated_unavailable', 0)} outdated-but-retained (source unavailable), "
                       f"{e.get('parse_failures', 0)} failed")
            out.append(f"waveform files    : {self.waveforms.get('written', 0)} written, {self.waveforms.get('reused', 0)} reused "
                       "(verified), plus those referenced by reused extractions")
        if self.registry_status:
            r = self.registry_status
            out.append(f"registry          : {r.get('parsed', 0)} parsed, {r.get('registered_only', 0)} unsupported "
                       f"(registered only), {r.get('parse_failed', 0)} failed")
        for f in self.failures:
            out.append(f"  failed [{f['code']}] source {f['source'][:12]}: {f['detail']}")
        for w in self.warnings:
            out.append(f"  warning: {w}")
        if self.evidence_changes:
            out.append("evidence changes  : " + "; ".join(
                f"{t} +{c['added']}/-{c['removed']}/~{c['changed']}" for t, c in self.evidence_changes.items()))
        p = self.publication
        if p:
            out.append(f"snapshot          : {p.get('outcome')}" + (f" {p['snapshot_id']}" if p.get("snapshot_id") else "")
                       + (f" (schema {p['schema']})" if p.get("schema") else ""))
        if self.mode != "dry-run":
            out.append(f"decisions         : {len(self.stale_decisions)} became stale of {self.decisions_total}")
            for d in self.stale_decisions:
                out.append(f"  stale {d['entry_id'][:12]} {d['target_kind']} / {d['dimension']}: {d['changes']}")
        if self.eligibility_changes:
            out.append("eligibility       : " + ", ".join(f"{k} {v}" for k, v in self.eligibility_changes.items()))
        if self.publication_retries.get("retries"):
            out.append(f"file publication  : {self.publication_retries['retries']} transient retries "
                       f"({self.publication_retries['exhausted']} exhausted)")
        t = self.timings
        out.append("time (s)          : " + ", ".join(f"{k} {v:.2f}" for k, v in t.items()) + f"; total {self.elapsed_s:.2f}")
        return out


# --------------------------------------------------------------------------- #
# State access
# --------------------------------------------------------------------------- #
def _base_input_names() -> tuple[str, ...]:
    return tuple(sh.definition("3").tables) + tuple(M4E_INPUT) + M7_INPUT_TABLE_NAMES


# a file of this name in a source directory declares its whole content fictional
SYNTHETIC_MARKER = "SYNTHETIC_DATA.txt"


def refuse_synthetic_sources(cfg: Config, database: Path) -> None:
    """A production database never ingests a directory that declares itself fictional."""
    if devstore.database_kind(database) != "production":
        return
    for directory in (cfg.raw_dir, cfg.register_dir):
        found = next(directory.rglob(SYNTHETIC_MARKER), None) if directory is not None else None
        if found is not None:
            raise IngestError(f"{found.parent} is marked synthetic ({SYNTHETIC_MARKER}): it is never ingested into a "
                              "production database. Nothing was changed.")


def load_dev_state(dev_dir: Path) -> tuple[dict[str, list[dict[str, Any]]] | None, dict[str, Any] | None,
                                           dict[str, Any] | None]:
    """(evidence dataset to build on, all tables of the snapshot, pointer) of a development database, fully verified.
    (None, None, None) when nothing was published yet."""
    pointer = devstore.read_pointer(dev_dir)
    if pointer is None:
        return None, None, None
    info = devstore.validate_snapshot(devstore.snapshot_path(dev_dir, pointer["snapshot_id"]),
                                      pointer["snapshot_id"], deep=True)
    full = info["tables"]
    prior = empty_dataset()
    prior.update({n: full[n] for n in _base_input_names() if n in full})
    return prior, full, pointer


def _governance(cfg: Config, injected: GovernanceStore | None) -> GovernanceStore:
    gov = injected or GovernanceStore(cfg.decisions_dir, cfg.governance_dir, witness_dirs=cfg.governance_witness_dirs)
    state = gov.status()["state"]
    if state != "initialized":
        raise IngestError(
            f"Governance is {state} ({cfg.decisions_dir} | {cfg.governance_dir}): a development snapshot embeds the "
            "decision ledger it was evaluated against, so ingestion into a development database needs an initialised "
            "ledger. Use an isolated DEVELOPMENT governance (set decisions_dir / governance_dir, see "
            "docs/INGESTION.md); real governance is never initialised by ingestion. Nothing was changed. "
            "`ingest --dry-run` needs no governance.")
    return gov


def require_register_dir(cfg: Config, prior: dict[str, Any] | None) -> None:
    """Historical evidence is never silently treated as vanished because its directory is not configured or not
    reachable."""
    if cfg.register_dir is not None and cfg.register_dir.is_dir():
        return
    published = bool(prior) and any(p["event_id"] is None and p["path_status"] == "present"
                                    for p in prior["source_paths"])
    if cfg.register_dir is not None:
        raise IngestError(f"The historical register directory is not available: {cfg.register_dir}. Nothing was "
                          "changed.")
    if published:
        raise IngestError("This database holds historical register sources but register_dir is not configured "
                          "(--register-dir / ABC_PIPELINE_REGISTER_DIR). Nothing was changed.")


def check_register_scan_is_plausible(cfg: Config, prior: dict[str, Any] | None, scan: ScanResult) -> None:
    """The register counterpart of the empty-raw-root safeguard: a directory that suddenly holds nothing (wrong or
    unsynchronised folder) does not mark every historical source as missing."""
    had_present = bool(prior) and any(p["event_id"] is None and p["path_status"] == "present"
                                      for p in prior["source_paths"])
    found = any(f.status != "ignored" for e in scan.events if e.event_id is None for f in e.files)
    if had_present and not found and not cfg.allow_empty_root:
        raise IngestError("The historical register directory holds no files but processed historical sources exist. "
                          "Nothing was changed (possible wrong or unsynchronised folder). If the files were really "
                          "removed, rerun with --allow-empty-root.")


def _stale(tables: dict[str, list[dict[str, Any]]] | None) -> dict[str, dict[str, Any]]:
    return {e["entry_id"]: e for e in (tables or {}).get("decision_effects", []) if e["effective_status"] == "stale"}


def _summarise_changes(raw: str | None) -> str:
    if not raw:
        return "evidence changed"
    try:
        d = json.loads(raw)
    except ValueError:
        return "evidence changed"
    return ", ".join(f"{k} {len(v)}" for k, v in d.items() if v) or "evidence changed"


def _eligibility_changes(old: dict[str, Any] | None, new: dict[str, Any]) -> dict[str, int]:
    if not new.get("eligibility_results"):
        return {}
    before = {(r["rule_id"], r["target_key"]): r["status"] for r in (old or {}).get("eligibility_results", [])}
    after = {(r["rule_id"], r["target_key"]): r["status"] for r in new["eligibility_results"]}
    out = {"results": len(after), "status_changed": sum(1 for k in after.keys() & before.keys() if after[k] != before[k]),
           "added": len(after.keys() - before.keys()), "removed": len(before.keys() - after.keys())}
    return out if old is not None else {"results": len(after)}


# --------------------------------------------------------------------------- #
# Operations
# --------------------------------------------------------------------------- #
def run(cfg: Config, *, dev_dir: Path, dry_run: bool = False, selection: syncplan.Selection = syncplan.Selection(),
        now: dt.datetime | None = None, governance_store: GovernanceStore | None = None) -> IngestReport:
    """Preview (``dry_run``) or perform one ingestion into the development database ``dev_dir``."""
    now = now or dt.datetime.now(dt.timezone.utc)
    t_start = time.monotonic()
    rep = IngestReport("dry-run" if dry_run else "ingest", new_run_id(now), str(dev_dir))
    require_raw_dir(cfg)
    dev_dir = Path(dev_dir)
    if dry_run:
        _body(cfg, dev_dir, rep, True, selection, now, None)
    else:
        gov = _governance(cfg, governance_store)           # fail before any write
        if devstore.database_kind(dev_dir) is None:
            devstore.init_dev_database(dev_dir)
        refuse_synthetic_sources(cfg, dev_dir)
        setup_logging(cfg.log_level, dev_dir / "logs")
        record: dict[str, Any] = {"run_id": rep.run_id, "started_utc": now.isoformat(), "pipeline_version": __version__,
                                  "raw_dir": str(cfg.raw_dir), "status": "failed", "mode": "dev-ingest"}
        try:
            with RunLock(dev_dir):
                store._cleanup_tmp(dev_dir)                # leftovers of an interrupted run (the lock proves none is active)
                _body(cfg, dev_dir, rep, False, selection, now, gov)
            record.update(status="ok", snapshot_id=rep.publication.get("snapshot_id"),
                          changed=rep.publication.get("outcome") == "published")
        except BaseException as exc:
            record["error"] = f"{type(exc).__name__}: {exc}"
            log.error("Run %s aborted: %s", rep.run_id, exc)
            raise
        finally:
            record["duration_s"] = round(time.monotonic() - t_start, 3)
            record["counts"] = {"occurrences": rep.occurrences, "source_plan": rep.source_plan}
            try:
                append_run(dev_dir, record)
            except OSError:
                log.exception("Could not write run log")
    rep.elapsed_s = time.monotonic() - t_start
    return rep


def _body(cfg: Config, dev_dir: Path, rep: IngestReport, dry: bool, selection: syncplan.Selection, now: dt.datetime,
          gov: GovernanceStore | None) -> None:
    marker_ok = devstore.database_kind(dev_dir) is not None
    if dry and not marker_ok and dev_dir.exists() and any(dev_dir.iterdir()):
        raise IngestError(f"{dev_dir} exists but is not a development database; nothing was changed.")
    prior, full, _pointer = load_dev_state(dev_dir) if marker_ok else (None, None, None)

    t = time.monotonic()
    require_register_dir(cfg, prior)
    scan = scan_raw_root(cfg, now.timestamp(), include_registers=True)
    rep.timings["discovery"] = time.monotonic() - t
    check_scan_is_plausible(cfg, prior, scan)
    check_register_scan_is_plausible(cfg, prior, scan)
    t = time.monotonic()
    checks = FileChecks(dev_dir)                       # each stored file is verified once per run
    plan = syncplan.build_plan(prior, scan, dev_dir, selection, checks)
    rep.timings["planning"] = time.monotonic() - t
    rep.occurrences = plan.occurrence_counts()
    rep.occurrences_discovered = len(plan.occurrences)
    rep.distinct_contents = syncplan.distinct_contents(plan)
    rep.ignored_files = plan.ignored
    rep.events_awaiting_ready = plan.events_awaiting_ready
    rep.source_plan = plan.source_counts()
    rep.reprocess_reasons = plan.reprocess_reasons()
    rep.warnings += plan.warnings
    for sid, a in plan.sources.items():
        if a.action == "retained" and any("outdated" in r for r in a.reasons):
            rep.warnings.append(f"source {sid[:12]} is unavailable and its stored extraction is outdated "
                                f"({'; '.join(a.reasons[1:])}): the older interpretation is retained until the source returns")
    if dry:
        rep.publication = {"outcome": "not published (dry run: nothing was written)"}
        return

    run_id = rep.run_id
    fsretry.COUNTERS.reset()
    waveforms.COUNTERS.update(written=0, reused=0)
    schema_id = (devstore.DEV_SCHEMA_ID if devstore.database_kind(dev_dir) == "development"
                 else PRODUCTION_SCHEMA_ID)
    built = build_dataset(cfg, dev_dir, prior, scan, run_id, now, plan.forced, checks, schema_id)
    rep.timings.update({k: v for k, v in built.timings.items() if k != "registry_merge"})
    ex = dict(built.extraction)
    ex["parse_failures"] = len(built.failures)
    rep.execution = ex
    rep.waveforms = dict(waveforms.COUNTERS)
    rep.failures = [{"source": f.source_id, "code": f.code, "detail": f.detail} for f in built.failures]
    if ex.get("changed_during_run"):
        rep.warnings.append(f"{ex['changed_during_run']} file(s) changed after discovery and were deferred to the next run")
    for sid in ex.get("reprocessed_changed_ids", []):
        rep.warnings.append(f"source {sid[:12]}: reprocessing changed the extracted interpretation (see evidence changes)")
    reg = built.tables["source_registry"]
    rep.registry_status = {k: sum(1 for r in reg if r["parse_status"] == k) for k in ("parsed", "registered_only", "parse_failed")}

    t = time.monotonic()
    result = devstore.rebuild(dev_dir, built.tables, gov, run_id)
    rep.timings["publication"] = time.monotonic() - t
    rep.publication = {"outcome": "published" if result.changed else "unchanged - nothing published",
                       "snapshot_id": result.snapshot_id, "previous_snapshot_id": result.previous_snapshot_id,
                       "schema": schema_id}
    rep.evidence_changes = table_changes(prior, built.tables, EVIDENCE_TABLES) if prior is not None else {}
    new_tables = result.tables or {}
    before_stale, now_stale = _stale(full), _stale(new_tables)
    rep.decisions_total = len(new_tables.get("decision_effects", []))
    rep.stale_decisions = [
        {"entry_id": i, "target_kind": e["target_kind"], "dimension": e["dimension"],
         "changes": _summarise_changes(e.get("stale_changes_json"))}
        for i, e in sorted(now_stale.items()) if i not in before_stale]
    rep.eligibility_changes = _eligibility_changes(full, new_tables)
    rep.publication_retries = fsretry.COUNTERS.snapshot()


# --------------------------------------------------------------------------- #
# Status and verification
# --------------------------------------------------------------------------- #
def status(dev_dir: Path) -> list[str]:
    """Ingestion state of a development database without touching the raw directory (read-only)."""
    dev_dir = Path(dev_dir)
    if devstore.database_kind(dev_dir) is None:
        return [f"{dev_dir}: not a development database (nothing ingested yet)"]
    prior, full, pointer = load_dev_state(dev_dir)
    if prior is None:
        return [f"{dev_dir}: initialised, no snapshot published"]
    reg, paths = prior["source_registry"], prior["source_paths"]
    out = [f"database          : {dev_dir}",
           f"current snapshot  : {pointer['snapshot_id']} (schema {pointer['schema_version']}"
           f"{', PINNED by rollback' if pointer['pinned'] else ''})",
           f"source contents   : {len(reg)} ("
           + ", ".join(f"{k} {sum(1 for r in reg if r['parse_status'] == k)}" for k in ("parsed", "registered_only", "parse_failed"))
           + ")",
           "source occurrences: " + ", ".join(
               f"{k} {sum(1 for p in paths if p['path_status'] == k)}" for k in ("present", "missing", "superseded")),
           f"open failures    : {sum(1 for f in prior['ingestion_failures'] if f['status'] == 'open')}; "
           f"open review flags: {sum(1 for f in prior['review_flags'] if f['status'] == 'open')}"]
    states: dict[str, int] = {}
    reasons: dict[str, int] = {}
    pending = lost = 0
    checks = FileChecks(dev_dir)
    present_ids = {p["source_id"] for p in paths if p["path_status"] == "present"}
    for r in reg:
        st = extract.cache_status(dev_dir, r["source_id"], checks, r["parse_status"])
        present = r["source_id"] in present_ids
        key = st.state + ("" if present or st.state == "valid" else " (source unavailable)")
        states[key] = states.get(key, 0) + 1
        for why in st.reasons:
            reasons[why] = reasons.get(why, 0) + 1
        pending += bool(st.pending)
        lost += r["parse_status"] == "parsed" and st.state in ("absent", "invalid")
    out.append("stored extractions: " + ", ".join(f"{k} {v}" for k, v in sorted(states.items())))
    for why, n in sorted(reasons.items()):
        out.append(f"  {n} x {why}")
    if pending:
        out.append(f"reprocessing pending (earlier interpretation retained): {pending}")
    if lost:
        out.append(f"parsed sources with a lost or damaged stored extraction: {lost} "
                   "(publication blocked unless each source can be read again)")
    stale = _stale(full)
    out.append(f"decisions         : {len(full.get('decision_effects', []))} total, {len(stale)} stale")
    runs = dev_dir / "logs" / "runs.jsonl"
    if runs.is_file():
        for line in runs.read_text(encoding="utf-8").splitlines()[-5:]:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            out.append(f"run {r.get('run_id')}: {r.get('status')}"
                       + (f", snapshot {r.get('snapshot_id')} ({'published' if r.get('changed') else 'unchanged'})"
                          if r.get("status") == "ok" else f", {str(r.get('error', ''))[:100]}")
                       + f", {r.get('duration_s')} s")
    return out


def verify(dev_dir: Path, *, deep: bool = True, all_snapshots: bool = False) -> tuple[bool, list[str]]:
    """Validate the current development snapshot (and optionally every historical one). Read-only.

    Two different things are verified and reported separately, for each snapshot examined: its own TABLES, and the
    waveform and asset FILES it refers to (by content). Historical snapshots are examined only with ``all_snapshots``."""
    dev_dir = Path(dev_dir)
    out: list[str] = []
    ok = True
    pointer = devstore.read_pointer(dev_dir)
    if pointer is None:
        return True, [f"No snapshot published in {dev_dir}"]
    sid = pointer["snapshot_id"]
    checks = FileChecks(dev_dir)
    try:
        info = devstore.validate_snapshot(devstore.snapshot_path(dev_dir, sid), sid, deep=deep)
    except devstore.DevStoreError as exc:
        return False, [f"CURRENT {sid}: FAILED", *exc.problems]
    out.append(f"CURRENT {sid}: OK (schema {info['schema_version']}, "
               f"{'content hashes and derived tables verified' if deep else 'structure only'})")
    if deep:
        ok, text = snapshot_references(devstore.snapshot_path(dev_dir, sid), checks)
        out += text.split("\n")
    else:
        out.append("referenced files: not checked (structure only)")
    if all_snapshots:
        for d in sorted((dev_dir / store.SNAPSHOT_DIR).iterdir()):
            if d.is_dir() and not d.name.startswith(store.TMP_PREFIX) and d.name != sid:
                try:
                    r = devstore.validate_snapshot(d, d.name, deep=deep)
                except devstore.DevStoreError as exc:
                    ok = False
                    out.append(f"snapshot {d.name}: FAILED\n  - " + "\n  - ".join(exc.problems))
                    continue
                files_ok, text = (snapshot_references(d, checks) if deep
                                  else (True, "referenced files: not checked (structure only)"))
                ok = ok and files_ok
                out.append(f"snapshot {d.name}: {'OK' if files_ok else 'FAILED'} (schema {r['schema_version']}); "
                           f"{'tables verified' if deep else 'table structure only'}; {text}")
    return ok, out


def plan_preview(cfg: Config, plan_dir: Path, selection: syncplan.Selection = syncplan.Selection()) -> IngestReport:
    """Dry run against a production-layout directory (schema 3, read-only). Used by `ingest --dry-run` without a
    development database."""
    now = dt.datetime.now(dt.timezone.utc)
    t0 = time.monotonic()
    rep = IngestReport("dry-run", new_run_id(now), str(plan_dir))
    require_raw_dir(cfg)
    prior = store.load_current(plan_dir)
    scan = scan_raw_root(cfg, now.timestamp())
    check_scan_is_plausible(cfg, prior, scan)
    plan = syncplan.build_plan(prior, scan, plan_dir, selection)
    rep.occurrences, rep.occurrences_discovered = plan.occurrence_counts(), len(plan.occurrences)
    rep.distinct_contents, rep.ignored_files = syncplan.distinct_contents(plan), plan.ignored
    rep.events_awaiting_ready, rep.source_plan = plan.events_awaiting_ready, plan.source_counts()
    rep.reprocess_reasons, rep.warnings = plan.reprocess_reasons(), list(plan.warnings)
    rep.publication = {"outcome": "not published (dry run: nothing was written)"}
    rep.elapsed_s = time.monotonic() - t0
    return rep
