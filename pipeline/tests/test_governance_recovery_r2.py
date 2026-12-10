"""M4B review corrections R2 - B01 (restoration must not discard committed history) and B02 (recovery must validate
before publishing; interrupted recovery is never committed or audited). Synthetic identities, temporary directories."""

from __future__ import annotations

import datetime as dt
import shutil

import pytest

from abc_pipeline import devstore
from abc_pipeline.governance import RECOVERY_CONFIRMATION, GovernanceError, GovernanceStore
from abc_pipeline.governance import store as gstore
from abc_pipeline.governance.backup import create_backup, restore, verify_bundle
from abc_pipeline.governance.chainlog import serialize
from abc_pipeline.governance.fingerprint import EvidenceContext
from abc_pipeline.governance.store import PLAN_FILE, RECOVERY_DIR
from governance_fixtures import (ENGINEER, OWNER, POLICY_2, Clock, dataset, decision, keys, new_store, revoke,
                                 ts, with_engineer)

NUM = "measurement_validity_numerical"
OK = dict(confirm=RECOVERY_CONFIRMATION, performed_by=OWNER, reasoning="synthetic drill")


def add(store, **kw):
    d = dataset()
    ctx, k = EvidenceContext(d), keys(d)
    kw.setdefault("action", "verify")
    return store.append_decision(decision(ctx, kind="measurement", key=k["reported"], dimension=NUM, person=OWNER,
                                          evidence_type="comparison_record", **kw), context=ctx)


def files_of(store) -> dict[str, bytes]:
    out = {}
    for root in (store.decisions_dir, store.governance_dir):
        if root.is_dir():
            for p in sorted(root.rglob("*")):
                rel = p.relative_to(root)
                if p.is_file() and rel.parts[0] not in ("quarantine", ".lock"):
                    out[f"{root.name}/{rel.as_posix()}"] = p.read_bytes()
    return out


def clone(store, tmp_path, name) -> GovernanceStore:
    shutil.copytree(store.decisions_dir.parent, tmp_path / name)
    return GovernanceStore(tmp_path / name / "decisions", tmp_path / name / "governance", clock=store.clock)


def quarantined(store) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in store.quarantine_dir.rglob("*") if p.is_file()}


# =========================================================================== B01
def test_reviewer_reproduction_policy_regression(tmp_path):
    store = new_store(tmp_path)
    backup = create_backup(store, tmp_path / "backups")
    store.adopt_policy(POLICY_2, adopted_by=OWNER, reasoning="synthetic newer policy")
    before, files = store.read_state(), files_of(store)
    with pytest.raises(GovernanceError, match="would discard committed governance history") as exc:
        restore(store, backup.path, **OK)
    assert any("authorities: committed records seq 3-3" in p for p in exc.value.problems)
    after = store.read_state()
    assert after.policy["policy_id"] == before.policy["policy_id"] == "synthetic-development-policy-2"
    assert files_of(store) == files                       # refused restoration changed nothing


def test_incomplete_required_heads_cannot_bypass_protection(tmp_path):
    store = new_store(tmp_path)
    backup = create_backup(store, tmp_path / "backups")
    add(store)
    files = files_of(store)
    with pytest.raises(GovernanceError, match="decisions: committed records seq 1-1"):
        restore(store, backup.path, required_heads=[backup.head], **OK)      # caller supplies only the old head
    assert files_of(store) == files


def test_restore_cannot_remove_committed_revocation(tmp_path):
    store = new_store(tmp_path)
    g = with_engineer(store)
    backup = create_backup(store, tmp_path / "backups")
    revoke(store, g, retroactive=True, effective=dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc))
    files = files_of(store)
    with pytest.raises(GovernanceError, match="authorities: committed records"):
        restore(store, backup.path, **OK)
    assert files_of(store) == files
    assert store.read_state().authorities.records[-1]["record_type"] == "revoke"


@pytest.mark.parametrize("second", ["withdraw", "supersede"])
def test_restore_cannot_remove_withdrawal_or_supersession(tmp_path, second):
    store = new_store(tmp_path)
    a = add(store)
    backup = create_backup(store, tmp_path / "backups")
    if second == "withdraw":
        add(store, action="withdraw", withdraws=a["entry_id"])
    else:
        add(store, action="reject", supersedes=[a["entry_id"]])
    files = files_of(store)
    with pytest.raises(GovernanceError, match="decisions: committed records seq 2-2"):
        restore(store, backup.path, **OK)
    assert files_of(store) == files


