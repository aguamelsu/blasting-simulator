"""Tables added by the development schema ``4.dev-m4e.1`` (frozen in schema_history/dev/4.dev-m4e.1.json).

``4.dev-m4e.1`` = ``4.dev-m4d.2`` unchanged + 5 tables:

* two EVIDENCE INPUT tables for externally supplied predictions (``predictions``, ``prediction_pairings``). No
  ingestion path writes them yet (M6/M7): they are empty in every production-derived snapshot and exist so that the
  benchmarking eligibility interface can be defined and tested; a prediction is never a measurement;
* three DERIVED tables: ``eligibility_rule_sets`` (the exact rule definitions applied), ``eligibility_results`` (one
  row per rule and observation) and ``eligibility_reasons`` (one row per reason of a result). Results are computed
  from the schema-3 tables, the M4C and M4D tables and the lifecycle evaluation of the snapshot's own governance
  lines; nothing here is editable and nothing replaces original evidence.
"""

from __future__ import annotations

from ..schemas import C, NN, ForeignKey, TableSchema

M4E_DEV_SCHEMA_ID = "4.dev-m4e.1"
RULE_SET = "er1"

PREDICTION_ORIGINS = ("supplier_independent", "internal_model")
INDEPENDENCE_STATUS = ("documented_independent", "not_documented", "derived_from_measurement")
PAIRING_BASIS = ("named_in_prediction_document", "assigned_by_note", "location_description_only")
RULE_KINDS = ("rule_set", "population", "purpose")
APPROVAL_STATUS = ("development_unapproved",)
STATUSES = ("eligible", "ineligible", "unresolved", "not_applicable")
# Reason roles: exclusion -> ineligible; missing_evidence / conflicting_evidence -> unresolved; the others never
# change the status (inclusion: why it qualifies; limitation: a caveat that stays attached to an eligible result).
REASON_ROLES = ("inclusion", "exclusion", "missing_evidence", "conflicting_evidence", "limitation", "not_applicable")
# Evidence states (never collapsed into one another): what actually supports a requirement.
EVIDENCE_STATES = ("documented_source_assertion", "automatically_extracted", "numerical_compatibility",
                   "provisional_association", "metadata_corroboration", "human_verified", "human_rejected",
                   "conflicting_evidence", "stale_verification", "review_required", "missing", "not_applicable")
LEVELS = ("-", "A", "R", "H")          # not required / documented-or-automatic / resolved / human verified
TARGET_KINDS = ("source_document", "measurement_item", "recording", "receiver_deployment", "waveform", "prediction")

PREDICTIONS = TableSchema(
    name="predictions",
    purpose="Externally supplied (or internal) predictions of a vibration quantity, as documented. A prediction is a "
            "benchmark, NEVER an empirical measurement and never ground truth. EVIDENCE INPUT: empty until a later "
            "milestone ingests prediction documents; nothing here is derived from measurements.",
    grain="1 row per documented prediction", primary_key=("prediction_id",), milestone=4,
    foreign_keys=(ForeignKey(("source_id",), "source_registry", ("source_id",)),
                  ForeignKey(("event_id",), "events", ("event_id",))),
    provenance="Prediction documents (not yet ingested); synthetic rows in tests.",
    columns=(
        NN("prediction_id", "string"),
        NN("prediction_origin", "string", allowed=PREDICTION_ORIGINS),
        C("provider_label", "string", desc="who supplied it, as documented (display only)"),
        NN("independence_status", "string", allowed=INDEPENDENCE_STATUS,
           desc="whether the document establishes that the prediction was made independently of the measurement"),
        NN("source_id", "string"), NN("event_id", "string"), C("locator", "string"),
        C("quantity_id", "string", desc="vocabulary quantity (e.g. max_component_ppv) when the document defines it; "
                                         "NULL when the definition is not documented"),
        C("value_text", "string", desc="value as printed"), C("value_original_f64", "float64"),
        C("unit_original", "string"),
        C("target_description", "string", desc="receiver description as printed; never used to pair by itself"),
    ),
)

