"""Isolated DEVELOPMENT databases and (M7) governed databases.

New development snapshots are written with ``DEV_SCHEMA_ID`` (``4.dev-m7.3``); earlier readable schemas stay verifiable
under their own frozen definitions and rule sets. A GOVERNED database (marker ``GOVERNED_DATABASE.json``, kind
``rehearsal`` or ``production``) holds only the proposed schema ``4``; kind ``production`` refuses synthetic identities
and synthetic-marked sources.

The M4C tables are computed from the snapshot's own schema-3 tables by ``measurement.compare``; the
identity evidence (``recordings``, ``recording_evidence_links``) from those tables and the M4C items by
``identity.recordings.evidence``; the decision-dependent identity tables from that evidence and the lifecycle
evaluation of the snapshot's own governance lines by ``identity.recordings.apply`` (rule set id2). Snapshots written under
``4.dev-m4b.1`` or ``4.dev-m4c.2`` stay readable and verifiable under their own frozen definition (and can still be
written on request). ``4.dev-m4c.1`` (the superseded first M4C review candidate, rule set cm1, never published to a
persistent database) stays frozen in the schema history but is not read or written here.

Production stays at schema 3 (``store.py`` / ``pipeline/data``). A development database is a separate directory
marked by ``DEVELOPMENT_DATABASE.json``; production code refuses such a directory and this module refuses the
production output directory, so a development schema can never be published into, or read as, production.

A development snapshot = the 16 schema-3 tables of a dataset (unchanged) + governance tables built from one
consistent governance revision (``GovernanceStore.read_state``): exact ledger/registry lines, HEAD and adopted policy,
parsed decisions/evidence/authority events, and the materialised lifecycle result (``decision_effects``,
``decision_dimension_states``) evaluated against that snapshot's own evidence. The manifest carries a ``governance``
block (heads, state hash, policy hash, definition hashes) and the snapshot id (``sid-dev1``) covers it, so the same
data + the same governance revision always give the same snapshot.

Modes
-----
* **historical inspection** (:func:`inspect`): read a snapshot exactly as stored, fully verified, with its own
  embedded governance; no recomputation, no current ledger.
* **current rebuild** (:func:`rebuild`): dataset + the current governance revision -> new snapshot (or reuse).
* **rollback** (:func:`rollback`): re-point CURRENT.json at an older verified snapshot, ``pinned``; publishing then
  requires ``unpin=True``. :func:`governance_lag` reports what the pinned snapshot does not reflect.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from . import fsretry
from . import schema_history as sh
from .config import DEFAULT_OUTPUT_DIR
from .governance import canonical
from .governance.authority import RegistryState
from .governance.backup import relation, verify_bundle, write_bundle
from .governance.chainlog import parse_bytes
from .governance.definitions import definition_hashes, definition_texts
from .governance.engine import evaluate
from .governance.fingerprint import EvidenceContext
from .governance.records import parse_utc
from .governance.store import GovernanceError, GovernanceState, GovernanceStore, parse_head
from .governance.tables import DEV_SCHEMA_ID as M4B_DEV_SCHEMA_ID, GOVERNANCE_TABLES
from .eligibility import evaluate as m4e
from .eligibility import rules as m4e_rules
from .eligibility.tables import (DERIVED_TABLE_NAMES as M4E_DERIVED, INPUT_TABLE_NAMES as M4E_INPUT,
                                 M4E_DEV_SCHEMA_ID, M4E_TABLE_NAMES)
from .historical import M6_DEV_SCHEMA_ID, M6_R2_DEV_SCHEMA_ID
from .identity import recordings as m4d
from .release import (GOVERNED_SCHEMA_IDS, M7_DEV_SCHEMA_ID, M7_INPUT_TABLE_NAMES, M7_PROPOSED_SCHEMA_ID,
                      M7_R3_DEV_SCHEMA_ID, M7_R3_PROPOSED_SCHEMA_ID, M7_R4_DEV_SCHEMA_ID, PRODUCTION_SCHEMA_ID)
from .identity.tables import (EVIDENCE_TABLE_NAMES as M4D_EVIDENCE_TABLES, M4D_DEV_SCHEMA_ID, M4D_TABLE_NAMES,
                              SUPERSEDED_M4D_SCHEMA_IDS)
from .measurement import compare as m4c
from .measurement.tables import M4C_DEV_SCHEMA_ID, M4C_TABLE_NAMES, SUPERSEDED_M4C_SCHEMA_IDS
from .store import CURRENT_FILE, DEV_MARKER, GOVERNED_MARKER, SNAPSHOT_DIR, TMP_PREFIX

DEV_SCHEMA_ID = M7_R4_DEV_SCHEMA_ID                            # written by publish() to a development database
SUPPORTED_DEV_SCHEMAS = (M4B_DEV_SCHEMA_ID, M4C_DEV_SCHEMA_ID, M4D_DEV_SCHEMA_ID, M4E_DEV_SCHEMA_ID,
                         M6_DEV_SCHEMA_ID, M6_R2_DEV_SCHEMA_ID, M7_DEV_SCHEMA_ID, M7_R3_DEV_SCHEMA_ID, M7_R4_DEV_SCHEMA_ID)   # readable
READABLE_SCHEMAS = SUPPORTED_DEV_SCHEMAS + GOVERNED_SCHEMA_IDS
# a GOVERNED database holds the proposed production schema; its kind never changes
GOVERNED_KINDS = ("production", "rehearsal")
SYNTHETIC_PATH_MARK = "synthetic"                # a production database refuses sources whose path says so
GOVERNANCE_TABLE_NAMES = tuple(t.name for t in GOVERNANCE_TABLES)


def method_set_of(schema_id: str) -> str:
    """The comparison method set a development schema is computed with (earlier schemas keep theirs)."""
    if schema_id in (M7_R4_DEV_SCHEMA_ID, PRODUCTION_SCHEMA_ID):          # M7 R4: cm4 plus the component additions
        return m4c.COMPONENT_METHOD_SET
    historical = (M6_DEV_SCHEMA_ID, M6_R2_DEV_SCHEMA_ID, M7_DEV_SCHEMA_ID, M7_R3_DEV_SCHEMA_ID) + GOVERNED_SCHEMA_IDS
    return m4c.HISTORICAL_METHOD_SET if schema_id in historical else m4c.METHOD_SET


def rule_set_of(schema_id: str) -> str:
    """The eligibility rule set a development schema is evaluated with: a stored snapshot is verified with its own."""
    if schema_id in (M7_R4_DEV_SCHEMA_ID, PRODUCTION_SCHEMA_ID):
        return m4e_rules.RULE_SET_5
    if schema_id in (M7_R3_DEV_SCHEMA_ID, M7_R3_PROPOSED_SCHEMA_ID):
        return m4e_rules.RULE_SET_4
    if schema_id in (M7_DEV_SCHEMA_ID, M7_PROPOSED_SCHEMA_ID):
        return m4e_rules.RULE_SET_3
    return m4e_rules.RULE_SET_2 if schema_id == M6_R2_DEV_SCHEMA_ID else m4e_rules.RULE_SET


def _base_names() -> tuple[str, ...]:
    """The 16 schema-3 evidence tables carried unchanged by every development snapshot."""
    return tuple(sh.definition("3").tables)
POINTER_KEYS = ("snapshot_id", "previous_snapshot_id", "published_by_run_id", "schema_version", "pinned",
                "rolled_back_from", "rollback_reason")


class DevStoreError(RuntimeError):
    def __init__(self, where: str, problems: list[str]):
        self.where, self.problems = where, list(problems)
        super().__init__(f"Development database {where}:\n  - " + "\n  - ".join(self.problems))


@dataclass(frozen=True)
class DevPublishResult:
    snapshot_id: str
    changed: bool
    previous_snapshot_id: str | None
    # The complete table set of the (new or unchanged) snapshot, for reporting (M5). Not part of the identity.
    tables: dict[str, list[dict[str, Any]]] | None = field(default=None, repr=False, compare=False)


# --------------------------------------------------------------------------- #
# Isolation
# --------------------------------------------------------------------------- #
def _resolve(p: Path) -> Path:
    return Path(os.path.realpath(p))


def _is_within(a: Path, b: Path) -> bool:
    return a == b or b in a.parents


def init_dev_database(path: Path, *, production_output_dir: Path = DEFAULT_OUTPUT_DIR) -> Path:
    path, prod = _resolve(Path(path)), _resolve(Path(production_output_dir))
    if _is_within(path, prod) or _is_within(prod, path):
        raise DevStoreError(str(path), [f"refusing to place a development database in or around the production "
                                        f"output directory {prod}"])
    if path.exists() and any(path.iterdir()) and not (path / DEV_MARKER).exists():
        raise DevStoreError(str(path), ["directory is not empty and is not a development database"])
    path.mkdir(parents=True, exist_ok=True)
    marker = path / DEV_MARKER
    if not marker.exists():
        marker.write_text(json.dumps({"schema_id": DEV_SCHEMA_ID, "status": "development",
                                      "note": "Isolated M4 development database. Never production."}, indent=1),
                          encoding="utf-8")
    return path


def database_kind(path: Path) -> str | None:
    """"development", "production", "rehearsal", or None for a directory that is none of them."""
    path = Path(path)
    governed = path / GOVERNED_MARKER
    if governed.is_file():
        try:
            kind = json.loads(governed.read_text(encoding="utf-8"))["kind"]
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise DevStoreError(str(path), [f"{GOVERNED_MARKER} is unreadable ({exc})"]) from exc
        if kind not in GOVERNED_KINDS or (path / DEV_MARKER).exists():
            raise DevStoreError(str(path), [f"{GOVERNED_MARKER}: kind {kind!r} is not valid for this directory"])
        return kind
    return "development" if (path / DEV_MARKER).is_file() else None


def init_governed_database(path: Path, kind: str, *, production_output_dir: Path = DEFAULT_OUTPUT_DIR) -> Path:
    """An empty directory marked as a governed database (proposed production schema). ``rehearsal`` is for trials with copies
    and synthetic authority; ``production`` refuses synthetic identities and synthetic sources."""
    path, prod = _resolve(Path(path)), _resolve(Path(production_output_dir))
    if kind not in GOVERNED_KINDS:
        raise DevStoreError(str(path), [f"unknown database kind {kind!r} ({', '.join(GOVERNED_KINDS)})"])
    if _is_within(path, prod) or _is_within(prod, path):
        raise DevStoreError(str(path), [f"refusing to place a governed database in or around the production output "
                                        f"directory {prod}: the schema-3 database is never written by it"])
    if path.exists() and any(path.iterdir()):
        if database_kind(path) != kind:
            raise DevStoreError(str(path), [f"directory is not empty and is not a {kind} governed database"])
        return path
    path.mkdir(parents=True, exist_ok=True)
    (path / GOVERNED_MARKER).write_text(json.dumps({"schema_id": PRODUCTION_SCHEMA_ID, "kind": kind}, indent=1),
                                        encoding="utf-8")
    return path


def _require_dev(path: Path, production_output_dir: Path = DEFAULT_OUTPUT_DIR) -> Path:
    """A development or governed database directory (never the schema-3 production directory)."""
    path = _resolve(Path(path))
    if _is_within(path, _resolve(Path(production_output_dir))):
        raise DevStoreError(str(path), ["this is the production output directory"])
    if database_kind(path) is None:
        raise DevStoreError(str(path), [f"not a development database (missing {DEV_MARKER}); use init_dev_database"])
    return path


def synthetic_problems(st: GovernanceState, dataset: dict[str, list[dict[str, Any]]]) -> list[str]:
    """Why this evidence or governance must never enter a production database (empty: no synthetic marker)."""
    problems = []
    people = sorted(p.person_id for p in st.registry.persons.values() if p.synthetic)
    if people:
        problems.append(f"the governance state holds synthetic identities: {', '.join(people[:5])}")
    paths = sorted({r["relative_path"] for r in dataset.get("source_paths", [])
                    if SYNTHETIC_PATH_MARK in r["relative_path"].casefold()})
    if paths:
        problems.append(f"{len(paths)} source path(s) are marked synthetic, e.g. {paths[0]}")
    return problems


# --------------------------------------------------------------------------- #
# Governance tables
# --------------------------------------------------------------------------- #
def _actor(rt: str, b: dict[str, Any]) -> str | None:
    for k in ("registered_by", "granted_by", "revoked_by", "adopted_by", "corrected_by", "performed_by"):
        if k in b:
            return b[k]
    return b["person"]["person_id"] if rt == "bootstrap" else None


def governance_tables(dataset: dict[str, list[dict[str, Any]]], st: GovernanceState):
    """The governance tables of a development snapshot, plus the evaluation they materialise."""
    j = canonical.dumps
    lines = [{"log_kind": kind, "seq": r["seq"], "entry_id": r["entry_id"], "record_type": r["record_type"],
              "record_hash": r["record_hash"], "line_text": line}
             for kind, parsed in (("decisions", st.decisions), ("authorities", st.authorities))
             for r, line in zip(parsed.records, parsed.lines)]
    auth = st.authorities.records
    last_time = parse_utc(auth[-1]["recorded_at_utc"])            # deterministic: disclosures as of the registry head
    reg = RegistryState.build(auth)
    invalid = {i: why for _s, i, why in reg.invalid_entries}
    state_row = [{"state_hash": st.state_hash, "state_seq": st.head["state_seq"], "head_text": st.head_text,
                  "policy_sha256": st.head["policy_sha256"], "policy_id": st.policy["policy_id"],
                  "policy_text": st.policy_text, "definitions_json": j(st.manifest_block()["definitions"]),
                  "disclosures_json": j(reg.disclosures(last_time))}]
    decisions = [r for r in st.decisions.records if r["record_type"] == "decision"]
    review = [{"entry_id": r["entry_id"], "seq": r["seq"], "recorded_at_utc": r["recorded_at_utc"],
               **{k: r["body"][k] for k in ("submission_id", "action", "target_kind", "target_key", "target_event_id",
                                            "dimension", "outcome_value", "person_id", "claimed_role", "reasoning",
                                            "withdraws", "reaffirms", "fingerprint_version", "evidence_fingerprint",
                                            "decided_at", "registry_seq", "registry_head_hash", "policy_sha256")},
               "supersedes_json": j(r["body"]["supersedes"]),
               "evidence_items_json": None if r["body"]["evidence_items"] is None else j(r["body"]["evidence_items"])}
              for r in decisions]
    evidence = [{"entry_id": r["entry_id"], "ordinal": i, **{k: e.get(k) for k in (
        "evidence_type", "source_id", "locator", "external_reference", "description")}}
                for r in decisions for i, e in enumerate(r["body"]["evidence"])]
    events = [{"entry_id": r["entry_id"], "seq": r["seq"], "entry_type": r["record_type"],
               "recorded_at_utc": r["recorded_at_utc"], "actor_person_id": _actor(r["record_type"], r["body"]),
               "subject_person_id": (r["body"].get("person") or {}).get("person_id") or r["body"].get("person_id"),
               "grant_id": r["entry_id"] if r["record_type"] in ("grant", "bootstrap") else r["body"].get("grant_id"),
               "body_json": j(r["body"]), "validity": "invalid" if r["entry_id"] in invalid else "valid",
               "validity_reason": invalid.get(r["entry_id"])} for r in auth]
    ev = evaluate(st.decisions.records, auth, EvidenceContext(dataset))
    effects = [{"entry_id": e.entry_id, "seq": e.seq, "action": e.action, "target_kind": e.target_kind,
                "target_key": e.target_key, "dimension": e.dimension, "entry_status": e.entry_status,
                "effective_status": e.effective_status, "is_blocker": e.is_blocker,
                "covering_grants_json": j(list(e.covering_grants)), "reasons_json": j(e.reasons),
                "current_fingerprint": e.current_fingerprint,
                "stale_changes_json": None if e.stale_changes is None else j(e.stale_changes),
                "superseded_by_json": j(e.superseded_by), "withdrawn_by": e.withdrawn_by,
                "lifecycle_version": ev.lifecycle_version} for e in ev.effects.values()]
    states = [{"target_kind": s.target_kind, "target_key": s.target_key, "dimension": s.dimension,
               "human_status": s.human_status, "outcome_value": s.outcome_value,
               "active_decision_ids_json": j(s.active_ids), "blocking_decision_ids_json": j(s.blocking_ids),
               "conflicting_decision_ids_json": j(s.conflicting_ids), "lifecycle_version": ev.lifecycle_version}
              for s in ev.states.values()]
    return {"governance_log_lines": lines, "governance_state": state_row, "review_decisions": review,
            "decision_evidence": evidence, "authority_events": events, "decision_effects": effects,
            "decision_dimension_states": states}, ev


def snapshot_id_dev(schema_id: str, hashes: dict[str, str], governance: dict[str, Any]) -> str:
    """Algorithm ``sid-dev1``: covers the schema id, every table hash and the governance manifest block."""
    return canonical.sha256_hex(schema_id + "|" + "|".join(f"{n}:{h}" for n, h in sorted(hashes.items()))
                                + "|governance:" + canonical.dumps(governance))[:16]


# --------------------------------------------------------------------------- #
# Pointer
# --------------------------------------------------------------------------- #
def read_pointer(dev_dir: Path) -> dict[str, Any] | None:
    path = Path(dev_dir) / CURRENT_FILE
    if not path.exists():
        snaps = Path(dev_dir) / SNAPSHOT_DIR
        if snaps.is_dir() and any(not d.name.startswith(TMP_PREFIX) for d in snaps.iterdir()):
            raise DevStoreError(str(dev_dir), ["CURRENT.json is missing but snapshots exist"])
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise DevStoreError(str(dev_dir), [f"CURRENT.json is not valid JSON ({exc})"]) from exc
    if not isinstance(data, dict) or set(data) != set(POINTER_KEYS):
        raise DevStoreError(str(dev_dir), [f"CURRENT.json fields are not exactly {POINTER_KEYS}"])
    return data


def _write_pointer(dev_dir: Path, pointer: dict[str, Any]) -> None:
    tmp = Path(dev_dir) / f"{CURRENT_FILE}.{TMP_PREFIX}{uuid.uuid4().hex}"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(pointer, fh, indent=2)
        fh.flush()
        os.fsync(fh.fileno())
    try:
        fsretry.replace_with_retry(tmp, Path(dev_dir) / CURRENT_FILE, operation="CURRENT.json pointer",
                                   diagnostics_dir=Path(dev_dir) / "logs")
    except BaseException:
        tmp.unlink(missing_ok=True)              # CURRENT.json is untouched: the previous snapshot stays current
        raise


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #
def validate_snapshot(base: Path, snapshot_id: str, *, deep: bool = True,
                      governance_store: GovernanceStore | None = None) -> dict[str, Any]:
    base = Path(base)
    problems: list[str] = []
    try:
        man = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise DevStoreError(str(base), [f"manifest.json missing or unreadable ({exc})"]) from exc
    for key in ("snapshot_id", "schema_version", "schema_status", "schema_definition_sha256", "row_counts",
                "table_hashes", "governance"):
        if key not in man:
            problems.append(f"manifest.json: field {key!r} is missing")
    if problems:
        raise DevStoreError(str(base), problems)
    schema_id = man["schema_version"]
    if schema_id not in READABLE_SCHEMAS or man["schema_status"] != sh.definition(schema_id).status:
        why = (" (superseded review candidate; its rule set is no longer implemented)"
               if schema_id in SUPERSEDED_M4C_SCHEMA_IDS + SUPERSEDED_M4D_SCHEMA_IDS else "")
        raise DevStoreError(str(base), [f"schema {schema_id!r} ({man['schema_status']}) is not a development schema "
                                        f"this code reads ({', '.join(READABLE_SCHEMAS)}){why}"])
    defn = sh.definition(schema_id)
    if man["schema_definition_sha256"] != defn.sha256:
        raise DevStoreError(str(base), ["snapshot was written under a different definition of the same development "
                                        "schema id (refused: one id, one definition)"])
    if man["snapshot_id"] != snapshot_id:
        problems.append(f"snapshot identifier mismatch: expected {snapshot_id}, manifest says {man['snapshot_id']}")
    if snapshot_id_dev(schema_id, man["table_hashes"], man["governance"]) != snapshot_id:
        problems.append("snapshot id is not the hash of the table hashes and governance block")
    if set(man["table_hashes"]) != set(defn.tables) or set(man["row_counts"]) != set(defn.tables):
        problems.append("manifest tables differ from the development schema's table set")
    data: dict[str, list[dict[str, Any]]] = {}
    for name, t in defn.tables.items():
        path = base / f"{name}.parquet"
        if not path.is_file():
            problems.append(f"{name}: table file is missing")
            continue
        try:
            fs = pq.read_schema(path)
            n = pq.read_metadata(path).num_rows
        except Exception as exc:
            problems.append(f"{name}: Parquet file is unreadable ({type(exc).__name__}: {exc})")
            continue
        if not fs.equals(t.arrow_schema(), check_metadata=False):
            problems.append(f"{name}: columns/types do not match the development schema")
            continue
        if n != man["row_counts"].get(name):
            problems.append(f"{name}: row count {n} differs from manifest")
            continue
        if deep:
            rows = pq.read_table(path).to_pylist()
            if sh.table_hash(defn, name, rows) != man["table_hashes"].get(name):
                problems.append(f"{name}: content hash differs from the manifest (data altered or corrupted)")
                continue
            problems += [f"constraint: {e}" for e in sh.validate_rows(t, rows)]
            data[name] = rows
    if deep and not problems:
        problems += [f"constraint: {e}" for e in sh.validate_foreign_keys(defn, data)]
        if all(n in defn.tables for n in M4C_TABLE_NAMES):
            problems += _measurement_consistency(defn, data)
        if not problems and all(n in defn.tables for n in M4D_TABLE_NAMES):
            problems += _identity_evidence_consistency(defn, data)
        if not problems:
            problems += _governance_consistency(man, data)
    if problems:
        raise DevStoreError(str(base), problems)
    info = {"schema_version": schema_id, "manifest": man, "tables": data if deep else None}
    if governance_store is not None:
        info["governance_lag"] = _lag(man["governance"], governance_store)
        if info["governance_lag"]["relation"] in ("diverged", "governance_older_than_snapshot"):
            raise DevStoreError(str(base), [
                f"operational governance state is {info['governance_lag']['relation']} relative to the state this "
                "snapshot was built from: decisions used by the snapshot are missing or different (restore the "
                "governance state - e.g. export_governance_bundle from this snapshot - do not rebuild)"])
    return info


def _snapshot_logs(data: dict[str, list[dict[str, Any]]]) -> dict[str, tuple[list[dict], list[str], bytes]]:
    out = {}
    for kind in ("decisions", "authorities"):
        rows = sorted((r for r in data["governance_log_lines"] if r["log_kind"] == kind), key=lambda r: r["seq"])
        raw = "".join(r["line_text"] + "\n" for r in rows).encode("utf-8")
        recs, _lines, problems = parse_bytes(kind, raw)
        out[kind] = (recs, problems, raw)
    return out


def _governance_consistency(man: dict[str, Any], data: dict[str, list[dict[str, Any]]]) -> list[str]:
    """The stored ledger/registry lines verify, end at the manifest heads, and the parsed and materialised governance
    tables are exactly what those lines and this snapshot's own evidence produce."""
    problems = []
    g = man["governance"]
    logs = _snapshot_logs(data)
    for kind, (recs, probs, raw) in logs.items():
        problems += [f"governance {kind}: {p}" for p in probs]
        h = g[kind]
        if not probs and (not recs or recs[-1]["seq"] != h["seq"] or recs[-1]["record_hash"] != h["record_hash"]
                          or len(raw) != h["byte_length"] or recs[-1]["log_id"] != h["log_id"]):
            problems.append(f"governance {kind}: stored lines do not end at the manifest head")
    if problems:
        return problems
    if len(data["governance_state"]) != 1:
        return ["governance_state must have exactly one row"]
    row = data["governance_state"][0]
    head, probs = parse_head(row["head_text"].rstrip("\n"))
    if head is None or head["state_hash"] != g["state_hash"] or row["state_hash"] != g["state_hash"]:
        return probs + ["governance_state HEAD does not match the manifest"]
    if canonical.sha256_hex(row["policy_text"].encode("utf-8")) != g["policy_sha256"] or \
            row["policy_sha256"] != g["policy_sha256"]:
        problems.append("stored policy text does not match the manifest policy hash")
    reg = RegistryState.build(logs["authorities"][0])
    cur = reg.current_policy()
    if cur is None or cur[1] != g["policy_sha256"]:
        problems.append("manifest policy is not the policy adopted at the registry head")
    # recompute the parsed and materialised tables from the lines + this snapshot's evidence
    from .governance.store import GovernanceState
    from .governance.chainlog import ParsedLog
    st = GovernanceState(head, row["head_text"],
                         ParsedLog("decisions", logs["decisions"][0], [r["line_text"] for r in sorted(
                             (x for x in data["governance_log_lines"] if x["log_kind"] == "decisions"),
                             key=lambda x: x["seq"])], [], logs["decisions"][2]),
                         ParsedLog("authorities", logs["authorities"][0], [r["line_text"] for r in sorted(
                             (x for x in data["governance_log_lines"] if x["log_kind"] == "authorities"),
                             key=lambda x: x["seq"])], [], logs["authorities"][2]),
                         row["policy_text"], _policy(row["policy_text"]), reg)
    evidence = {n: data[n] for n in data if n not in GOVERNANCE_TABLE_NAMES}
    rebuilt, ev = governance_tables(evidence, st)
    defn = sh.definition(man["schema_version"])
    if all(n in defn.tables for n in M4D_TABLE_NAMES):
        rebuilt.update(m4d.apply({n: data[n] for n in M4D_EVIDENCE_TABLES}, evidence, ev, st.decisions.records))
    if all(n in defn.tables for n in M4E_TABLE_NAMES):
        rebuilt.update(m4e.build(evidence, evidence, {**{n: data[n] for n in M4D_EVIDENCE_TABLES}, **rebuilt}, ev,
                                 rule_set_of(man["schema_version"]), rebuilt["decision_evidence"]))
    for name, rows in rebuilt.items():
        if sh.table_hash(defn, name, rows) != sh.table_hash(defn, name, data[name]):
            problems.append(f"{name}: stored rows are not what the stored governance lines and evidence produce")
    return problems


