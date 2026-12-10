"""M4B.3 - authority, lifecycle (lc1) and fingerprints (fp1). Synthetic identities and data only."""

from __future__ import annotations

import datetime as dt

import pytest

from abc_pipeline.governance import GovernanceError
from abc_pipeline.governance.engine import evaluate
from abc_pipeline.governance.fingerprint import EvidenceContext, UnsupportedTarget
from governance_fixtures import (DEP, ENGINEER, EV1, OWNER, POLICY_2, REVIEWER2, S_BLAST, S_REPORT, Clock, dataset,
                                 decision, grant, keys, mutate, new_store, register, revoke, with_engineer)

NUM, PHYS, ASSOC = "measurement_validity_numerical", "measurement_validity_physical", "event_association"


@pytest.fixture
def env(tmp_path):
    clock = Clock()
    store = new_store(tmp_path, clock)
    d = dataset()
    return store, clock, d, EvidenceContext(d), keys(d)


def ev_of(store, d):
    st = store.read_state()
    return evaluate(st.decisions.records, st.authorities.records, EvidenceContext(d))


def num(ctx, k, person=OWNER, **kw):
    kw.setdefault("action", "verify")
    return decision(ctx, kind="measurement", key=k["reported"], dimension=NUM, person=person,
                    evidence_type="comparison_record", **kw)


# --------------------------------------------------------------------------- authority
def test_reviewer_can_verify_documentary_dimension(env):
    store, _c, d, ctx, k = env
    r = store.append_decision(num(ctx, k), context=ctx)
    e = ev_of(store, d)
    assert e.effects[r["entry_id"]].entry_status == "valid"
    assert e.state("measurement", k["reported"], NUM).human_status == "verified"


def test_reviewer_cannot_verify_physical_dimension(env):
    store, _c, d, ctx, _k = env
    body = decision(ctx, action="verify", kind="deployment", key=DEP, dimension=PHYS, person=OWNER,
                    evidence_type="installation_record")
    with pytest.raises(GovernanceError, match="unauthorized"):
        store.append_decision(body, context=ctx)
    rec = store.append_decision(body, context=ctx, allow_inert=True)          # recorded, but inert
    e = ev_of(store, d)
    assert e.effects[rec["entry_id"]].entry_status == "unauthorized"
    assert e.state("deployment", DEP, PHYS).human_status == "no_human_decision"


def test_engineer_can_verify_physical_but_needs_allowed_evidence(env):
    store, _c, d, ctx, _k = env
    with_engineer(store)
    bad = decision(ctx, action="verify", kind="deployment", key=DEP, dimension=PHYS, person=ENGINEER,
                   evidence_type="source_document")
    with pytest.raises(GovernanceError, match="no evidence of a type allowed"):
        store.append_decision(bad, context=ctx)
    store.append_decision(decision(ctx, action="verify", kind="deployment", key=DEP, dimension=PHYS, person=ENGINEER,
                                   evidence_type="installation_record"), context=ctx)
    assert ev_of(store, d).state("deployment", DEP, PHYS).human_status == "verified"


def test_waveform_integrity_is_automated_only(env):
    store, _c, _d, ctx, _k = env
    body = decision(ctx, action="verify", kind="waveform", key=f"{EV1}__abcdef0123456789",
                    dimension="waveform_integrity", person=OWNER)
    with pytest.raises(GovernanceError, match="automated only"):
        store.append_decision(body, context=ctx)


def test_event_scope_restriction(env):
    store, _c, d, ctx, k = env
    with_engineer(store, events=["SYN-EVENT-OTHER"])
    body = decision(ctx, action="verify", kind="source_event", key=k["assoc"], dimension=ASSOC, person=ENGINEER,
                    evidence_type="blast_log")
    with pytest.raises(GovernanceError, match="no grant in force covers"):
        store.append_decision(body, context=ctx)


def test_dimension_scope_restriction(env):
    store, _c, _d, ctx, _k = env
    with_engineer(store, dims=["geographic_verification"])
    body = decision(ctx, action="verify", kind="deployment", key=DEP, dimension=PHYS, person=ENGINEER,
                    evidence_type="installation_record")
    with pytest.raises(GovernanceError, match="no grant in force covers"):
        store.append_decision(body, context=ctx)


