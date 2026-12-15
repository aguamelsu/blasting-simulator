"""Versioned governance definitions: roles, dimensions, authority matrix ``am1``, lifecycle ``lc1``, policy format.

Definitions are data. Each has a version id and a canonical hash; a policy names the versions in force, a snapshot
records their hashes, and a governance backup bundle contains their exact canonical text, so a historical state can be
re-evaluated with exactly the rules that produced it. A released definition is never edited: a change is a new version.
"""

from __future__ import annotations

import tomllib
from typing import Any

from . import canonical

ROLES = ("research_administrator", "data_reviewer", "engineering_authority")
AUTOMATED_PRINCIPAL = "automated_pipeline"          # reserved: can never register, hold a grant or author a decision

DIMENSIONS = (
    "source_provenance", "event_association", "deployment_identity", "measurement_validity_numerical",
    "measurement_validity_physical", "unit_verification", "geographic_verification", "timestamp_verification",
    "waveform_integrity", "prediction_pairing",
)

EVIDENCE_TYPES = (
    "source_document", "transmittal_record", "instrument_export_metadata", "instrument_report",
    "instrument_specification", "configuration_printout", "calibration_certificate", "comparison_record",
    "installation_record", "photograph", "field_log", "sensor_setup_file", "operator_statement", "blast_log",
    "site_record", "position_record", "survey_record", "site_plan", "clock_setting_record", "time_sync_record",
    "time_zone_document", "supplier_report", "appointment_record", "approval_record", "procedure_document",
)

DECISION_ACTIONS = ("verify", "reject", "mark_not_applicable", "select_value", "note", "withdraw", "reaffirm")
OUTCOME_ACTIONS = ("verify", "reject", "mark_not_applicable", "select_value")

# --------------------------------------------------------------------------- #
# Authority matrix am1 (architecture rev 3, section 9.2)
# --------------------------------------------------------------------------- #
AM1: dict[str, Any] = {
    "version": "am1",
    "roles": list(ROLES),
    "dimension_roles": {
        "source_provenance": ["research_administrator", "data_reviewer"],
        "waveform_integrity": [],                                 # automated only; humans may add notes
        "unit_verification": ["data_reviewer", "engineering_authority"],
        "measurement_validity_numerical": ["data_reviewer", "engineering_authority"],
        "measurement_validity_physical": ["engineering_authority"],
        "event_association": ["engineering_authority"],
        "deployment_identity": ["engineering_authority"],
        "geographic_verification": ["engineering_authority"],
        "timestamp_verification": ["engineering_authority"],
        "prediction_pairing": ["data_reviewer", "engineering_authority"],
    },
    "dimension_evidence": {
        "source_provenance": ["source_document", "transmittal_record", "instrument_export_metadata"],
        "waveform_integrity": [],
        "unit_verification": ["instrument_report", "instrument_specification", "configuration_printout",
                              "calibration_certificate", "source_document"],
        "measurement_validity_numerical": ["comparison_record", "source_document", "instrument_report"],
        "measurement_validity_physical": ["installation_record", "photograph", "field_log", "calibration_certificate",
                                          "sensor_setup_file", "operator_statement", "instrument_report"],
        "event_association": ["blast_log", "instrument_report", "site_record", "field_log", "source_document"],
        "deployment_identity": ["position_record", "sensor_setup_file", "field_log", "operator_statement",
                                "instrument_report"],
        "geographic_verification": ["survey_record", "position_record", "site_plan", "source_document"],
        "timestamp_verification": ["clock_setting_record", "field_log", "time_sync_record", "time_zone_document",
                                   "instrument_report"],
        "prediction_pairing": ["supplier_report", "transmittal_record", "source_document"],
    },
    "administration": {
        "registry_actions": ["research_administrator"],          # register persons, grants, revocations, policy
        "withdraw_for_procedural_error": ["research_administrator"],
        "note": "any person holding a valid grant",
    },
    "rules": [
        "a role is a scope, never a rank; administrative authority never implies physical verification",
        "no self-grant; the first administrator is a flagged bootstrap entry with an external approval reference",
        "when fewer than two research administrators hold a valid grant, a grant needs external_approval_ref and is "
        "flagged single_administrator_grant",
        "the automated pipeline can never author a decision or hold a grant",
    ],
}

