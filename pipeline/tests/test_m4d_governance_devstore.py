"""M4D - identity decisions through M4B governance, fingerprint fp3, development schema 4.dev-m4d.1 (synthetic only).

Every decision is authored by a SYNTHETIC person holding a synthetic grant; the automated pipeline never decides."""

from __future__ import annotations

import json
import uuid

import pyarrow.parquet as pq
import pytest

from abc_pipeline import SCHEMA_VERSION, devstore, schema_history as sh
from abc_pipeline.governance import GovernanceError, canonical
from abc_pipeline.governance.definitions import definition_hashes
from abc_pipeline.governance.engine import evaluate
from abc_pipeline.governance.fingerprint import EvidenceContext, UnsupportedTarget, measurement_key, source_event_key
from abc_pipeline.identity import recordings as idr
from abc_pipeline.identity.tables import (M4D_DEV_SCHEMA_ID as M4D, M4D_TABLE_NAMES, SUPERSEDED_M4D_SCHEMA_IDS,
                                          definition_m4d)
from abc_pipeline.measurement import compare
from abc_pipeline.measurement.tables import M4C_DEV_SCHEMA_ID as M4C, M4C_TABLE_NAMES
from abc_pipeline.schema_history import freeze
from abc_pipeline.schema_history.migrate import migrate
from abc_pipeline.store import SnapshotIntegrityError, validate_current
from governance_fixtures import ENGINEER, OWNER, POLICY, Clock, grant, new_store, register, with_engineer
from m4c_fixtures import S_CSV, standard
from m4d_fixtures import (CSV, EV1, EV2, NOMIS, PDF, Builder, children, deep, effective, fp, groups, identity, recs_by,
                          sid, with_times)

POLICY_FP2 = POLICY.replace("policy-1", "policy-fp2").replace('fingerprint_version = "fp1"', 'fingerprint_version = "fp2"')
POLICY_FP3 = POLICY.replace("policy-1", "policy-fp3").replace('fingerprint_version = "fp1"', 'fingerprint_version = "fp3"')
DI, EA, NUM = "deployment_identity", "event_association", "measurement_validity_numerical"

# fp2 vectors on m4c_fixtures.standard(), computed by the committed M4C code (8ef15d0) BEFORE any M4D change.
FP2_GOLDEN_MEASUREMENT = "fp2:cdc89536bb09dc02831b9cf06ad7d4ddf734aa9a8f5eb1e3dacd649a8ec815cc"
FP2_GOLDEN_COMPARISON = ("cmp1_435f518cac6c34cbbb99582a9c99900e",
                         "fp2:bc56c3caa44b6bfe7490a523d59e9cb0c1367d2519b922e24b70b076cc33d553")
FP2_GOLDEN_DEPLOYMENT = "fp2:be33c9dd95b442b6fd9def0fcc217a5da978aaee6cd9b3201f05316db15e5193"
DEFINITION_HASHES = {"fp1": "883f94212489bdc2bb0335160a597c0a0b0bd6847aee3b869a185806dc4288da",
                     "fp2": "5f511cb0ce02da4c12090522313806e91c86ec997110ca8ddcf8995971b70669"}
FROZEN_HASHES = {"1": "88ad304175cd105e9e48833736f47f9ebff1f815fec9b2d16c383f3975cdc4db",
                 "2": "877082ec9599b784970528c7ae38ba6fa7504e8c80b9c5b2dc10dbb3c12a139e",
                 "3": "8fe5d8bd64f47694113112e0ef052230c3b1699b90c4b5eb33c86ac52d16ee8f",
                 "4.dev-m4b.1": "d8d916fd3ac270f652b9cc997584e023dadcc5a9ffbe3b24a16dd5d8d4a20853"}


def body(ctx, kind, key, dim, action="verify", outcome=None, person=ENGINEER, supersedes=(), version="fp3",
         evidence_type="field_log"):
    f = ctx.fingerprint(version, dim, kind, key)
    return {"submission_id": uuid.uuid4().hex, "action": action, "target_kind": kind, "target_key": key,
            "target_event_id": ctx.target_event(kind, key), "dimension": dim, "outcome_value": outcome,
            "person_id": person, "claimed_role": None, "reasoning": f"synthetic {action}",
            "evidence": [{"evidence_type": evidence_type, "source_id": None, "locator": None,
                          "external_reference": "SYNTHETIC-FIELD-LOG", "description": "synthetic"}],
            "fingerprint_version": f.version, "evidence_fingerprint": f.fingerprint,
            "evidence_items": [dict(i) for i in f.items], "supersedes": list(supersedes), "withdraws": None,
            "reaffirms": None, "decided_at": None}


@pytest.fixture
def gov(tmp_path):
    store = new_store(tmp_path, Clock())
    store.adopt_policy(POLICY_FP3, adopted_by=OWNER, reasoning="synthetic fp3 policy")
    with_engineer(store)
    return store


def apply_ledger(store, d):
    st = store.read_state()
    ev = evaluate(st.decisions.records, st.authorities.records, EvidenceContext(d))
    return identity(d, ev, st.decisions.records), ev


def two_recordings():
    """One instrument, one event, two recordings (the instrument may or may not have moved: not documented)."""
    b = Builder()
    dep = b.deployment(EV1, "S1")
    b.report(dep, "R1", b.source(sid(1), PDF, EV1), time="2026-01-15T10:30:00")
    b.report(dep, "R2", b.source(sid(2), PDF, EV1), values=(("Tran", "0.900"),), time="2026-01-15T10:31:00")
    r = recs_by(identity(b.d), "recording_ref_canonical")
    return b, dep, r["R1"]["recording_id"], r["R2"]["recording_id"]


