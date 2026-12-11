"""Scientific decision engine, lifecycle ``lc1`` (M4B.3).

``evaluate(decisions, registry, context)`` is a pure function of (ledger records, registry records, current evidence).
Entries are processed in ledger order (``seq``); timestamps never order, resolve or reactivate anything. Nothing is
ever deleted: every entry keeps a row with its status and reasons.

1. **Entry status** (static, fixed once the entry is recorded): ``invalid_reference`` - a referenced decision does not
   exist, is not earlier (forward/self references; circular supersession is therefore impossible), is inert, has another
   target or dimension, or is of the wrong kind; the named registry position or policy does not exist; the target
   kind is not supported for the dimension. ``unauthorized`` - no grant in the named registry prefix authorises the
   author for this role, dimension and scope at ``recorded_at_utc``, or no allowed evidence type. Otherwise ``valid``.
2. **Effective status** of a valid entry, by precedence:
   ``withdrawn`` > ``superseded`` > ``authority_retracted`` > ``stale`` > ``conflicting`` > ``active``.
   * superseded / withdrawn are permanent (a later problem with the superseding or withdrawing entry never reactivates
     the earlier one);
   * ``authority_retracted``: every grant that authorised the entry was revoked *retroactively* in the current registry
     with an effective time at or before the entry;
   * ``stale``: the evidence fingerprint, recomputed with the decision's own version, differs (or the target vanished).
3. **Blockers** (cause ``review_required``): an outcome decision that is not superseded and is (a) withdrawn while it
   had superseded others, or (b) not withdrawn but authority-retracted or stale; a withdrawal that is not superseded
   and authority-retracted. A blocker is cleared only by a later valid entry naming it in ``supersedes`` - the blocker
   keeps its row and status label (history preserved, never deleted, never reactivated).
4. **Conflicts**: among live outcome decisions (valid, not withdrawn/superseded/retracted/stale) of one target and
   dimension, different outcomes - or two of them superseding the same predecessor (a fork) - are ``conflicting``. Only
   a valid decision whose ``supersedes`` names all of them resolves it.
5. **Dimension state**: ``disputed`` (any conflict) > ``review_required`` (any blocker) > the live outcome
   (``verified`` | ``rejected`` | ``not_applicable`` | ``value_selected``) > ``no_human_decision``. The automated status of
   the dimension is never changed by this engine; it is shown next to it.
"""

from __future__ import annotations

import json

from dataclasses import dataclass, field
from typing import Any

from .authority import RegistryState, authorize, retracted_grants
from .definitions import LC1, OUTCOME_ACTIONS
from .fingerprint import VERSIONS as FP_VERSIONS, EvidenceContext, UnsupportedTarget, diff, supported_kinds
from .records import entry_id as compute_entry_id, parse_utc

LIFECYCLE_VERSION = LC1["version"]
OUTCOME_OF = {"verify": "verified", "reject": "rejected", "mark_not_applicable": "not_applicable",
              "select_value": "value_selected"}


@dataclass
class DecisionEffect:
    entry_id: str
    seq: int
    action: str
    target_kind: str
    target_key: str
    dimension: str
    person_id: str
    entry_status: str = "valid"
    effective_status: str = ""
    is_blocker: bool = False
    covering_grants: tuple[str, ...] = ()
    reasons: list[str] = field(default_factory=list)
    current_fingerprint: str | None = None
    stale_changes: dict[str, list[str]] | None = None
    superseded_by: list[str] = field(default_factory=list)
    withdrawn_by: str | None = None
    outcome: tuple[str, str | None] | None = None


@dataclass
class DimensionState:
    target_kind: str
    target_key: str
    dimension: str
    human_status: str
    outcome_value: str | None
    active_ids: list[str]
    blocking_ids: list[str]
    conflicting_ids: list[str]


@dataclass
class Evaluation:
    lifecycle_version: str
    effects: dict[str, DecisionEffect]
    states: dict[tuple[str, str, str], DimensionState]
    staleness_evaluated: bool

    def state(self, kind: str, key: str, dimension: str) -> DimensionState | None:
        return self.states.get((kind, key, dimension))


def _td(b: dict[str, Any]) -> tuple[str, str, str]:
    return b["target_kind"], b["target_key"], b["dimension"]