def _identity_evidence_consistency(defn: sh.SchemaDefinition, data: dict[str, list[dict[str, Any]]]) -> list[str]:
    """The stored identity evidence is exactly what rule set id2 produces from the snapshot's own schema-3 tables and
    (already verified) M4C items; a different rule set is refused rather than trusted."""
    rows = {n: data[n] for n in M4D_EVIDENCE_TABLES}
    if any(r["rule_set"] != m4d.RULE_SET for n in M4D_TABLE_NAMES for r in data[n]):
        return [f"identity tables were computed with a rule set this code does not implement ({m4d.RULE_SET})"]
    rebuilt = m4d.evidence({n: data[n] for n in _base_names()}, data["measurement_characteristics"])
    return [f"{name}: stored rows are not what identity rule set {m4d.RULE_SET} produces from the snapshot's evidence"
            for name in M4D_EVIDENCE_TABLES
            if sh.table_hash(defn, name, rebuilt[name]) != sh.table_hash(defn, name, rows[name])]


def _measurement_consistency(defn: sh.SchemaDefinition, data: dict[str, list[dict[str, Any]]]) -> list[str]:
    """The stored M4C tables are exactly what their recorded comparison method set produces from the snapshot's own
    schema-3 tables (a method set unknown to this code is refused rather than trusted)."""
    method_set = method_set_of(defn.schema_id)
    if sh.table_hash(defn, "comparison_methods", data["comparison_methods"]) != \
            sh.table_hash(defn, "comparison_methods", m4c.method_rows(method_set)):
        return ["comparison_methods: the snapshot was computed with a comparison method set this code does not "
                f"implement (this code implements {method_set} {m4c.method_set_sha256(method_set)[:16]})"]
    rebuilt = m4c.build({n: data[n] for n in _base_names()}, method_set)
    return [f"{name}: stored rows are not what {method_set} produces from the snapshot's evidence"
            for name in M4C_TABLE_NAMES
            if sh.table_hash(defn, name, rebuilt[name]) != sh.table_hash(defn, name, data[name])]