def test_grant_validity_window(env):
    store, clock, _d, ctx, _k = env
    with_engineer(store, valid_from=clock.t + dt.timedelta(days=10))
    body = decision(ctx, action="verify", kind="deployment", key=DEP, dimension=PHYS, person=ENGINEER,
                    evidence_type="installation_record")
    with pytest.raises(GovernanceError, match="no grant in force"):
        store.append_decision(body, context=ctx)
    clock.jump(days=11)
    store.append_decision(body | {"submission_id": "later-submission"}, context=ctx)


def test_registry_rules(env):
    store, _c, _d, _ctx, _k = env
    register(store, ENGINEER, "Synthetic Engineer")
    with pytest.raises(GovernanceError, match="self-grant"):
        store.append_registry("grant", {"person_id": OWNER, "roles": ["engineering_authority"],
                                        "scope": {"dimensions": ["*"], "events": None},
                                        "valid_from_utc": "2026-01-01T00:00:00.000000Z", "valid_to_utc": None,
                                        "granted_by": OWNER, "external_approval_ref": "X",
                                        "grant_evidence": [], "reasoning": "self"})
    with pytest.raises(GovernanceError, match="external_approval_ref is required"):
        store.append_registry("grant", {"person_id": ENGINEER, "roles": ["engineering_authority"],
                                        "scope": {"dimensions": ["*"], "events": None},
                                        "valid_from_utc": "2026-01-01T00:00:00.000000Z", "valid_to_utc": None,
                                        "granted_by": OWNER, "external_approval_ref": None,
                                        "grant_evidence": [], "reasoning": "x"})
    with pytest.raises(GovernanceError, match="not a research administrator"):
        store.append_registry("register_person", {"person": {"person_id": REVIEWER2, "display_name": "R",
                                                             "organisation": "S", "contact_ref": None,
                                                             "synthetic": True},
                                                  "registered_by": ENGINEER, "reasoning": "x"})
    with pytest.raises(GovernanceError, match="cannot take effect before"):
        g = grant(store, ENGINEER, ["engineering_authority"])
        revoke(store, g, retroactive=False, effective=dt.datetime(2020, 1, 1, tzinfo=dt.timezone.utc))
    with pytest.raises(GovernanceError):
        store.append_registry("bootstrap", {})
    st = store.read_state()
    assert "single_research_administrator" in " ".join(st.registry.disclosures(store.clock.t))
    assert "no_independent_review" in " ".join(st.registry.disclosures(store.clock.t))
    flags = [g.flags for g in st.registry.grants.values() if g.person_id == ENGINEER]
    assert flags == [("single_administrator_grant",)]


def test_automated_pipeline_cannot_author(env):
    store, _c, _d, ctx, k = env
    with pytest.raises(GovernanceError):
        store.append_decision(num(ctx, k, person="automated_pipeline"), context=ctx)


def test_authority_evaluated_against_named_registry_revision(env):
    """A later non-retroactive revocation does not affect a decision recorded while the grant was in force."""
    store, clock, d, ctx, _k = env
    g = with_engineer(store)
    r = store.append_decision(decision(ctx, action="verify", kind="deployment", key=DEP, dimension=PHYS,
                                       person=ENGINEER, evidence_type="installation_record"), context=ctx)
    revoke(store, g, retroactive=False)
    clock.jump(minutes=5)
    e = ev_of(store, d)
    assert e.effects[r["entry_id"]].effective_status == "active"
    with pytest.raises(GovernanceError, match="no grant in force"):
        store.append_decision(decision(ctx, action="reject", kind="deployment", key=DEP, dimension=PHYS,
                                       person=ENGINEER, evidence_type="installation_record",
                                       supersedes=[r["entry_id"]]), context=ctx)


def test_retroactive_revocation_retracts_and_blocks(env):
    store, clock, d, ctx, _k = env
    g = with_engineer(store)
    r = store.append_decision(decision(ctx, action="verify", kind="deployment", key=DEP, dimension=PHYS,
                                       person=ENGINEER, evidence_type="installation_record"), context=ctx)
    revoke(store, g, retroactive=True, effective=dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc))
    e = ev_of(store, d)
    eff = e.effects[r["entry_id"]]
    assert (eff.entry_status, eff.effective_status, eff.is_blocker) == ("valid", "authority_retracted", True)
    assert e.state("deployment", DEP, PHYS).human_status == "review_required"