PREDICTION_PAIRINGS = TableSchema(
    name="prediction_pairings",
    purpose="Documented claim that a prediction was made for one event-receiver deployment. The basis says how the "
            "pairing is documented; numerical similarity between a prediction and a measurement is never a basis. "
            "EVIDENCE INPUT (empty until a later milestone); an engineering decision (prediction_pairing, target "
            "kind prediction_pair, fp4) verifies or rejects it.",
    grain="1 row per (prediction, deployment) claim", primary_key=("pairing_id",), milestone=4,
    foreign_keys=(ForeignKey(("prediction_id",), "predictions", ("prediction_id",)),
                  ForeignKey(("deployment_id",), "deployments", ("deployment_id",)),
                  ForeignKey(("source_id",), "source_registry", ("source_id",))),
    provenance="Prediction documents (not yet ingested); synthetic rows in tests.",
    columns=(
        NN("pairing_id", "string"), NN("prediction_id", "string"), NN("deployment_id", "string"),
        NN("pairing_basis", "string", allowed=PAIRING_BASIS), C("source_id", "string"), C("locator", "string"),
    ),
)

ELIGIBILITY_RULE_SETS = TableSchema(
    name="eligibility_rule_sets",
    purpose="The exact eligibility rule set and each rule definition (purpose, profile, grain, required evidence "
            "levels, handling of missing values and repeated observations, known limitations) that produced the "
            "results of the snapshot. Rules are DEVELOPMENT definitions awaiting scientific approval; a change is a "
            "new rule set, never an edit.",
    grain="1 row per rule (+ 1 for the rule set)", primary_key=("rule_id",), milestone=4,
    provenance="eligibility.rules (code), rule set er1.",
    columns=(
        NN("rule_id", "string"), NN("rule_set", "string"), NN("rule_kind", "string", allowed=RULE_KINDS),
        C("purpose", "string"), C("profile", "string"), C("grain", "string", allowed=TARGET_KINDS),
        NN("approval_status", "string", allowed=APPROVAL_STATUS),
        NN("definition_json", "string", desc="canonical (cj1) definition"),
        NN("definition_sha256", "string", pattern=r"[0-9a-f]{64}"), NN("description", "string"),
    ),
)

ELIGIBILITY_RESULTS = TableSchema(
    name="eligibility_results",
    purpose="Eligibility of one observation for one purpose (or the membership of one analytical population). "
            "Excluded and unresolved observations are listed; nothing is discarded. The status follows only from the "
            "rule and the evidence: exclusion reasons -> ineligible, missing or conflicting evidence -> unresolved, "
            "otherwise eligible; limitations stay attached. Counts of different grains (target_kind) are not "
            "interchangeable and several documentary assertions are never counted as several physical observations.",
    grain="1 row per (rule, observation)", primary_key=("result_id",), milestone=4,
    foreign_keys=(ForeignKey(("rule_id",), "eligibility_rule_sets", ("rule_id",)),),
    provenance="eligibility.evaluate over the schema-3, M4C, M4D tables and the snapshot's lifecycle evaluation.",
    columns=(
        NN("result_id", "string", pattern=r"er1_[0-9a-f]{32}"), NN("rule_id", "string"), NN("purpose", "string"),
        NN("profile", "string"), NN("rule_kind", "string", allowed=("population", "purpose")),
        NN("target_kind", "string", allowed=TARGET_KINDS, desc="the analytical grain of this observation"),
        NN("target_key", "string"), C("event_id", "string"),
        NN("status", "string", allowed=STATUSES), NN("reason_codes_json", "string"),
        C("physical_observation_key", "string",
          desc="the effective recording row this documentary result belongs to (never counted twice)"),
        NN("n_candidates", "int32", min=0, desc="candidate observations under this target (e.g. recordings of a "
                                                  "deployment)"),
        NN("characteristics_json", "string", desc="measurement characteristics used (item ids, quantity, unit)"),
        NN("identity_json", "string", desc="effective recordings, deployment association and link statuses used"),
        NN("decisions_json", "string", desc="governance states and decision ids applied"),
        NN("inputs_sha256", "string", pattern=r"[0-9a-f]{64}",
           desc="hash of the rule definition and every input fact of this result (reproducibility)"),
        NN("rule_set", "string"),
    ),
)