def test_divergent_histories_with_identical_sequence_numbers(tmp_path):
    store = new_store(tmp_path)
    add(store)
    other = clone(store, tmp_path, "clone")
    add(store, action="reject")                            # seq 2 in the original ...
    add(other, action="mark_not_applicable")               # ... and a different seq 2 in the clone (same log ids)
    assert store.read_state().head["decisions"]["seq"] == other.read_state().head["decisions"]["seq"]
    bundle = create_backup(other, tmp_path / "clone_backups")
    files = files_of(store)
    with pytest.raises(GovernanceError, match=r"seq 2-2 \(divergent\)"):
        restore(store, bundle.path, **OK)
    assert files_of(store) == files


def test_identical_state_is_a_no_op(tmp_path):
    store = new_store(tmp_path)
    add(store)
    bundle = create_backup(store, tmp_path / "backups")
    files = files_of(store)
    out = restore(store, bundle.path, **OK)
    assert out["restored"] is False and out["relation"] == "identical"
    assert files_of(store) == files


def test_newer_compatible_bundle_is_restored_without_loss(tmp_path):
    store = new_store(tmp_path)
    old = clone(store, tmp_path, "old")
    add(store)
    store.adopt_policy(POLICY_2, adopted_by=OWNER, reasoning="synthetic")
    newer = create_backup(store, tmp_path / "backups")
    out = restore(old, newer.path, **OK)
    assert out["existing_state"]["relation"] == "bundle_is_newer"
    assert out["losses"] == [] and out["loss_accepted"] is False
    st, ref = old.read_state(), store.read_state()
    assert st.decisions.committed == ref.decisions.committed
    assert st.authorities.committed.startswith(ref.authorities.committed)
    assert st.policy["policy_id"].endswith("policy-2")


def test_explicitly_accepted_loss_is_quarantined_and_audited(tmp_path):
    store = new_store(tmp_path)
    backup = create_backup(store, tmp_path / "backups")
    lost = add(store)
    originals = files_of(store)
    out = restore(store, backup.path, accept_loss=True, **OK)
    assert out["loss_accepted"] and out["losses"]
    # every displaced file preserved byte-exact
    q = quarantined(store)
    for rel, data in originals.items():
        assert data in q.values(), rel
    # the audit record names what was lost, with hashes, and is committed with the restoration
    st = store.read_state()
    rec = st.authorities.records[-1]
    assert rec["record_type"] == "recovery" and rec["body"]["action"] == "restore_from_bundle"
    info = rec["body"]["details"]["existing_state"]["lost_history"]["decisions"]
    assert info["lost_records"][0][1] == lost["entry_id"] and info["lost_records"][0][3] == lost["record_hash"]
    assert rec["body"]["details"]["loss_accepted"] is True
    assert [r for r in st.decisions.records if r["record_type"] == "decision"] == []


def test_genuine_total_loss(tmp_path):
    store = new_store(tmp_path)
    add(store)
    before = store.read_state()
    bundle = create_backup(store, tmp_path / "backups")
    shutil.rmtree(tmp_path / "gov")
    fresh = GovernanceStore(store.decisions_dir, store.governance_dir, clock=Clock())
    out = restore(fresh, bundle.path, **OK)
    assert out["existing_state"]["status"] == "absent" and not out["loss_accepted"]
    assert fresh.read_state().decisions.committed == before.decisions.committed


@pytest.mark.parametrize("damage", ["head_garbage", "ledger_edit", "uncommitted_tail", "head_missing"])
def test_damaged_existing_state_is_not_treated_as_absent(tmp_path, damage):
    store = new_store(tmp_path)
    add(store)
    bundle = create_backup(store, tmp_path / "backups")
    add(store, action="reject")
    if damage == "head_garbage":
        store.head_path.write_bytes(b"{not json")
    elif damage == "ledger_edit":
        store.ledger_path.write_bytes(store.ledger_path.read_bytes().replace(b"synthetic verify", b"synthetic VERIFY"))
    elif damage == "uncommitted_tail":
        with open(store.ledger_path, "ab") as fh:
            fh.write(b'{"partial')
    else:
        store.head_path.unlink()
    damaged = files_of(store)
    with pytest.raises(GovernanceError, match="cannot be fully verified"):
        restore(store, bundle.path, **OK)
    assert files_of(store) == damaged
    out = restore(store, bundle.path, accept_loss=True, **OK)
    assert out["existing_state"]["status"] == "unverifiable"
    q = quarantined(store)
    assert all(data in q.values() for data in damaged.values())
    store.read_state()


