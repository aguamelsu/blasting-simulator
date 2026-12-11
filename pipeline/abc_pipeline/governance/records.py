"""Record formats of the two governance logs (structural schemas, no state).

Envelope (one canonical JSON object per line, LF-terminated)::

    {"log": <kind>, "log_id": <uuid>, "seq": <int>, "prev_hash": <hex64>, "record_type": <str>,
     "entry_id": <str>, "recorded_at_utc": <ISO-8601 Z>, "body": {...}, "record_hash": <hex64>}

* ``record_hash = sha256(cj1(envelope without record_hash))`` and ``prev_hash`` = record_hash of ``seq - 1``;
  the genesis record (seq 0) uses ``sha256("abc-governance-genesis|<kind>|<log_id>")``.
* ``entry_id`` is a content identity: ``<prefix> + sha256(cj1({"record_type", "body"}))[:32]``. A decision body carries a
  caller-chosen ``submission_id``, so resubmitting the same submission yields the same id and is refused as a
  duplicate (safe retry after an interrupted append).

Logs: ``decisions`` (record types genesis, decision, recovery) and ``authorities`` (genesis, bootstrap,
register_person, correct_identity, grant, revoke, adopt_policy, recovery).
"""

from __future__ import annotations

import datetime as dt
import re
from typing import Any

from . import canonical
from .definitions import (AUTOMATED_PRINCIPAL, DECISION_ACTIONS, DIMENSIONS, EVIDENCE_TYPES, OUTCOME_ACTIONS, ROLES)

LOG_KINDS = ("decisions", "authorities")
RECORD_TYPES = {
    "decisions": ("genesis", "decision", "recovery"),
    "authorities": ("genesis", "bootstrap", "register_person", "correct_identity", "grant", "revoke", "adopt_policy",
                    "recovery"),
}
PREFIX = {"genesis": "gen_", "decision": "dec_", "recovery": "rcv_"}
ENVELOPE_KEYS = ("log", "log_id", "seq", "prev_hash", "record_type", "entry_id", "recorded_at_utc", "body",
                 "record_hash")
TARGET_KINDS = ("event", "source", "source_event", "deployment", "measurement", "waveform", "reconciliation",
                "assertion", "prediction_pair", "comparison",       # comparison: M4C, selectable from fp2 on
                "recording", "recording_identity")                  # M4D, selectable from fp3 on
HEX64 = re.compile(r"[0-9a-f]{64}")
TS = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z")
PERSON_ID = re.compile(r"[a-z0-9][a-z0-9_.-]{2,63}")
RECOVERY_ACTIONS = ("discard_uncommitted_tail", "commit_uncommitted_tail", "rebuild_head", "restore_policy_file",
                    "restore_from_bundle", "abandon_initialization")


class RecordError(ValueError):
    """A record does not satisfy its structural schema."""


def genesis_hash(kind: str, log_id: str) -> str:
    return canonical.sha256_hex(f"abc-governance-genesis|{kind}|{log_id}")


def entry_id(record_type: str, body: dict[str, Any]) -> str:
    prefix = PREFIX.get(record_type, "reg_")
    return prefix + canonical.digest({"record_type": record_type, "body": body})[:32]


def record_hash(envelope: dict[str, Any]) -> str:
    return canonical.digest({k: v for k, v in envelope.items() if k != "record_hash"})


def utc_text(value: dt.datetime) -> str:
    return canonical.iso(value)


def parse_utc(text: str) -> dt.datetime:
    return dt.datetime.strptime(text, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=dt.timezone.utc)


# --------------------------------------------------------------------------- #
# Small structural checker
# --------------------------------------------------------------------------- #
def _req(body: dict, key: str, typ, where: str, *, nullable: bool = False, nonempty: bool = False):
    if key not in body:
        raise RecordError(f"{where}: missing field {key!r}")
    v = body[key]
    if v is None:
        if nullable:
            return None
        raise RecordError(f"{where}: field {key!r} may not be null")
    if typ is int and isinstance(v, bool) or not isinstance(v, typ):
        raise RecordError(f"{where}: field {key!r} must be {getattr(typ, '__name__', typ)}")
    if nonempty and (not v or (isinstance(v, str) and not v.strip())):
        raise RecordError(f"{where}: field {key!r} may not be empty")
    return v