def _policy(text: str) -> dict[str, Any]:
    from .governance.definitions import parse_policy
    return parse_policy(text)


# --------------------------------------------------------------------------- #
# Publication, inspection, rollback
# --------------------------------------------------------------------------- #
def snapshot_path(dev_dir: Path, sid: str) -> Path:
    return Path(dev_dir) / SNAPSHOT_DIR / sid


def publish(dev_dir: Path, dataset: dict[str, list[dict[str, Any]]], st: GovernanceState, run_id: str, *,
            unpin: bool = False, production_output_dir: Path = DEFAULT_OUTPUT_DIR,
            schema_id: str | None = None) -> DevPublishResult:
    """Publish ``dataset`` (its 16 schema-3 tables; anything else in it is ignored) with governance state ``st``.
    The M4C and M4D tables are computed here from those tables (and the governance state), never taken from the
    caller."""
    if schema_id is not None and schema_id not in READABLE_SCHEMAS:
        raise DevStoreError(str(dev_dir), [f"unknown development schema {schema_id!r}"])
    dev_dir = _require_dev(dev_dir, production_output_dir)
    kind = database_kind(dev_dir)
    allowed = SUPPORTED_DEV_SCHEMAS if kind == "development" else (PRODUCTION_SCHEMA_ID,)
    schema_id = schema_id or (DEV_SCHEMA_ID if kind == "development" else PRODUCTION_SCHEMA_ID)
    if schema_id not in allowed:
        raise DevStoreError(str(dev_dir), [f"schema {schema_id!r} cannot be written to a {kind} database"])
    if kind == "production":
        refused = synthetic_problems(st, dataset)
        if refused:
            raise DevStoreError(str(dev_dir), ["a production database never holds synthetic material"] + refused)
    pointer = read_pointer(dev_dir)
    if pointer is not None:
        validate_snapshot(snapshot_path(dev_dir, pointer["snapshot_id"]), pointer["snapshot_id"])
        if pointer["pinned"] and not unpin:
            raise DevStoreError(str(dev_dir), [f"CURRENT.json is pinned to {pointer['snapshot_id']} by a rollback "
                                               f"({pointer['rollback_reason']}); pass unpin=True to publish"])
    defn = sh.definition(schema_id)
    base_tables = {n: [dict(r) for r in dataset.get(n, [])] for n in _base_names()}
    if all(n in defn.tables for n in M4E_TABLE_NAMES):                 # evidence inputs (empty unless supplied)
        base_tables.update({n: [dict(r) for r in dataset.get(n, [])] for n in M4E_INPUT})
    base_tables.update({n: [dict(r) for r in dataset.get(n, [])] for n in M7_INPUT_TABLE_NAMES if n in defn.tables})
    if all(n in defn.tables for n in M4C_TABLE_NAMES):
        base_tables.update(m4c.build(base_tables, method_set_of(schema_id)))
    identity = all(n in defn.tables for n in M4D_TABLE_NAMES)
    if identity:
        base_tables.update(m4d.evidence(base_tables, base_tables["measurement_characteristics"]))
    gov, ev = governance_tables(base_tables, st)
    tables = {**base_tables, **gov}
    if identity:
        tables.update(m4d.apply({n: base_tables[n] for n in M4D_EVIDENCE_TABLES}, base_tables, ev,
                                st.decisions.records))
    if all(n in defn.tables for n in M4E_TABLE_NAMES):
        tables.update(m4e.build(base_tables, base_tables, tables, ev, rule_set_of(schema_id),
                                gov["decision_evidence"]))
    errors = [e for n, t in defn.tables.items() for e in sh.validate_rows(t, tables[n])]
    errors += sh.validate_foreign_keys(defn, tables)
    if errors:
        raise DevStoreError(str(dev_dir), ["dataset validation failed; nothing published"] + errors[:20])
    hashes = {n: sh.table_hash(defn, n, tables[n]) for n in defn.tables}
    governance = st.manifest_block()
    sid = snapshot_id_dev(schema_id, hashes, governance)
    previous = pointer["snapshot_id"] if pointer else None
    if previous == sid and not (pointer and pointer["pinned"]):
        return DevPublishResult(sid, False, previous, tables)
    root = dev_dir / SNAPSHOT_DIR
    root.mkdir(parents=True, exist_ok=True)
    final = root / sid
    if final.exists():
        validate_snapshot(final, sid)
    else:
        tmp = root / f"{TMP_PREFIX}{run_id}-{uuid.uuid4().hex[:6]}"
        tmp.mkdir()
        try:
            for n, t in defn.tables.items():
                pq.write_table(sh.to_arrow(t, tables[n]), tmp / f"{n}.parquet", compression="zstd")
            (tmp / "manifest.json").write_text(json.dumps({
                "snapshot_id": sid, "schema_version": schema_id, "schema_status": defn.status,
                "schema_definition_sha256": defn.sha256, "row_counts": {n: len(tables[n]) for n in defn.tables},
                "table_hashes": hashes, "governance": governance}, indent=2), encoding="utf-8")
            validate_snapshot(tmp, sid)
            fsretry.replace_with_retry(tmp, final, operation="snapshot publication",
                                       diagnostics_dir=dev_dir / "logs")
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
    _write_pointer(dev_dir, {"snapshot_id": sid, "previous_snapshot_id": previous, "published_by_run_id": run_id,
                             "schema_version": schema_id, "pinned": False, "rolled_back_from": None,
                             "rollback_reason": None})
    return DevPublishResult(sid, True, previous, tables)