# --------------------------------------------------------------------------- reference rules
def test_reference_rules(env):
    store, _c, d, ctx, k = env
    a = store.append_decision(num(ctx, k), context=ctx)
    other = decision(ctx, action="verify", kind="reconciliation", key=k["recon"], dimension=NUM, person=OWNER,
                     evidence_type="comparison_record")
    b = store.append_decision(other, context=ctx)
    with pytest.raises(GovernanceError, match="another target"):
        store.append_decision(num(ctx, k, action="reject", supersedes=[b["entry_id"]]), context=ctx)
    with pytest.raises(GovernanceError, match="no such decision"):
        store.append_decision(num(ctx, k, action="reject", supersedes=["dec_" + "0" * 32]), context=ctx)
    note = store.append_decision(num(ctx, k, action="note", evidence=[]), context=ctx)
    with pytest.raises(GovernanceError, match="notes cannot be superseded"):
        store.append_decision(num(ctx, k, action="reject", supersedes=[note["entry_id"]]), context=ctx)
    w = store.append_decision(num(ctx, k, action="withdraw", withdraws=a["entry_id"]), context=ctx)
    with pytest.raises(GovernanceError, match="withdrawal cannot be withdrawn"):
        store.append_decision(num(ctx, k, action="withdraw", withdraws=w["entry_id"]), context=ctx)
    with pytest.raises(GovernanceError):       # schema-level: a withdrawal cannot supersede
        store.append_decision(num(ctx, k, action="withdraw", withdraws=a["entry_id"], supersedes=[a["entry_id"]]),
                              context=ctx)
    assert all(eff.entry_status == "valid" for eff in ev_of(store, d).effects.values())


def test_stale_fingerprint_refused_at_append(env):
    store, _c, d, ctx, k = env
    body = num(ctx, k)
    changed = mutate(d, "deployment_measurements", 0, value=0.130, value_standardized=0.130)
    with pytest.raises(GovernanceError, match="fingerprint does not match"):
        store.append_decision(body, context=EvidenceContext(changed))


def test_target_event_must_match(env):
    store, _c, _d, ctx, k = env
    with pytest.raises(GovernanceError, match="target_event_id"):
        store.append_decision(num(ctx, k, target="SYN-EVENT-OTHER"), context=ctx)


def test_unsupported_target_kind(env):
    store, _c, _d, ctx, _k = env
    body = decision(ctx, action="verify", kind="measurement", key=keys()["reported"], dimension=NUM, person=OWNER,
                    evidence_type="comparison_record")
    body["target_kind"] = "event"
    with pytest.raises(GovernanceError):
        store.append_decision(body, context=ctx)


# --------------------------------------------------------------------------- lifecycle matrix
def test_supersession(env):
    store, _c, d, ctx, k = env
    a = store.append_decision(num(ctx, k), context=ctx)
    b = store.append_decision(num(ctx, k, action="reject", supersedes=[a["entry_id"]]), context=ctx)
    e = ev_of(store, d)
    assert e.effects[a["entry_id"]].effective_status == "superseded"
    assert e.effects[a["entry_id"]].superseded_by == [b["entry_id"]]
    assert e.state("measurement", k["reported"], NUM).human_status == "rejected"


def test_conflict_without_supersession_and_its_resolution(env):
    store, _c, d, ctx, k = env
    a = store.append_decision(num(ctx, k), context=ctx)
    b = store.append_decision(num(ctx, k, action="reject"), context=ctx)
    e = ev_of(store, d)
    assert {e.effects[x["entry_id"]].effective_status for x in (a, b)} == {"conflicting"}
    assert e.state("measurement", k["reported"], NUM).human_status == "disputed"
    c = store.append_decision(num(ctx, k, supersedes=[a["entry_id"], b["entry_id"]]), context=ctx)
    e = ev_of(store, d)
    assert e.state("measurement", k["reported"], NUM).human_status == "verified"
    assert e.effects[c["entry_id"]].effective_status == "active"
    assert len(e.effects) == 3                          # history preserved


def test_same_outcome_twice_is_not_a_conflict(env):
    store, _c, d, ctx, k = env
    store.append_decision(num(ctx, k), context=ctx)
    store.append_decision(num(ctx, k), context=ctx)
    assert ev_of(store, d).state("measurement", k["reported"], NUM).human_status == "verified"


def test_fork_is_conflicting(env):
    store, _c, d, ctx, k = env
    a = store.append_decision(num(ctx, k), context=ctx)
    store.append_decision(num(ctx, k, supersedes=[a["entry_id"]]), context=ctx)
    store.append_decision(num(ctx, k, supersedes=[a["entry_id"]]), context=ctx)
    assert ev_of(store, d).state("measurement", k["reported"], NUM).human_status == "disputed"


