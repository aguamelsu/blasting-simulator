"""Synthetic governance fixtures: invented identities, grants, evidence and a tiny schema-3 dataset.

Nothing here describes a real person, approval, instrument, event or measurement."""

from __future__ import annotations

import copy
import datetime as dt
import uuid
from pathlib import Path
from typing import Any

from abc_pipeline.governance import NEW_SYSTEM_CONFIRMATION, GovernanceStore
from abc_pipeline.governance.fingerprint import EvidenceContext, measurement_key, reconciliation_key, source_event_key

T0 = dt.datetime(2026, 3, 1, 8, 0, 0, tzinfo=dt.timezone.utc)
OWNER, ENGINEER, REVIEWER2 = "synthetic.owner", "synthetic.engineer", "synthetic.reviewer"
POLICY = """policy_format = 1
policy_id = "synthetic-development-policy-1"
fingerprint_version = "fp1"
lifecycle_version = "lc1"
authority_matrix_version = "am1"
description = "SYNTHETIC policy for development tests only"
"""
POLICY_2 = POLICY.replace("policy-1", "policy-2")


class Clock:
    def __init__(self, start: dt.datetime = T0):
        self.t = start

    def __call__(self) -> dt.datetime:
        self.t += dt.timedelta(seconds=1)       # strictly increasing, deterministic
        return self.t

    def jump(self, **kw) -> None:
        self.t += dt.timedelta(**kw)


def ts(d: dt.datetime) -> str:
    return d.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def ev(description: str = "synthetic evidence", evidence_type: str = "source_document",
       source_id: str | None = None, external: str | None = "SYNTHETIC-REF") -> dict[str, Any]:
    return {"evidence_type": evidence_type, "source_id": source_id, "locator": None,
            "external_reference": None if source_id else external, "description": description}


def bootstrap_body(roles=("research_administrator", "data_reviewer")) -> dict[str, Any]:
    return {"person": {"person_id": OWNER, "display_name": "Synthetic Project Owner", "organisation": "SYNTHETIC ORG",
                       "contact_ref": None, "synthetic": True},
            "roles": list(roles), "scope": {"dimensions": ["*"], "events": None},
            "valid_from_utc": ts(T0 - dt.timedelta(days=1)), "valid_to_utc": None,
            "external_approval_ref": "SYNTHETIC-APPROVAL-0001",
            "grant_evidence": [ev("synthetic appointment", "appointment_record")],
            "reasoning": "synthetic bootstrap for development tests"}


def new_store(tmp_path: Path, clock: Clock | None = None, name: str = "gov") -> GovernanceStore:
    store = GovernanceStore(tmp_path / name / "decisions", tmp_path / name / "governance", clock=clock or Clock(),
                            lock_timeout=2.0)
    store.initialize(bootstrap=bootstrap_body(), policy_text=POLICY, adoption_reasoning="synthetic initial policy",
                     confirm=NEW_SYSTEM_CONFIRMATION)
    return store


def register(store: GovernanceStore, person_id: str, display: str) -> None:
    store.append_registry("register_person", {
        "person": {"person_id": person_id, "display_name": display, "organisation": "SYNTHETIC ORG",
                   "contact_ref": None, "synthetic": True},
        "registered_by": OWNER, "reasoning": "synthetic registration"})


def grant(store: GovernanceStore, person_id: str, roles, *, dims=("*",), events=None, valid_from=None,
          valid_to=None) -> str:
    rec = store.append_registry("grant", {
        "person_id": person_id, "roles": list(roles), "scope": {"dimensions": list(dims), "events": events},
        "valid_from_utc": ts(valid_from or (T0 - dt.timedelta(days=1))),
        "valid_to_utc": None if valid_to is None else ts(valid_to), "granted_by": OWNER,
        "external_approval_ref": "SYNTHETIC-ORG-APPROVAL-0002",
        "grant_evidence": [ev("synthetic approval", "approval_record")], "reasoning": "synthetic grant"})
    return rec["entry_id"]


def with_engineer(store: GovernanceStore, **kw) -> str:
    register(store, ENGINEER, "Synthetic Responsible Engineer")
    return grant(store, ENGINEER, ["engineering_authority"], **kw)