def _only(body: dict, allowed: set[str], where: str) -> None:
    extra = set(body) - allowed
    if extra:
        raise RecordError(f"{where}: unknown fields {sorted(extra)}")


def _ts(body: dict, key: str, where: str, nullable: bool = False) -> None:
    v = _req(body, key, str, where, nullable=nullable)
    if v is not None and not TS.fullmatch(v):
        raise RecordError(f"{where}: {key!r} must be UTC 'YYYY-MM-DDTHH:MM:SS.ffffffZ'")


def check_evidence(items: Any, where: str) -> None:
    if not isinstance(items, list):
        raise RecordError(f"{where}: evidence must be a list")
    for i, e in enumerate(items):
        w = f"{where}.evidence[{i}]"
        if not isinstance(e, dict):
            raise RecordError(f"{w}: must be an object")
        _only(e, {"evidence_type", "source_id", "locator", "external_reference", "description"}, w)
        if _req(e, "evidence_type", str, w) not in EVIDENCE_TYPES:
            raise RecordError(f"{w}: unknown evidence_type {e['evidence_type']!r}")
        sid = _req(e, "source_id", str, w, nullable=True)
        if sid is not None and not HEX64.fullmatch(sid):
            raise RecordError(f"{w}: source_id must be a SHA-256 hex digest")
        _req(e, "locator", str, w, nullable=True)
        ext = _req(e, "external_reference", str, w, nullable=True, nonempty=False)
        _req(e, "description", str, w, nonempty=True)
        if sid is None and not (ext and ext.strip()):
            raise RecordError(f"{w}: needs a source_id or an external_reference")


def _person(p: Any, where: str) -> None:
    if not isinstance(p, dict):
        raise RecordError(f"{where}: person must be an object")
    _only(p, {"person_id", "display_name", "organisation", "contact_ref", "synthetic"}, where)
    pid = _req(p, "person_id", str, where)
    if not PERSON_ID.fullmatch(pid) or pid == AUTOMATED_PRINCIPAL:
        raise RecordError(f"{where}: invalid or reserved person_id {pid!r}")
    _req(p, "display_name", str, where, nonempty=True)
    _req(p, "organisation", str, where, nullable=True)
    _req(p, "contact_ref", str, where, nullable=True)
    _req(p, "synthetic", bool, where)


def _roles(v: Any, where: str) -> None:
    if not isinstance(v, list) or not v or len(set(v)) != len(v) or any(r not in ROLES for r in v):
        raise RecordError(f"{where}: roles must be a non-empty list of distinct roles from {ROLES}")


def _scope(s: Any, where: str) -> None:
    if not isinstance(s, dict):
        raise RecordError(f"{where}: scope must be an object")
    _only(s, {"dimensions", "events"}, where)
    dims = _req(s, "dimensions", list, where)
    if dims != ["*"] and (not dims or any(d not in DIMENSIONS for d in dims)):
        raise RecordError(f"{where}: scope.dimensions must be ['*'] or known dimensions")
    ev = _req(s, "events", list, where, nullable=True)
    if ev is not None and (not ev or any(not isinstance(e, str) or not e for e in ev)):
        raise RecordError(f"{where}: scope.events must be null or a non-empty list of event ids")


