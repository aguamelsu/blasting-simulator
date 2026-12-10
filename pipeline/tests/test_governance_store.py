"""M4B.2 - governance storage: initialisation, append, integrity, crash recovery, locking, concurrency, backups.

All tests run in temporary synthetic directories."""

from __future__ import annotations

import json
import multiprocessing as mp
import shutil
from pathlib import Path

import pytest

from abc_pipeline.governance import (NEW_SYSTEM_CONFIRMATION, RECOVERY_CONFIRMATION, GovernanceError,
                                     GovernanceNotInitialized, GovernanceStore)
from abc_pipeline.governance import store as gstore
from abc_pipeline.governance.backup import create_backup, restore, verify_bundle
from abc_pipeline.governance.canonical import CanonicalError, dumps, num
from abc_pipeline.governance.fingerprint import EvidenceContext
from abc_pipeline.governance.lock import FORCE_CONFIRMATION, GovernanceLock, LockHeldError, force_unlock
from governance_fixtures import (OWNER, POLICY, POLICY_2, Clock, bootstrap_body, dataset, decision, keys, new_store)

NUM = "measurement_validity_numerical"


def add(store, ctx=None, k=None, **kw):
    d = dataset()
    ctx = ctx or EvidenceContext(d)
    k = k or keys(d)
    kw.setdefault("action", "verify")
    return store.append_decision(decision(ctx, kind="measurement", key=k["reported"], dimension=NUM, person=OWNER,
                                          evidence_type="comparison_record", **kw), context=ctx)


def snapshot_files(store):
    return {p.name: p.read_bytes() for p in store.existing_files() if p.is_file()}


# --------------------------------------------------------------------------- canonical form
def test_canonical_rules():
    assert dumps({"b": 1, "a": "x"}) == '{"a":"x","b":1}'
    with pytest.raises(CanonicalError):
        dumps({"v": 0.1})
    assert num(0.1) == num(float("0.10")) and num(0.1) != num(0.1000000001)
    assert num(-0.0) == num(0.0)
    assert num(float("nan")) == "f64:nan" and num(3) == "int:3"
    assert dumps("é") == dumps("é")               # NFC


def test_governance_location_guard(tmp_path):
    from abc_pipeline.config import Config, governance_location_problems
    cfg = Config(raw_dir=tmp_path / "raw", output_dir=tmp_path / "data", decisions_dir=tmp_path / "data" / "dec",
                 governance_dir=tmp_path / "gov")
    assert any("output_dir" in p for p in governance_location_problems(cfg, env={}))
    cfg = Config(raw_dir=tmp_path / "raw", output_dir=tmp_path / "data", decisions_dir=tmp_path / "dec",
                 governance_dir=tmp_path / "cloud" / "gov")
    assert any("synchronised" in p for p in governance_location_problems(cfg, env={"OneDrive": str(tmp_path / "cloud")}))
    cfg = Config(raw_dir=tmp_path / "raw", output_dir=tmp_path / "data", decisions_dir=tmp_path / "dec",
                 governance_dir=tmp_path / "gov")
    assert governance_location_problems(cfg, env={"OneDrive": str(tmp_path / "cloud")}) == []


# --------------------------------------------------------------------------- initialisation
def test_uninitialized_is_not_silently_created(tmp_path):
    store = GovernanceStore(tmp_path / "d", tmp_path / "g")
    with pytest.raises(GovernanceNotInitialized):
        store.read_state()
    assert store.status()["state"] == "uninitialized"
    with pytest.raises(GovernanceError):
        add(store)
    assert not (tmp_path / "d").exists() or not any((tmp_path / "d").iterdir())


def test_initialize_requires_confirmation_and_refuses_existing(tmp_path):
    store = GovernanceStore(tmp_path / "d", tmp_path / "g", clock=Clock())
    with pytest.raises(GovernanceError, match="confirm"):
        store.initialize(bootstrap=bootstrap_body(), policy_text=POLICY, adoption_reasoning="x", confirm="yes")
    store.initialize(bootstrap=bootstrap_body(), policy_text=POLICY, adoption_reasoning="x",
                     confirm=NEW_SYSTEM_CONFIRMATION)
    with pytest.raises(GovernanceError, match="already exist"):
        store.initialize(bootstrap=bootstrap_body(), policy_text=POLICY, adoption_reasoning="x",
                         confirm=NEW_SYSTEM_CONFIRMATION)