def test_change_by_another_process_before_lock_is_protected(tmp_path):
    store = new_store(tmp_path)
    bundle = create_backup(store, tmp_path / "backups")        # equals the state when the restore is requested
    other = GovernanceStore(store.decisions_dir, store.governance_dir, clock=store.clock)
    real_lock = store.lock

    def racing_lock(purpose="write"):
        if purpose == "restore":                              # another process commits just before we get the lock
            other.adopt_policy(POLICY_2, adopted_by=OWNER, reasoning="concurrent synthetic change")
        return real_lock(purpose)
    store.lock = racing_lock
    with pytest.raises(GovernanceError, match="would discard committed governance history"):
        restore(store, bundle.path, **OK)
    store.lock = real_lock
    assert store.read_state().policy["policy_id"].endswith("policy-2")


def test_older_snapshot_export_refused_when_newer_snapshots_exist(tmp_path):
    clock = Clock()
    store = new_store(tmp_path, clock)
    dev = devstore.init_dev_database(tmp_path / "devdb", production_output_dir=tmp_path / "prod")
    d = dataset()
    s1 = devstore.publish(dev, d, store.read_state(), "r1", production_output_dir=tmp_path / "prod").snapshot_id
    add(store)
    s2 = devstore.publish(dev, d, store.read_state(), "r2", production_output_dir=tmp_path / "prod").snapshot_id
    shutil.rmtree(tmp_path / "gov")
    fresh = GovernanceStore(store.decisions_dir, store.governance_dir, clock=Clock(), witness_dirs=[dev])
    old = devstore.export_governance_bundle(dev, s1, tmp_path / "exports")
    with pytest.raises(GovernanceError, match=f"snapshot {s2}: decisions head seq 1"):
        restore(fresh, old, **OK)                              # no required_heads supplied: discovered automatically
    assert fresh.status()["state"] == "uninitialized"
    new = devstore.export_governance_bundle(dev, s2, tmp_path / "exports")
    restore(fresh, new, **OK)
    devstore.validate_snapshot(devstore.snapshot_path(dev, s2), s2, governance_store=fresh)
    # historical inspection of the older snapshot stays available and does not touch operational governance
    before = files_of(fresh)
    devstore.inspect(dev, s1)
    assert files_of(fresh) == before


def test_newer_bundle_in_backup_target_is_protected(tmp_path):
    store = new_store(tmp_path)
    old = create_backup(store, tmp_path / "backups")
    add(store)
    create_backup(store, tmp_path / "backups")
    shutil.rmtree(tmp_path / "gov")
    fresh = GovernanceStore(store.decisions_dir, store.governance_dir, clock=Clock(),
                            witness_dirs=[tmp_path / "backups"])
    with pytest.raises(GovernanceError, match="not contained in the bundle"):
        restore(fresh, old.path, **OK)


def test_tampered_bundle_refused_without_changes(tmp_path):
    store = new_store(tmp_path)
    bundle = create_backup(store, tmp_path / "backups")
    (bundle.path / "governance" / "policy.toml").write_text("tampered", encoding="utf-8")
    shutil.rmtree(tmp_path / "gov")
    fresh = GovernanceStore(store.decisions_dir, store.governance_dir, clock=Clock())
    with pytest.raises(GovernanceError, match="does not verify"):
        restore(fresh, bundle.path, **OK)
    assert fresh.status()["state"] == "uninitialized"


# =========================================================================== B02
def _tail(store, record_type, body):
    """Append a structurally valid, correctly chained record WITHOUT committing it (simulates residue)."""
    st = store.read_state()
    env = store._chain(st.authorities.records[-1], record_type, body, ts(store.clock()))
    with open(store.registry_path, "ab") as fh:
        fh.write(serialize(env))
    return env


def _assert_refused_unchanged(store, **kw):
    files = files_of(store)
    with pytest.raises(GovernanceError, match="would be invalid"):
        store.recover("commit_uncommitted_tail", **kw)
    assert files_of(store) == files
    assert not (store.governance_dir / RECOVERY_DIR).exists()


def test_semantically_invalid_registry_tail_is_not_published(tmp_path):
    store = new_store(tmp_path)
    _tail(store, "grant", {"person_id": "synthetic.nobody", "roles": ["data_reviewer"],
                           "scope": {"dimensions": ["*"], "events": None},
                           "valid_from_utc": "2026-01-01T00:00:00.000000Z", "valid_to_utc": None,
                           "granted_by": OWNER, "external_approval_ref": "SYN", "grant_evidence": [],
                           "reasoning": "grantee never registered"})
    _assert_refused_unchanged(store, **OK)
    store.recover("discard_uncommitted_tail", **OK)          # the valid alternative still works
    assert store.read_state().authorities.records[-1]["record_type"] == "recovery"