# --------------------------------------------------------------------------- #
# Bodies
# --------------------------------------------------------------------------- #
def check_decision_body(b: Any) -> None:
    w = "decision"
    if not isinstance(b, dict):
        raise RecordError(f"{w}: body must be an object")
    _only(b, {"submission_id", "action", "target_kind", "target_key", "target_event_id", "dimension", "outcome_value",
              "person_id", "claimed_role", "reasoning", "evidence", "fingerprint_version", "evidence_fingerprint",
              "evidence_items", "supersedes", "withdraws", "reaffirms", "decided_at", "registry_seq",
              "registry_head_hash", "policy_sha256"}, w)
    sub = _req(b, "submission_id", str, w)
    if not 8 <= len(sub) <= 128:
        raise RecordError(f"{w}: submission_id must have 8-128 characters")
    action = _req(b, "action", str, w)
    if action not in DECISION_ACTIONS:
        raise RecordError(f"{w}: unknown action {action!r}")
    if _req(b, "target_kind", str, w) not in TARGET_KINDS:
        raise RecordError(f"{w}: unknown target_kind {b['target_kind']!r}")
    _req(b, "target_key", str, w, nonempty=True)
    _req(b, "target_event_id", str, w, nullable=True)
    if _req(b, "dimension", str, w) not in DIMENSIONS:
        raise RecordError(f"{w}: unknown dimension {b['dimension']!r}")
    ov = _req(b, "outcome_value", str, w, nullable=True)
    if (action == "select_value") != (ov is not None):
        raise RecordError(f"{w}: outcome_value is required for select_value and forbidden otherwise")
    pid = _req(b, "person_id", str, w)
    if pid == AUTOMATED_PRINCIPAL:
        raise RecordError(f"{w}: the automated pipeline can never author a decision")
    _req(b, "claimed_role", str, w, nullable=True)
    _req(b, "reasoning", str, w, nonempty=True)
    check_evidence(_req(b, "evidence", list, w), w)
    fv = _req(b, "fingerprint_version", str, w, nullable=True)
    fp = _req(b, "evidence_fingerprint", str, w, nullable=True)
    items = _req(b, "evidence_items", list, w, nullable=True)
    needs_fp = action in OUTCOME_ACTIONS or action == "reaffirm"
    if needs_fp and (fv is None or fp is None or items is None):
        raise RecordError(f"{w}: {action} requires fingerprint_version, evidence_fingerprint and evidence_items")
    if action == "withdraw" and (fv or fp or items):
        raise RecordError(f"{w}: withdraw carries no evidence fingerprint")
    if items is not None:
        for i, it in enumerate(items):
            if not isinstance(it, dict) or set(it) != {"kind", "stable_id", "content_hash"} or \
                    not all(isinstance(it[k], str) for k in it) or not HEX64.fullmatch(it["content_hash"]):
                raise RecordError(f"{w}: evidence_items[{i}] must be {{kind, stable_id, content_hash}}")
    if needs_fp and action != "reaffirm" and not b["evidence"]:
        raise RecordError(f"{w}: {action} requires at least one evidence item")
    if action == "reaffirm" and not b["evidence"]:
        raise RecordError(f"{w}: reaffirm requires fresh evidence")
    sup = _req(b, "supersedes", list, w)
    if len(set(sup)) != len(sup) or any(not isinstance(s, str) or not s.startswith("dec_") for s in sup):
        raise RecordError(f"{w}: supersedes must be a list of distinct decision entry ids")
    if sup and action in ("note", "withdraw"):
        raise RecordError(f"{w}: {action} cannot supersede")
    wd = _req(b, "withdraws", str, w, nullable=True)
    if (action == "withdraw") != (wd is not None):
        raise RecordError(f"{w}: withdraws is required for withdraw and forbidden otherwise")
    ra = _req(b, "reaffirms", str, w, nullable=True)
    if (action == "reaffirm") != (ra is not None):
        raise RecordError(f"{w}: reaffirms is required for reaffirm and forbidden otherwise")
    _req(b, "decided_at", str, w, nullable=True)
    if _req(b, "registry_seq", int, w) < 0:
        raise RecordError(f"{w}: registry_seq must be >= 0")
    for k in ("registry_head_hash", "policy_sha256"):
        if not HEX64.fullmatch(_req(b, k, str, w)):
            raise RecordError(f"{w}: {k} must be a SHA-256 hex digest")