def revoke(store: GovernanceStore, grant_id: str, *, retroactive: bool, effective=None) -> dict[str, Any]:
    return store.append_registry("revoke", {
        "grant_id": grant_id, "effective_from_utc": ts(effective or store.clock.t + dt.timedelta(seconds=2)),
        "retroactive": retroactive, "revoked_by": OWNER, "reasoning": "synthetic revocation"})


# --------------------------------------------------------------------------- #
# Synthetic schema-3 dataset
# --------------------------------------------------------------------------- #
EV1 = "SYN-EVENT-001"
S_REPORT, S_WAVE, S_BLAST, S_OTHER = ("1" * 64, "2" * 64, "3" * 64, "4" * 64)
INSTR = "synvendor:SYN0001"
DEP = f"{EV1}__{INSTR}"
WF = f"{EV1}__abcdef0123456789"
NOW = dt.datetime(2026, 2, 1, tzinfo=dt.timezone.utc)


def _src(sid, name, doc):
    return {"source_id": sid, "size_bytes": 100, "file_extension": ".pdf", "first_file_name": name, "doc_type": doc,
            "parse_status": "parsed", "parser_version": "syn-1", "first_run_id": "r1", "first_seen_utc": NOW}


def _assert(aid, entity_type, entity_id, field, value, source, locator, unit=None):
    return {"assertion_id": aid, "event_id": EV1, "entity_type": entity_type, "entity_id": entity_id,
            "field_name": field, "value_original": value, "value_normalized": value, "unit_original": unit,
            "unit_standard": unit, "source_id": source, "locator": locator, "parser_version": "syn-1",
            "extracted_run_id": "r1"}


def dataset() -> dict[str, list[dict[str, Any]]]:
    from abc_pipeline.schemas import empty_dataset
    d = empty_dataset()
    d["events"] = [{"event_id": EV1, "event_id_origin": "user_assigned_folder_name", "raw_folder_status": "present",
                    "ready_marker_present": False, "review_status": "unreviewed", "first_run_id": "r1",
                    "event_date": dt.date(2026, 1, 15)}]
    d["source_registry"] = [_src(S_REPORT, "syn_report.pdf", "instantel_event_report_pdf"),
                            _src(S_WAVE, "syn_wave.csv", "instantel_csv_full_header"),
                            _src(S_BLAST, "syn_blast.pdf", "blast_report_pdf")]
    d["source_event_associations"] = [
        {"event_id": EV1, "source_id": s, "association_basis": "user_assigned_folder",
         "corroboration_status": "corroborated", "corroboration_evidence": "synthetic", "first_run_id": "r1"}
        for s in (S_REPORT, S_WAVE, S_BLAST)]
    d["instruments"] = [{"instrument_id": INSTR, "vendor": "synvendor", "model": None, "serial_number": "SYN0001"}]
    d["deployments"] = [{"deployment_id": DEP, "event_id": EV1, "instrument_id": INSTR, "recording_count": 1,
                         "has_waveform": True, "sample_rate_hz": 1024.0, "calibration_date": dt.date(2025, 6, 1),
                         "max_component_ppv_reported_in_s": 0.125, "max_component_ppv_waveform_in_s": 0.125,
                         "ppv_validation_status": "match_within_precision", "sensor_latitude_deg": 1.5,
                         "sensor_longitude_deg": 2.5}]
    d["waveform_registry"] = [{"waveform_id": WF, "event_id": EV1, "deployment_id": DEP,
                               "deployment_link_status": "documented_in_file", "deployment_link_evidence": "synthetic",
                               "source_id": S_WAVE, "format_variant": "instantel_full_header", "recording_ref": "R1",
                               "n_samples": 2048, "sample_rate_hz": 1024.0, "time_reference_status": "not_established",
                               "channel_names": "Tran|Vert|Long", "channel_units": "in/s|in/s|in/s",
                               "content_fingerprint": "f" * 64, "waveform_path": "waveforms/syn/wf.parquet"}]
    d["deployment_measurements"] = [
        {"deployment_id": DEP, "recording_ref": "R1", "origin": "instrument_reported", "channel_native": "Tran",
         "metric": "ppv", "source_id": S_REPORT, "waveform_id": None, "value": 0.125, "unit": "in/s",
         "value_standardized": 0.125, "unit_standardized": "in/s", "conversion_note": "none (identity)",
         "locator": "pdf:p1:PPV Tran"},
        {"deployment_id": DEP, "recording_ref": "R1", "origin": "waveform_derived", "channel_native": "Tran",
         "metric": "ppv", "source_id": S_WAVE, "waveform_id": WF, "value": 0.125, "unit": "in/s",
         "value_standardized": 0.125, "unit_standardized": "in/s", "conversion_note": "none (identity)",
         "sample_index": 100}]
    d["measurement_reconciliation"] = [
        {"deployment_id": DEP, "recording_ref": "R1", "channel_native": "Tran", "metric": "ppv",
         "reported_source_id": S_REPORT, "waveform_id": WF, "reported_value": 0.125, "waveform_value": 0.125,
         "difference": 0.0, "tolerance": 0.0005, "tolerance_basis": "printed decimals (synthetic)", "unit": "in/s",
         "status": "match_within_precision"}]
    d["field_assertions"] = [
        _assert("a01", "event", EV1, "event_date", "2026-01-15", S_BLAST, "pdf:p1:Fecha"),
        _assert("a02", "deployment", DEP, "instrument_event_datetime", "2026-01-15T10:30:00", S_REPORT, "pdf:p1:Date"),
        _assert("a03", "deployment", DEP, "ppv.Tran", "0.125", S_REPORT, "pdf:p1:PPV Tran", "in/s"),
        _assert("a04", "event", EV1, "gps_location", "SYNTHETIC POSITION", S_BLAST, "pdf:p1:GPS"),
        _assert("a05", "deployment", DEP, "calibration_date", "2025-06-01", S_REPORT, "pdf:p1:Cal"),
        _assert("a06", "source", S_BLAST, "office.modified", "2026-01-16T00:00:00", S_BLAST, "docProps/core.xml:modified"),
    ]
    d["event_geometry"] = [{"event_id": EV1, "vertex_seq": 1, "latitude_deg": 1.0, "longitude_deg": 2.0,
                            "source_id": S_BLAST, "locator": "pdf:p1:polygon"}]
    return d