def evaluate(decision_records: list[dict[str, Any]], authority_records: list[dict[str, Any]],
             context: EvidenceContext | None) -> Evaluation:
    decisions = [r for r in decision_records if r["record_type"] == "decision"]
    by_id = {r["entry_id"]: r for r in decisions}
    current_registry = RegistryState.build(authority_records)
    prefix_cache: dict[int, RegistryState] = {}
    effects: dict[str, DecisionEffect] = {}
    author_of: dict[str, str] = {}

    # ---------------- 1. static entry status (ledger order)
    for r in decisions:
        b = r["body"]
        e = DecisionEffect(r["entry_id"], r["seq"], b["action"], *_td(b)[:2], b["dimension"], b["person_id"])
        effects[r["entry_id"]] = e
        problem = _reference_problem(r, by_id, effects)
        if problem is None:
            reg_seq = b["registry_seq"]
            if current_registry.hash_at_seq.get(reg_seq) != b["registry_head_hash"]:
                problem = (f"names registry position {reg_seq} with hash {b['registry_head_hash'][:12]}, which this "
                           "registry does not contain (registry lost, truncated or divergent)")
            else:
                if reg_seq not in prefix_cache:
                    prefix_cache[reg_seq] = RegistryState.build(authority_records, upto_seq=reg_seq)
                pol = prefix_cache[reg_seq].policy_at(reg_seq)
                if pol is None or pol[1] != b["policy_sha256"]:
                    problem = "names a policy that was not the adopted policy at its registry position"
        if problem is None and b["action"] != "withdraw":
            kinds = supported_kinds(b.get("fingerprint_version"), b["dimension"])
            if b["target_kind"] not in kinds:
                problem = (f"target kind {b['target_kind']!r} is not supported for {b['dimension']!r} by "
                           f"{b.get('fingerprint_version') or 'fp1'}")
        if problem:
            e.entry_status, e.effective_status = "invalid_reference", "inert"
            e.reasons.append(problem)
            continue
        auth = authorize(prefix_cache[b["registry_seq"]], b, parse_utc(r["recorded_at_utc"]), author_of)
        if not auth.authorized:
            e.entry_status, e.effective_status = "unauthorized", "inert"
            e.reasons.append(auth.reason)
            continue
        e.covering_grants = auth.covering_grants
        author_of[r["entry_id"]] = b["person_id"]
        if b["action"] in OUTCOME_ACTIONS:
            e.outcome = (OUTCOME_OF[b["action"]], b["outcome_value"])
        elif b["action"] == "reaffirm":
            e.outcome = effects[b["reaffirms"]].outcome

    valid = [effects[r["entry_id"]] for r in decisions if effects[r["entry_id"]].entry_status == "valid"]
    body = {r["entry_id"]: r["body"] for r in decisions}
    recorded = {r["entry_id"]: parse_utc(r["recorded_at_utc"]) for r in decisions}

    # ---------------- 2. dynamic facts
    for e in valid:
        b = body[e.entry_id]
        for ref in b["supersedes"]:
            effects[ref].superseded_by.append(e.entry_id)
        if b["action"] == "withdraw":
            effects[b["withdraws"]].withdrawn_by = e.entry_id
    retracted = {e.entry_id for e in valid
                 if e.covering_grants and
                 len(retracted_grants(current_registry, e.covering_grants, recorded[e.entry_id])) == len(e.covering_grants)}
    stale: set[str] = set()
    staleness_evaluated = context is not None
    for e in valid:
        b = body[e.entry_id]
        if context is None or b["evidence_items"] is None or b["action"] == "withdraw":
            continue
        try:
            fp = context.fingerprint(b["fingerprint_version"], b["dimension"], b["target_kind"], b["target_key"])
        except UnsupportedTarget as exc:
            fp = None
            e.reasons.append(str(exc))
        e.current_fingerprint = fp.fingerprint if fp else None
        if fp is None:
            stale.add(e.entry_id)
            e.stale_changes = {"added": [], "removed": [], "changed": [], "target": ["missing"]}
            e.reasons.append("target no longer exists in the evidence")
        elif fp.fingerprint != b["evidence_fingerprint"]:
            stale.add(e.entry_id)
            e.stale_changes = diff(b["evidence_items"], fp)
            e.reasons.append("relevant evidence changed since the decision")

    # ---------------- 3. effective status
    for e in valid:
        if e.withdrawn_by:
            e.effective_status = "withdrawn"
        elif e.superseded_by:
            e.effective_status = "superseded"
        elif e.entry_id in retracted:
            e.effective_status = "authority_retracted"
            e.reasons.append("every authorising grant was revoked retroactively")
        elif e.entry_id in stale:
            e.effective_status = "stale"
        elif e.action == "withdraw":
            e.effective_status = "applied"
        elif e.action == "note":
            e.effective_status = "noted"
        else:
            e.effective_status = "active"

    # ---------------- 4. conflicts (live outcome decisions per target+dimension)
    groups: dict[tuple[str, str, str], list[DecisionEffect]] = {}
    for e in valid:
        groups.setdefault((e.target_kind, e.target_key, e.dimension), []).append(e)
    for td, members in groups.items():
        live = [e for e in members if e.outcome is not None and e.effective_status == "active"]
        conflicting: set[str] = set()
        if len({e.outcome for e in live}) > 1:
            conflicting |= {e.entry_id for e in live}
        preds: dict[str, list[str]] = {}
        for e in live:
            for p in body[e.entry_id]["supersedes"]:
                preds.setdefault(p, []).append(e.entry_id)
        for p, succ in preds.items():
            if len(succ) > 1:
                conflicting |= set(succ)
                for s in succ:
                    effects[s].reasons.append(f"fork: several live decisions supersede {p}")
        for cid in conflicting:
            effects[cid].effective_status = "conflicting"

    # ---------------- 5. blockers
    for e in valid:
        if e.superseded_by:
            continue
        b = body[e.entry_id]
        if e.outcome is not None:
            if e.withdrawn_by:
                e.is_blocker = bool(b["supersedes"])
                if e.is_blocker:
                    e.reasons.append("withdrawn after superseding earlier decisions; the earlier decisions stay "
                                     "superseded - an explicit new decision must resolve it")
            elif e.entry_id in retracted or e.entry_id in stale:
                e.is_blocker = True
        elif b["action"] == "withdraw" and e.entry_id in retracted:
            e.is_blocker = True
            e.reasons.append("withdrawal by an authority that was retracted; its target stays withdrawn")

    # ---------------- 6. dimension states
    states: dict[tuple[str, str, str], DimensionState] = {}
    for td in sorted({(e.target_kind, e.target_key, e.dimension) for e in effects.values()}):
        members = groups.get(td, [])
        confl = [e.entry_id for e in members if e.effective_status == "conflicting"]
        block = [e.entry_id for e in members if e.is_blocker]
        live = [e for e in members if e.outcome is not None and e.effective_status == "active"]
        if confl:
            status, value = "disputed", None
        elif block:
            status, value = "review_required", None
        elif live:
            status, value = live[0].outcome
        else:
            status, value = "no_human_decision", None
        states[td] = DimensionState(*td, status, value, [e.entry_id for e in live], block, confl)
    return Evaluation(LIFECYCLE_VERSION, effects, states, staleness_evaluated)