# ---------------------------------------------------------------- historical fingerprint compatibility
def test_fp1_and_fp2_interpretations_are_unchanged():
    d = standard()
    ctx = EvidenceContext(d)
    rep = next(m for m in d["deployment_measurements"] if m["channel_native"] == "Vert"
               and m["origin"] == "instrument_reported" and m["source_id"].startswith("1"))
    assert ctx.fingerprint("fp2", NUM, "measurement", measurement_key(rep)).fingerprint == FP2_GOLDEN_MEASUREMENT
    assert ctx.fingerprint("fp2", NUM, "comparison", FP2_GOLDEN_COMPARISON[0]).fingerprint == FP2_GOLDEN_COMPARISON[1]
    assert ctx.fingerprint("fp2", DI, "deployment", d["deployments"][0]["deployment_id"]).fingerprint == \
        FP2_GOLDEN_DEPLOYMENT
    h = definition_hashes()
    assert {k: h[k] for k in DEFINITION_HASHES} == DEFINITION_HASHES and set(h) == {"am1", "lc1", "fp1", "fp2", "fp3", "fp4"}
    rid = identity(d)["recordings"][0]["recording_id"]
    for v in ("fp1", "fp2"):
        with pytest.raises(UnsupportedTarget):
            ctx.fingerprint(v, DI, "recording", rid)


def test_new_decisions_cannot_use_an_obsolete_fingerprint_version(gov):
    d = standard()
    ctx = EvidenceContext(d)
    b = body(ctx, "deployment", d["deployments"][0]["deployment_id"], DI, version="fp2")
    with pytest.raises(GovernanceError, match="older than fp3"):
        gov.append_decision(b, context=ctx, allow_inert=True)


def test_recorded_fp2_decisions_keep_their_interpretation_under_fp3(tmp_path):
    store = new_store(tmp_path, Clock())
    store.adopt_policy(POLICY_FP2, adopted_by=OWNER, reasoning="synthetic fp2 policy")
    with_engineer(store)
    d = standard()
    ctx = EvidenceContext(d)
    rec = store.append_decision(body(ctx, "deployment", d["deployments"][0]["deployment_id"], DI, version="fp2"),
                                context=ctx)
    store.adopt_policy(POLICY_FP3, adopted_by=OWNER, reasoning="synthetic fp3 policy")
    st = store.read_state()
    x = deep(d)
    for s in x["source_registry"]:
        s["first_file_name"] = "renamed.bin"
    ev = evaluate(st.decisions.records, st.authorities.records, EvidenceContext(x))
    assert ev.effects[rec["entry_id"]].effective_status == "active"        # no identity evidence in fp2


# ---------------------------------------------------------------- fp3 sensitivity
def test_fp3_detects_identity_relevant_changes_and_ignores_irrelevant_ones():
    b, dep = Builder(), None
    dep = b.deployment(EV1, "S1")
    s1 = b.source(sid(1), CSV, EV1)
    w = b.waveform(EV1, dep, s1, "R1", "a" * 64)
    b.report(dep, "R1", s1, time="2026-01-15T10:30:00", sensor_check=False)
    rid = identity(b.d)["recordings"][0]["recording_id"]
    before = fp(b.d, "fp3", DI, "recording", rid)
    assert before == fp(b.d, "fp3", DI, "recording", rid)
    same = deep(b.d)
    for s in same["source_registry"]:
        s.update(first_file_name="moved.bin", first_run_id="r7")
    same["waveform_registry"][0]["waveform_path"] = "elsewhere.parquet"
    b2 = Builder(); b2.d = same
    b2.derived(dep, "R1", w, s1)                                   # a newly extracted value of the same recording
    assert fp(same, "fp3", DI, "recording", rid) == before
    changed = deep(b.d)
    b3 = Builder(); b3.d = changed
    b3.report(dep, "R1", b3.source(sid(2), PDF, EV1), time="2026-01-15T11:45:00", sensor_check=False)
    assert identity(changed)["recordings"][0]["identity_status"] == "conflicting_evidence"
    assert fp(changed, "fp3", DI, "recording", rid) != before       # an additional, contradicting document
    b4 = Builder(); b4.d = deep(b.d)
    b4.report(dep, "R9", b4.source(sid(3), PDF, EV1), sensor_check=False)
    assert fp(b4.d, "fp3", DI, "recording", rid) != before          # another recording of the instrument appeared


def test_fp3_detects_changed_identity_rules(monkeypatch):
    d = standard()
    rid = identity(d)["recordings"][0]["recording_id"]
    before = fp(d, "fp3", DI, "recording", rid)
    monkeypatch.setitem(idr.ID2_DEFINITION, "conflicts", {"changed": "a different identity rule"})
    assert fp(d, "fp3", DI, "recording", rid) != before


def test_fp3_adds_identity_evidence_to_numerical_validity():
    d = standard()
    rep = next(m for m in d["deployment_measurements"] if m["origin"] == "instrument_reported")
    k = measurement_key(rep)
    before2, before3 = fp(d, "fp2", NUM, "measurement", k), fp(d, "fp3", NUM, "measurement", k)
    x = deep(d)
    b = Builder(); b.d = x
    b.report(rep["deployment_id"], rep["recording_ref"], b.source(sid(77), PDF, EV1), values=(("Tran", "0.0001"),),
             time="2030-01-01T00:00:00", sensor_check=False)
    if not any(a["field_name"] == "instrument_event_datetime" and a["source_id"] == rep["source_id"]
               for a in x["field_assertions"]):
        b.assertion(EV1, "deployment", rep["deployment_id"], "instrument_event_datetime", "2026-01-01T00:00:00",
                    rep["source_id"], "syn:time")
    assert identity(x)["links"][("measurement", k)]["recording_id"]
    assert fp(x, "fp3", NUM, "measurement", k) != before3
    assert before2 == fp(d, "fp2", NUM, "measurement", k)


# ---------------------------------------------------------------- decisions on recordings
def test_pipeline_never_decides_an_identity(gov):
    b, dep, r1, _ = two_recordings()
    ctx = EvidenceContext(b.d)
    with pytest.raises(GovernanceError):
        gov.append_decision(body(ctx, "recording", r1, DI, person="automated_pipeline"), context=ctx)
    assert all(e["human_status"] == "no_human_decision" for e in apply_ledger(gov, b.d)[0]["recording_deployment_effective"])


