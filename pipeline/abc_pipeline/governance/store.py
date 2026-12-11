"""Local single-writer governance storage (M4B.2).

Layout (both directories are Git-ignored and live OUTSIDE the database output directory)::

    pipeline/decisions/review_decisions.jsonl      decision ledger (hash-chained, append-only)
    pipeline/governance/authorities.jsonl          authority registry (hash-chained, append-only)
    pipeline/governance/HEAD.json                  committed head of BOTH logs + adopted policy hash (state_hash chain)
    pipeline/governance/policy.toml                working copy of the adopted policy (must equal the adopted text)
    pipeline/governance/.lock                      exclusive writer lock
    pipeline/governance/quarantine/                byte-exact copies of anything recovery replaced

Protocols
---------
* **Commit point.** A record is committed only when HEAD.json (written to a temporary file, fsynced, ``os.replace``d)
  names it. HEAD covers the decision ledger, the registry and the policy together, so a reader that takes HEAD and
  reads each log up to the byte length HEAD names always obtains one consistent governance revision.
* **Consistent read** (:meth:`GovernanceStore.read_state`, used by snapshot builds): take the lock (waits briefly; a
  writer holds it only for one append), read HEAD, read exactly the committed prefix of each log, verify both chains,
  the HEAD hashes, the registry replay and that ``policy.toml`` equals the adopted text. Under the lock any byte after
  the committed prefix is crash residue and the read is refused until explicit recovery. Without the lock (``verify``)
  such bytes are reported as a possible in-flight write.
* **Append** (:meth:`append_decision`, :meth:`append_registry`, :meth:`adopt_policy`): acquire the lock, re-read and
  fully verify the committed ledger, registry and policy **under the lock**, validate the new record against that
  state, write one LF-terminated line with a single ``O_APPEND`` write + fsync, write the policy file if adopting,
  publish the new HEAD, re-read and verify, release.
* **Nothing is repaired silently.** Damage raises :class:`GovernanceError`; only :meth:`recover` (explicit, with a
  confirmation string) changes files, after copying the originals into ``quarantine/``, and it appends a ``recovery``
  record that documents what was discarded or committed.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Sequence

from .. import __version__
from . import canonical
from .authority import RegistryState
from .chainlog import ParsedLog, parse_bytes, read_committed, serialize
from .definitions import PolicyError, definition_hashes, parse_policy, referenced_definitions
from .lock import GovernanceLock, LockHeldError
from .definitions import AUTOMATED_PRINCIPAL
from .records import (PERSON_ID, RecordError, check_body, entry_id, genesis_hash, record_hash, utc_text)

DECISIONS_FILE = "review_decisions.jsonl"
REGISTRY_FILE = "authorities.jsonl"
HEAD_FILE = "HEAD.json"
POLICY_FILE = "policy.toml"
INIT_MARKER = "INITIALIZING.json"
QUARANTINE = "quarantine"
RECOVERY_CONFIRMATION = "I_REVIEWED_THE_DAMAGE_AND_ACCEPT_THIS_RECOVERY"
NEW_SYSTEM_CONFIRMATION = "THIS_IS_A_NEW_GOVERNANCE_SYSTEM"
HEAD_KEYS = ("head_format", "state_seq", "decisions", "authorities", "policy_sha256", "previous_state_hash", "state_hash")
RECOVERY_DIR = ".recovery"
PLAN_FILE = "PLAN.json"
STAGED = {"decisions": "decisions.jsonl", "authorities": "authorities.jsonl", "policy": "policy.toml",
          "head": "HEAD.json"}
COMPLETE_ACTION = "complete_interrupted_recovery"


class GovernanceError(RuntimeError):
    def __init__(self, what: str, problems: list[str]):
        self.what, self.problems = what, list(problems)
        super().__init__(f"Governance {what}:\n  - " + "\n  - ".join(self.problems) +
                         "\nNothing was repaired, truncated or discarded automatically.")


class GovernanceNotInitialized(GovernanceError):
    pass


@dataclass
class GovernanceState:
    head: dict[str, Any]
    head_text: str
    decisions: ParsedLog
    authorities: ParsedLog
    policy_text: str
    policy: dict[str, Any]
    registry: RegistryState
    warnings: list[str] = field(default_factory=list)

    @property
    def state_hash(self) -> str:
        return self.head["state_hash"]

    def manifest_block(self) -> dict[str, Any]:
        """Identity of this governance revision, as recorded in a development snapshot manifest."""
        defs = definition_hashes()
        return {
            "state_hash": self.head["state_hash"], "state_seq": self.head["state_seq"],
            "decisions": dict(self.head["decisions"]), "authorities": dict(self.head["authorities"]),
            "policy_sha256": self.head["policy_sha256"], "policy_id": self.policy["policy_id"],
            "definitions": {k: defs[k] for k in referenced_definitions(self.policy)},
        }


# --------------------------------------------------------------------------- #
# Low-level durable writes (module functions so tests can inject faults)
# --------------------------------------------------------------------------- #
def _fsync_dir(path: Path) -> None:
    if os.name == "nt":       # directory handles cannot be fsynced on Windows; os.replace is still atomic on NTFS
        return
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _append_bytes(path: Path, data: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0))
    try:
        view = memoryview(data)
        while view:
            n = os.write(fd, view)
            view = view[n:]
        os.fsync(fd)
    finally:
        os.close(fd)


def _atomic_write(path: Path, data: bytes) -> None:
    tmp = path.with_name(f"{path.name}.tmp-{uuid.uuid4().hex}")
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()
    _fsync_dir(path.parent)


def _publish_head(path: Path, head: dict[str, Any]) -> None:
    _atomic_write(path, canonical.dumps_bytes(head) + b"\n")


def make_head(prev: dict[str, Any] | None, decisions: dict[str, Any], authorities: dict[str, Any],
              policy_sha256: str) -> dict[str, Any]:
    head = {"head_format": 1, "state_seq": 0 if prev is None else prev["state_seq"] + 1,
            "decisions": decisions, "authorities": authorities, "policy_sha256": policy_sha256,
            "previous_state_hash": None if prev is None else prev["state_hash"]}
    head["state_hash"] = canonical.digest(head)
    return head


def log_head(last: dict[str, Any], byte_length: int) -> dict[str, Any]:
    return {"log_id": last["log_id"], "seq": last["seq"], "byte_length": byte_length, "record_hash": last["record_hash"]}


def _finish_recovery(staging: Path) -> None:
    """Remove the staging directory of a completed recovery (PLAN first: from then on the recovery is complete)."""
    (staging / PLAN_FILE).unlink()
    shutil.rmtree(staging)


def head_bytes(head: dict[str, Any]) -> bytes:
    return canonical.dumps_bytes(head) + b"\n"


def validate_candidate(files: dict[str, bytes], *, performer: str | None = None) -> list[str]:
    """Full structural AND semantic validation of a complete candidate governance state (both logs, policy text,
    HEAD) before anything is published: chains, record schemas, HEAD consistency, registry replay (every entry
    valid), adopted policy, and that the performer of a recovery is a registered person."""
    problems: list[str] = []
    head, p = parse_head(files["head"].decode("utf-8", "replace").rstrip("\n"))
    if head is None:
        return [f"candidate HEAD: {x}" for x in p]
    recs: dict[str, list[dict]] = {}
    for kind in ("decisions", "authorities"):
        data = files[kind]
        r, _lines, pr = parse_bytes(kind, data)
        problems += [f"candidate {kind} log: {x}" for x in pr]
        if not pr:
            h, last = head[kind], r[-1]
            if (last["log_id"], last["seq"], last["record_hash"], len(data)) != \
                    (h["log_id"], h["seq"], h["record_hash"], h["byte_length"]):
                problems.append(f"candidate {kind} log does not end exactly at the candidate HEAD")
        recs[kind] = r
    if problems:
        return problems
    reg = RegistryState.build(recs["authorities"])
    problems += [f"candidate registry seq {s} ({i}): {why}" for s, i, why in reg.invalid_entries]
    current = reg.current_policy()
    if current is None:
        problems.append("candidate registry has no adopted policy")
    elif current[1] != head["policy_sha256"]:
        problems.append("candidate HEAD names a policy that is not the last validly adopted policy")
    if canonical.sha256_hex(files["policy"]) != head["policy_sha256"]:
        problems.append("candidate policy file is not the adopted policy text")
    else:
        try:
            parse_policy(files["policy"].decode("utf-8"))
        except (PolicyError, UnicodeDecodeError) as exc:
            problems.append(f"candidate policy: {exc}")
    if performer is not None and performer not in reg.persons:
        problems.append(f"recovery performer {performer!r} is not a registered person in the resulting registry")
    return problems


def parse_head(text: str) -> tuple[dict[str, Any] | None, list[str]]:
    try:
        head = json.loads(text)
    except ValueError as exc:
        return None, [f"{HEAD_FILE} is not valid JSON ({exc})"]
    if not isinstance(head, dict) or set(head) != set(HEAD_KEYS):
        return None, [f"{HEAD_FILE} fields are not exactly {HEAD_KEYS}"]
    if canonical.digest({k: v for k, v in head.items() if k != "state_hash"}) != head["state_hash"]:
        return None, [f"{HEAD_FILE}: state_hash does not match its content (altered head)"]
    return head, []


# --------------------------------------------------------------------------- #
class GovernanceStore:
    def __init__(self, decisions_dir: Path, governance_dir: Path, *, clock: Callable[[], dt.datetime] | None = None,
                 lock_timeout: float = 5.0, witness_dirs: Sequence[Path] = ()):
        self.decisions_dir, self.governance_dir = Path(decisions_dir), Path(governance_dir)
        # Development databases and backup targets whose snapshots/bundles witness committed governance states.
        # Initialisation refuses when they show a previous state; restoration must contain every head they reference.
        self.witness_dirs = tuple(Path(p) for p in witness_dirs)
        self.clock = clock or (lambda: dt.datetime.now(dt.timezone.utc))
        self.lock_timeout = lock_timeout

    # paths
    @property
    def ledger_path(self) -> Path:
        return self.decisions_dir / DECISIONS_FILE

    @property
    def registry_path(self) -> Path:
        return self.governance_dir / REGISTRY_FILE

    @property
    def head_path(self) -> Path:
        return self.governance_dir / HEAD_FILE

    @property
    def policy_path(self) -> Path:
        return self.governance_dir / POLICY_FILE

    @property
    def quarantine_dir(self) -> Path:
        return self.governance_dir / QUARANTINE

    def _path(self, kind: str) -> Path:
        return self.ledger_path if kind == "decisions" else self.registry_path

    def lock(self, purpose: str = "write") -> GovernanceLock:
        self.governance_dir.mkdir(parents=True, exist_ok=True)
        return GovernanceLock(self.governance_dir, timeout=self.lock_timeout, purpose=purpose)

    def _now(self) -> dt.datetime:
        now = self.clock()
        if now.tzinfo is None:
            raise ValueError("clock must return timezone-aware UTC datetimes")
        return now.astimezone(dt.timezone.utc)

    def existing_files(self) -> list[Path]:
        """Governance files present (lock files and the quarantine folder excluded)."""
        out = []
        for root in (self.decisions_dir, self.governance_dir):
            if root.is_dir():
                for p in root.iterdir():
                    if p.name in (".lock", QUARANTINE):
                        continue
                    out.append(p)
        return sorted(out)

    # ------------------------------------------------------------------ reading
    def _read(self, *, strict_tails: bool, ignore_plan: bool = False) -> GovernanceState:
        if not ignore_plan and (self.governance_dir / RECOVERY_DIR / PLAN_FILE).exists():
            raise GovernanceError("recovery incomplete", [
                f"{RECOVERY_DIR}/{PLAN_FILE} is present: a recovery or restoration was interrupted after its plan became "
                "durable. Its result is NOT committed and NOT audited until recover('complete_interrupted_recovery') "
                "rolls it forward from the staged, hash-verified files."])
        if (self.governance_dir / INIT_MARKER).exists():
            raise GovernanceError("initialisation incomplete", [
                f"{INIT_MARKER} is present: a previous initialisation did not finish. Inspect the files; "
                "abandon_initialization() preserves them in quarantine."])
        if not self.head_path.is_file():
            files = self.existing_files()
            if not files:
                raise GovernanceNotInitialized("not initialised", [
                    f"no governance state in {self.decisions_dir} / {self.governance_dir}"])
            raise GovernanceError("head missing", [
                f"{HEAD_FILE} is missing but governance files exist ({', '.join(p.name for p in files)}); "
                "restore from a verified backup or run recover('rebuild_head')"])
        head_text = self.head_path.read_text(encoding="utf-8")
        head, problems = parse_head(head_text.rstrip("\n"))
        if head is None:
            raise GovernanceError("head damaged", problems)
        dec = read_committed("decisions", self.ledger_path, head["decisions"])
        auth = read_committed("authorities", self.registry_path, head["authorities"])
        problems = dec.problems + auth.problems
        if problems:
            raise GovernanceError("integrity failure", problems)
        warnings = []
        for p in (dec, auth):
            if p.tail_status != "none":
                msg = (f"{p.kind} log has an uncommitted tail ({len(p.tail)} bytes, {p.tail_status}"
                       f"{', ' + str(len(p.tail_records)) + ' complete record(s)' if p.tail_records else ''})")
                if strict_tails:
                    problems.append(msg + "; an interrupted write - run recover() explicitly")
                else:
                    warnings.append(msg + "; possibly an in-flight write (read without the lock)")
        if problems:
            raise GovernanceError("uncommitted data", problems)
        registry = RegistryState.build(auth.records)
        if registry.invalid_entries:
            raise GovernanceError("invalid registry", [f"registry seq {s} ({i}): {why}"
                                                       for s, i, why in registry.invalid_entries])
        current = registry.current_policy()
        if current is None:
            raise GovernanceError("policy", ["no policy has been adopted"])
        if current[1] != head["policy_sha256"]:
            raise GovernanceError("policy", ["HEAD names a policy that is not the last adopted one"])
        if not self.policy_path.is_file():
            raise GovernanceError("policy", [f"{POLICY_FILE} is missing (the adopted text is in the registry; "
                                             "recover('restore_policy_file') rewrites it)"])
        file_sha = canonical.sha256_hex(self.policy_path.read_bytes())
        if file_sha != head["policy_sha256"]:
            raise GovernanceError("policy", [
                f"{POLICY_FILE} (sha256 {file_sha[:16]}) differs from the adopted policy ({head['policy_sha256'][:16]}): "
                "an unadopted edit is never applied - adopt it with adopt_policy() or restore the adopted file"])
        try:
            policy = parse_policy(current[2])
        except PolicyError as exc:
            raise GovernanceError("policy", [str(exc)]) from exc
        return GovernanceState(head, head_text, dec, auth, current[2], policy, registry, warnings)

    def read_state(self, *, lock: bool = True) -> GovernanceState:
        """Consistent governance revision. With ``lock`` (default) the read waits for the writer lock, so ledger,
        registry and policy are captured from one committed HEAD and any residue is classified definitively."""
        if not lock:
            return self._read(strict_tails=False)
        with self.lock("read"):
            return self._read(strict_tails=True)

    def status(self) -> dict[str, Any]:
        """Read-only diagnosis; never raises for damage and never writes."""
        try:
            st = self._read(strict_tails=False)
        except GovernanceNotInitialized:
            return {"state": "uninitialized", "problems": [], "warnings": []}
        except GovernanceError as exc:
            state = {"initialisation incomplete": "initialization_incomplete",
                     "recovery incomplete": "recovery_incomplete"}.get(exc.what, "damaged")
            return {"state": state, "problems": exc.problems, "warnings": []}
        return {"state": "initialized", "problems": [], "warnings": st.warnings, "state_hash": st.state_hash,
                "decisions_seq": st.head["decisions"]["seq"], "authorities_seq": st.head["authorities"]["seq"],
                "disclosures": st.registry.disclosures(self._now())}

    # ------------------------------------------------------------------ initialisation
    def initialize(self, *, bootstrap: dict[str, Any], policy_text: str, adoption_reasoning: str, confirm: str,
                   previous_state_witnesses: list[Path] = ()) -> GovernanceState:
        """Create a NEW governance system. Refused when any governance file exists, when an initialisation is
        incomplete, or when a witness (a development database whose snapshots reference governance, or a backup
        target containing bundles) shows that a previous governance state is expected - restore it instead."""
        if confirm != NEW_SYSTEM_CONFIRMATION:
            raise GovernanceError("initialisation refused", [f"pass confirm={NEW_SYSTEM_CONFIRMATION!r}"])
        problems = []
        if self.existing_files():
            problems.append("governance files already exist: " + ", ".join(p.name for p in self.existing_files()))
        from .backup import witnesses_of_previous_state
        problems += witnesses_of_previous_state(list(previous_state_witnesses) + list(self.witness_dirs))
        if problems:
            raise GovernanceError("initialisation refused (a previous governance state is expected or present; "
                                  "restore it from a verified backup instead)", problems)
        try:
            parse_policy(policy_text)
            check_body("authorities", "bootstrap", bootstrap)
        except (PolicyError, RecordError) as exc:
            raise GovernanceError("initialisation refused", [str(exc)]) from exc
        self.decisions_dir.mkdir(parents=True, exist_ok=True)
        self.governance_dir.mkdir(parents=True, exist_ok=True)
        with self.lock("initialise"):
            marker = self.governance_dir / INIT_MARKER
            _atomic_write(marker, json.dumps({"started_utc": utc_text(self._now())}).encode())
            now = utc_text(self._now())
            dec_recs = [self._genesis("decisions", now)]
            auth_recs = [self._genesis("authorities", now)]
            auth_recs.append(self._chain(auth_recs[-1], "bootstrap", bootstrap, now))
            adopt = {"policy_text": policy_text, "policy_sha256": canonical.sha256_hex(policy_text.encode("utf-8")),
                     "adopted_by": bootstrap["person"]["person_id"], "reasoning": adoption_reasoning}
            auth_recs.append(self._chain(auth_recs[-1], "adopt_policy", adopt, now))
            try:
                RegistryState.build(auth_recs, strict=True)
            except ValueError as exc:
                raise GovernanceError("initialisation refused", [str(exc)]) from exc
            dec_bytes = b"".join(serialize(r) for r in dec_recs)
            auth_bytes = b"".join(serialize(r) for r in auth_recs)
            _atomic_write(self.ledger_path, dec_bytes)
            _atomic_write(self.registry_path, auth_bytes)
            _atomic_write(self.policy_path, policy_text.encode("utf-8"))
            head = make_head(None, log_head(dec_recs[-1], len(dec_bytes)), log_head(auth_recs[-1], len(auth_bytes)),
                             adopt["policy_sha256"])
            _publish_head(self.head_path, head)
            marker.unlink()
            return self._read(strict_tails=True)

    def abandon_initialization(self, *, confirm: str, reason: str) -> Path:
        """Move the files of an unfinished initialisation into quarantine (nothing is deleted)."""
        if confirm != RECOVERY_CONFIRMATION:
            raise GovernanceError("refused", [f"pass confirm={RECOVERY_CONFIRMATION!r}"])
        if not (self.governance_dir / INIT_MARKER).exists():
            raise GovernanceError("refused", ["no unfinished initialisation"])
        with self.lock("abandon-init"):
            dest = self.quarantine_dir / f"{self._stamp()}-abandoned-initialisation"
            dest.mkdir(parents=True)
            for p in self.existing_files():
                shutil.move(str(p), dest / f"{p.parent.name}__{p.name}")
            (dest / "REASON.json").write_text(json.dumps({"reason": reason}), encoding="utf-8")
            return dest

    # ------------------------------------------------------------------ appending
    def _genesis(self, kind: str, now: str) -> dict[str, Any]:
        log_id = str(uuid.uuid4())
        body = {"log_kind": kind, "ledger_format": 1, "created_by": f"abc_pipeline {__version__}"}
        env = {"log": kind, "log_id": log_id, "seq": 0, "prev_hash": genesis_hash(kind, log_id),
               "record_type": "genesis", "entry_id": entry_id("genesis", body), "recorded_at_utc": now, "body": body}
        env["record_hash"] = record_hash(env)
        return env

    @staticmethod
    def _chain(prev: dict[str, Any], record_type: str, body: dict[str, Any], now: str) -> dict[str, Any]:
        env = {"log": prev["log"], "log_id": prev["log_id"], "seq": prev["seq"] + 1, "prev_hash": prev["record_hash"],
               "record_type": record_type, "entry_id": entry_id(record_type, body), "recorded_at_utc": now,
               "body": body}
        env["record_hash"] = record_hash(env)
        return env

    def _commit(self, st: GovernanceState, kind: str, record_type: str, body: dict[str, Any], now: str,
                policy_text: str | None = None) -> dict[str, Any]:
        """Write one record and publish HEAD. Caller holds the lock and validated ``body`` against ``st``."""
        parsed = st.decisions if kind == "decisions" else st.authorities
        try:
            check_body(kind, record_type, body)
        except RecordError as exc:
            raise GovernanceError("record refused", [str(exc)]) from exc
        env = self._chain(parsed.records[-1], record_type, body, now)
        if env["entry_id"] in {r["entry_id"] for r in parsed.records}:
            raise GovernanceError("record refused", [f"duplicate entry_id {env['entry_id']} (already recorded)"])
        line = serialize(env)
        _append_bytes(self._path(kind), line)
        policy_sha = st.head["policy_sha256"]
        if policy_text is not None:
            _atomic_write(self.policy_path, policy_text.encode("utf-8"))
            policy_sha = canonical.sha256_hex(policy_text.encode("utf-8"))
        heads = {"decisions": dict(st.head["decisions"]), "authorities": dict(st.head["authorities"])}
        heads[kind] = log_head(env, heads[kind]["byte_length"] + len(line))
        _publish_head(self.head_path, make_head(st.head, heads["decisions"], heads["authorities"], policy_sha))
        after = self._read(strict_tails=True)
        if (after.decisions if kind == "decisions" else after.authorities).records[-1]["entry_id"] != env["entry_id"]:
            raise GovernanceError("append verification failed", ["the committed head does not name the new record"])
        return env

    def append_decision(self, body: dict[str, Any], *, context: Any = None, allow_inert: bool = False) -> dict[str, Any]:
        """Append a human review decision. Registry and policy bindings are filled from the state read under the
        lock. With ``context`` (an EvidenceContext) the target must exist and the evidence fingerprint must equal the
        current one. A decision that would be inert (invalid reference / unauthorized) is refused unless
        ``allow_inert``."""
        from .engine import new_decision_guard, preview_decision
        with self.lock("append-decision"):
            st = self._read(strict_tails=True)
            full = dict(body)
            full["registry_seq"] = st.head["authorities"]["seq"]
            full["registry_head_hash"] = st.head["authorities"]["record_hash"]
            full["policy_sha256"] = st.head["policy_sha256"]
            try:
                check_body("decisions", "decision", full)
            except RecordError as exc:
                raise GovernanceError("decision refused", [str(exc)]) from exc
            guard = new_decision_guard(st.policy, full, context)      # not waivable by allow_inert
            if guard:
                raise GovernanceError("decision refused", guard)
            now = utc_text(self._now())
            problems = preview_decision(st, full, now, context)
            if problems and not allow_inert:
                raise GovernanceError("decision refused", problems)
            return self._commit(st, "decisions", "decision", full, now)

    def append_registry(self, record_type: str, body: dict[str, Any]) -> dict[str, Any]:
        """Append an authority-registry entry; invalid entries are refused (never stored)."""
        if record_type in ("bootstrap", "adopt_policy", "recovery", "genesis"):
            raise GovernanceError("record refused", [f"{record_type} entries are written only by their dedicated "
                                                     "operations"])
        with self.lock("append-registry"):
            st = self._read(strict_tails=True)
            now = utc_text(self._now())
            self._validate_registry(st, record_type, body, now)
            return self._commit(st, "authorities", record_type, body, now)

    def adopt_policy(self, policy_text: str, *, adopted_by: str, reasoning: str) -> dict[str, Any]:
        try:
            parse_policy(policy_text)
        except PolicyError as exc:
            raise GovernanceError("policy refused", [str(exc)]) from exc
        body = {"policy_text": policy_text, "policy_sha256": canonical.sha256_hex(policy_text.encode("utf-8")),
                "adopted_by": adopted_by, "reasoning": reasoning}
        with self.lock("adopt-policy"):
            st = self._read(strict_tails=True)
            now = utc_text(self._now())
            self._validate_registry(st, "adopt_policy", body, now)
            return self._commit(st, "authorities", "adopt_policy", body, now, policy_text=policy_text)

    def _validate_registry(self, st: GovernanceState, record_type: str, body: dict[str, Any], now: str) -> None:
        try:
            check_body("authorities", record_type, body)
        except RecordError as exc:
            raise GovernanceError("registry entry refused", [str(exc)]) from exc
        candidate = self._chain(st.authorities.records[-1], record_type, body, now)
        state = RegistryState.build(st.authorities.records)
        problem = state.apply(candidate)
        if problem:
            raise GovernanceError("registry entry refused", [problem])

    # ------------------------------------------------------------------ recovery
    #
    # Transaction protocol shared by recover(), rebuild_head and backup.restore():
    #   1. under the lock, build the COMPLETE candidate state in memory: both logs (including the recovery audit
    #      record), the policy text and the new HEAD; validate it structurally and semantically (validate_candidate).
    #      A refusal changes nothing.
    #   2. copy every original that will be replaced or removed into quarantine/ (write-once, verified).
    #   3. stage the candidate files in .recovery/ and write .recovery/PLAN.json atomically (hashes of every staged
    #      file). From this point the operation is decided and can only be rolled FORWARD.
    #   4. install the staged files, remove superseded extra files, publish HEAD (the commit point: the state change
    #      and its audit record become committed together), re-read and verify, then remove .recovery/.
    # While PLAN.json exists every read and write is refused ("recovery incomplete"); an interrupted operation can
    # never look committed or audited. recover("complete_interrupted_recovery") re-verifies the staged bytes against
    # PLAN.json, re-validates them, and finishes step 4 deterministically.
    def _stamp(self) -> str:
        return self._now().strftime("%Y%m%dT%H%M%S%fZ")

    @property
    def staging_dir(self) -> Path:
        return self.governance_dir / RECOVERY_DIR

    def _quarantine(self, path: Path, label: str) -> dict[str, Any]:
        """Copy one file into quarantine (write-once, verified). Returns its audit description."""
        return self._write_capture(self._capture(path, label, self._stamp()))

    def _capture(self, path: Path, label: str, stamp: str) -> dict[str, Any]:
        """Plan a byte-exact quarantine copy of a file or directory (its name is known before anything is written)."""
        if path.is_dir():
            files = {p.relative_to(path).as_posix(): p.read_bytes() for p in sorted(path.rglob("*")) if p.is_file()}
            digest = canonical.digest({k: canonical.sha256_hex(v) for k, v in files.items()})
            dest = self.quarantine_dir / f"{stamp}-{label}-{digest[:16]}"
            return {"source": path, "dest": dest, "files": files,
                    "info": {"original": f"{path.parent.name}/{path.name}", "quarantined_as": dest.name,
                             "directory": True, "sha256": digest,
                             "file_sha256": {k: canonical.sha256_hex(v) for k, v in files.items()}}}
        data = path.read_bytes()
        digest = canonical.sha256_hex(data)
        dest = self.quarantine_dir / f"{stamp}-{label}-{digest[:16]}{path.suffix}"
        return {"source": path, "dest": dest, "data": data,
                "info": {"original": f"{path.parent.name}/{path.name}", "quarantined_as": dest.name,
                         "sha256": digest, "size": len(data)}}

    def _write_capture(self, c: dict[str, Any]) -> dict[str, Any]:
        self.quarantine_dir.mkdir(parents=True, exist_ok=True)
        items = {"": c["data"]} if "data" in c else c["files"]
        for rel, data in items.items():
            dest = c["dest"] / rel if rel else c["dest"]
            if dest.exists() and dest.is_file() and dest.read_bytes() == data:
                continue                                   # identical copy already preserved
            dest.parent.mkdir(parents=True, exist_ok=True)
            with open(dest, "xb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            if dest.read_bytes() != data:
                raise GovernanceError("recovery aborted", [f"quarantine copy {dest.name} does not verify"])
        return c["info"]

    def _check_recovery_meta(self, action: str, performed_by: str, reasoning: str) -> None:
        """Validate recovery metadata before anything is read for modification or written."""
        problems = []
        try:
            check_body("authorities", "recovery", {"action": action, "details": {}, "performed_by": performed_by,
                                                   "reasoning": reasoning})
        except RecordError as exc:
            problems.append(str(exc))
        if isinstance(performed_by, str) and not PERSON_ID.fullmatch(performed_by):
            problems.append(f"performed_by {performed_by!r} is not a valid person id")
        if performed_by == AUTOMATED_PRINCIPAL:
            problems.append("the automated pipeline cannot perform a recovery")
        if isinstance(reasoning, str) and not reasoning.strip():
            problems.append("reasoning must not be blank")
        if problems:
            raise GovernanceError("recovery refused (invalid recovery metadata; nothing was changed)", problems)

    def _guard_staging(self) -> None:
        """Refuse when an interrupted recovery awaits completion; preserve plan-less staging debris in quarantine."""
        if (self.staging_dir / PLAN_FILE).exists():
            raise GovernanceError("recovery refused", [
                "an interrupted recovery awaits completion: run recover('complete_interrupted_recovery') first"])
        if self.staging_dir.exists():
            self._write_capture(self._capture(self.staging_dir, "unplanned-staging-debris", self._stamp()))
            shutil.rmtree(self.staging_dir)

    def _transact(self, *, action: str, logs: dict[str, bytes], records: dict[str, list[dict]], policy: bytes,
                  prev_head: dict[str, Any] | None, target: str, details: dict[str, Any], performed_by: str,
                  reasoning: str, captures: list[dict[str, Any]], remove: list[Path]) -> dict[str, Any]:
        """Build, validate and (only if valid) durably apply a recovery state with its audit record."""
        details = dict(details)
        details["quarantined"] = [c["info"] for c in captures]
        body = {"action": action, "details": details, "performed_by": performed_by, "reasoning": reasoning}
        try:
            check_body(target, "recovery", body)
            env = self._chain(records[target][-1], "recovery", body, utc_text(self._now()))
            line = serialize(env)
        except (RecordError, canonical.CanonicalError) as exc:
            raise GovernanceError("recovery refused (invalid recovery record; nothing was changed)", [str(exc)]) from exc
        files = {"decisions": logs["decisions"], "authorities": logs["authorities"], "policy": policy}
        files[target] = files[target] + line
        last = {k: records[k][-1] for k in ("decisions", "authorities")}
        last[target] = env
        head = make_head(prev_head, log_head(last["decisions"], len(files["decisions"])),
                         log_head(last["authorities"], len(files["authorities"])), canonical.sha256_hex(policy))
        files["head"] = head_bytes(head)
        problems = validate_candidate(files, performer=performed_by)
        if problems:
            raise GovernanceError("recovery refused: the resulting governance state would be invalid (nothing was "
                                  "changed; restore from a verified backup if the committed state is damaged)", problems)
        # 2. quarantine originals
        for c in captures:
            self._write_capture(c)
        # 3. stage + durable plan
        staging = self.staging_dir
        staging.mkdir(parents=True)
        for key, name in STAGED.items():
            _atomic_write(staging / name, files[key])
        plan = {"plan_format": 1, "action": action, "recovery_entry_id": env["entry_id"], "recovery_log": target,
                "state_hash": head["state_hash"],
                "files": {k: {"sha256": canonical.sha256_hex(v), "size": len(v)} for k, v in files.items()},
                "remove": [[("decisions" if p.parent == self.decisions_dir else "governance"), p.name] for p in remove],
                "quarantined": [c["info"]["quarantined_as"] for c in captures]}
        _atomic_write(staging / PLAN_FILE, (json.dumps(plan, indent=1, sort_keys=True) + "\n").encode("utf-8"))
        # 4. install + commit
        self._install(plan, files)
        return {**details, "action": action, "recovery_entry_id": env["entry_id"], "state_hash": head["state_hash"]}

    def _install(self, plan: dict[str, Any], files: dict[str, bytes]) -> None:
        roots = {"decisions": self.decisions_dir, "governance": self.governance_dir}
        for root, name in plan["remove"]:
            p = roots[root] / name
            if p.is_dir():
                shutil.rmtree(p)
            elif p.exists():
                p.unlink()
        self.decisions_dir.mkdir(parents=True, exist_ok=True)
        _atomic_write(self.ledger_path, files["decisions"])
        _atomic_write(self.registry_path, files["authorities"])
        _atomic_write(self.policy_path, files["policy"])
        head, problems = parse_head(files["head"].decode("utf-8").rstrip("\n"))
        if head is None:
            raise GovernanceError("recovery aborted", problems)
        _publish_head(self.head_path, head)
        st = self._read(strict_tails=True, ignore_plan=True)
        if st.head != head:
            raise GovernanceError("recovery verification failed", ["the published HEAD is not the planned HEAD"])
        _finish_recovery(self.staging_dir)

    def _complete_interrupted(self) -> dict[str, Any]:
        staging = self.staging_dir
        plan_path = staging / PLAN_FILE
        if not plan_path.is_file():
            raise GovernanceError("recovery refused", ["there is no interrupted recovery to complete"])
        try:
            plan = json.loads(plan_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise GovernanceError("recovery refused", [f"{PLAN_FILE} is unreadable ({exc}); the originals are in "
                                                       "quarantine - restore from a verified backup"]) from exc
        files, problems = {}, []
        for key, name in STAGED.items():
            path = staging / name
            data = path.read_bytes() if path.is_file() else None
            exp = plan["files"][key]
            if data is None or canonical.sha256_hex(data) != exp["sha256"] or len(data) != exp["size"]:
                problems.append(f"staged {name} is missing or differs from the plan")
            else:
                files[key] = data
        if not problems:
            problems = validate_candidate(files)
        if problems:
            raise GovernanceError("completion refused (staged state does not verify; originals are in quarantine - "
                                  "restore from a verified backup)", problems)
        self._install(plan, files)
        return {"action": COMPLETE_ACTION, "completed_action": plan["action"],
                "recovery_entry_id": plan["recovery_entry_id"], "state_hash": plan["state_hash"]}

    def recover(self, action: str, *, performed_by: str = "", reasoning: str = "", confirm: str) -> dict[str, Any]:
        """Explicit recovery (transactional, see the protocol above). Actions:

        * ``discard_uncommitted_tail`` - quarantine each log that has bytes after its committed head and rewrite it
          to exactly the committed prefix; the discarded bytes stay in quarantine (byte-exact).
        * ``commit_uncommitted_tail``  - only when every tail consists of complete, valid, chained records AND the
          resulting state is semantically valid: publish a HEAD that includes them.
        * ``rebuild_head``             - HEAD.json is missing: rebuild it from two complete, valid logs.
        * ``restore_policy_file``      - quarantine a policy.toml that differs from the adopted text and rewrite it.
        * ``complete_interrupted_recovery`` - roll an interrupted recovery/restoration forward from its durable plan.

        Each action (except completion, whose audit record is already part of the plan) commits a ``recovery``
        record atomically with its state change. Broken chains, altered records and divergent histories are refused:
        restore those from a verified backup.
        """
        if confirm != RECOVERY_CONFIRMATION:
            raise GovernanceError("recovery refused", [f"pass confirm={RECOVERY_CONFIRMATION!r}"])
        known = ("discard_uncommitted_tail", "commit_uncommitted_tail", "rebuild_head", "restore_policy_file")
        if action not in known + (COMPLETE_ACTION,):
            raise GovernanceError("recovery refused", [f"unknown action {action!r}"])
        if action != COMPLETE_ACTION:
            self._check_recovery_meta(action, performed_by, reasoning)
        with self.lock("recover"):
            if action == COMPLETE_ACTION:
                return self._complete_interrupted()
            self._guard_staging()
            if action == "rebuild_head":
                return self._rebuild_head(performed_by, reasoning)
            if not self.head_path.is_file():
                raise GovernanceError("recovery refused", [f"{HEAD_FILE} is missing: use rebuild_head or restore"])
            head, problems = parse_head(self.head_path.read_text(encoding="utf-8").rstrip("\n"))
            if head is None:
                raise GovernanceError("recovery refused", problems + ["restore from a verified backup"])
            dec = read_committed("decisions", self.ledger_path, head["decisions"])
            auth = read_committed("authorities", self.registry_path, head["authorities"])
            if dec.problems or auth.problems:
                raise GovernanceError("recovery refused (committed data is damaged; restore from a verified backup)",
                                      dec.problems + auth.problems)
            parsed = {"decisions": dec, "authorities": auth}
            if action == "restore_policy_file":
                tails = [f"{kind} log has {len(p.tail)} uncommitted byte(s) after its committed head ({p.tail_status})"
                         for kind, p in parsed.items() if p.tail_status != "none"]
                if tails:
                    # Fail closed: a policy-only recovery must never drop interrupted-write evidence as a side effect.
                    raise GovernanceError("recovery refused (nothing was changed)", tails + [
                        "resolve the interrupted write explicitly first with discard_uncommitted_tail or "
                        "commit_uncommitted_tail (each also restores the policy file to the adopted text), then retry"])
            stamp = self._stamp()
            logs = {k: p.committed for k, p in parsed.items()}
            records = {k: list(p.records) for k, p in parsed.items()}
            report: dict[str, Any] = {"logs": {}}
            captures: list[dict[str, Any]] = []
            if action == "discard_uncommitted_tail":
                for kind, p in parsed.items():
                    if p.tail_status == "none":
                        continue
                    c = self._capture(self._path(kind), f"{kind}-before-recovery", stamp)
                    captures.append(c)
                    report["logs"][kind] = {**c["info"], "tail_offset": len(p.committed), "tail_length": len(p.tail),
                                            "tail_sha256": canonical.sha256_hex(p.tail), "tail_status": p.tail_status,
                                            "discarded_entry_ids": [r["entry_id"] for r in p.tail_records]}
            elif action == "commit_uncommitted_tail":
                for kind, p in parsed.items():
                    if p.tail_status == "partial":
                        raise GovernanceError("recovery refused", [f"{kind}: the tail is not a sequence of complete "
                                                                   "valid records; use discard_uncommitted_tail"])
                    if p.tail_status == "complete":
                        logs[kind] = p.committed + p.tail
                        records[kind] += p.tail_records
                        report["logs"][kind] = {"committed_entry_ids": [r["entry_id"] for r in p.tail_records],
                                                "first_seq": p.tail_records[0]["seq"],
                                                "last_seq": p.tail_records[-1]["seq"]}
            if action != "restore_policy_file" and not report["logs"]:
                raise GovernanceError("recovery refused", ["there is no uncommitted tail"])
            current = RegistryState.build(records["authorities"]).current_policy()
            if current is None:
                raise GovernanceError("recovery refused", ["the resulting registry has no adopted policy"])
            policy = current[2].encode("utf-8")
            if not self.policy_path.is_file() or self.policy_path.read_bytes() != policy:
                if self.policy_path.is_file():
                    c = self._capture(self.policy_path, "policy-before-recovery", stamp)
                    captures.append(c)
                    report["policy_file"] = dict(c["info"])
                report.setdefault("policy_file", {})["rewritten_from_adopted_sha256"] = current[1]
            elif action == "restore_policy_file":
                raise GovernanceError("recovery refused", ["policy.toml already equals the adopted policy"])
            target = "decisions" if "decisions" in report["logs"] else "authorities"
            out = self._transact(action=action, logs=logs, records=records, policy=policy, prev_head=head,
                                 target=target, details=report, performed_by=performed_by, reasoning=reasoning,
                                 captures=captures, remove=[])
            out.pop("quarantined", None)
            return out

    def _rebuild_head(self, performed_by: str, reasoning: str) -> dict[str, Any]:
        if self.head_path.is_file():
            raise GovernanceError("recovery refused", [f"{HEAD_FILE} exists; rebuild_head only replaces a missing head"])
        logs, records = {}, {}
        for kind in ("decisions", "authorities"):
            path = self._path(kind)
            if not path.is_file():
                raise GovernanceError("recovery refused", [f"{kind} log is missing: restore from a verified backup"])
            data = path.read_bytes()
            recs, _lines, problems = parse_bytes(kind, data)
            if problems:
                raise GovernanceError("recovery refused", [f"{kind}: {p}" for p in problems] +
                                      ["only complete, valid logs can be re-headed; restore from a verified backup"])
            logs[kind], records[kind] = data, recs
        current = RegistryState.build(records["authorities"]).current_policy()
        if current is None:
            raise GovernanceError("recovery refused", ["the registry has no adopted policy"])
        policy = current[2].encode("utf-8")
        report: dict[str, Any] = {"logs": {k: {"seq": v[-1]["seq"], "byte_length": len(logs[k])}
                                           for k, v in records.items()},
                                  "note": "the previous HEAD was lost; every complete record present was treated as "
                                          "committed"}
        captures = []
        if self.policy_path.is_file() and self.policy_path.read_bytes() != policy:
            c = self._capture(self.policy_path, "policy-before-recovery", self._stamp())
            captures.append(c)
            report["policy_file"] = dict(c["info"])
        out = self._transact(action="rebuild_head", logs=logs, records=records, policy=policy, prev_head=None,
                             target="authorities", details=report, performed_by=performed_by, reasoning=reasoning,
                             captures=captures, remove=[])
        out.pop("quarantined", None)
        return out


__all__ = ["GovernanceStore", "GovernanceState", "GovernanceError", "GovernanceNotInitialized", "LockHeldError",
           "RECOVERY_CONFIRMATION", "NEW_SYSTEM_CONFIRMATION"]