def test_withdrawal_of_plain_decision(env):
    store, _c, d, ctx, k = env
    a = store.append_decision(num(ctx, k), context=ctx)
    store.append_decision(num(ctx, k, action="withdraw", withdraws=a["entry_id"]), context=ctx)
    e = ev_of(store, d)
    assert e.effects[a["entry_id"]].effective_status == "withdrawn"
    assert not e.effects[a["entry_id"]].is_blocker
    assert e.state("measurement", k["reported"], NUM).human_status == "no_human_decision"


def test_withdrawal_of_superseding_decision_never_reactivates(env):
    store, _c, d, ctx, k = env
    a = store.append_decision(num(ctx, k), context=ctx)
    b = store.append_decision(num(ctx, k, action="reject", supersedes=[a["entry_id"]]), context=ctx)
    store.append_decision(num(ctx, k, action="withdraw", withdraws=b["entry_id"]), context=ctx)
    e = ev_of(store, d)
    assert e.effects[a["entry_id"]].effective_status == "superseded"        # NOT reactivated
    assert e.effects[b["entry_id"]].is_blocker
    assert e.state("measurement", k["reported"], NUM).human_status == "review_required"
    # an explicit new resolution clears the blocker; nothing is deleted
    c = store.append_decision(num(ctx, k, supersedes=[b["entry_id"]]), context=ctx)
    e = ev_of(store, d)
    s = e.state("measurement", k["reported"], NUM)
    assert (s.human_status, s.active_ids, s.blocking_ids) == ("verified", [c["entry_id"]], [])
    assert e.effects[b["entry_id"]].effective_status == "withdrawn"
    assert len(e.effects) == 4


def test_withdrawal_by_non_author_non_admin_is_unauthorized(env):
    store, _c, d, ctx, k = env
    register(store, REVIEWER2, "Synthetic Second Reviewer")
    grant(store, REVIEWER2, ["data_reviewer"])
    a = store.append_decision(num(ctx, k), context=ctx)
    w = num(ctx, k, person=REVIEWER2, action="withdraw", withdraws=a["entry_id"])
    with pytest.raises(GovernanceError, match="only the original author"):
        store.append_decision(w, context=ctx)


def test_stale_blocks_and_new_resolution_clears(env):
    store, _c, d, ctx, k = env
    a = store.append_decision(num(ctx, k), context=ctx)
    changed = mutate(d, "deployment_measurements", 0, value=0.130, value_standardized=0.130)
    e = ev_of(store, changed)
    eff = e.effects[a["entry_id"]]
    assert (eff.effective_status, eff.is_blocker) == ("stale", True)
    assert eff.stale_changes["changed"]
    assert e.state("measurement", k["reported"], NUM).human_status == "review_required"
    ctx2 = EvidenceContext(changed)
    store.append_decision(num(ctx2, k, supersedes=[a["entry_id"]]), context=ctx2)
    e = ev_of(store, changed)
    assert e.state("measurement", k["reported"], NUM).human_status == "verified"
    assert e.effects[a["entry_id"]].effective_status == "superseded"


def test_reaffirmation_resolves_staleness(env):
    store, _c, d, ctx, k = env
    a = store.append_decision(num(ctx, k), context=ctx)
    changed = mutate(d, "deployment_measurements", 0, locator="pdf:p2:PPV Tran")
    ctx2 = EvidenceContext(changed)
    r = store.append_decision(num(ctx2, k, action="reaffirm", reaffirms=a["entry_id"], supersedes=[a["entry_id"]]),
                              context=ctx2)
    e = ev_of(store, changed)
    assert e.effects[r["entry_id"]].outcome == ("verified", None)
    assert e.state("measurement", k["reported"], NUM).human_status == "verified"


def test_reverting_evidence_does_not_reactivate_superseded(env):
    store, _c, d, ctx, k = env
    a = store.append_decision(num(ctx, k), context=ctx)
    changed = mutate(d, "deployment_measurements", 0, value=0.130, value_standardized=0.130)
    ctx2 = EvidenceContext(changed)
    store.append_decision(num(ctx2, k, action="reject", supersedes=[a["entry_id"]]), context=ctx2)
    e = ev_of(store, d)                                 # evidence reverted
    assert e.effects[a["entry_id"]].effective_status == "superseded"
    assert e.state("measurement", k["reported"], NUM).human_status == "review_required"   # the reject is now stale