def test_provisional_association_upgraded_by_explicit_review(gov):
    b, dep, r1, r2 = two_recordings()
    ctx = EvidenceContext(b.d)
    gov.append_decision(body(ctx, "recording", r1, DI), context=ctx)                         # verify
    gov.append_decision(body(ctx, "recording", r2, DI, "select_value", dep), context=ctx)    # names the deployment
    t, _ = apply_ledger(gov, b.d)
    e = effective(t)
    assert (e[r1]["effective_status"], e[r1]["status_reason"], e[r1]["effective_deployment_id"]) == \
        ("confirmed", "decision_verified", dep)
    assert (e[r2]["effective_status"], e[r2]["status_reason"]) == ("confirmed", "decision_selected_deployment")
    assert [x["effective_recordings"] for x in t["receiver_deployments"]] == [2]
    assert sorted(c["origin"] for c in t["recording_deployment_associations"]) == ["decision", "decision",
                                                                                     "legacy_schema3", "legacy_schema3"]


def test_correction_by_supersession_keeps_the_history(gov):
    b, dep, r1, _ = two_recordings()
    ctx = EvidenceContext(b.d)
    first = gov.append_decision(body(ctx, "recording", r1, DI), context=ctx)
    gov.append_decision(body(ctx, "recording", r1, DI, "reject", supersedes=[first["entry_id"]]), context=ctx)
    t, ev = apply_ledger(gov, b.d)
    e = effective(t)[r1]
    assert (e["effective_status"], e["status_reason"], e["human_status"]) == \
        ("unresolved", "association_rejected", "rejected")
    hist = json.loads(e["history_json"])
    assert [h[1:3] for h in hist] == [["legacy_schema3", "associates"], ["decision", "associates"],
                                      ["decision", "rejects"]]
    claims = {c["decision_id"]: c for c in t["recording_deployment_associations"] if c["recording_id"] == r1}
    assert claims[first["entry_id"]]["decision_effective_status"] == "superseded"
    assert ev.effects[first["entry_id"]].effective_status == "superseded"


def test_new_deployment_is_minted_only_by_decision_and_is_stable(gov):
    b, dep, r1, r2 = two_recordings()
    ctx = EvidenceContext(b.d)
    m = gov.append_decision(body(ctx, "recording", r2, DI, "select_value", "new_deployment:second position"),
                            context=ctx)
    t, _ = apply_ledger(gov, b.d)
    minted = idr.minted_deployment_id(m["entry_id"])
    assert minted == "dep_" + canonical.sha256_hex(f"dep1|{m['entry_id']}|0")[:16]
    rd = {x["deployment_id"]: x for x in t["receiver_deployments"]}
    assert rd[minted]["deployment_origin"] == "decision_minted" and rd[minted]["deployment_label"] == "second position"
    assert rd[minted]["geographic_evidence_status"] == "not_established"           # no coordinates invented
    assert effective(t)[r2]["effective_deployment_id"] == minted
    assert effective(t)[r2]["status_reason"] == "decision_minted_deployment"
    assert effective(t)[r1]["effective_status"] == "unresolved"                    # r1 not decided: not inferred
    gov.append_decision(body(ctx, "recording", r1, DI, "select_value", minted), context=ctx)   # same position
    t2, _ = apply_ledger(gov, b.d)
    assert effective(t2)[r1]["effective_deployment_id"] == minted
    assert {x["deployment_id"] for x in t2["receiver_deployments"]} == {dep, minted}            # ids unchanged
    again = apply_ledger(gov, b.d)[0]
    assert all(again[n] == t2[n] for n in M4D_TABLE_NAMES)                                      # deterministic


def test_invalid_deployment_selections_are_refused(gov):
    b, dep, r1, _ = two_recordings()
    other = b.deployment(EV2, "S1")                                # same instrument, another event
    b.report(other, "R1", b.source(sid(5), PDF, EV2))
    ctx = EvidenceContext(b.d)
    for value, msg in ((other, "another event"), ("dep_0000000000000000", "neither"), ("new_deployment:", "neither")):
        with pytest.raises(GovernanceError, match=msg):
            gov.append_decision(body(ctx, "recording", r1, DI, "select_value", value), context=ctx, allow_inert=True)


def test_conflicting_recording_identity_blocks_association_and_comparison_decisions(gov):
    b = Builder()
    dep = b.deployment(EV1, "S1")                                   # one reference, two acquisition times
    b.report(dep, "R1", b.source(sid(1), PDF, EV1), values=(("Tran", "0.010"),), time="2026-01-15T10:30:00")
    b.report(dep, "R1", b.source(sid(2), PDF, EV1), values=(("Tran", "0.300"),), time="2026-01-20T08:00:00")
    t = identity(b.d)
    [r] = groups(t)
    ctx = EvidenceContext(b.d)
    gov.append_decision(body(ctx, "recording", r["recording_id"], DI), context=ctx)     # verify is recorded ...
    t2, _ = apply_ledger(gov, b.d)
    e = effective(t2)[r["recording_id"]]
    assert (e["effective_status"], e["status_reason"], e["human_status"]) == \
        ("unresolved", "recording_identity_conflicting", "verified")                     # ... but cannot override
    [c] = t["m4c"]["comparisons"]
    with pytest.raises(GovernanceError, match="same-acquisition applicability is identity_conflicting"):
        gov.append_decision(body(ctx, "comparison", c["comparison_id"], NUM, evidence_type="comparison_record"),
                            context=ctx, allow_inert=True)