def _reference_problem(r: dict[str, Any], by_id: dict[str, dict], effects: dict[str, DecisionEffect]) -> str | None:
    b = r["body"]
    td = _td(b)
    refs = [("supersedes", x) for x in b["supersedes"]]
    if b["withdraws"]:
        refs.append(("withdraws", b["withdraws"]))
    if b["reaffirms"]:
        refs.append(("reaffirms", b["reaffirms"]))
    for how, ref in refs:
        target = by_id.get(ref)
        if target is None:
            return f"{how} {ref}: no such decision in the ledger"
        if target["seq"] >= r["seq"]:
            return f"{how} {ref}: forward or self reference (references must point to earlier entries)"
        eff = effects[ref]
        if eff.entry_status != "valid":
            return f"{how} {ref}: the referenced entry is {eff.entry_status}"
        if _td(target["body"]) != td:
            return f"{how} {ref}: the referenced decision concerns another target or dimension"
        action = target["body"]["action"]
        if how == "supersedes" and action == "note":
            return f"supersedes {ref}: notes cannot be superseded"
        if how == "withdraws" and action == "withdraw":
            return f"withdraws {ref}: a withdrawal cannot be withdrawn (record a new decision instead)"
        if how == "reaffirms" and action not in OUTCOME_ACTIONS + ("reaffirm",):
            return f"reaffirms {ref}: only an outcome decision can be reaffirmed"
    return None