def test_missing_target_is_stale(env):
    store, _c, d, ctx, k = env
    a = store.append_decision(num(ctx, k), context=ctx)
    gone = dict(d)
    gone["deployment_measurements"] = d["deployment_measurements"][1:]
    eff = ev_of(store, gone).effects[a["entry_id"]]
    assert eff.effective_status == "stale" and eff.stale_changes["target"] == ["missing"]


def test_retraction_precedes_staleness_and_resolution_clears(env):
    store, _c, d, ctx, _k = env
    g = with_engineer(store)
    body = decision(ctx, action="verify", kind="deployment", key=DEP, dimension=PHYS, person=ENGINEER,
                    evidence_type="installation_record")
    a = store.append_decision(body, context=ctx)
    revoke(store, g, retroactive=True, effective=dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc))
    changed = mutate(d, "deployments", 0, calibration_date=dt.date(2025, 7, 1))
    e = ev_of(store, changed)
    assert e.effects[a["entry_id"]].effective_status == "authority_retracted"
    # a newly authorised engineer explicitly resolves it
    register(store, "synthetic.engineer2", "Synthetic Engineer Two")
    grant(store, "synthetic.engineer2", ["engineering_authority"])
    ctx2 = EvidenceContext(changed)
    store.append_decision(decision(ctx2, action="reject", kind="deployment", key=DEP, dimension=PHYS,
                                   person="synthetic.engineer2", evidence_type="field_log",
                                   supersedes=[a["entry_id"]]), context=ctx2)
    s = ev_of(store, changed).state("deployment", DEP, PHYS)
    assert s.human_status == "rejected" and s.blocking_ids == []


def test_retracted_withdrawal_is_a_blocker(env):
    store, _c, d, ctx, _k = env
    g = with_engineer(store)
    a = store.append_decision(decision(ctx, action="verify", kind="deployment", key=DEP, dimension=PHYS,
                                       person=ENGINEER, evidence_type="installation_record"), context=ctx)
    w = store.append_decision(decision(ctx, action="withdraw", kind="deployment", key=DEP, dimension=PHYS,
                                       person=ENGINEER, withdraws=a["entry_id"]), context=ctx)
    revoke(store, g, retroactive=True, effective=dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc))
    e = ev_of(store, d)
    assert e.effects[a["entry_id"]].effective_status == "withdrawn"      # stays withdrawn, never reactivated
    assert e.effects[w["entry_id"]].is_blocker
    assert e.state("deployment", DEP, PHYS).human_status == "review_required"


def test_policy_binding(env):
    store, _c, d, ctx, k = env
    a = store.append_decision(num(ctx, k), context=ctx)
    store.adopt_policy(POLICY_2, adopted_by=OWNER, reasoning="synthetic policy change")
    b = store.append_decision(num(ctx, k), context=ctx)
    st = store.read_state()
    assert st.decisions.records[-1]["body"]["policy_sha256"] != st.decisions.records[-2]["body"]["policy_sha256"]
    e = ev_of(store, d)
    assert e.effects[a["entry_id"]].entry_status == e.effects[b["entry_id"]].entry_status == "valid"


def test_forged_registry_binding_is_invalid_reference(env):
    store, _c, d, ctx, k = env
    st = store.read_state()
    rec = store.append_decision(num(ctx, k), context=ctx)
    forged = [dict(r) for r in st.decisions.records] + [dict(rec)]
    forged[-1] = dict(forged[-1], body=dict(forged[-1]["body"], registry_head_hash="0" * 64))
    e = evaluate(forged, st.authorities.records, None)
    assert e.effects[rec["entry_id"]].entry_status == "invalid_reference"


def test_evaluation_is_deterministic_and_preserves_original_evidence(env):
    store, _c, d, ctx, k = env
    import copy
    before = copy.deepcopy(d)
    a = store.append_decision(num(ctx, k), context=ctx)
    store.append_decision(num(ctx, k, action="reject", supersedes=[a["entry_id"]]), context=ctx)
    e1, e2 = ev_of(store, d), ev_of(store, d)
    assert [vars(x) for x in e1.effects.values()] == [vars(x) for x in e2.effects.values()]
    assert d == before