def test_event_association_conflict_is_resolved_only_by_an_explicit_decision(gov):
    b = Builder()
    shared = b.source(sid(1), CSV, EV1, EV2)
    for ev_ in (EV1, EV2):
        b.report(b.deployment(ev_, "S1"), "R1", shared, sensor_check=False)
    rid = recs_by(identity(b.d), "event_id")[EV1]["recording_id"]
    ctx = EvidenceContext(b.d)
    gov.append_decision(body(ctx, "recording", rid, EA, evidence_type="blast_log"), context=ctx)
    e = effective(apply_ledger(gov, b.d)[0])
    assert e[rid]["effective_status"] == "automatic_single"
    other = recs_by(identity(b.d), "event_id")[EV2]["recording_id"]
    assert e[other]["status_reason"] == "event_association_conflicting"                 # not inferred for EV2


def test_identity_decision_goes_stale_when_identity_evidence_changes(gov):
    b, dep, r1, r2 = two_recordings()
    ctx = EvidenceContext(b.d)
    rec = gov.append_decision(body(ctx, "recording", r1, DI), context=ctx)
    x = deep(b.d)
    bx = Builder(); bx.d = x
    bx.report(dep, "R1", bx.source(sid(9), CSV, EV1), values=(("Tran", "0.1000"),), time="2026-02-01T00:00:00",
              sensor_check=False)
    t, ev = apply_ledger(gov, x)
    assert ev.effects[rec["entry_id"]].effective_status == "stale"
    assert effective(t)[r1]["effective_status"] == "unresolved"


# ---------------------------------------------------------------- shared helpers for the R2 tests
ENG2 = "synthetic.engineer2"
RI = "recording_identity"
T1, T2 = "2026-01-15T10:30:00", "2026-01-20T08:00:00"


def second_engineer(store):
    register(store, ENG2, "Synthetic Engineer Two")
    grant(store, ENG2, ["engineering_authority"])


def put(store, d, kind, key, dim, action="verify", ctx=None, **kw):
    ctx = ctx or EvidenceContext(d)
    return store.append_decision(body(ctx, kind, key, dim, action, **kw), context=ctx)


def view(store, d):
    return apply_ledger(store, d)[0]


def ambiguous():
    """One instrument, one reference, two stating documents without any acquisition time (D01)."""
    b = Builder()
    dep = b.deployment(EV1, "S1")
    b.report(dep, "R1", b.source(sid(1), PDF, EV1))
    b.report(dep, "R1", b.source(sid(2), PDF, EV1), values=(("Tran", "0.300"), ("Vert", "0.400"), ("Long", "0.250")))
    return b, dep, groups(identity(b.d))[0]["recording_id"]


def conflicting_times():
    b = Builder()
    dep = b.deployment(EV1, "S1")
    b.report(dep, "R1", b.source(sid(1), PDF, EV1), time=T1)
    b.report(dep, "R1", b.source(sid(2), PDF, EV1), values=(("Tran", "0.300"),), time=T2)
    return b, dep, groups(identity(b.d))[0]["recording_id"]


def corroborated():
    b = Builder()
    dep = b.deployment(EV1, "S1")
    b.report(dep, "R1", b.source(sid(1), PDF, EV1), time=T1)
    b.report(dep, "R1", b.source(sid(2), PDF, EV1), values=(("Tran", "0.300"),), time=T1, sensor_check=False)
    return b, dep, groups(identity(b.d))[0]["recording_id"]


def single():
    b = Builder()
    dep = b.deployment(EV1, "S1")
    b.report(dep, "R1", b.source(sid(1), PDF, EV1), time=T1)
    return b, dep, groups(identity(b.d))[0]["recording_id"]


# ---------------------------------------------------------------- D04: resolving an ambiguous recording identity
def test_deployment_verification_alone_does_not_establish_recording_equivalence(gov):
    b, dep, g = ambiguous()
    put(gov, b.d, "recording", g, DI)
    e = effective(view(gov, b.d))[g]
    assert (e["effective_status"], e["status_reason"], e["human_status"], e["identity_established"]) == \
        ("unresolved", "recording_identity_unestablished", "verified", False)


def test_identity_verification_confirms_one_acquisition_and_leaves_the_evidence_untouched(gov):
    b, dep, g = ambiguous()
    before = identity(b.d)
    d1 = put(gov, b.d, RI, g, DI)
    t = view(gov, b.d)
    e = effective(t)[g]
    assert (e["identity_effective_status"], e["identity_established"], e["identity_human_status"]) == \
        ("confirmed_same_acquisition", True, "verified")
    assert json.loads(e["identity_basis_decision_ids_json"]) == [d1["entry_id"]]
    assert e["effective_status"] == "automatic_single"                  # still the provisional rule, now established
    assert t["recordings"] == before["recordings"] and t["recording_evidence_links"] == before["recording_evidence_links"]
    put(gov, b.d, "recording", g, DI)                                   # only now a deployment decision can confirm
    e = effective(view(gov, b.d))[g]
    assert (e["effective_status"], e["status_reason"], e["effective_deployment_id"]) == \
        ("confirmed", "decision_verified", dep)


def test_identity_reject_separates_the_documents_without_destroying_the_group(gov):
    b, dep, g = ambiguous()
    before = identity(b.d)
    rej = put(gov, b.d, RI, g, DI, "reject")
    t = view(gov, b.d)
    e, kids = effective(t), children(t, g)
    assert (e[g]["identity_effective_status"], e[g]["effective_status"], e[g]["status_reason"]) == \
        ("superseded_by_split", "not_in_effect", "superseded_by_split")
    assert len(kids) == 2
    for c in kids:
        x = e[c["recording_id"]]
        assert (x["identity_effective_status"], x["identity_established"]) == ("distinct_source_acquisition", True)
        assert (x["effective_status"], x["status_reason"]) == ("unresolved", "multiple_recordings_of_instrument_in_event")
        assert json.loads(x["identity_basis_decision_ids_json"]) == [rej["entry_id"]]
    assert t["recordings"] == before["recordings"]                      # nothing merged, split or deleted
    c1, c2 = (c["recording_id"] for c in kids)
    put(gov, b.d, "recording", c1, DI)                                  # each acquisition is now associable
    put(gov, b.d, "recording", c2, DI, "select_value", outcome=dep)
    t = view(gov, b.d)
    assert {effective(t)[c]["effective_status"] for c in (c1, c2)} == {"confirmed"}
    assert [r["effective_recordings"] for r in t["receiver_deployments"]] == [2]


