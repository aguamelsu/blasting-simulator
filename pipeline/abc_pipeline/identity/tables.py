"""Tables added by the development schema ``4.dev-m4d.2`` (frozen in schema_history/dev/4.dev-m4d.2.json).

``4.dev-m4d.2`` = ``4.dev-m4c.2`` unchanged (16 schema-3 tables, 7 governance tables, 3 M4C tables) + six identity
tables (rule set ``id2``, ``identity.recordings``). ``4.dev-m4d.1`` (the first M4D review candidate, rule set id1) stays
frozen and unchanged but is superseded: its recordings were presented as established identities although a shared
instrument reference is only a candidate grouping (review finding D01-D05).

* evidence-derived (a pure function of the schema-3 tables and the M4C items): ``recordings`` and
  ``recording_evidence_links``;
* governance-derived (the evidence plus the lifecycle evaluation of the snapshot's own ledger):
  ``recording_deployment_associations``, ``recording_deployment_effective``, ``receiver_deployments`` and
  ``comparison_identity_applicability``.

Nothing here replaces or alters an original record. Existing identifiers (event_id, instrument_id, deployment_id,
waveform_id, source_id, measurement keys, M4C item ids) are referenced verbatim.
"""

from __future__ import annotations

from ..schemas import C, NN, ForeignKey, TableSchema

M4D_DEV_SCHEMA_ID = "4.dev-m4d.2"
SUPERSEDED_M4D_SCHEMA_IDS = ("4.dev-m4d.1",)
RULE_SET = "id2"

REF_KINDS = ("instrument_reference", "waveform_identity")
RECORD_SCOPES = ("candidate_group", "source_candidate")
# Evidence status of a candidate group. NOTHING here is "verified": a shared reference is only a grouping key.
IDENTITY_STATUS = ("single_document", "corroborated_by_acquisition_time", "unestablished_candidate_group",
                   "conflicting_evidence")
SOURCE_BASIS = ("states_reference", "states_instrument_only", "content_duplicate_member", "amplitude_match_member")
# Status in effect after the lifecycle evaluation of identity decisions (recording_identity target kind).
IDENTITY_EFFECTIVE = IDENTITY_STATUS + ("confirmed_same_acquisition", "distinct_source_acquisition",
                                        "superseded_by_split", "not_in_effect")
IDENTITY_ESTABLISHED = ("single_document", "corroborated_by_acquisition_time", "confirmed_same_acquisition",
                        "distinct_source_acquisition")
APPLICABILITY = ("same_document", "same_acquisition_established", "provisional_link",
                 "same_candidate_group_unestablished", "distinct_acquisitions", "identity_conflicting",
                 "recording_unlinked")
IDENTITY_CONFLICTS = ("acquisition_time_conflict", "multiple_waveform_contents",
                      "waveform_content_shared_with_other_recording")
EVENT_ASSOCIATION_STATUS = ("user_assigned_folder", "corroborated", "uncorroborated", "conflicting")
EVIDENCE_KINDS = ("measurement", "waveform", "transcription", "derived_value")
LINK_STATUS = (
    "instrument_reference",            # a measurement row stating its instrument's own recording reference
    "waveform_documented_in_file",     # the waveform file names its instrument (reference from its header or content)
    "waveform_amplitude_match",        # the waveform was tied to the report only by matching amplitudes (circular)
    "derived_from_linked_waveform",    # a waveform-derived measurement inherits its waveform's link
    "transcription_single_reference",  # M4C provisional single association of an engineering transcription
    "derived_from_components",         # a derived value (M4C) of components that share one recording
    "recording_not_stated",            # the document does not identify the recording
    "instrument_unidentified",         # no instrument identity (e.g. a metadata-free waveform copy)
    "instrument_conflicting",          # conflicting instrument identities
    "transcription_unresolved",        # transcription not attributable to one recording
)
CLAIMS = ("associates", "rejects", "not_applicable")
ORIGINS = ("legacy_schema3", "decision")
EFFECTIVE_STATUS = ("automatic_single", "confirmed", "unresolved", "not_applicable", "not_in_effect")
STATUS_REASONS = (
    "single_recording_of_instrument_in_event", "multiple_recordings_of_instrument_in_event",
    "recording_identity_conflicting", "event_association_conflicting", "decision_verified",
    "decision_selected_deployment", "decision_minted_deployment", "selected_deployment_invalid",
    "association_rejected", "decision_disputed", "decision_review_required", "decision_not_applicable",
    "recording_identity_unestablished", "event_association_rejected", "event_association_disputed",
    "event_association_review_required", "event_association_not_applicable", "event_association_value_selected",
    "superseded_by_split", "group_not_split",
)
HUMAN_STATUS = ("no_human_decision", "verified", "rejected", "not_applicable", "value_selected", "disputed",
                "review_required")