# --------------------------------------------------------------------------- fingerprints
def test_fingerprint_invariance(env):
    _s, _c, d, ctx, k = env
    base = ctx.fingerprint("fp1", NUM, "measurement", k["reported"])
    shuffled = {n: list(reversed(rows)) for n, rows in d.items()}
    assert EvidenceContext(shuffled).fingerprint("fp1", NUM, "measurement", k["reported"]) == base
    renamed = mutate(d, "source_registry", 0, first_file_name="moved/elsewhere.pdf", first_seen_utc=dt.datetime(
        2030, 1, 1, tzinfo=dt.timezone.utc), first_run_id="r9")
    assert EvidenceContext(renamed).fingerprint("fp1", NUM, "measurement", k["reported"]) == base
    office = mutate(d, "field_assertions", 5, value_original="2030-01-01", value_normalized="2030-01-01")
    assert EvidenceContext(office).fingerprint("fp1", "source_provenance", "source", S_BLAST) == \
        ctx.fingerprint("fp1", "source_provenance", "source", S_BLAST)
    # float formatting: the same double gives the same fingerprint
    same = mutate(d, "deployment_measurements", 0, value=float("0.1250"))
    assert EvidenceContext(same).fingerprint("fp1", NUM, "measurement", k["reported"]) == base


@pytest.mark.parametrize("table,idx,change,dimension,kind,key", [
    ("deployment_measurements", 0, {"value": 0.126}, NUM, "measurement", "reported"),
    ("deployment_measurements", 0, {"unit": "mm/s"}, NUM, "measurement", "reported"),
    ("deployment_measurements", 1, {"value_standardized": 0.2}, NUM, "measurement", "reported"),   # derived counterpart
    ("measurement_reconciliation", 0, {"tolerance": 0.005}, NUM, "reconciliation", "recon"),     # method parameter
    ("deployments", 0, {"calibration_date": dt.date(2025, 1, 1)}, PHYS, "deployment", DEP),
    ("deployments", 0, {"sample_rate_hz": 2048.0}, PHYS, "deployment", DEP),                    # acquisition metadata
    ("field_assertions", 2, {"value_original": "0.126"}, NUM, "measurement", "reported"),
    ("source_event_associations", 2, {"corroboration_status": "conflicting"}, ASSOC, "source_event", "assoc"),
    ("events", 0, {"event_date": dt.date(2026, 1, 16)}, ASSOC, "source_event", "assoc"),
])
def test_fingerprint_sensitivity(env, table, idx, change, dimension, kind, key):
    _s, _c, d, ctx, k = env
    key = k.get(key, key)
    base = ctx.fingerprint("fp1", dimension, kind, key)
    after = EvidenceContext(mutate(d, table, idx, **change)).fingerprint("fp1", dimension, kind, key)
    assert after is not None and after.fingerprint != base.fingerprint


def test_fingerprint_selectors_complete_and_canonical(env):
    from abc_pipeline.governance.definitions import DIMENSIONS
    from abc_pipeline.governance.fingerprint import SELECTORS, SUPPORTED
    for dim in DIMENSIONS:
        assert dim in SUPPORTED
        for kind in SUPPORTED[dim]:
            assert f"{dim}/{kind}" in SELECTORS
    _s, _c, d, ctx, k = env
    fp = ctx.fingerprint("fp1", NUM, "measurement", k["reported"])
    assert fp.fingerprint.startswith("fp1:")
    assert all(set(i) == {"kind", "stable_id", "content_hash"} for i in fp.items)
    assert list(fp.items) == sorted(fp.items, key=lambda i: (i["kind"], i["stable_id"]))
    with pytest.raises(UnsupportedTarget):
        ctx.fingerprint("fp9", NUM, "measurement", k["reported"])
    with pytest.raises(UnsupportedTarget):
        ctx.fingerprint("fp1", "prediction_pairing", "prediction_pair", "x")
    assert ctx.fingerprint("fp1", NUM, "measurement", "no-such-key") is None


def test_instrument_and_waveform_measurements_are_distinct_targets(env):
    _s, _c, _d, ctx, k = env
    assert k["reported"] != k["derived"]
    a = ctx.fingerprint("fp1", NUM, "measurement", k["reported"])
    b = ctx.fingerprint("fp1", NUM, "measurement", k["derived"])
    assert a.fingerprint != b.fingerprint


def test_source_report_unchanged_by_decisions(env):
    store, _c, d, ctx, k = env
    store.append_decision(num(ctx, k), context=ctx)
    assert [r["source_id"] for r in d["source_registry"]][0] == S_REPORT