COMPARISON_OUTCOMES_NOT_DECIDABLE = ("quantity_definition_unresolved", "unit_unresolved", "insufficient_association")


def new_decision_guard(policy: dict[str, Any], body: dict[str, Any], context: EvidenceContext | None,
                       state: Any = None) -> list[str]:
    """M4C/M4D checks applied when a NEW decision is appended (never to recorded decisions, whose evaluation is
    unchanged).

    * A new decision may not use a fingerprint version older than the adopted policy's (no fp1/fp2 bypass of the M4C
      or M4D evidence once a policy names a later version). Recorded decisions keep their own interpretation.
    * An outcome decision (or reaffirmation) on a ``comparison`` needs the evidence and is refused when the comparison
      is blocked by an undocumented quantity definition, an unresolved unit or an unresolved association: a
      numerical-validity decision does not establish those (they stay unresolved; review question Q1). A ``verify`` or
      ``select_value`` on a comparison that reads the two items as one acquisition is also refused (M4D) when the
      identity in effect does not support that reading (unestablished, conflicting or provisional recording identity,
      distinct recordings): the numbers may come from different physical acquisitions. ``reject`` and
      ``mark_not_applicable`` stay possible.
      These identity checks apply only when the adopted policy names fp3 or later.
    * A ``select_value`` on a recording's deployment identity must name ``new_deployment[:label]`` or an existing
      deployment (schema-3 or minted by an earlier valid decision) of the recording's own event and instrument.
    * A ``recording_identity`` decision applies to a candidate group with two or more stating documents and is a
      ``verify`` (same acquisition; not for conflicting evidence) or a ``reject`` (separate acquisitions): nothing
      else is defined for identity.
    """
    if body["action"] == "withdraw":
        return []
    problems: list[str] = []
    fv, pv = body.get("fingerprint_version"), policy.get("fingerprint_version")
    # The identity safeguards need fp3 evidence: under an older policy a decision could not become stale when the
    # recording identity changes, so M4C behaviour is kept unchanged there.
    identity_in_scope = pv in FP_VERSIONS and FP_VERSIONS.index(pv) >= FP_VERSIONS.index("fp3")
    if fv in FP_VERSIONS and pv in FP_VERSIONS and FP_VERSIONS.index(fv) < FP_VERSIONS.index(pv):
        problems.append(f"fingerprint version {fv} is older than {pv} named by the adopted policy: a new decision "
                        f"must use {pv} (or later)")
    if body["target_kind"] == "comparison" and body["action"] in OUTCOME_ACTIONS + ("reaffirm",):
        row = context.target_row("comparison", body["target_key"]) if context is not None else None
        if context is None:
            problems.append("an outcome decision on a comparison requires the evidence to check the comparison")
        elif row is not None and row["outcome"] in COMPARISON_OUTCOMES_NOT_DECIDABLE:
            problems.append(f"comparison outcome {row['outcome']}: a {body['dimension']} decision cannot establish an "
                            "undocumented quantity definition, unit or association (it stays unresolved)")
        elif row is not None and row["relationship"] != "unresolved" and identity_in_scope and \
                body["action"] in ("verify", "select_value", "reaffirm"):
            app = _applicability(context, state, body["target_key"])
            if app is not None and not app["same_acquisition_supported"]:
                problems.append(f"same-acquisition applicability is {app['applicability']} ({app['reason']}): the "
                                "values may come from different physical acquisitions; resolve the recording identity "
                                "first (reject or not-applicable remain possible)")
    if body["target_kind"] == "recording_identity" and body["action"] not in ("withdraw", "note"):
        problems += _identity_problems(body, context)
    if body["target_kind"] == "recording" and body["dimension"] == "deployment_identity" and \
            body["action"] == "select_value":
        problems += _selection_problems(body, context, state)
    return problems


def _applicability(context: EvidenceContext, state: Any, comparison_id: str) -> dict[str, Any] | None:
    if state is not None:
        records = state.decisions.records
        ev = evaluate(records, state.authorities.records, context)
    else:
        records, ev = [], evaluate([], [], context)
    tables = context.identity_tables(ev, records)
    return next((a for a in tables["comparison_identity_applicability"] if a["comparison_id"] == comparison_id), None)