def test_missing_head_with_files_is_damage_not_new_system(tmp_path):
    store = new_store(tmp_path)
    store.head_path.unlink()
    assert store.status()["state"] == "damaged"
    with pytest.raises(GovernanceError, match="head missing"):
        store.read_state()
    with pytest.raises(GovernanceError, match="already exist"):
        store.initialize(bootstrap=bootstrap_body(), policy_text=POLICY, adoption_reasoning="x",
                         confirm=NEW_SYSTEM_CONFIRMATION)


def test_initialize_refused_when_backups_witness_a_previous_state(tmp_path):
    store = new_store(tmp_path)
    create_backup(store, tmp_path / "backups")
    fresh = GovernanceStore(tmp_path / "d2", tmp_path / "g2", clock=Clock())
    with pytest.raises(GovernanceError, match="backup bundles"):
        fresh.initialize(bootstrap=bootstrap_body(), policy_text=POLICY, adoption_reasoning="x",
                         confirm=NEW_SYSTEM_CONFIRMATION, previous_state_witnesses=[tmp_path / "backups"])


def test_interrupted_initialisation_is_detected(tmp_path, monkeypatch):
    store = GovernanceStore(tmp_path / "d", tmp_path / "g", clock=Clock())

    def boom(*a, **k):
        raise OSError("simulated crash")
    monkeypatch.setattr(gstore, "_publish_head", boom)
    with pytest.raises(OSError):
        store.initialize(bootstrap=bootstrap_body(), policy_text=POLICY, adoption_reasoning="x",
                         confirm=NEW_SYSTEM_CONFIRMATION)
    monkeypatch.undo()
    assert store.status()["state"] == "initialization_incomplete"
    q = store.abandon_initialization(confirm=RECOVERY_CONFIRMATION, reason="synthetic")
    assert any(q.iterdir())                                  # preserved, not deleted
    store.initialize(bootstrap=bootstrap_body(), policy_text=POLICY, adoption_reasoning="x",
                     confirm=NEW_SYSTEM_CONFIRMATION)


# --------------------------------------------------------------------------- append and integrity
def test_append_chain_and_idempotent_submission(tmp_path):
    store = new_store(tmp_path)
    d = dataset()
    ctx, k = EvidenceContext(d), keys(d)
    body = decision(ctx, action="verify", kind="measurement", key=k["reported"], dimension=NUM, person=OWNER,
                    evidence_type="comparison_record")
    r = store.append_decision(body, context=ctx)
    with pytest.raises(GovernanceError, match="duplicate entry_id"):
        store.append_decision(body, context=ctx)            # same submission -> same entry id -> refused
    st = store.read_state()
    assert [x["seq"] for x in st.decisions.records] == [0, 1]
    assert st.decisions.records[1]["prev_hash"] == st.decisions.records[0]["record_hash"]
    assert st.head["decisions"]["record_hash"] == r["record_hash"]
    assert st.head["state_seq"] > 0


def test_invalid_records_are_refused_and_not_stored(tmp_path):
    store = new_store(tmp_path)
    before = snapshot_files(store)
    d = dataset()
    ctx, k = EvidenceContext(d), keys(d)
    bad = decision(ctx, action="verify", kind="measurement", key=k["reported"], dimension=NUM, person=OWNER)
    bad["evidence"] = []
    with pytest.raises(GovernanceError):
        store.append_decision(bad, context=ctx)
    bad2 = dict(bad, dimension="not_a_dimension")
    with pytest.raises(GovernanceError):
        store.append_decision(bad2)
    with pytest.raises(GovernanceError):
        store.append_registry("grant", {"person_id": "nobody"})
    assert snapshot_files(store) == before