def check_registry_body(record_type: str, b: Any) -> None:
    w = record_type
    if not isinstance(b, dict):
        raise RecordError(f"{w}: body must be an object")
    if record_type == "bootstrap":
        _only(b, {"person", "roles", "scope", "valid_from_utc", "valid_to_utc", "external_approval_ref",
                  "grant_evidence", "reasoning"}, w)
        _person(_req(b, "person", dict, w), w)
        _roles(_req(b, "roles", list, w), w)
        _scope(_req(b, "scope", dict, w), w)
        _ts(b, "valid_from_utc", w)
        _ts(b, "valid_to_utc", w, nullable=True)
        _req(b, "external_approval_ref", str, w, nonempty=True)
        check_evidence(_req(b, "grant_evidence", list, w), w)
        _req(b, "reasoning", str, w, nonempty=True)
    elif record_type == "register_person":
        _only(b, {"person", "registered_by", "reasoning"}, w)
        _person(_req(b, "person", dict, w), w)
        _req(b, "registered_by", str, w)
        _req(b, "reasoning", str, w, nonempty=True)
    elif record_type == "correct_identity":
        _only(b, {"person_id", "display_name", "organisation", "contact_ref", "corrected_by", "reasoning"}, w)
        for k in ("person_id", "display_name", "corrected_by"):
            _req(b, k, str, w, nonempty=True)
        _req(b, "organisation", str, w, nullable=True)
        _req(b, "contact_ref", str, w, nullable=True)
        _req(b, "reasoning", str, w, nonempty=True)
    elif record_type == "grant":
        _only(b, {"person_id", "roles", "scope", "valid_from_utc", "valid_to_utc", "granted_by",
                  "external_approval_ref", "grant_evidence", "reasoning"}, w)
        _req(b, "person_id", str, w)
        _roles(_req(b, "roles", list, w), w)
        _scope(_req(b, "scope", dict, w), w)
        _ts(b, "valid_from_utc", w)
        _ts(b, "valid_to_utc", w, nullable=True)
        _req(b, "granted_by", str, w)
        _req(b, "external_approval_ref", str, w, nullable=True)
        check_evidence(_req(b, "grant_evidence", list, w), w)
        _req(b, "reasoning", str, w, nonempty=True)
    elif record_type == "revoke":
        _only(b, {"grant_id", "effective_from_utc", "retroactive", "revoked_by", "reasoning"}, w)
        _req(b, "grant_id", str, w)
        _ts(b, "effective_from_utc", w)
        _req(b, "retroactive", bool, w)
        _req(b, "revoked_by", str, w)
        _req(b, "reasoning", str, w, nonempty=True)
    elif record_type == "adopt_policy":
        _only(b, {"policy_text", "policy_sha256", "adopted_by", "reasoning"}, w)
        text = _req(b, "policy_text", str, w, nonempty=True)
        if canonical.sha256_hex(text.encode("utf-8")) != _req(b, "policy_sha256", str, w):
            raise RecordError(f"{w}: policy_sha256 does not match policy_text")
        _req(b, "adopted_by", str, w)
        _req(b, "reasoning", str, w, nonempty=True)
    elif record_type == "recovery":
        check_recovery_body(b)
    else:
        raise RecordError(f"unknown registry record type {record_type!r}")


def check_recovery_body(b: Any) -> None:
    w = "recovery"
    if not isinstance(b, dict):
        raise RecordError(f"{w}: body must be an object")
    _only(b, {"action", "details", "performed_by", "reasoning"}, w)
    if _req(b, "action", str, w) not in RECOVERY_ACTIONS:
        raise RecordError(f"{w}: unknown action {b['action']!r}")
    _req(b, "details", dict, w)
    _req(b, "performed_by", str, w, nonempty=True)
    _req(b, "reasoning", str, w, nonempty=True)


def check_genesis_body(kind: str, b: Any) -> None:
    if not isinstance(b, dict) or set(b) != {"log_kind", "ledger_format", "created_by"} or b["log_kind"] != kind \
            or b["ledger_format"] != 1:
        raise RecordError(f"genesis: invalid body for log {kind!r}")


def check_body(kind: str, record_type: str, body: Any) -> None:
    if record_type not in RECORD_TYPES[kind]:
        raise RecordError(f"record type {record_type!r} is not allowed in the {kind} log")
    if record_type == "genesis":
        check_genesis_body(kind, body)
    elif record_type == "decision":
        check_decision_body(body)
    elif record_type == "recovery":
        check_recovery_body(body)
    else:
        check_registry_body(record_type, body)