def _identity_problems(body: dict[str, Any], context: EvidenceContext | None) -> list[str]:
    if body["action"] not in ("verify", "reject", "reaffirm"):
        return [f"{body['action']} is not defined for recording identity (only verify = same acquisition and "
                "reject = separate acquisitions)"]
    if context is None:
        return ["a recording identity decision requires the evidence to check the candidate group"]
    row = context.target_row("recording", body["target_key"])
    if row is None:
        return []
    if row["record_scope"] != "candidate_group" or \
            sum(b in ("states_reference", "states_instrument_only")
                for b in json.loads(row["source_basis_json"]).values()) < 2:
        return ["only a candidate group with two or more stating documents has an identity to resolve"]
    if body["action"] == "verify" and row["identity_status"] == "conflicting_evidence":
        return ["the group's evidence conflicts: a decision cannot override it; reject (separate the documents) "
                "instead"]
    return []


def _selection_problems(body: dict[str, Any], context: EvidenceContext | None, state: Any) -> list[str]:
    from ..identity.recordings import NEW_DEPLOYMENT, minted_deployment_id
    value = body.get("outcome_value") or ""
    if context is None:
        return ["a deployment selection for a recording requires the evidence to check the deployment"]
    rec = context.target_row("recording", body["target_key"])
    if rec is None:
        return []                                       # reported by the target check
    if value == NEW_DEPLOYMENT or (value.startswith(NEW_DEPLOYMENT + ":") and value[len(NEW_DEPLOYMENT) + 1:].strip()):
        return []
    same = (rec["event_id"], rec["instrument_id"])
    dep = context.deployments.get(value)
    if dep is not None:
        return [] if (dep["event_id"], dep["instrument_id"]) == same else \
            [f"deployment {value} belongs to another event or instrument than the recording"]
    if state is not None:
        records = state.decisions.records
        ev = evaluate(records, state.authorities.records, None)
        for r in records:
            b = r.get("body") or {}
            if r["record_type"] == "decision" and ev.effects[r["entry_id"]].entry_status == "valid" and \
                    b.get("action") == "select_value" and b.get("target_kind") == "recording" and \
                    (b.get("outcome_value") or "").startswith(NEW_DEPLOYMENT) and \
                    minted_deployment_id(r["entry_id"]) == value:
                other = context.target_row("recording", b["target_key"])
                if other is not None and (other["event_id"], other["instrument_id"]) == same:
                    return []
                return [f"deployment {value} was minted for another event or instrument"]
    return [f"outcome_value {value!r} is neither '{NEW_DEPLOYMENT}[:label]' nor a deployment of the recording's event "
            "and instrument"]


def preview_decision(st: Any, body: dict[str, Any], now: str, context: EvidenceContext | None) -> list[str]:
    """Problems that would make a candidate decision inert, or (with ``context``) not match the current evidence."""
    problems: list[str] = []
    candidate = {"log": "decisions", "log_id": st.decisions.records[-1]["log_id"],
                 "seq": st.decisions.records[-1]["seq"] + 1, "prev_hash": "", "record_type": "decision",
                 "entry_id": compute_entry_id("decision", body), "recorded_at_utc": now, "body": body,
                 "record_hash": ""}
    ev = evaluate(st.decisions.records + [candidate], st.authorities.records, None)
    eff = ev.effects[candidate["entry_id"]]
    if eff.entry_status != "valid":
        problems.append(f"{eff.entry_status}: {'; '.join(eff.reasons)}")
    if context is not None and body["action"] != "withdraw":
        if context.target_row(body["target_kind"], body["target_key"]) is None:
            problems.append("target does not exist in the evidence provided")
        elif context.target_event(body["target_kind"], body["target_key"]) != body["target_event_id"]:
            problems.append("target_event_id does not match the evidence")
        elif body["evidence_items"] is not None:
            try:
                fp = context.fingerprint(body["fingerprint_version"], body["dimension"], body["target_kind"],
                                         body["target_key"])
            except UnsupportedTarget as exc:
                problems.append(str(exc))
            else:
                if fp is None or fp.fingerprint != body["evidence_fingerprint"] or list(fp.items) != body["evidence_items"]:
                    problems.append("evidence fingerprint does not match the current evidence (recompute it)")
    return problems