GEO_STATUS = ("no_assertions", "assertions_consistent", "assertions_conflicting", "not_established")
DEPLOYMENT_ORIGINS = ("legacy_natural_key", "decision_minted")

RECORDINGS = TableSchema(
    name="recordings",
    purpose="CANDIDATE recording groups: documents that state the same instrument reference in one event, or one "
            "waveform file that names an instrument but no reference (key wf:<waveform_id>). A candidate group is a "
            "grouping key, NOT proof of one physical acquisition: identity_status says what the evidence supports. "
            "Construction rec1 = sha256(rec1|event_id|instrument_id|canonical reference)[:16] (independent of the "
            "deployment, file names and number of documents). A group with several documents also has one "
            "source_candidate row per stating document (rec1s), so a human decision can separate them without "
            "touching the evidence. Identical samples, reused counters, matching values or timestamps never "
            "establish identity; conflicting evidence is reported, never resolved here.",
    grain="1 row per candidate group (+ 1 per stating document of a multi-document group)",
    primary_key=("recording_id",), milestone=4,
    foreign_keys=(ForeignKey(("event_id",), "events", ("event_id",)),
                  ForeignKey(("instrument_id",), "instruments", ("instrument_id",)),
                  ForeignKey(("legacy_deployment_id",), "deployments", ("deployment_id",)),
                  ForeignKey(("parent_recording_id",), "recordings", ("recording_id",))),
    provenance="identity.recordings (rule set id2) over deployment_measurements, waveform_registry, deployments, "
               "field_assertions, source_event_associations.",
    columns=(
        NN("recording_id", "string", pattern=r"rec_[0-9a-f]{16}"),
        NN("construction", "string", allowed=("rec1", "rec1s")),
        NN("record_scope", "string", allowed=RECORD_SCOPES),
        C("parent_recording_id", "string", desc="the candidate group of a source_candidate row"),
        NN("event_id", "string"),
        NN("instrument_id", "string"),
        NN("recording_ref_canonical", "string", desc="instrument reference as printed (NFC, trimmed) or "
                                                      "wf:<waveform_id> when the waveform carries none"),
        NN("ref_kind", "string", allowed=REF_KINDS),
        NN("legacy_deployment_id", "string", desc="the schema-3 deployment (event__instrument) holding the evidence"),
        NN("source_ids_json", "string", desc="sorted documents of this row (stating documents and members)"),
        NN("source_basis_json", "string",
           desc=f"cj1 object source_id -> basis in {SOURCE_BASIS}: only states_* documents establish anything; "
                "content duplicates and amplitude matches are members, never independent corroboration"),
        NN("waveform_ids_json", "string", desc="sorted waveform_registry rows linked to it"),
        NN("measurement_count", "int32", min=0),
        NN("acquisition_times_json", "string",
           desc="sorted distinct instrument_event_datetime values stated by its stating single-reference documents"),
        NN("identity_status", "string", allowed=IDENTITY_STATUS),
        NN("identity_conflicts_json", "string", desc=f"sorted codes from {IDENTITY_CONFLICTS}"),
        NN("event_association_status", "string", allowed=EVENT_ASSOCIATION_STATUS),
        NN("event_association_basis", "string"),
        NN("same_instrument_candidate_groups_in_event", "int32", min=1,
           desc="candidate groups of the same instrument in the same event: a count of groups, NOT of physical "
                "recordings"),
        NN("rule_set", "string"),
    ),
)

RECORDING_EVIDENCE_LINKS = TableSchema(
    name="recording_evidence_links",
    purpose="Which recording each measurement row, waveform, engineering transcription and derived value belongs "
            "to, with how that was established. recording_id is NULL when it is not established; the reason is "
            "explicit. Links that rest on matching compared values are marked (never independent corroboration).",
    grain="1 row per evidence item", primary_key=("link_id",), milestone=4,
    foreign_keys=(ForeignKey(("recording_id",), "recordings", ("recording_id",)),
                  ForeignKey(("event_id",), "events", ("event_id",))),
    provenance="identity.recordings (rule set id2).",
    columns=(
        NN("link_id", "string", pattern=r"rl1_[0-9a-f]{32}"),
        NN("evidence_kind", "string", allowed=EVIDENCE_KINDS),
        NN("evidence_key", "string", desc="measurement key (cj1), waveform_id, or M4C item_id"),
        NN("event_id", "string"),
        C("recording_id", "string", desc="the CANDIDATE GROUP (never a source_candidate row)"),
        C("source_id", "string", desc="the document that carries the evidence (resolves it after a split)"),
        NN("link_status", "string", allowed=LINK_STATUS),
        NN("link_depends_on_compared_values", "bool"),
        NN("link_basis", "string"),
        NN("rule_set", "string"),
    ),
)