def rebuild(dev_dir: Path, dataset: dict[str, list[dict[str, Any]]], store: GovernanceStore, run_id: str, *,
            unpin: bool = False) -> DevPublishResult:
    """Current rebuild: the dataset + the CURRENT governance revision (consistent locked read)."""
    st = store.read_state(lock=True)
    return publish(dev_dir, dataset, st, run_id, unpin=unpin)


def inspect(dev_dir: Path, snapshot_id: str | None = None) -> dict[str, Any]:
    """Historical inspection: the snapshot exactly as stored (fully verified), with its own governance."""
    dev_dir = _require_dev(dev_dir)
    if snapshot_id is None:
        pointer = read_pointer(dev_dir)
        if pointer is None:
            raise DevStoreError(str(dev_dir), ["no snapshot published"])
        snapshot_id = pointer["snapshot_id"]
    info = validate_snapshot(snapshot_path(dev_dir, snapshot_id), snapshot_id, deep=True)
    return {"snapshot_id": snapshot_id, "manifest": info["manifest"], "tables": info["tables"]}


def rollback(dev_dir: Path, snapshot_id: str, *, reason: str) -> dict[str, Any]:
    dev_dir = _require_dev(dev_dir)
    if not reason.strip():
        raise DevStoreError(str(dev_dir), ["a rollback needs a reason"])
    pointer = read_pointer(dev_dir)
    info = validate_snapshot(snapshot_path(dev_dir, snapshot_id), snapshot_id, deep=True)
    new = {"snapshot_id": snapshot_id, "previous_snapshot_id": pointer["snapshot_id"] if pointer else None,
           "published_by_run_id": "rollback", "schema_version": info["schema_version"], "pinned": True,
           "rolled_back_from": pointer["snapshot_id"] if pointer else None, "rollback_reason": reason}
    _write_pointer(dev_dir, new)
    return new