def test_identity_correction_by_supersession_keeps_every_claim(gov):
    b, dep, g = ambiguous()
    first = put(gov, b.d, RI, g, DI)
    second = put(gov, b.d, RI, g, DI, "reject", supersedes=[first["entry_id"]])
    t, ev = apply_ledger(gov, b.d)
    e = effective(t)[g]
    assert json.loads(e["identity_history_json"]) == [[first["entry_id"], "verify", "superseded"],
                                                       [second["entry_id"], "reject", "active"]]
    assert e["identity_effective_status"] == "superseded_by_split" and e["identity_human_status"] == "rejected"
    assert ev.effects[first["entry_id"]].effective_status == "superseded"


def test_conflicting_evidence_cannot_be_overridden_but_the_documents_can_be_separated(gov):
    b, dep, g = conflicting_times()
    ctx = EvidenceContext(b.d)
    with pytest.raises(GovernanceError, match="cannot override it"):
        gov.append_decision(body(ctx, RI, g, DI), context=ctx, allow_inert=True)
    put(gov, b.d, RI, g, DI, "reject")
    t = view(gov, b.d)
    e = effective(t)
    assert e[g]["identity_effective_status"] == "superseded_by_split"
    assert {e[c["recording_id"]]["identity_effective_status"] for c in children(t, g)} == {"distinct_source_acquisition"}
    [grp] = groups(t)
    assert grp["identity_status"] == "conflicting_evidence"             # the contradiction itself stays on record


def test_identity_decisions_are_restricted_to_what_is_defined(gov):
    b, dep, g = ambiguous()
    ctx = EvidenceContext(b.d)
    for action, outcome in (("select_value", "x"), ("mark_not_applicable", None)):
        with pytest.raises(GovernanceError, match="not defined for recording identity"):
            gov.append_decision(body(ctx, RI, g, DI, action, outcome), context=ctx, allow_inert=True)
    kid = children(identity(b.d), g)[0]["recording_id"]
    on_child = dict(body(ctx, RI, g, DI), target_key=kid)               # a per-document candidate is not a target
    with pytest.raises(GovernanceError, match="two or more stating documents"):
        gov.append_decision(on_child, context=ctx, allow_inert=True)
    s, dep1, g1 = single()
    ctx1 = EvidenceContext(s.d)
    with pytest.raises(GovernanceError, match="two or more stating documents"):
        gov.append_decision(body(ctx1, RI, g1, DI), context=ctx1, allow_inert=True)


def test_nothing_resolves_a_group_without_a_stating_document_except_independent_evidence(gov):
    """D06: deployment verification, event association and identity decisions cannot establish it."""
    b = Builder()
    dep = b.deployment(EV1, "S1")
    b.report(dep, "-", b.source(sid(1), PDF, EV1))
    s2 = b.source(sid(2), CSV, EV1)
    b.waveform(EV1, dep, s2, None, "a" * 64, link="corroborated_by_report")
    g = groups(identity(b.d))[0]["recording_id"]
    assert effective(view(gov, b.d))[g]["effective_status"] == "unresolved"
    put(gov, b.d, "recording", g, DI)                                       # deployment verification ...
    put(gov, b.d, "recording", g, EA, evidence_type="blast_log")           # ... and a verified event association
    e = effective(view(gov, b.d))[g]
    assert (e["human_status"], e["effective_status"], e["status_reason"], e["identity_established"]) == \
        ("verified", "unresolved", "recording_identity_unestablished", False)
    ctx = EvidenceContext(b.d)
    for action in ("verify", "reject"):                                     # no identity to resolve: refused
        with pytest.raises(GovernanceError, match="two or more stating documents"):
            gov.append_decision(body(ctx, RI, g, DI, action), context=ctx, allow_inert=True)


def test_disputed_identity_decisions_leave_even_a_corroborated_group_unestablished(gov):
    second_engineer(gov)
    b, dep, g = corroborated()
    assert effective(view(gov, b.d))[g]["identity_effective_status"] == "corroborated_by_acquisition_time"
    put(gov, b.d, RI, g, DI)
    put(gov, b.d, RI, g, DI, "reject", person=ENG2)
    e = effective(view(gov, b.d))[g]
    assert (e["identity_human_status"], e["identity_effective_status"], e["identity_established"]) == \
        ("disputed", "unestablished_candidate_group", False)
    assert (e["effective_status"], e["status_reason"]) == ("unresolved", "recording_identity_unestablished")


def test_stale_identity_verification_no_longer_establishes_the_group(gov):
    b, dep, g = ambiguous()
    rec = put(gov, b.d, RI, g, DI)
    x = deep(b.d)
    bx = Builder()
    bx.d = x
    bx.report(dep, "R1", bx.source(sid(3), CSV, EV1), values=(("Vert", "0.1000"),), sensor_check=False)
    t, ev = apply_ledger(gov, x)
    assert ev.effects[rec["entry_id"]].effective_status == "stale"
    e = effective(t)[g]
    assert (e["identity_human_status"], e["identity_effective_status"]) == ("review_required", "unestablished_candidate_group")
    assert e["effective_status"] == "unresolved"


def test_identity_fingerprint_detects_relevant_changes_and_ignores_irrelevant_ones():
    b, dep, g = ambiguous()
    before = fp(b.d, "fp3", DI, RI, g)
    x = deep(b.d)
    for src in x["source_registry"]:
        src.update(first_file_name="moved.bin", first_run_id="r9")
    assert fp(x, "fp3", DI, RI, g) == before
    y = deep(b.d)
    by = Builder()
    by.d = y
    by.report(dep, "R1", by.source(sid(3), CSV, EV1), values=(("Vert", "0.1000"),), sensor_check=False)
    assert fp(y, "fp3", DI, RI, g) != before                       # another stating document
    z = deep(b.d)
    z["field_assertions"] = [a for a in z["field_assertions"] if a["source_id"] != sid(2)]
    z["deployment_measurements"] = [m for m in z["deployment_measurements"] if m["source_id"] != sid(2)]
    assert fp(z, "fp3", DI, RI, g) != before                       # the document set changed
    assert fp(b.d, "fp3", DI, RI, children(identity(b.d), g)[0]["recording_id"]) is None   # only groups are targets


