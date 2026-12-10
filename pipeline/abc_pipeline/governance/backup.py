"""Consistent governance backup bundles, verification and restoration (no cloud connection).

A bundle is one immutable directory ``govbundle-<state_seq>-<state_hash16>`` holding one committed governance
revision, captured under the writer lock::

    MANIFEST.json                         bundle format, state hash, HEAD, sha256 + size of every file
    decisions/review_decisions.jsonl      committed prefix of the decision ledger (byte-exact)
    governance/authorities.jsonl          committed prefix of the authority registry (byte-exact)
    governance/HEAD.json                  the committed head (byte-exact)
    governance/policy.toml                exact adopted policy text
    definitions/<id>.json                 canonical text of the rule/method definitions the policy references

The bundle is written to a temporary directory inside the target, verified by re-reading it from the target, then
renamed. Existing bundles are never overwritten or deleted. The target may later be a restricted company location
(possibly a OneDrive folder that receives finished bundles); it is never the operational ledger.
"""

from __future__ import annotations

import json
import os
import shutil
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .. import __version__
from . import canonical
from .authority import RegistryState
from .chainlog import parse_bytes
from .definitions import definition_hashes, definition_texts, parse_policy, referenced_definitions
from .records import utc_text
from .store import (DECISIONS_FILE, HEAD_FILE, POLICY_FILE, REGISTRY_FILE, GovernanceError, GovernanceStore,
                    parse_head)

BUNDLE_PREFIX = "govbundle-"
FILES = {"decisions": f"decisions/{DECISIONS_FILE}", "authorities": f"governance/{REGISTRY_FILE}",
         "head": f"governance/{HEAD_FILE}", "policy": f"governance/{POLICY_FILE}"}


@dataclass
class BundleReport:
    path: Path
    ok: bool
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    head: dict[str, Any] | None = None
    records: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    # the exact bytes that were verified (an immutable capture: restoration writes these, never re-reads the bundle)
    files: dict[str, bytes] = field(default_factory=dict, repr=False)


def bundle_name(head: dict[str, Any]) -> str:
    return f"{BUNDLE_PREFIX}{head['state_seq']:06d}-{head['state_hash'][:16]}"


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "xb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())


def write_bundle(directory: Path, *, head_text: str, decisions: bytes, authorities: bytes, policy_text: str,
                 definitions: dict[str, str], created_by: str) -> None:
    """Write bundle files into an empty ``directory`` (no verification; callers verify)."""
    head, problems = parse_head(head_text.rstrip("\n"))
    if head is None:
        raise GovernanceError("bundle refused", problems)
    contents = {FILES["decisions"]: decisions, FILES["authorities"]: authorities,
                FILES["head"]: head_text.encode("utf-8"), FILES["policy"]: policy_text.encode("utf-8")}
    for name, text in definitions.items():
        contents[f"definitions/{name}.json"] = text.encode("utf-8")
    for rel, data in contents.items():
        _write(directory / rel, data)
    manifest = {"bundle_format": 1, "created_by": created_by, "state_hash": head["state_hash"],
                "state_seq": head["state_seq"], "head": head,
                "files": {rel: {"sha256": canonical.sha256_hex(d), "size": len(d)} for rel, d in sorted(contents.items())},
                "definitions": {n: canonical.sha256_hex(t) for n, t in definitions.items()}}
    _write(directory / "MANIFEST.json", (json.dumps(manifest, indent=1, sort_keys=True) + "\n").encode("utf-8"))


def create_backup(store: GovernanceStore, target: Path) -> BundleReport:
    """Capture the committed governance state (under the lock) as a new verified bundle in ``target``."""
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    with store.lock("backup"):
        st = store._read(strict_tails=True)
        final = target / bundle_name(st.head)
        if final.exists():
            rep = verify_bundle(final)
            if not rep.ok:
                raise GovernanceError("backup refused: an existing bundle with this name does not verify",
                                      rep.problems)
            return rep
        tmp = target / f".tmp-{uuid.uuid4().hex}"
        tmp.mkdir()
        try:
            texts = definition_texts()
            write_bundle(tmp, head_text=st.head_text, decisions=st.decisions.committed,
                         authorities=st.authorities.committed, policy_text=st.policy_text,
                         definitions={k: texts[k] for k in referenced_definitions(st.policy)},
                         created_by=f"abc_pipeline {__version__} at {utc_text(store._now())}")
            rep = verify_bundle(tmp, expected_name=final.name)
            if not rep.ok:
                raise GovernanceError("backup verification failed (bundle not published)", rep.problems)
            os.replace(tmp, final)
        finally:
            if tmp.exists():
                shutil.rmtree(tmp, ignore_errors=True)
    return verify_bundle(final)