def test_invalid_policy_adoption_in_recovered_tail_is_not_published(tmp_path):
    store = new_store(tmp_path)
    with_engineer(store)
    _tail(store, "adopt_policy", {"policy_text": POLICY_2,
                                  "policy_sha256": __import__("hashlib").sha256(POLICY_2.encode()).hexdigest(),
                                  "adopted_by": ENGINEER, "reasoning": "not an administrator"})
    _assert_refused_unchanged(store, **OK)


@pytest.mark.parametrize("performed_by,reasoning", [("", "x"), ("Not A Valid Id!", "x"), (OWNER, "   "),
                                                    ("automated_pipeline", "x"), ("synthetic.stranger", "x")])
def test_invalid_recovery_metadata_changes_nothing(tmp_path, performed_by, reasoning):
    store = new_store(tmp_path)
    add(store)
    with open(store.ledger_path, "ab") as fh:
        fh.write(b'{"torn')
    files = files_of(store)
    with pytest.raises(GovernanceError, match="invalid recovery metadata|would be invalid"):
        store.recover("discard_uncommitted_tail", confirm=RECOVERY_CONFIRMATION, performed_by=performed_by,
                      reasoning=reasoning)
    assert files_of(store) == files and not store.quarantine_dir.exists()
    bundle = create_backup(new_store(tmp_path, name="src"), tmp_path / "bk")
    with pytest.raises(GovernanceError):
        restore(store, bundle.path, confirm=RECOVERY_CONFIRMATION, performed_by=performed_by, reasoning=reasoning,
                accept_loss=True)
    assert files_of(store) == files


def _fail(monkeypatch, name, on_call=1):
    real = getattr(gstore, name)
    calls = {"n": 0}

    def flaky(*a, **k):
        calls["n"] += 1
        if calls["n"] == on_call:
            raise OSError(f"simulated interruption in {name}")
        return real(*a, **k)
    monkeypatch.setattr(gstore, name, flaky)


def _restart_and_complete(store):
    fresh = GovernanceStore(store.decisions_dir, store.governance_dir, clock=store.clock)
    assert fresh.status()["state"] == "recovery_incomplete"
    with pytest.raises(GovernanceError, match="recovery incomplete"):
        fresh.read_state()
    with pytest.raises(GovernanceError):
        add(fresh, action="mark_not_applicable")
    with pytest.raises(GovernanceError, match="awaits completion"):
        fresh.recover("discard_uncommitted_tail", **OK)
    out = fresh.recover("complete_interrupted_recovery", confirm=RECOVERY_CONFIRMATION)
    st = fresh.read_state()
    assert not (fresh.governance_dir / RECOVERY_DIR).exists()
    assert fresh.status()["state"] == "initialized"
    assert out["state_hash"] == st.head["state_hash"]
    return fresh, st, out


def _torn(store):
    add(store)
    committed = store.ledger_path.read_bytes()
    with open(store.ledger_path, "ab") as fh:
        fh.write(b'{"torn tail')
    return committed


def test_interruption_before_plan_is_durable_changes_nothing(tmp_path, monkeypatch):
    store = new_store(tmp_path)
    _torn(store)
    files = files_of(store)
    _fail(monkeypatch, "_atomic_write", on_call=3)            # while staging candidate files
    with pytest.raises(OSError):
        store.recover("discard_uncommitted_tail", **OK)
    monkeypatch.undo()
    assert {k: v for k, v in files_of(store).items() if f"/{RECOVERY_DIR}/" not in k} == files
    fresh = GovernanceStore(store.decisions_dir, store.governance_dir, clock=store.clock)
    assert fresh.status()["state"] == "initialized"           # plan never became durable: nothing committed
    fresh.recover("discard_uncommitted_tail", **OK)            # debris preserved, recovery proceeds
    assert any("unplanned-staging-debris" in p.name for p in fresh.quarantine_dir.iterdir())