ELIGIBILITY_REASONS = TableSchema(
    name="eligibility_reasons",
    purpose="Machine-readable reasons of every result: inclusion, exclusion, missing or conflicting evidence, "
            "limitations. Reasons of one result may overlap; reason counts are not mutually exclusive.",
    grain="1 row per (result, reason)", primary_key=("reason_id",), milestone=4,
    foreign_keys=(ForeignKey(("result_id",), "eligibility_results", ("result_id",)),),
    provenance="eligibility.evaluate.",
    columns=(
        NN("reason_id", "string", pattern=r"erz_[0-9a-f]{32}"), NN("result_id", "string"), NN("rule_id", "string"),
        NN("reason_code", "string"), NN("reason_role", "string", allowed=REASON_ROLES), C("dimension", "string"),
        C("required_level", "string", allowed=LEVELS), C("actual_state", "string", allowed=EVIDENCE_STATES),
        NN("detail", "string"), NN("decision_ids_json", "string"),
    ),
)

INPUT_TABLES = (PREDICTIONS, PREDICTION_PAIRINGS)
DERIVED_TABLES = (ELIGIBILITY_RULE_SETS, ELIGIBILITY_RESULTS, ELIGIBILITY_REASONS)
M4E_TABLES = INPUT_TABLES + DERIVED_TABLES
M4E_TABLE_NAMES = tuple(t.name for t in M4E_TABLES)
INPUT_TABLE_NAMES = tuple(t.name for t in INPUT_TABLES)
DERIVED_TABLE_NAMES = tuple(t.name for t in DERIVED_TABLES)

M4E_PROVENANCE = {
    "known": ["table set", "columns", "types", "nullability", "allowed values", "patterns", "ranges", "primary keys",
              "foreign keys"],
    "method": "code",
    "notes": "DEVELOPMENT schema of M4E (not a production release) = 4.dev-m4d.2 unchanged + predictions, "
             "prediction_pairings (evidence inputs, empty until prediction documents are ingested) + "
             "eligibility_rule_sets, eligibility_results, eligibility_reasons (rule set er1, derived). Used only in "
             "isolated development databases (abc_pipeline.devstore). Snapshot id algorithm sid-dev1 covers the "
             "governance manifest.",
    "source": "abc_pipeline/schemas.py + governance/tables.py + measurement/tables.py + identity/tables.py (all "
              "unchanged) + abc_pipeline/eligibility/tables.py",
    "unknown": [],
}


def definition_m4e() -> dict:
    """The definition frozen as ``schema_history/dev/4.dev-m4e.1.json`` (regenerated from code; tested byte-exact)."""
    from .. import store
    from ..governance.tables import DEV_SCHEMA_ID as M4B, GOVERNANCE_TABLES
    from ..identity.tables import M4D_DEV_SCHEMA_ID as M4D, M4D_TABLES
    from ..measurement.tables import M4C_DEV_SCHEMA_ID as M4C, M4C_TABLES
    from ..schema_history import freeze
    from ..schemas import TABLES
    intro = {**store.TABLE_INTRODUCED_IN, **{t.name: M4B for t in GOVERNANCE_TABLES},
             **{t.name: M4C for t in M4C_TABLES}, **{t.name: M4D for t in M4D_TABLES},
             **{t.name: M4E_DEV_SCHEMA_ID for t in M4E_TABLES}}
    return freeze.definition_from_schemas(M4E_DEV_SCHEMA_ID, "development",
                                          list(TABLES.values()) + list(GOVERNANCE_TABLES) + list(M4C_TABLES)
                                          + list(M4D_TABLES) + list(M4E_TABLES), intro, M4E_PROVENANCE, "sid-dev1")
