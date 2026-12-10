"""Hash-chained JSONL logs: strict parsing of the committed prefix and classification of any uncommitted tail.

Reading never writes. The committed part of a log is exactly the first ``head.byte_length`` bytes named by the
governance HEAD; bytes after it are an *uncommitted tail* (an append interrupted before the HEAD was published, or an
in-flight append when read without the lock). A tail is classified as

* ``complete``  - one or more complete, valid records that continue the chain (interrupted between line write and HEAD
  publication). Never applied automatically; explicit recovery may commit or discard them.
* ``partial``   - anything else (a torn final line, garbage, a record that does not chain). Never truncated
  automatically; explicit recovery quarantines the file and discards the tail.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import canonical
from .records import ENVELOPE_KEYS, TS, RecordError, check_body, entry_id, genesis_hash, record_hash


@dataclass
class ParsedLog:
    kind: str
    records: list[dict[str, Any]] = field(default_factory=list)
    lines: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    committed: bytes = b""
    tail: bytes = b""
    tail_status: str = "none"                   # none | complete | partial
    tail_records: list[dict[str, Any]] = field(default_factory=list)


def check_record(kind: str, line: str, index: int, prev: dict[str, Any] | None, log_id: str | None,
                 seen_ids: set[str]) -> tuple[dict[str, Any] | None, str | None]:
    """Validate one line as record number ``index``. Returns (record, problem)."""
    try:
        env = json.loads(line)
    except ValueError as exc:
        return None, f"seq {index}: not valid JSON ({exc})"
    if not isinstance(env, dict) or set(env) != set(ENVELOPE_KEYS):
        return None, f"seq {index}: envelope fields are not exactly {ENVELOPE_KEYS}"
    if not canonical.is_canonical_line(line):
        return None, f"seq {index}: line is not in canonical form (edited by hand?)"
    if env["log"] != kind:
        return None, f"seq {index}: record belongs to log {env['log']!r}, not {kind!r}"
    if not isinstance(env["seq"], int) or env["seq"] != index:
        return None, f"seq {index}: found seq {env['seq']!r} (duplicate, missing or reordered record - divergent history)"
    if log_id is not None and env["log_id"] != log_id:
        return None, f"seq {index}: log_id {env['log_id']!r} differs from the log's {log_id!r} (records spliced from another log)"
    expected_prev = genesis_hash(kind, env["log_id"]) if prev is None else prev["record_hash"]
    if env["prev_hash"] != expected_prev:
        return None, f"seq {index}: prev_hash does not chain to the previous record (broken chain)"
    if record_hash(env) != env["record_hash"]:
        return None, f"seq {index}: record_hash does not match the record content (altered record)"
    if not isinstance(env["recorded_at_utc"], str) or not TS.fullmatch(env["recorded_at_utc"]):
        return None, f"seq {index}: invalid recorded_at_utc"
    if (index == 0) != (env["record_type"] == "genesis"):
        return None, f"seq {index}: genesis must be exactly the first record"
    try:
        check_body(kind, env["record_type"], env["body"])
    except RecordError as exc:
        return None, f"seq {index}: malformed record: {exc}"
    if entry_id(env["record_type"], env["body"]) != env["entry_id"]:
        return None, f"seq {index}: entry_id does not match the body"
    if env["entry_id"] in seen_ids:
        return None, f"seq {index}: duplicate entry_id {env['entry_id']}"
    return env, None


def parse_bytes(kind: str, data: bytes, *, require_terminated: bool = True) -> tuple[list[dict], list[str], list[str]]:
    """Parse a complete byte sequence of records. Returns (records, lines, problems)."""
    records: list[dict] = []
    lines: list[str] = []
    problems: list[str] = []
    if not data:
        return records, lines, ["log is empty (no genesis record)"]
    if require_terminated and not data.endswith(b"\n"):
        problems.append("last record is not LF-terminated")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        return records, lines, [f"log is not valid UTF-8 ({exc})"]
    raw_lines = text.split("\n")
    if raw_lines and raw_lines[-1] == "":
        raw_lines.pop()
    seen: set[str] = set()
    log_id = None
    for i, line in enumerate(raw_lines):
        rec, problem = check_record(kind, line, i, records[-1] if records else None, log_id, seen)
        if problem:
            problems.append(problem)
            break
        log_id = rec["log_id"]
        seen.add(rec["entry_id"])
        records.append(rec)
        lines.append(line)
    return records, lines, problems


def classify_tail(kind: str, tail: bytes, last: dict[str, Any], seen: set[str]) -> tuple[str, list[dict]]:
    if not tail:
        return "none", []
    if not tail.endswith(b"\n"):
        return "partial", []
    try:
        lines = tail.decode("utf-8").split("\n")[:-1]
    except UnicodeDecodeError:
        return "partial", []
    recs: list[dict] = []
    prev = last
    seen = set(seen)
    for line in lines:
        rec, problem = check_record(kind, line, prev["seq"] + 1, prev, prev["log_id"], seen)
        if problem:
            return "partial", []
        seen.add(rec["entry_id"])
        recs.append(rec)
        prev = rec
    return "complete", recs


def read_committed(kind: str, path: Path, head: dict[str, Any]) -> ParsedLog:
    """Read the committed prefix named by ``head`` (``log_id``, ``seq``, ``byte_length``, ``record_hash``)."""
    out = ParsedLog(kind)
    if not path.is_file():
        out.problems.append(f"{kind} log is missing: {path}")
        return out
    data = path.read_bytes()
    n = head["byte_length"]
    if len(data) < n:
        out.problems.append(f"{kind} log is shorter ({len(data)} bytes) than its committed head ({n} bytes): "
                            "truncated or replaced by an older copy")
        return out
    out.committed, out.tail = data[:n], data[n:]
    out.records, out.lines, problems = parse_bytes(kind, out.committed)
    out.problems += problems
    if problems:
        return out
    last = out.records[-1]
    if last["seq"] != head["seq"] or last["record_hash"] != head["record_hash"] or last["log_id"] != head["log_id"]:
        out.problems.append(f"{kind} log does not end at the committed head (seq {head['seq']}, hash "
                            f"{head['record_hash'][:12]}): divergent history")
        return out
    out.tail_status, out.tail_records = classify_tail(kind, out.tail, last, {r["entry_id"] for r in out.records})
    return out


def serialize(env: dict[str, Any]) -> bytes:
    return canonical.dumps_bytes(env) + b"\n"