def _lag(gov: dict[str, Any], store: GovernanceStore) -> dict[str, Any]:
    st = store.read_state(lock=True)
    kinds = ("decisions", "authorities")
    if any(gov[k]["log_id"] != st.head[k]["log_id"] for k in kinds):
        rel = "diverged"
    elif not all(gov[k]["seq"] <= st.head[k]["seq"] for k in kinds):
        rel = "governance_older_than_snapshot"
    else:
        rel = relation(gov, {}, st.head, {"decisions": st.decisions.records, "authorities": st.authorities.records})
    if rel == "bundle_is_prefix":
        rel = "snapshot_behind"
    out = {"relation": rel, "decisions_not_reflected": st.head["decisions"]["seq"] - gov["decisions"]["seq"],
           "registry_entries_not_reflected": st.head["authorities"]["seq"] - gov["authorities"]["seq"]}
    newer = [r for r in st.authorities.records if r["seq"] > gov["authorities"]["seq"]]
    out["retroactive_revocations_not_reflected"] = [r["entry_id"] for r in newer
                                                    if r["record_type"] == "revoke" and r["body"]["retroactive"]]
    out["policy_changed"] = st.head["policy_sha256"] != gov["policy_sha256"]
    return out


def governance_lag(dev_dir: Path, store: GovernanceStore, snapshot_id: str | None = None) -> dict[str, Any]:
    """What the (current or given) snapshot does not reflect of the operational governance state."""
    dev_dir = _require_dev(dev_dir)
    pointer = read_pointer(dev_dir)
    sid = snapshot_id or pointer["snapshot_id"]
    man = json.loads((snapshot_path(dev_dir, sid) / "manifest.json").read_text(encoding="utf-8"))
    out = _lag(man["governance"], store)
    out.update(snapshot_id=sid, pinned=bool(pointer and pointer["pinned"] and pointer["snapshot_id"] == sid))
    return out