def keys(d=None) -> dict[str, str]:
    d = d or dataset()
    rep = next(m for m in d["deployment_measurements"] if m["origin"] == "instrument_reported")
    der = next(m for m in d["deployment_measurements"] if m["origin"] == "waveform_derived")
    return {"reported": measurement_key(rep), "derived": measurement_key(der),
            "recon": reconciliation_key(d["measurement_reconciliation"][0]), "assoc": source_event_key(EV1, S_BLAST)}


def decision(ctx: EvidenceContext, *, action: str, kind: str, key: str, dimension: str, person: str,
             evidence_type: str = "source_document", supersedes=(), withdraws: str | None = None,
             reaffirms: str | None = None, outcome_value: str | None = None, target=None,
             evidence: list | None = None) -> dict[str, Any]:
    fp = None if action == "withdraw" else ctx.fingerprint("fp1", dimension, kind, key)
    if evidence is None:
        evidence = [] if action in ("withdraw", "note") else [ev("synthetic document", evidence_type, S_REPORT)]
    return {"submission_id": uuid.uuid4().hex, "action": action, "target_kind": kind, "target_key": key,
            "target_event_id": ctx.target_event(kind, key) if target is None else target, "dimension": dimension,
            "outcome_value": outcome_value, "person_id": person, "claimed_role": None,
            "reasoning": f"synthetic {action}", "evidence": evidence,
            "fingerprint_version": None if fp is None else fp.version,
            "evidence_fingerprint": None if fp is None else fp.fingerprint,
            "evidence_items": None if fp is None else [dict(i) for i in fp.items],
            "supersedes": list(supersedes), "withdraws": withdraws, "reaffirms": reaffirms, "decided_at": None}


def mutate(d, table, idx, **changes):
    d = copy.deepcopy(d)
    d[table][idx].update(changes)
    return d