# ---------------------------------------------------------------- D03: upstream event-association decisions
def test_event_association_rejection_without_any_automatic_conflict_blocks_the_association(gov):
    b, dep, g = single()
    assert effective(view(gov, b.d))[g]["effective_status"] == "automatic_single"
    rej = put(gov, b.d, "recording", g, EA, "reject", evidence_type="blast_log")
    e = effective(view(gov, b.d))[g]
    assert (e["effective_status"], e["status_reason"]) == ("unresolved", "event_association_rejected")
    [blk] = json.loads(e["blocking_decisions_json"])
    assert (blk["target_kind"], blk["dimension"], blk["human_status"], blk["decision_ids"]) == \
        ("recording", EA, "rejected", [rej["entry_id"]])


def test_a_deployment_verification_cannot_override_a_rejected_event_association(gov):
    b, dep, g = single()
    put(gov, b.d, "recording", g, EA, "reject", evidence_type="blast_log")
    put(gov, b.d, "recording", g, DI)
    e = effective(view(gov, b.d))[g]
    assert (e["human_status"], e["effective_status"], e["status_reason"]) == \
        ("verified", "unresolved", "event_association_rejected")


def test_a_disputed_event_association_blocks_with_every_conflicting_decision(gov):
    second_engineer(gov)
    b, dep, g = single()
    a = put(gov, b.d, "recording", g, EA, evidence_type="blast_log")
    c = put(gov, b.d, "recording", g, EA, "reject", evidence_type="blast_log", person=ENG2)
    e = effective(view(gov, b.d))[g]
    assert (e["effective_status"], e["status_reason"]) == ("unresolved", "event_association_disputed")
    [blk] = json.loads(e["blocking_decisions_json"])
    assert sorted(blk["decision_ids"]) == sorted([a["entry_id"], c["entry_id"]])


def test_event_association_not_applicable_makes_the_association_not_applicable(gov):
    b, dep, g = single()
    put(gov, b.d, "recording", g, EA, "mark_not_applicable", evidence_type="blast_log")
    e = effective(view(gov, b.d))[g]
    assert (e["effective_status"], e["status_reason"]) == ("not_applicable", "event_association_not_applicable")


def test_stale_event_association_verification_no_longer_clears_a_conflict(gov):
    b = Builder()
    shared = b.source(sid(1), CSV, EV1, EV2)                          # the same bytes filed under two events
    for ev_ in (EV1, EV2):
        b.report(b.deployment(ev_, "S1"), "R1", shared, sensor_check=False)
    g = recs_by(identity(b.d), "event_id")[EV1]["recording_id"]
    ver = put(gov, b.d, "recording", g, EA, evidence_type="blast_log")
    assert effective(view(gov, b.d))[g]["effective_status"] == "automatic_single"     # explicit resolution
    x = deep(b.d)
    bx = Builder()
    bx.d = x
    bx.assertion(EV1, "deployment", f"{EV1}__synvendor:S1", "instrument_event_datetime", T1, shared, "syn:time")
    t, ev = apply_ledger(gov, x)
    assert ev.effects[ver["entry_id"]].effective_status == "stale"
    e = effective(t)[g]
    assert (e["effective_status"], e["status_reason"]) == ("unresolved", "event_association_review_required")
    assert json.loads(e["blocking_decisions_json"])[0]["decision_ids"] == [ver["entry_id"]]


def test_document_and_deployment_level_event_association_rejections_are_not_ignored(gov):
    b, dep, g = single()
    put(gov, b.d, "source_event", source_event_key(EV1, sid(1)), EA, "reject", evidence_type="blast_log")
    e = effective(view(gov, b.d))[g]
    assert (e["effective_status"], e["status_reason"]) == ("unresolved", "event_association_rejected")
    assert json.loads(e["blocking_decisions_json"])[0]["target_kind"] == "source_event"
    b2, dep2, g2 = single()
    put(gov, b2.d, "deployment", dep2, EA, "reject", evidence_type="blast_log")
    e2 = effective(view(gov, b2.d))[g2]
    assert (e2["effective_status"], e2["status_reason"]) == ("unresolved", "event_association_rejected")
    assert {x["target_kind"] for x in json.loads(e2["blocking_decisions_json"])} == {"source_event", "deployment"}


def test_a_parent_group_event_association_decision_reaches_its_documents_after_a_split(gov):
    b, dep, g = ambiguous()
    put(gov, b.d, RI, g, DI, "reject")
    put(gov, b.d, "recording", g, EA, "reject", evidence_type="blast_log")
    t = view(gov, b.d)
    for c in children(t, g):
        e = effective(t)[c["recording_id"]]
        assert (e["effective_status"], e["status_reason"]) == ("unresolved", "event_association_rejected")


# ---------------------------------------------------------------- D05: comparison decisions and recording identity
def _comparison(d, relationship="same_acquisition_derived"):
    return next(c for c in identity(d)["m4c"]["comparisons"] if c["relationship"] == relationship)


def test_comparison_verification_needs_a_supported_same_acquisition_reading(gov):
    d = standard()
    c = _comparison(d)
    ctx = EvidenceContext(d)
    with pytest.raises(GovernanceError, match="same-acquisition applicability is same_candidate_group_unestablished"):
        gov.append_decision(body(ctx, "comparison", c["comparison_id"], NUM, evidence_type="comparison_record"),
                            context=ctx, allow_inert=True)
    put(gov, d, "comparison", c["comparison_id"], NUM, "reject", evidence_type="comparison_record")   # still possible
    [g] = [r for r in groups(identity(d)) if len(json.loads(r["source_basis_json"])) > 1]
    put(gov, d, RI, g["recording_id"], DI)                                         # explicit identity decision
    put(gov, d, "comparison", c["comparison_id"], NUM, evidence_type="comparison_record")
    t = view(gov, d)
    app = {a["comparison_id"]: a for a in t["comparison_identity_applicability"]}[c["comparison_id"]]
    assert (app["applicability"], app["same_acquisition_supported"]) == ("same_acquisition_established", True)
    assert app["decisions_on_unsupported_json"] == "[]"