@pytest.mark.parametrize("mutation", ["edit_body", "delete_line", "reorder", "truncate_committed"])
def test_tampering_is_detected(tmp_path, mutation):
    store = new_store(tmp_path)
    add(store)
    add(store, action="reject")
    lines = store.ledger_path.read_bytes().splitlines(keepends=True)
    if mutation == "edit_body":
        lines[1] = lines[1].replace(b"synthetic verify", b"synthetic VERIFY")
    elif mutation == "delete_line":
        del lines[1]
    elif mutation == "reorder":
        lines[1], lines[2] = lines[2], lines[1]
    else:
        lines = lines[:2]
    store.ledger_path.write_bytes(b"".join(lines))
    assert store.status()["state"] == "damaged"
    with pytest.raises(GovernanceError):
        store.read_state()
    with pytest.raises(GovernanceError):
        add(store, action="mark_not_applicable")
    with pytest.raises(GovernanceError, match="restore from a verified backup"):
        store.recover("discard_uncommitted_tail", performed_by=OWNER, reasoning="x", confirm=RECOVERY_CONFIRMATION)


def test_unadopted_policy_edit_is_never_applied(tmp_path):
    store = new_store(tmp_path)
    store.policy_path.write_text(POLICY_2, encoding="utf-8")
    with pytest.raises(GovernanceError, match="unadopted edit"):
        store.read_state()
    r = store.recover("restore_policy_file", performed_by=OWNER, reasoning="x", confirm=RECOVERY_CONFIRMATION)
    assert r["policy_file"]["quarantined_as"]
    assert store.read_state().policy_text == POLICY


def test_policy_adoption(tmp_path):
    store = new_store(tmp_path)
    store.adopt_policy(POLICY_2, adopted_by=OWNER, reasoning="synthetic")
    st = store.read_state()
    assert st.policy_text == POLICY_2 and st.policy["policy_id"].endswith("policy-2")
    with pytest.raises(GovernanceError):
        store.adopt_policy("policy_format = 1\n", adopted_by=OWNER, reasoning="bad")


# --------------------------------------------------------------------------- crash injection and recovery
def test_crash_before_head_publication_leaves_complete_uncommitted_tail(tmp_path, monkeypatch):
    store = new_store(tmp_path)
    add(store)
    committed = store.read_state()

    def boom(*a, **k):
        raise OSError("simulated power loss")
    monkeypatch.setattr(gstore, "_publish_head", boom)
    with pytest.raises(OSError):
        add(store, action="reject")
    monkeypatch.undo()
    # readers without the lock see the committed state and a warning; locked readers refuse
    assert store.read_state(lock=False).head == committed.head
    assert "uncommitted tail" in store.read_state(lock=False).warnings[0]
    with pytest.raises(GovernanceError, match="uncommitted"):
        store.read_state()
    with pytest.raises(GovernanceError):
        add(store, action="mark_not_applicable")
    rep = store.recover("commit_uncommitted_tail", performed_by=OWNER, reasoning="durable line, lost head",
                        confirm=RECOVERY_CONFIRMATION)
    st = store.read_state()
    assert [r["body"]["action"] for r in st.decisions.records if r["record_type"] == "decision"] == ["verify", "reject"]
    assert st.decisions.records[-1]["record_type"] == "recovery"
    assert rep["logs"]["decisions"]["committed_entry_ids"]


@pytest.mark.parametrize("keep", [10, 57])
def test_partial_tail_is_discarded_into_quarantine(tmp_path, keep):
    store = new_store(tmp_path)
    add(store)
    committed = store.ledger_path.read_bytes()

    def torn(path, data):
        with open(path, "ab") as fh:
            fh.write(data[:keep])
        raise OSError("torn write")
    import abc_pipeline.governance.store as m
    orig = m._append_bytes
    m._append_bytes = torn
    try:
        with pytest.raises(OSError):
            add(store, action="reject")
    finally:
        m._append_bytes = orig
    assert store.status()["state"] == "initialized"           # damage beyond head is only a warning
    with pytest.raises(GovernanceError, match="commit_uncommitted_tail|not a sequence"):
        store.recover("commit_uncommitted_tail", performed_by=OWNER, reasoning="x", confirm=RECOVERY_CONFIRMATION)
    rep = store.recover("discard_uncommitted_tail", performed_by=OWNER, reasoning="torn append",
                        confirm=RECOVERY_CONFIRMATION)
    info = rep["logs"]["decisions"]
    q = store.quarantine_dir / info["quarantined_as"]
    assert q.read_bytes()[: len(committed)] == committed and len(q.read_bytes()) == len(committed) + keep
    st = store.read_state()
    assert st.decisions.committed.startswith(committed)
    add(store, action="mark_not_applicable")