RECEIVER_DEPLOYMENTS = TableSchema(
    name="receiver_deployments",
    purpose="Receiver deployment identities: every schema-3 deployment (permanent natural key, kept verbatim) and "
            "every deployment minted by a valid engineering decision (dep1 = sha256(dep1|decision_id|0)[:16], never "
            "re-identified). Geographic evidence is referenced, never filled in; no value is pooled here.",
    grain="1 row per deployment identity", primary_key=("deployment_id",), milestone=4,
    foreign_keys=(ForeignKey(("event_id",), "events", ("event_id",)),
                  ForeignKey(("instrument_id",), "instruments", ("instrument_id",))),
    provenance="identity.recordings (rule set id2) over deployments, field_assertions and the snapshot's decisions.",
    columns=(
        NN("deployment_id", "string"),
        NN("event_id", "string"),
        NN("instrument_id", "string"),
        NN("deployment_origin", "string", allowed=DEPLOYMENT_ORIGINS),
        C("construction", "string", allowed=("dep1",)),
        C("minted_by_decision_id", "string"),
        C("deployment_label", "string", desc="display only"),
        NN("geographic_evidence_status", "string", allowed=GEO_STATUS,
           desc="receiver-position assertions of the deployment: present/consistent/conflicting - never verification"),
        NN("geographic_assertion_ids_json", "string"),
        NN("recordings_with_evidence_claim", "int32", min=0),
        NN("effective_recordings", "int32", min=0),
        NN("rule_set", "string"),
    ),
)

RECORDING_DEPLOYMENT_ASSOCIATIONS = TableSchema(
    name="recording_deployment_associations",
    purpose="Every claim that a recording belongs (or not) to a deployment: the schema-3 association backfilled as "
            "origin legacy_schema3, and every valid engineering decision. Rows are never removed; a correction adds "
            "a claim.",
    grain="1 row per claim", primary_key=("association_id",), milestone=4,
    foreign_keys=(ForeignKey(("recording_id",), "recordings", ("recording_id",)),
                  ForeignKey(("deployment_id",), "receiver_deployments", ("deployment_id",))),
    provenance="identity.recordings (rule set id2).",
    columns=(
        NN("association_id", "string", pattern=r"rda1_[0-9a-f]{32}"),
        NN("recording_id", "string"),
        NN("deployment_id", "string"),
        NN("origin", "string", allowed=ORIGINS),
        NN("claim", "string", allowed=CLAIMS),
        C("decision_id", "string"),
        C("decision_seq", "int64", min=0),
        C("decision_effective_status", "string"),
        NN("rule_set", "string"),
    ),
)

RECORDING_DEPLOYMENT_EFFECTIVE = TableSchema(
    name="recording_deployment_effective",
    purpose="The effective identity and deployment association per recordings row (architecture 3.4). Identity is "
            "resolved first (evidence status, then recording_identity decisions: a decision confirms or separates "
            "documents but cannot override conflicting evidence); the event association decisions upstream then gate "
            "the association; only then a deployment_identity decision or, with no decision and a single established "
            "candidate, the PROVISIONAL automatic_single. A deployment decision never establishes recording "
            "equivalence. An earlier association is never reinstated by a stale or withdrawn decision.",
    grain="1 row per recordings row", primary_key=("recording_id",), milestone=4,
    foreign_keys=(ForeignKey(("recording_id",), "recordings", ("recording_id",)),
                  ForeignKey(("effective_deployment_id",), "receiver_deployments", ("deployment_id",))),
    provenance="identity.recordings (rule set id2) over the snapshot's lifecycle evaluation.",
    columns=(
        NN("recording_id", "string"),
        NN("identity_effective_status", "string", allowed=IDENTITY_EFFECTIVE),
        NN("identity_established", "bool", desc="the row may carry scientific associations (evidence or decision)"),
        NN("identity_human_status", "string", allowed=HUMAN_STATUS,
           desc="recording_identity dimension state of the candidate group"),
        NN("identity_basis_decision_ids_json", "string"),
        NN("identity_history_json", "string", desc="identity decisions in ledger order with their lifecycle status"),
        NN("effective_status", "string", allowed=EFFECTIVE_STATUS),
        C("effective_deployment_id", "string"),
        NN("status_reason", "string", allowed=STATUS_REASONS),
        NN("human_status", "string", allowed=HUMAN_STATUS, desc="deployment_identity dimension state of the row"),
        NN("blocking_decisions_json", "string",
           desc="upstream decisions (event association of the row, its parent group, documents, waveforms, "
                "deployment) that block or clear the association: decision id, target, dimension, status"),
        NN("basis_decision_ids_json", "string"),
        NN("history_json", "string", desc="every claim in order: legacy first, then decisions by ledger seq"),
        NN("rule_set", "string"),
    ),
)