def test_identity_safeguards_apply_only_under_an_fp3_policy(tmp_path):
    store = new_store(tmp_path, Clock())
    store.adopt_policy(POLICY_FP2, adopted_by=OWNER, reasoning="synthetic fp2 policy")
    with_engineer(store)
    d = standard()
    c = _comparison(d)
    ctx = EvidenceContext(d)
    store.append_decision(body(ctx, "comparison", c["comparison_id"], NUM, version="fp2",
                               evidence_type="comparison_record"), context=ctx)       # M4C behaviour is unchanged


def test_a_later_identity_separation_keeps_the_comparison_decision_but_not_the_reading(gov):
    d = standard()
    c = _comparison(d)
    [g] = [r for r in groups(identity(d)) if len(json.loads(r["source_basis_json"])) > 1]
    ver = put(gov, d, RI, g["recording_id"], DI)
    cmp_dec = put(gov, d, "comparison", c["comparison_id"], NUM, evidence_type="comparison_record")
    put(gov, d, RI, g["recording_id"], DI, "reject", supersedes=[ver["entry_id"]])
    t, ev = apply_ledger(gov, d)
    app = {a["comparison_id"]: a for a in t["comparison_identity_applicability"]}[c["comparison_id"]]
    assert (app["applicability"], app["same_acquisition_supported"]) == ("distinct_acquisitions", False)
    assert json.loads(app["decisions_on_unsupported_json"]) == [cmp_dec["entry_id"]]
    assert ev.effects[cmp_dec["entry_id"]].effective_status == "active"            # the decision is not rewritten
    assert compare.build(d)["comparisons"] == t["m4c"]["comparisons"]              # numerical result unchanged


def test_comparison_decision_goes_stale_when_identity_evidence_changes(gov):
    d = with_times(standard(), **{S_CSV: T1, "2" * 64: T1})                         # corroborated by evidence
    c = _comparison(d)
    dec = put(gov, d, "comparison", c["comparison_id"], NUM, evidence_type="comparison_record")
    t, ev = apply_ledger(gov, d)
    assert ev.effects[dec["entry_id"]].effective_status == "active"
    changed = with_times(standard(), **{S_CSV: T1, "2" * 64: T2})                   # a contradicting time appears
    t2, ev2 = apply_ledger(gov, changed)
    assert ev2.effects[dec["entry_id"]].effective_status == "stale"
    app = {a["comparison_id"]: a for a in t2["comparison_identity_applicability"]}[c["comparison_id"]]
    assert app["applicability"] == "identity_conflicting"


# ---------------------------------------------------------------- development schema
def test_frozen_definitions_unchanged_and_m4d_definition_reproducible():
    for s, digest in FROZEN_HASHES.items():
        assert sh.recorded_hashes()[s] == digest and sh.definition(s).sha256 == digest
    assert sh.recorded_hashes()[M4C].startswith("d872d437") and sh.recorded_hashes()["4.dev-m4c.1"].startswith("76b802c5")
    assert M4D == "4.dev-m4d.2" and SUPERSEDED_M4D_SCHEMA_IDS == ("4.dev-m4d.1",)    # the first candidate stays frozen
    assert sh.recorded_hashes()["4.dev-m4d.1"].startswith("b69fb2cb") and sh.definition("4.dev-m4d.1").is_development
    assert sh.recorded_hashes()[M4D] != sh.recorded_hashes()["4.dev-m4d.1"]
    assert freeze.render(definition_m4d()) == sh._file_for(M4D).read_bytes()
    assert b"\r" not in sh._file_for(M4D).read_bytes() and SCHEMA_VERSION == "3"
    m4c, m4d = sh.definition(M4C), sh.definition(M4D)
    assert m4d.is_development and set(m4d.tables) == set(m4c.tables) | set(M4D_TABLE_NAMES)
    for name, t in m4c.tables.items():
        assert m4d.tables[name].arrow_schema().equals(t.arrow_schema()) and m4d.tables[name].columns == t.columns
    with pytest.raises(sh.SchemaDefinitionError, match="frozen"):
        freeze.write_definition(M4C, freeze.render(definition_m4d()), sh._file_for(M4C))


def test_production_refuses_the_m4d_development_schema(tmp_path):
    from schema_fixtures import rows_for, write_snapshot
    out = tmp_path / "out"
    s, snap = write_snapshot(out, "3", {"events": rows_for(sh.definition("3").tables["events"], 1)})
    man = json.loads((snap / "manifest.json").read_text())
    man["schema_version"] = M4D
    (snap / "manifest.json").write_text(json.dumps(man))
    (out / "CURRENT.json").write_text(json.dumps({"snapshot_id": s, "schema_version": M4D}))
    with pytest.raises(SnapshotIntegrityError, match="unsupported schema version"):
        validate_current(out)


def test_migration_to_m4d_preserves_evidence_and_adds_empty_tables():
    d = standard()
    out, rep = migrate(d, "3", M4D)                                  # migrations start from a released schema
    for name in sh.definition("3").tables:
        assert out[name] == [{c: r.get(c) for c in sh.definition(M4D).tables[name].column_names} for r in d[name]]
    assert set(M4D_TABLE_NAMES) <= set(rep.added_tables) and all(out[n] == [] for n in M4D_TABLE_NAMES)
    with pytest.raises(sh.SchemaDefinitionError):
        migrate({**d, **compare.build(d)}, M4C, M4D)