def test_head_loss_rebuild(tmp_path):
    store = new_store(tmp_path)
    add(store)
    store.head_path.unlink()
    with pytest.raises(GovernanceError, match="confirm"):
        store.recover("rebuild_head", performed_by=OWNER, reasoning="x", confirm="no")
    store.recover("rebuild_head", performed_by=OWNER, reasoning="head lost", confirm=RECOVERY_CONFIRMATION)
    st = store.read_state()
    assert st.authorities.records[-1]["record_type"] == "recovery"
    assert len([r for r in st.decisions.records if r["record_type"] == "decision"]) == 1


def test_recovery_refuses_when_nothing_to_do(tmp_path):
    store = new_store(tmp_path)
    with pytest.raises(GovernanceError, match="no uncommitted tail"):
        store.recover("discard_uncommitted_tail", performed_by=OWNER, reasoning="x", confirm=RECOVERY_CONFIRMATION)
    with pytest.raises(GovernanceError, match="unknown action"):
        store.recover("truncate", performed_by=OWNER, reasoning="x", confirm=RECOVERY_CONFIRMATION)


# --------------------------------------------------------------------------- locking and concurrency
def test_lock_is_exclusive_and_never_broken_automatically(tmp_path):
    store = new_store(tmp_path)
    store.lock_timeout = 0.2
    with GovernanceLock(store.governance_dir, purpose="test-holder"):
        with pytest.raises(LockHeldError):
            add(store)
    add(store)
    # a stale lock (crashed writer) blocks until explicitly removed
    (store.governance_dir / ".lock").write_text('{"purpose": "crashed"}', encoding="utf-8")
    with pytest.raises(LockHeldError):
        add(store, action="reject")
    with pytest.raises(Exception):
        force_unlock(store.governance_dir, "yes", "x")
    force_unlock(store.governance_dir, FORCE_CONFIRMATION, "synthetic crashed writer")
    add(store, action="reject")


def _worker(args):
    tmp, n, tag = args
    import sys
    sys.path.insert(0, str(Path(__file__).parent))
    from governance_fixtures import Clock as C
    s = GovernanceStore(Path(tmp) / "gov" / "decisions", Path(tmp) / "gov" / "governance", clock=_RealClock(),
                        lock_timeout=60.0)
    d = dataset()
    ctx, k = EvidenceContext(d), keys(d)
    ok = 0
    for i in range(n):
        body = decision(ctx, action="note", kind="measurement", key=k["reported"], dimension=NUM, person=OWNER,
                        evidence=[])
        body["reasoning"] = f"{tag}-{i}"
        s.append_decision(body, context=ctx)
        ok += 1
    del C
    return ok


class _RealClock:
    def __call__(self):
        import datetime as dt
        return dt.datetime.now(dt.timezone.utc)


def test_concurrent_appends_from_processes(tmp_path):
    new_store(tmp_path, clock=_RealClock())
    with mp.get_context("spawn").Pool(4) as pool:
        counts = pool.map(_worker, [(str(tmp_path), 5, f"w{i}") for i in range(4)])
    assert counts == [5, 5, 5, 5]
    st = GovernanceStore(tmp_path / "gov" / "decisions", tmp_path / "gov" / "governance").read_state()
    notes = [r for r in st.decisions.records if r["record_type"] == "decision"]
    assert len(notes) == 20 and len({r["body"]["reasoning"] for r in notes}) == 20
    assert [r["seq"] for r in st.decisions.records] == list(range(21))