def verify_bundle(path: Path, *, expected_name: str | None = None) -> BundleReport:
    """Read-only verification of a bundle: manifest, file hashes, both chains, HEAD, policy, registry, definitions."""
    path = Path(path)
    rep = BundleReport(path, False)
    try:
        man = json.loads((path / "MANIFEST.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        rep.problems.append(f"MANIFEST.json unreadable ({exc})")
        return rep
    present = {p.relative_to(path).as_posix() for p in path.rglob("*") if p.is_file()} - {"MANIFEST.json"}
    listed = set(man.get("files", {}))
    if present != listed:
        rep.problems.append(f"files differ from the manifest: missing {sorted(listed - present)}, "
                            f"unlisted {sorted(present - listed)}")
    data: dict[str, bytes] = {}
    for rel, info in man.get("files", {}).items():
        f = path / rel
        if not f.is_file():
            continue
        b = f.read_bytes()
        data[rel] = b
        if canonical.sha256_hex(b) != info["sha256"] or len(b) != info["size"]:
            rep.problems.append(f"{rel}: content does not match the manifest (altered or corrupted)")
    if rep.problems:
        return rep
    rep.files = data
    head, problems = parse_head(data[FILES["head"]].decode("utf-8").rstrip("\n"))
    if head is None:
        rep.problems += problems
        return rep
    rep.head = head
    if head != man.get("head") or head["state_hash"] != man.get("state_hash"):
        rep.problems.append("HEAD.json differs from the manifest's head")
    for kind in ("decisions", "authorities"):
        b = data[FILES[kind]]
        recs, _lines, problems = parse_bytes(kind, b)
        rep.problems += [f"{kind}: {p}" for p in problems]
        h = head[kind]
        if recs and (recs[-1]["seq"] != h["seq"] or recs[-1]["record_hash"] != h["record_hash"]
                     or recs[-1]["log_id"] != h["log_id"] or len(b) != h["byte_length"]):
            rep.problems.append(f"{kind}: log does not end exactly at the bundle HEAD")
        rep.records[kind] = recs
    if rep.problems:
        return rep
    reg = RegistryState.build(rep.records["authorities"])
    if reg.invalid_entries:
        rep.problems.append(f"registry has invalid entries: {reg.invalid_entries}")
    cur = reg.current_policy()
    policy_bytes = data[FILES["policy"]]
    if cur is None or cur[1] != head["policy_sha256"] or canonical.sha256_hex(policy_bytes) != head["policy_sha256"]:
        rep.problems.append("policy.toml is not the policy adopted at the bundle HEAD")
    else:
        policy = parse_policy(policy_bytes.decode("utf-8"))
        known = definition_hashes()
        for name in referenced_definitions(policy):
            rel = f"definitions/{name}.json"
            if rel not in data:
                rep.problems.append(f"referenced definition {name} is missing from the bundle")
            elif man["definitions"].get(name) != canonical.sha256_hex(data[rel]):
                rep.problems.append(f"definition {name}: hash differs from the manifest")
            elif known.get(name) != man["definitions"][name]:
                rep.warnings.append(f"definition {name} in the bundle differs from this code's {name} "
                                    "(the bundle copy is authoritative for reproduction)")
    if expected_name is not None and bundle_name(head) != expected_name:
        rep.problems.append("bundle name does not match its HEAD")
    elif expected_name is None and path.name.startswith(BUNDLE_PREFIX) and path.name != bundle_name(head):
        rep.problems.append("bundle directory name does not match its HEAD")
    rep.ok = not rep.problems
    return rep


def relation(bundle_head: dict[str, Any], records: dict[str, list[dict]], other_head: dict[str, Any],
             other_records: dict[str, list[dict]]) -> str:
    """identical | bundle_is_prefix | bundle_is_newer | diverged (per both logs)."""
    rels = set()
    for kind in ("decisions", "authorities"):
        a, b = bundle_head[kind], other_head[kind]
        if a["log_id"] != b["log_id"]:
            return "diverged"
        if a["seq"] == b["seq"]:
            rels.add("identical" if a["record_hash"] == b["record_hash"] else "diverged")
        elif a["seq"] < b["seq"]:
            rels.add("bundle_is_prefix" if other_records[kind][a["seq"]]["record_hash"] == a["record_hash"] else "diverged")
        else:
            rels.add("bundle_is_newer" if records[kind][b["seq"]]["record_hash"] == b["record_hash"] else "diverged")
    if "diverged" in rels or {"bundle_is_prefix", "bundle_is_newer"} <= rels:
        return "diverged"
    rels.discard("identical")
    return rels.pop() if rels else "identical"


def contains_head(records: list[dict], required: dict[str, Any]) -> bool:
    return (bool(records) and records[0]["log_id"] == required["log_id"] and len(records) > required["seq"]
            and records[required["seq"]]["record_hash"] == required["record_hash"])


def lost_history(bundle_records: dict[str, list[dict]], existing_records: dict[str, list[dict]]) -> dict[str, Any]:
    """Committed records of the existing state that a restoration of ``bundle_records`` would remove from the active
    history (compared by log identity and record hashes, never by sequence numbers alone)."""
    out: dict[str, Any] = {}
    for kind in ("decisions", "authorities"):
        e, b = existing_records.get(kind) or [], bundle_records.get(kind) or []
        if not e:
            continue
        i = 0
        if b and e[0]["log_id"] == b[0]["log_id"]:
            while i < len(e) and i < len(b) and e[i]["record_hash"] == b[i]["record_hash"]:
                i += 1
        lost = e[i:]
        if lost:
            out[kind] = {"existing_log_id": e[0]["log_id"], "bundle_log_id": b[0]["log_id"] if b else None,
                         "kind_of_loss": "divergent" if i < len(b) else "newer_records_absent_from_bundle",
                         "first_lost_seq": lost[0]["seq"], "last_lost_seq": lost[-1]["seq"],
                         "existing_head_record_hash": e[-1]["record_hash"],
                         "bundle_head_seq": b[-1]["seq"] if b else None,
                         "bundle_head_record_hash": b[-1]["record_hash"] if b else None,
                         "lost_records": [[r["seq"], r["entry_id"], r["record_type"], r["record_hash"]] for r in lost]}
    return out


def witness_heads(paths: list[Path]) -> tuple[list[dict[str, Any]], list[str]]:
    """Governance heads witnessed by development snapshots (manifest ``governance`` block) and backup bundles
    (MANIFEST ``head``) in the given directories, plus problems for witnesses that cannot be read."""
    heads, problems = [], []
    for p in paths:
        p = Path(p)
        if not p.is_dir():
            continue
        for d in sorted(p.iterdir()):
            if d.is_dir() and d.name.startswith(BUNDLE_PREFIX):
                try:
                    h = json.loads((d / "MANIFEST.json").read_text(encoding="utf-8"))["head"]
                    heads.append({"decisions": h["decisions"], "authorities": h["authorities"],
                                  "witness": f"bundle {d.name}"})
                except (OSError, ValueError, KeyError, TypeError):
                    problems.append(f"witness bundle {d.name} in {p} cannot be read; its state cannot be protected")
        snaps = p / "snapshots"
        if snaps.is_dir():
            for s in sorted(snaps.iterdir()):
                man = s / "manifest.json"
                if not man.is_file():
                    continue
                try:
                    g = json.loads(man.read_text(encoding="utf-8")).get("governance")
                except (OSError, ValueError):
                    problems.append(f"witness snapshot {s.name} in {p} has an unreadable manifest")
                    continue
                if g:
                    heads.append({"decisions": g["decisions"], "authorities": g["authorities"],
                                  "witness": f"snapshot {s.name}"})
    return heads, problems


def restore(store: GovernanceStore, bundle: Path, *, confirm: str, performed_by: str, reasoning: str,
            required_heads: list[dict[str, Any]] = (), accept_loss: bool = False) -> dict[str, Any]:
    """Restore the authoritative operational governance state from a verified bundle.

    Under the exclusive lock (so nothing can change between checking and replacing), the function:

    * captures the bundle bytes once and verifies exactly those bytes (they are what is written);
    * classifies the existing state: ``absent`` (no governance file at all - genuine total loss), ``valid`` (fully
      verified) or ``unverifiable`` (files present but damaged, incomplete or with an uncommitted tail - never
      treated as absent);
    * compares a valid existing state with the bundle by log identity and record hashes: ``identical`` (nothing to
      do), ``bundle_is_newer`` (compatible extension: allowed), ``bundle_is_prefix`` (would discard newer committed
      records) or ``diverged``;
    * requires the bundle to contain every governance head referenced by caller-supplied ``required_heads`` AND by
      the snapshots and bundles found in ``store.witness_dirs`` (caller input can add protection, never remove it);
    * refuses any loss (discarded or divergent committed history, unverifiable existing state, missing witnessed
      heads) unless ``accept_loss=True``; an accepted loss is recorded in the audit record with sequence ranges,
      entry ids and record hashes, and every displaced file is preserved byte-exact in quarantine;
    * applies the change through the recovery transaction (validated candidate, durable plan, HEAD commit point).

    Historical inspection of a snapshot (devstore.inspect) never touches the operational state; a snapshot can feed a
    restoration only through an exported bundle passed to this function."""
    from .store import RECOVERY_CONFIRMATION
    if confirm != RECOVERY_CONFIRMATION:
        raise GovernanceError("restore refused", [f"pass confirm={RECOVERY_CONFIRMATION!r}"])
    store._check_recovery_meta("restore_from_bundle", performed_by, reasoning)
    bundle = Path(bundle)
    with store.lock("restore"):
        store._guard_staging()
        rep = verify_bundle(bundle)
        if not rep.ok:
            raise GovernanceError("restore refused: the bundle does not verify", rep.problems)
        existing_paths = store.existing_files()
        existing: dict[str, Any] = {"status": "absent"}
        losses: list[str] = []
        if existing_paths:
            try:
                st = store._read(strict_tails=True)
            except GovernanceError as exc:
                existing = {"status": "unverifiable", "problems": exc.problems[:20]}
                losses.append("the existing governance state is present but cannot be fully verified; its committed "
                              "history cannot be shown to be contained in the bundle: " + "; ".join(exc.problems[:3]))
            else:
                ex_records = {"decisions": st.decisions.records, "authorities": st.authorities.records}
                rel = relation(rep.head, rep.records, st.head, ex_records)
                existing = {"status": "valid", "state_hash": st.head["state_hash"], "relation": rel,
                            "heads": {k: dict(st.head[k]) for k in ("decisions", "authorities")}}
                if rel == "identical":
                    return {"action": "restore_from_bundle", "restored": False, "relation": "identical",
                            "bundle": bundle.name, "existing_state": existing,
                            "note": "the existing committed state equals the bundle; nothing was changed"}
                lost = lost_history(rep.records, ex_records)
                if lost:
                    existing["lost_history"] = lost
                    for kind, info in lost.items():
                        losses.append(f"{kind}: committed records seq {info['first_lost_seq']}-{info['last_lost_seq']} "
                                      f"({info['kind_of_loss']}) would be removed from the active history")
        heads, witness_problems = witness_heads(list(store.witness_dirs))
        heads = [dict(h, witness=h.get("witness", f"required_heads[{i}]")) for i, h in enumerate(required_heads)] + heads
        gaps = list(witness_problems)
        for h in heads:
            for kind in ("decisions", "authorities"):
                if not contains_head(rep.records[kind], h[kind]):
                    gaps.append(f"{h['witness']}: {kind} head seq {h[kind]['seq']} "
                                f"({h[kind]['record_hash'][:16]}) is not contained in the bundle")
        if (losses or gaps) and not accept_loss:
            raise GovernanceError("restore refused: it would discard committed governance history (nothing was "
                                  "changed; restore a bundle that contains it, or pass accept_loss=True to record "
                                  "the loss explicitly)", losses + gaps)
        stamp = store._stamp()
        captures = [store._capture(p, f"before-restore-{p.parent.name}-{p.name.lstrip('.')}", stamp)
                    for p in existing_paths]
        keep = {store.ledger_path, store.registry_path, store.policy_path, store.head_path}
        remove = [p for p in existing_paths if p not in keep]
        details = {"bundle": bundle.name, "bundle_state_hash": rep.head["state_hash"], "existing_state": existing,
                   "losses": losses, "accepted_gaps": gaps, "loss_accepted": bool(losses or gaps),
                   "moved_to_quarantine": [c["info"]["quarantined_as"] for c in captures]}
        logs = {"decisions": rep.files[FILES["decisions"]], "authorities": rep.files[FILES["authorities"]]}
        return store._transact(action="restore_from_bundle", logs=logs, records=rep.records,
                               policy=rep.files[FILES["policy"]], prev_head=rep.head, target="authorities",
                               details=details, performed_by=performed_by, reasoning=reasoning, captures=captures,
                               remove=remove)


def witnesses_of_previous_state(paths: list[Path]) -> list[str]:
    """Evidence that a governance state existed before: bundles in backup targets, or development snapshots whose
    manifests reference a governance head."""
    problems = []
    for p in paths:
        p = Path(p)
        if not p.is_dir():
            continue
        bundles = sorted(d.name for d in p.iterdir() if d.is_dir() and d.name.startswith(BUNDLE_PREFIX))
        if bundles:
            problems.append(f"{p} contains governance backup bundles ({len(bundles)}, latest {bundles[-1]})")
        snaps = p / "snapshots"
        if snaps.is_dir():
            for s in sorted(snaps.iterdir()):
                man = s / "manifest.json"
                if man.is_file():
                    try:
                        if "governance" in json.loads(man.read_text(encoding="utf-8")):
                            problems.append(f"{p}: snapshot {s.name} was built from a governance state")
                            break
                    except ValueError:
                        problems.append(f"{p}: snapshot {s.name} has an unreadable manifest")
    return problems