# ---------------------------------------------------------------- development store
@pytest.fixture
def env(tmp_path, gov):
    dev = devstore.init_dev_database(tmp_path / "devdb", production_output_dir=tmp_path / "prod")
    return gov, dev


def pub(dev, d, store, run, **kw):
    return devstore.publish(dev, d, store.read_state(), run, production_output_dir=dev.parent / "prod", **kw)


def test_m4d_publication_is_reproducible_and_preserves_evidence_and_m4c(env, tmp_path):
    store, dev = env
    b, dep, r1, r2 = two_recordings()
    d = b.d
    frozen = deep(d)
    a = pub(dev, d, store, "r1", schema_id=M4D)
    assert d == frozen and pub(dev, d, store, "r2", schema_id=M4D).changed is False
    assert pub(dev, {n: list(reversed(r)) for n, r in d.items()}, store, "r3", schema_id=M4D).snapshot_id == a.snapshot_id
    dev2 = devstore.init_dev_database(tmp_path / "devdb2", production_output_dir=tmp_path / "prod")
    assert pub(dev2, d, store, "x", schema_id=M4D).snapshot_id == a.snapshot_id
    info = devstore.inspect(dev)
    assert info["manifest"]["schema_version"] == M4D
    tables, defn = info["tables"], sh.definition(M4D)
    built = identity(d)
    for n in M4D_TABLE_NAMES:
        assert sh.table_hash(defn, n, tables[n]) == sh.table_hash(defn, n, built[n])
    m4c_built = compare.build(d)                                     # cm3 results unchanged by M4D
    for n in M4C_TABLE_NAMES:
        assert sh.table_hash(defn, n, tables[n]) == sh.table_hash(defn, n, m4c_built[n])
    for n in sh.definition("3").tables:
        assert sh.table_hash(sh.definition("3"), n, tables[n]) == sh.table_hash(sh.definition("3"), n, d[n])


def test_decisions_are_materialised_and_staleness_follows_the_snapshot(env):
    store, dev = env
    b, dep, r1, r2 = two_recordings()
    ctx = EvidenceContext(b.d)
    store.append_decision(body(ctx, "recording", r1, DI), context=ctx)
    pub(dev, b.d, store, "r1")
    t = devstore.inspect(dev)["tables"]
    assert {e["recording_id"]: e["effective_status"] for e in t["recording_deployment_effective"]} == \
        {r1: "confirmed", r2: "unresolved"}                                   # two single-document groups only
    x = deep(b.d)
    bx = Builder(); bx.d = x
    bx.report(dep, "R1", bx.source(sid(9), CSV, EV1), values=(("Tran", "0.1000"),), time="2026-02-01T00:00:00",
              sensor_check=False)
    pub(dev, x, store, "r2")
    t2 = devstore.inspect(dev)["tables"]
    assert [e["effective_status"] for e in t2["decision_effects"]] == ["stale"]
    eff = {e["recording_id"]: e["effective_status"] for e in t2["recording_deployment_effective"]}
    assert eff[r1] == eff[r2] == "unresolved"            # r1 is now an unestablished group (and its decision stale)


def test_caller_supplied_identity_rows_are_ignored(env):
    store, dev = env
    b, *_ = two_recordings()
    a = pub(dev, b.d, store, "r1")
    forged = {**b.d, **identity(b.d)}
    forged["recording_deployment_effective"] = [dict(r, effective_status="confirmed")
                                                for r in forged["recording_deployment_effective"]]
    assert pub(dev, forged, store, "r2").snapshot_id == a.snapshot_id


@pytest.mark.parametrize("victim,col,value", [("recordings", "identity_status", "single_document"),
                                              ("recording_evidence_links", "link_status", "instrument_reference"),
                                              ("recording_deployment_effective", "effective_status", "confirmed"),
                                              ("receiver_deployments", "geographic_evidence_status",
                                               "assertions_consistent"),
                                              ("comparison_identity_applicability", "applicability",
                                               "same_document")])
def test_tampered_identity_tables_are_detected_even_with_consistent_hashes(env, victim, col, value):
    store, dev = env
    if victim == "comparison_identity_applicability":
        d = standard()
    else:
        b, *_ = two_recordings()
        b.waveform(EV1, b.d["deployments"][0]["deployment_id"], b.source(sid(3), CSV, EV1), "R1", "b" * 64)
        d = b.d
    s = pub(dev, d, store, "r1").snapshot_id
    base = devstore.snapshot_path(dev, s)
    defn = sh.definition(M4D)
    rows = pq.read_table(base / f"{victim}.parquet").to_pylist()
    target = next(r for r in rows if r[col] != value)
    target[col] = value
    pq.write_table(sh.to_arrow(defn.tables[victim], rows), base / f"{victim}.parquet")
    man = json.loads((base / "manifest.json").read_text())
    man["table_hashes"][victim] = sh.table_hash(defn, victim, rows)
    (base / "manifest.json").write_text(json.dumps(man))
    with pytest.raises(devstore.DevStoreError):
        devstore.inspect(dev, s)


def test_historical_m4c_snapshots_remain_inspectable_alongside_m4d(env):
    store, dev = env
    d = standard()
    old = pub(dev, d, store, "r1", schema_id=M4C)
    new = pub(dev, d, store, "r2", schema_id=M4D)
    i_old, i_new = devstore.inspect(dev, old.snapshot_id), devstore.inspect(dev, new.snapshot_id)
    assert i_old["manifest"]["schema_version"] == M4C and not set(M4D_TABLE_NAMES) & set(i_old["tables"])
    assert i_new["manifest"]["schema_version"] == M4D
    for n in sh.definition(M4C).tables:
        assert i_old["tables"][n] == i_new["tables"][n]
    devstore.rollback(dev, old.snapshot_id, reason="synthetic rollback to an M4C snapshot")
    assert devstore.read_pointer(dev)["snapshot_id"] == old.snapshot_id
    assert pub(dev, d, store, "r3", unpin=True, schema_id=M4D).snapshot_id == new.snapshot_id