COMPARISON_IDENTITY_APPLICABILITY = TableSchema(
    name="comparison_identity_applicability",
    purpose="Whether the two items of an M4C comparison may be treated as assertions about ONE physical acquisition. "
            "The M4C numerical result is untouched (cm3); this is its current scientific applicability, derived from "
            "the effective recording identity (evidence + decisions): items from one document, or from documents of "
            "one established recording, support a same-acquisition reading; provisional links, unestablished or "
            "conflicting groups and distinct recordings do not.",
    grain="1 row per comparison", primary_key=("comparison_id",), milestone=4,
    foreign_keys=(ForeignKey(("comparison_id",), "comparisons", ("comparison_id",)),),
    provenance="identity.recordings (rule set id2) over comparisons, recording_evidence_links and the effective "
               "identity.",
    columns=(
        NN("comparison_id", "string"),
        NN("event_id", "string"),
        C("item_a_recording_id", "string", desc="effective recordings row of item a (NULL when not established)"),
        C("item_b_recording_id", "string"),
        NN("applicability", "string", allowed=APPLICABILITY),
        NN("same_acquisition_supported", "bool"),
        NN("reason", "string"),
        NN("decisions_on_unsupported_json", "string",
           desc="active verify/select_value decisions on this comparison that rest on a same-acquisition reading "
                "the identity does not support (the decisions are kept; the reading is not)"),
        NN("rule_set", "string"),
    ),
)

M4D_TABLES = (RECORDINGS, RECORDING_EVIDENCE_LINKS, RECEIVER_DEPLOYMENTS, RECORDING_DEPLOYMENT_ASSOCIATIONS,
              RECORDING_DEPLOYMENT_EFFECTIVE, COMPARISON_IDENTITY_APPLICABILITY)
M4D_TABLE_NAMES = tuple(t.name for t in M4D_TABLES)
EVIDENCE_TABLE_NAMES = ("recordings", "recording_evidence_links")

M4D_PROVENANCE = {
    "known": ["table set", "columns", "types", "nullability", "allowed values", "patterns", "ranges", "primary keys",
              "foreign keys"],
    "method": "code",
    "notes": "DEVELOPMENT schema of M4D (not a production release) = 4.dev-m4c.2 unchanged + recordings, "
             "recording_evidence_links, receiver_deployments, recording_deployment_associations, "
             "recording_deployment_effective, comparison_identity_applicability (identity rule set id2; supersedes "
             "4.dev-m4d.1). Used only in isolated development databases "
             "(abc_pipeline.devstore). Snapshot id algorithm sid-dev1 covers the governance manifest.",
    "source": "abc_pipeline/schemas.py + abc_pipeline/governance/tables.py + abc_pipeline/measurement/tables.py "
              "(all unchanged) + abc_pipeline/identity/tables.py",
    "unknown": [],
}


def definition_m4d() -> dict:
    """The definition frozen as ``schema_history/dev/4.dev-m4d.2.json`` (regenerated from code; tested byte-exact)."""
    from .. import store
    from ..governance.tables import DEV_SCHEMA_ID as M4B, GOVERNANCE_TABLES
    from ..measurement.tables import M4C_DEV_SCHEMA_ID as M4C, M4C_TABLES
    from ..schema_history import freeze
    from ..schemas import TABLES
    intro = {**store.TABLE_INTRODUCED_IN, **{t.name: M4B for t in GOVERNANCE_TABLES},
             **{t.name: M4C for t in M4C_TABLES}, **{t.name: M4D_DEV_SCHEMA_ID for t in M4D_TABLES}}
    return freeze.definition_from_schemas(M4D_DEV_SCHEMA_ID, "development",
                                          list(TABLES.values()) + list(GOVERNANCE_TABLES) + list(M4C_TABLES)
                                          + list(M4D_TABLES), intro, M4D_PROVENANCE, "sid-dev1")