def referenced_heads(dev_dir: Path) -> list[dict[str, Any]]:
    """Governance heads referenced by every snapshot of a development database (for restore checks)."""
    out = []
    root = Path(dev_dir) / SNAPSHOT_DIR
    if root.is_dir():
        for s in sorted(root.iterdir()):
            m = s / "manifest.json"
            if m.is_file() and not s.name.startswith(TMP_PREFIX):
                g = json.loads(m.read_text(encoding="utf-8")).get("governance")
                if g:
                    out.append({"decisions": g["decisions"], "authorities": g["authorities"], "snapshot_id": s.name})
    return out


def export_governance_bundle(dev_dir: Path, snapshot_id: str, target: Path) -> Path:
    """Write the governance state embedded in a verified snapshot as a standard backup bundle (for restore when the
    operational ledger and every backup are lost)."""
    info = inspect(dev_dir, snapshot_id)
    data, man = info["tables"], info["manifest"]
    row = data["governance_state"][0]
    logs = _snapshot_logs(data)
    texts = definition_texts()
    defs = json.loads(row["definitions_json"])
    if any(definition_hashes().get(k) != v for k, v in defs.items()):
        raise DevStoreError(str(dev_dir), ["the snapshot was built with definitions this code does not have"])
    from .governance.backup import bundle_name
    head, _p = parse_head(row["head_text"].rstrip("\n"))
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    final = target / bundle_name(head)
    if final.exists():
        return final
    tmp = target / f".tmp-{uuid.uuid4().hex}"
    tmp.mkdir()
    try:
        write_bundle(tmp, head_text=row["head_text"], decisions=logs["decisions"][2], authorities=logs["authorities"][2],
                     policy_text=row["policy_text"], definitions={k: texts[k] for k in defs},
                     created_by=f"exported from development snapshot {snapshot_id}")
        rep = verify_bundle(tmp, expected_name=final.name)
        if not rep.ok:
            raise GovernanceError("export verification failed", rep.problems)
        os.replace(tmp, final)
    finally:
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
    del man
    return final
