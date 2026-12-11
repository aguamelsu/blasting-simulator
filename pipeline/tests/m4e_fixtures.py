"""Synthetic M4E fixtures (nothing here describes a real event, instrument or measurement).

Reuses the M4D ``Builder`` (valid schema-3 datasets) and adds predictions, pairings and a helper that runs M4C + M4D +
M4E on a dataset (optionally with a lifecycle evaluation of a synthetic ledger)."""

from __future__ import annotations

import json
import uuid
from typing import Any

from abc_pipeline.eligibility import evaluate as m4e
from abc_pipeline.governance.engine import evaluate
from abc_pipeline.governance.fingerprint import EvidenceContext, measurement_key
from abc_pipeline.identity import recordings as idr
from abc_pipeline.measurement import compare
from m4d_fixtures import EV1, PDF, Builder, sid

T1 = "2026-01-15T10:30:00"
DI, EA, NUM = "deployment_identity", "event_association", "measurement_validity_numerical"
UNIT, PHYS, GEO, PAIR = "unit_verification", "measurement_validity_physical", "geographic_verification", "prediction_pairing"
C = "primary_event_receiver_ppv"
D = "distance_vibration/default"


def run(d: dict[str, list[dict[str, Any]]], evaluation=None, records=()) -> dict[str, Any]:
    """M4C + M4D + M4E tables of ``d`` (``evaluation``: engine.evaluate of a ledger)."""
    m4c = compare.build(d)
    t4d = idr.build(d, m4c, evaluation, records)
    data = {**d, **m4c}
    t4e = m4e.build(data, m4c, {**t4d}, evaluation)
    t = {**d, **m4c, **t4d, **t4e}
    t["_res"] = {(r["rule_id"], r["target_key"]): r for r in t["eligibility_results"]}
    t["_why"] = {}
    for z in t["eligibility_reasons"]:
        t["_why"].setdefault(z["result_id"], []).append(z)
    return t


def ledger(store, d):
    """The lifecycle evaluation of a store's ledger against the evidence ``d`` (as devstore does)."""
    st = store.read_state()
    return evaluate(st.decisions.records, st.authorities.records, EvidenceContext(d)), st.decisions.records


def run_with(store, d) -> dict[str, Any]:
    ev, records = ledger(store, d)
    return run(d, ev, records)


def status(t, rule, key) -> str:
    return t["_res"][(rule, key)]["status"]


def codes(t, rule, key, *roles) -> list[str]:
    r = t["_res"][(rule, key)]
    return sorted({z["reason_code"] for z in t["_why"].get(r["result_id"], []) if not roles or z["reason_role"] in roles})


def body(ctx, kind, key, dim, action="verify", outcome=None, person="synthetic.engineer", supersedes=(),
         version="fp4", evidence_type="field_log", withdraws=None):
    f = None if action == "withdraw" else ctx.fingerprint(version, dim, kind, key)
    return {"submission_id": uuid.uuid4().hex, "action": action, "target_kind": kind, "target_key": key,
            "target_event_id": ctx.target_event(kind, key), "dimension": dim, "outcome_value": outcome,
            "person_id": person, "claimed_role": None, "reasoning": f"synthetic {action}",
            "evidence": [] if action == "withdraw" else [
                {"evidence_type": evidence_type, "source_id": None, "locator": None,
                 "external_reference": "SYNTHETIC-RECORD", "description": "synthetic"}],
            "fingerprint_version": None if f is None else f.version,
            "evidence_fingerprint": None if f is None else f.fingerprint,
            "evidence_items": None if f is None else [dict(i) for i in f.items], "supersedes": list(supersedes), "withdraws": withdraws,
            "reaffirms": None, "decided_at": None}


def put(store, d, kind, key, dim, action="verify", **kw):
    ctx = EvidenceContext(d)
    return store.append_decision(body(ctx, kind, key, dim, action, **kw), context=ctx)


def one_deployment(refs=(("R1", T1),), serial="S1", event=EV1, sensor_check=True):
    """One instrument in one event; one PDF report per (reference, time) with a complete component set."""
    b = Builder()
    dep = b.deployment(event, serial)
    for n, (ref, time) in enumerate(refs, 1):
        b.report(dep, ref, b.source(sid(n), PDF, event), time=time, sensor_check=sensor_check)
    return b, dep


def component_keys(d, dep=None):
    return [measurement_key(m) for m in d["deployment_measurements"] if m["origin"] == "instrument_reported"
            and (dep is None or m["deployment_id"] == dep)]


def verify_primary(store, d, dep, *, event=True, unit=True, physical=True, deployment=True):
    """The human decisions that primary PPV research asks for (synthetic engineer)."""
    rid = next(r["recording_id"] for r in idr.build(d, compare.build(d))["recordings"]
               if r["legacy_deployment_id"] == dep and r["record_scope"] == "candidate_group")
    ids = {}
    if event:
        ids["event"] = put(store, d, "recording", rid, EA)["entry_id"]
    if unit:
        ids["unit"] = [put(store, d, "measurement", k, UNIT, evidence_type="instrument_report")["entry_id"]
                       for k in component_keys(d, dep)]
    if physical:
        ids["physical"] = put(store, d, "deployment", dep, PHYS)["entry_id"]
    if deployment:
        ids["deployment"] = put(store, d, "recording", rid, DI)["entry_id"]
    return rid, ids


def prediction(b: Builder, event: str, pid: str, *, origin="supplier_independent", independence="documented_independent",
               quantity="max_component_ppv", value="0.30", unit="in/s", provider="SYN-SUPPLIER-A", source=None,
               f64="same"):
    source = source or b.source(sid(900 + len(b.d.setdefault("predictions", []))), "blast_report_pdf", event)
    b.d.setdefault("predictions", []).append({
        "prediction_id": pid, "prediction_origin": origin, "provider_label": provider, "independence_status": independence,
        "source_id": source, "event_id": event, "locator": "syn:p1", "quantity_id": quantity, "value_text": value,
        "value_original_f64": (float(value) if value is not None else None) if f64 == "same" else f64, "unit_original": unit,
        "target_description": "synthetic receiver"})
    return pid


def pairing(b: Builder, pid: str, dep: str, basis="named_in_prediction_document", n=1):
    b.d.setdefault("prediction_pairings", []).append({
        "pairing_id": f"{pid}-pair{n}", "prediction_id": pid, "deployment_id": dep, "pairing_basis": basis,
        "source_id": None, "locator": None})
    return f"{pid}-pair{n}"
