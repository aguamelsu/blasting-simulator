"""Governance tables of the development schema ``4.dev-m4b.1`` (frozen in schema_history/dev/4.dev-m4b.1.json).

They are added to the 16 unchanged schema-3 tables of a development snapshot. Exact ledger and registry lines are
stored byte-exact (``governance_log_lines``) so the governance state that produced a snapshot can be re-verified and
restored from the snapshot alone; the parsed tables and the materialised lifecycle results are derived from them.
"""

from __future__ import annotations

from ..schemas import C, NN, TableSchema

DEV_SCHEMA_ID = "4.dev-m4b.1"

GOVERNANCE_TABLES = (
    TableSchema(
        name="governance_log_lines", purpose="Exact committed lines of the decision ledger and the authority registry.",
        grain="1 row per log record", primary_key=("log_kind", "seq"), milestone=4,
        provenance="pipeline/decisions/review_decisions.jsonl and pipeline/governance/authorities.jsonl (committed prefix).",
        columns=(NN("log_kind", "string", allowed=("decisions", "authorities")), NN("seq", "int64", min=0),
                 NN("entry_id", "string"), NN("record_type", "string"), NN("record_hash", "string", pattern=r"[0-9a-f]{64}"),
                 NN("line_text", "string", desc="Exact canonical JSON line without the LF terminator"))),
    TableSchema(
        name="governance_state", purpose="The governance revision a snapshot was built from: HEAD and adopted policy.",
        grain="exactly 1 row", primary_key=("state_hash",), milestone=4, provenance="pipeline/governance/HEAD.json + policy.",
        columns=(NN("state_hash", "string", pattern=r"[0-9a-f]{64}"), NN("state_seq", "int64", min=0),
                 NN("head_text", "string", desc="Exact HEAD.json content"),
                 NN("policy_sha256", "string", pattern=r"[0-9a-f]{64}"), NN("policy_id", "string"),
                 NN("policy_text", "string", desc="Exact adopted policy text"),
                 NN("definitions_json", "string", desc="Referenced definition ids -> sha256"),
                 NN("disclosures_json", "string", desc="Governance disclosures (e.g. absence of independent review)"))),
    TableSchema(
        name="review_decisions", purpose="Parsed decision records (record_type decision) of the ledger.",
        grain="1 row per decision record", primary_key=("entry_id",), milestone=4, provenance="governance_log_lines.",
        columns=(NN("entry_id", "string"), NN("seq", "int64", min=1), NN("recorded_at_utc", "string"),
                 NN("submission_id", "string"), NN("action", "string"), NN("target_kind", "string"),
                 NN("target_key", "string"), C("target_event_id", "string"), NN("dimension", "string"),
                 C("outcome_value", "string"), NN("person_id", "string"), C("claimed_role", "string"),
                 NN("reasoning", "string"), NN("supersedes_json", "string"), C("withdraws", "string"),
                 C("reaffirms", "string"), C("fingerprint_version", "string"), C("evidence_fingerprint", "string"),
                 C("evidence_items_json", "string"), C("decided_at", "string"), NN("registry_seq", "int64", min=0),
                 NN("registry_head_hash", "string"), NN("policy_sha256", "string"))),
    TableSchema(
        name="decision_evidence", purpose="Documentary evidence cited by each decision.",
        grain="1 row per cited evidence item", primary_key=("entry_id", "ordinal"), milestone=4,
        provenance="governance_log_lines.",
        columns=(NN("entry_id", "string"), NN("ordinal", "int32", min=0), NN("evidence_type", "string"),
                 C("source_id", "string"), C("locator", "string"), C("external_reference", "string"),
                 NN("description", "string"))),
    TableSchema(
        name="authority_events", purpose="Parsed authority-registry entries with their replay validity.",
        grain="1 row per registry record", primary_key=("entry_id",), milestone=4, provenance="governance_log_lines.",
        columns=(NN("entry_id", "string"), NN("seq", "int64", min=0), NN("entry_type", "string"),
                 NN("recorded_at_utc", "string"), C("actor_person_id", "string"), C("subject_person_id", "string"),
                 C("grant_id", "string"), NN("body_json", "string"),
                 NN("validity", "string", allowed=("valid", "invalid")), C("validity_reason", "string"))),
    TableSchema(
        name="decision_effects", purpose="Materialised lifecycle result for every decision record (lc1).",
        grain="1 row per decision record", primary_key=("entry_id",), milestone=4,
        provenance="governance.engine.evaluate over the ledger, registry and this snapshot's evidence.",
        columns=(NN("entry_id", "string"), NN("seq", "int64", min=1), NN("action", "string"),
                 NN("target_kind", "string"), NN("target_key", "string"), NN("dimension", "string"),
                 NN("entry_status", "string", allowed=("valid", "invalid_reference", "unauthorized")),
                 NN("effective_status", "string", allowed=("active", "superseded", "withdrawn", "authority_retracted",
                                                           "stale", "conflicting", "applied", "noted", "inert")),
                 NN("is_blocker", "bool"), NN("covering_grants_json", "string"), NN("reasons_json", "string"),
                 C("current_fingerprint", "string"), C("stale_changes_json", "string"),
                 NN("superseded_by_json", "string"), C("withdrawn_by", "string"), NN("lifecycle_version", "string"))),
    TableSchema(
        name="decision_dimension_states", purpose="Human decision state per target and dimension (lc1). The automated "
                                                  "status is never changed by it.",
        grain="1 row per (target kind, target key, dimension) with at least one decision",
        primary_key=("target_kind", "target_key", "dimension"), milestone=4,
        provenance="governance.engine.evaluate.",
        columns=(NN("target_kind", "string"), NN("target_key", "string"), NN("dimension", "string"),
                 NN("human_status", "string", allowed=("verified", "rejected", "not_applicable", "value_selected",
                                                       "disputed", "review_required", "no_human_decision")),
                 C("outcome_value", "string"), NN("active_decision_ids_json", "string"),
                 NN("blocking_decision_ids_json", "string"), NN("conflicting_decision_ids_json", "string"),
                 NN("lifecycle_version", "string"))),
)