def test_interruption_before_head_publication(tmp_path, monkeypatch):
    store = new_store(tmp_path)
    committed = _torn(store)
    original = store.ledger_path.read_bytes()
    _fail(monkeypatch, "_publish_head")
    with pytest.raises(OSError):
        store.recover("discard_uncommitted_tail", **OK)
    monkeypatch.undo()
    fresh, st, out = _restart_and_complete(store)
    assert out["completed_action"] == "discard_uncommitted_tail"
    recs = [r for r in st.decisions.records if r["record_type"] == "recovery"]
    assert len(recs) == 1 and recs[0]["entry_id"] == out["recovery_entry_id"]
    assert st.decisions.committed.startswith(committed)
    assert original in quarantined(fresh).values()            # byte-exact damaged original preserved


def test_interruption_after_head_publication_before_completion(tmp_path, monkeypatch):
    store = new_store(tmp_path)
    _torn(store)
    _fail(monkeypatch, "_finish_recovery")
    with pytest.raises(OSError):
        store.recover("discard_uncommitted_tail", **OK)
    monkeypatch.undo()
    fresh, st, out = _restart_and_complete(store)
    assert st.decisions.records[-1]["entry_id"] == out["recovery_entry_id"]


def test_interrupted_missing_head_reconstruction(tmp_path, monkeypatch):
    store = new_store(tmp_path)
    add(store)
    store.head_path.unlink()
    _fail(monkeypatch, "_publish_head")
    with pytest.raises(OSError):
        store.recover("rebuild_head", **OK)
    monkeypatch.undo()
    fresh, st, out = _restart_and_complete(store)
    assert out["completed_action"] == "rebuild_head"
    assert st.authorities.records[-1]["body"]["action"] == "rebuild_head"


@pytest.mark.parametrize("fault,on_call", [("_atomic_write", 7), ("_publish_head", 1), ("_finish_recovery", 1)])
def test_interrupted_bundle_restoration(tmp_path, monkeypatch, fault, on_call):
    store = new_store(tmp_path)
    backup = create_backup(store, tmp_path / "backups")
    add(store)
    displaced = files_of(store)
    _fail(monkeypatch, fault, on_call)                        # 7th write = registry install, ledger already replaced
    with pytest.raises(OSError):
        restore(store, backup.path, accept_loss=True, **OK)
    monkeypatch.undo()
    fresh, st, out = _restart_and_complete(store)
    assert out["completed_action"] == "restore_from_bundle"
    assert st.decisions.committed == verify_bundle(backup.path).files["decisions/review_decisions.jsonl"]
    assert st.authorities.records[-1]["body"]["action"] == "restore_from_bundle"
    q = quarantined(fresh)
    assert all(data in q.values() for data in displaced.values())


def test_successful_policy_recovery_quarantine_is_byte_exact(tmp_path):
    store = new_store(tmp_path)
    edited = POLICY_2.encode("utf-8") + b"# unadopted edit\n"
    store.policy_path.write_bytes(edited)
    out = store.recover("restore_policy_file", **OK)
    assert (store.quarantine_dir / out["policy_file"]["quarantined_as"]).read_bytes() == edited
    st = store.read_state()
    assert st.authorities.records[-1]["body"]["details"]["policy_file"]["sha256"] == out["policy_file"]["sha256"]


def test_completion_refuses_tampered_staging(tmp_path, monkeypatch):
    store = new_store(tmp_path)
    _torn(store)
    _fail(monkeypatch, "_publish_head")
    with pytest.raises(OSError):
        store.recover("discard_uncommitted_tail", **OK)
    monkeypatch.undo()
    staged = store.governance_dir / RECOVERY_DIR / "decisions.jsonl"
    staged.write_bytes(staged.read_bytes() + b"x")
    with pytest.raises(GovernanceError, match="differs from the plan"):
        store.recover("complete_interrupted_recovery", confirm=RECOVERY_CONFIRMATION)
    assert (store.governance_dir / RECOVERY_DIR / PLAN_FILE).exists()
    assert store.status()["state"] == "recovery_incomplete"


def test_initialisation_refused_while_recovery_incomplete(tmp_path, monkeypatch):
    from abc_pipeline.governance import NEW_SYSTEM_CONFIRMATION
    from governance_fixtures import POLICY, bootstrap_body
    store = new_store(tmp_path)
    _torn(store)
    _fail(monkeypatch, "_publish_head")
    with pytest.raises(OSError):
        store.recover("discard_uncommitted_tail", **OK)
    monkeypatch.undo()
    with pytest.raises(GovernanceError, match="already exist"):
        store.initialize(bootstrap=bootstrap_body(), policy_text=POLICY, adoption_reasoning="x",
                         confirm=NEW_SYSTEM_CONFIRMATION)