def test_authority_validated_under_lock_after_reread(tmp_path):
    """A writer that prepared a decision before a revocation is re-checked against the registry read under the lock."""
    from governance_fixtures import ENGINEER, revoke, with_engineer
    store = new_store(tmp_path)
    g = with_engineer(store)
    d = dataset()
    ctx = EvidenceContext(d)
    from governance_fixtures import DEP
    body = decision(ctx, action="verify", kind="deployment", key=DEP, dimension="measurement_validity_physical",
                    person=ENGINEER, evidence_type="installation_record")
    other = GovernanceStore(store.decisions_dir, store.governance_dir, clock=store.clock)
    revoke(other, g, retroactive=False)
    store.clock.jump(minutes=1)
    with pytest.raises(GovernanceError, match="no grant in force"):
        store.append_decision(body, context=ctx)


# --------------------------------------------------------------------------- backups
def test_backup_bundle_contents_and_verification(tmp_path):
    store = new_store(tmp_path)
    add(store)
    rep = create_backup(store, tmp_path / "backups")
    assert rep.ok
    files = {p.relative_to(rep.path).as_posix() for p in rep.path.rglob("*") if p.is_file()}
    assert {"MANIFEST.json", "governance/HEAD.json", "governance/policy.toml", "governance/authorities.jsonl",
            "decisions/review_decisions.jsonl", "definitions/am1.json", "definitions/lc1.json",
            "definitions/fp1.json"} <= files
    assert create_backup(store, tmp_path / "backups").path == rep.path          # idempotent
    (rep.path / "decisions" / "review_decisions.jsonl").write_bytes(b"tampered\n")
    assert not verify_bundle(rep.path).ok


def test_full_restoration_after_total_loss(tmp_path):
    store = new_store(tmp_path)
    add(store)
    add(store, action="reject")
    before = store.read_state()
    rep = create_backup(store, tmp_path / "backups")
    shutil.rmtree(tmp_path / "gov")
    fresh = GovernanceStore(store.decisions_dir, store.governance_dir, clock=Clock())
    assert fresh.status()["state"] == "uninitialized"
    with pytest.raises(GovernanceError, match="confirm"):
        restore(fresh, rep.path, confirm="no", performed_by=OWNER, reasoning="x")
    out = restore(fresh, rep.path, confirm=RECOVERY_CONFIRMATION, performed_by=OWNER, reasoning="total loss drill")
    after = fresh.read_state()
    assert after.decisions.committed == before.decisions.committed
    assert after.authorities.committed.startswith(before.authorities.committed)
    assert after.authorities.records[-1]["body"]["action"] == "restore_from_bundle"
    assert out["recovery_entry_id"]


def test_restore_quarantines_existing_and_refuses_gaps(tmp_path):
    store = new_store(tmp_path)
    old = create_backup(store, tmp_path / "backups")
    add(store)
    newer = store.read_state().head
    with pytest.raises(GovernanceError, match="would discard committed governance history"):
        restore(store, old.path, confirm=RECOVERY_CONFIRMATION, performed_by=OWNER, reasoning="x",
                required_heads=[newer])
    out = restore(store, old.path, confirm=RECOVERY_CONFIRMATION, performed_by=OWNER, reasoning="accepted loss",
                  required_heads=[newer], accept_loss=True)
    assert out["accepted_gaps"] and out["moved_to_quarantine"]
    assert any("before-restore" in p.name for p in store.quarantine_dir.iterdir())


def test_divergent_history_detected(tmp_path):
    from abc_pipeline.governance.backup import relation
    a = new_store(tmp_path, name="a")
    b = new_store(tmp_path, name="b")
    sa, sb = a.read_state(), b.read_state()
    assert relation(sa.head, {}, sb.head, {}) == "diverged"                 # different log ids
    bundle = create_backup(a, tmp_path / "bk")
    add(a)
    st = a.read_state()
    assert relation(bundle.head, bundle.records, st.head, {"decisions": st.decisions.records,
                                                           "authorities": st.authorities.records}) == "bundle_is_prefix"