# --------------------------------------------------------------------------- #
# Lifecycle lc1 (architecture rev 3 section 4 + M4B addendum A2)
# --------------------------------------------------------------------------- #
LC1: dict[str, Any] = {
    "version": "lc1",
    "processing_order": "ledger seq; timestamps never order, resolve or reactivate anything",
    "entry_status_checks": ["invalid_reference", "unauthorized"],
    "effective_status_precedence": ["withdrawn", "superseded", "authority_retracted", "stale", "conflicting", "active"],
    "supersedable_statuses": ["active", "stale", "conflicting", "authority_retracted", "withdrawn", "superseded"],
    "blocker": [
        "an outcome decision that is not superseded and (withdrawn while it had superseded others, or "
        "authority_retracted, or stale)",
        "a withdrawal entry that is not superseded and authority_retracted (its target stays withdrawn)",
    ],
    "resolution": "a blocker is cleared only by a later valid entry on the same target and dimension that names it in "
                  "supersedes; the blocker stays in the ledger and keeps its status label",
    "dimension_state_order": ["disputed", "review_required", "human outcome", "no_human_decision"],
    "no_reactivation": "superseded and withdrawn are permanent; an earlier judgement returns only through an explicit "
                       "reaffirm decision with fresh evidence",
}

FINGERPRINT_VERSIONS = ("fp1", "fp2", "fp3", "fp4")
LIFECYCLE_VERSIONS = {"lc1": LC1}
AUTHORITY_MATRIX_VERSIONS = {"am1": AM1}


def definition_texts() -> dict[str, str]:
    """Canonical text of every governance definition this code knows (for bundles and snapshot manifests)."""
    from .fingerprint import FP1_DEFINITION, fp2_definition, fp3_definition, fp4_definition
    return {"am1": canonical.dumps(AM1), "lc1": canonical.dumps(LC1), "fp1": canonical.dumps(FP1_DEFINITION),
            "fp2": canonical.dumps(fp2_definition()), "fp3": canonical.dumps(fp3_definition()),
            "fp4": canonical.dumps(fp4_definition())}


def definition_hashes() -> dict[str, str]:
    return {k: canonical.sha256_hex(v) for k, v in definition_texts().items()}


# --------------------------------------------------------------------------- #
# Policy
# --------------------------------------------------------------------------- #
POLICY_KEYS = {"policy_format": int, "policy_id": str, "fingerprint_version": str, "lifecycle_version": str,
               "authority_matrix_version": str}
POLICY_OPTIONAL = {"description": str, "backup_targets": list, "approved_analyses": list}
# M7: the organisational approval of one analysis specification under one rule set (abc_pipeline.research)
APPROVAL_KEYS = ("name", "spec_sha256", "rules_sha256", "approved_by", "approval_ref")


class PolicyError(ValueError):
    pass


def parse_policy(text: str) -> dict[str, Any]:
    """Parse and validate a policy (TOML). Unknown keys and unknown definition versions are refused."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise PolicyError(f"policy is not valid TOML: {exc}") from exc
    for key, typ in POLICY_KEYS.items():
        if not isinstance(data.get(key), typ):
            raise PolicyError(f"policy: {key!r} is missing or not a {typ.__name__}")
    unknown = set(data) - set(POLICY_KEYS) - set(POLICY_OPTIONAL)
    if unknown:
        raise PolicyError(f"policy: unknown keys {sorted(unknown)}")
    if data["policy_format"] != 1:
        raise PolicyError("policy: only policy_format = 1 is supported")
    if data["fingerprint_version"] not in FINGERPRINT_VERSIONS:
        raise PolicyError(f"policy: unknown fingerprint_version {data['fingerprint_version']!r}")
    if data["lifecycle_version"] not in LIFECYCLE_VERSIONS:
        raise PolicyError(f"policy: unknown lifecycle_version {data['lifecycle_version']!r}")
    if data["authority_matrix_version"] not in AUTHORITY_MATRIX_VERSIONS:
        raise PolicyError(f"policy: unknown authority_matrix_version {data['authority_matrix_version']!r}")
    approvals = data.get("approved_analyses", [])
    if not isinstance(approvals, list) or any(
            not isinstance(a, dict) or set(a) != set(APPROVAL_KEYS)
            or not all(isinstance(v, str) and v.strip() for v in a.values()) for a in approvals):
        raise PolicyError(f"policy: each approved_analyses entry needs exactly the text fields {list(APPROVAL_KEYS)}")
    if len({a["name"] for a in approvals}) != len(approvals):
        raise PolicyError("policy: approved_analyses names one specification twice")
    return data


def referenced_definitions(policy: dict[str, Any]) -> list[str]:
    return [policy["authority_matrix_version"], policy["lifecycle_version"], policy["fingerprint_version"]]
