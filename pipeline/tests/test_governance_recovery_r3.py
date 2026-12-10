"""M4B review correction R3 - B03: policy-only recovery must never discard uncommitted governance evidence.
Synthetic identities, temporary directories."""

from __future__ import annotations

import pytest

from abc_pipeline.governance import RECOVERY_CONFIRMATION, GovernanceError
from abc_pipeline.governance.chainlog import serialize
from abc_pipeline.governance.fingerprint import EvidenceContext
from abc_pipeline.governance.store import RECOVERY_DIR
from governance_fixtures import OWNER, POLICY, dataset, decision, keys, new_store, ts

OK = dict(confirm=RECOVERY_CONFIRMATION, performed_by=OWNER, reasoning="synthetic review")
TORN = b"SYNTHETIC TORN TAIL"
EDITED = b"edited policy"


def files_of(store) -> dict[str, bytes]:
    out = {}
    for root in (store.decisions_dir, store.governance_dir):
        for p in sorted(root.rglob("*")):
            rel = p.relative_to(root)
            if p.is_file() and rel.parts[0] not in ("quarantine", ".lock"):
                out[f"{root.name}/{rel.as_posix()}"] = p.read_bytes()
    return out


def quarantined(store) -> list[bytes]:
    return [p.read_bytes() for p in store.quarantine_dir.rglob("*") if p.is_file()] if store.quarantine_dir.exists() else []


def complete_decision_tail(store) -> bytes:
    """A complete, correctly chained but uncommitted decision record (durable line, head never published)."""
    d = dataset()
    ctx, k = EvidenceContext(d), keys(d)
    st = store.read_state()
    body = decision(ctx, action="verify", kind="measurement", key=k["reported"],
                    dimension="measurement_validity_numerical", person=OWNER, evidence_type="comparison_record")
    body.update(registry_seq=st.head["authorities"]["seq"], registry_head_hash=st.head["authorities"]["record_hash"],
                policy_sha256=st.head["policy_sha256"])
    line = serialize(store._chain(st.decisions.records[-1], "decision", body, ts(store.clock())))
    with open(store.ledger_path, "ab") as fh:
        fh.write(line)
    return line


def complete_registry_tail(store) -> bytes:
    st = store.read_state()
    body = {"person": {"person_id": "synthetic.later", "display_name": "Synthetic Later", "organisation": "SYN",
                       "contact_ref": None, "synthetic": True}, "registered_by": OWNER, "reasoning": "synthetic"}
    line = serialize(store._chain(st.authorities.records[-1], "register_person", body, ts(store.clock())))
    with open(store.registry_path, "ab") as fh:
        fh.write(line)
    return line


def torn(path) -> bytes:
    with open(path, "ab") as fh:
        fh.write(TORN)
    return TORN


def test_reviewer_reproduction(tmp_path):
    store = new_store(tmp_path)
    store.ledger_path.write_bytes(store.ledger_path.read_bytes() + TORN)
    store.policy_path.write_bytes(EDITED)
    with pytest.raises(GovernanceError, match="uncommitted byte"):
        store.recover("restore_policy_file", **OK)
    assert TORN in store.ledger_path.read_bytes()


@pytest.mark.parametrize("tails", [("decisions_torn",), ("decisions_complete",), ("authorities_torn",),
                                   ("authorities_complete",), ("decisions_torn", "authorities_complete"),
                                   ("decisions_complete", "authorities_torn")])
def test_policy_recovery_refused_with_any_uncommitted_tail(tmp_path, tails):
    store = new_store(tmp_path)
    for t in sorted(tails, key=lambda x: x.endswith("_torn")):      # build complete records before tearing a log
        if t == "decisions_torn":
            torn(store.ledger_path)
        elif t == "decisions_complete":
            complete_decision_tail(store)
        elif t == "authorities_torn":
            torn(store.registry_path)
        else:
            complete_registry_tail(store)
    store.policy_path.write_bytes(EDITED)
    before = files_of(store)
    with pytest.raises(GovernanceError, match="resolve the interrupted write explicitly") as exc:
        store.recover("restore_policy_file", **OK)
    assert len([p for p in exc.value.problems if "uncommitted byte" in p]) == len(tails)
    assert files_of(store) == before                      # every original byte preserved
    assert quarantined(store) == [] and not (store.governance_dir / RECOVERY_DIR).exists()


def test_policy_only_recovery_without_tails_still_succeeds(tmp_path):
    store = new_store(tmp_path)
    store.policy_path.write_bytes(EDITED)
    out = store.recover("restore_policy_file", **OK)
    assert EDITED in quarantined(store)
    assert store.read_state().policy_text == POLICY
    assert out["logs"] == {}


def test_discard_then_policy_restored_in_one_explicit_operation(tmp_path):
    store = new_store(tmp_path)
    original_ledger = store.ledger_path.read_bytes() + torn(store.ledger_path)
    store.policy_path.write_bytes(EDITED)
    with pytest.raises(GovernanceError):
        store.recover("restore_policy_file", **OK)
    out = store.recover("discard_uncommitted_tail", **OK)
    q = quarantined(store)
    assert original_ledger in q and EDITED in q            # torn tail and edited policy both preserved
    assert out["logs"]["decisions"]["tail_length"] == len(TORN)
    assert out["policy_file"]["sha256"]
    st = store.read_state()
    audit = st.decisions.records[-1]["body"]["details"]
    assert audit["logs"]["decisions"]["tail_sha256"] == out["logs"]["decisions"]["tail_sha256"]
    assert audit["policy_file"]["quarantined_as"] == out["policy_file"]["quarantined_as"]
    assert st.policy_text == POLICY


def test_commit_tail_then_policy_restored_with_evidence(tmp_path):
    store = new_store(tmp_path)
    line = complete_registry_tail(store)
    store.policy_path.write_bytes(EDITED)
    out = store.recover("commit_uncommitted_tail", **OK)
    st = store.read_state()
    assert line in st.authorities.committed                # the uncommitted record is kept, now committed
    assert out["logs"]["authorities"]["committed_entry_ids"]
    assert EDITED in quarantined(store)
    assert st.authorities.records[-1]["body"]["details"]["policy_file"]["sha256"] == out["policy_file"]["sha256"]


def test_policy_recovery_after_separate_tail_recovery(tmp_path):
    store = new_store(tmp_path)
    original_registry = store.registry_path.read_bytes() + torn(store.registry_path)
    store.recover("discard_uncommitted_tail", **OK)        # policy file untouched here
    store.policy_path.write_bytes(EDITED)
    store.recover("restore_policy_file", **OK)
    q = quarantined(store)
    assert original_registry in q and EDITED in q
    actions = [r["body"]["action"] for r in store.read_state().authorities.records if r["record_type"] == "recovery"]
    assert actions == ["discard_uncommitted_tail", "restore_policy_file"]
