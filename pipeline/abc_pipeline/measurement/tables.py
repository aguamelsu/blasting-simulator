"""Tables added by the development schema ``4.dev-m4c.2`` (frozen in schema_history/dev/4.dev-m4c.2.json).

``4.dev-m4c.1`` (rule set cm1) was the first M4C review candidate. It stays frozen, unchanged, but is superseded: its
vocabularies did not distinguish provisional recording references from verified identities and it had no status for a
derived precision bound (review corrections C01-C04). It was never published to a persistent database.

They are derived, deterministic results of the unchanged schema-3 tables (``measurement.compare.build``). They never
replace or alter the original evidence: ``deployment_measurements``, ``field_assertions`` and the Milestone-2
``measurement_reconciliation`` stay exactly as ingested and every row here references them by key.
"""

from __future__ import annotations

from ..schemas import C, NN, TableSchema

M4C_DEV_SCHEMA_ID = "4.dev-m4c.2"
SUPERSEDED_M4C_SCHEMA_IDS = ("4.dev-m4c.1",)

ITEM_KINDS = ("measurement", "assertion", "derived")
EVIDENCE_ROLES = ("instrument_report", "waveform_derivation", "derived_from_instrument_report",
                  "engineering_transcription")
# provisional_reference: deployment_id + recording_ref (legacy, provisional). No M4C status means a verified physical
# recording identity (that is M4D) or research eligibility (M4E).
ACQUISITION_STATUS = ("provisional_reference", "recording_unidentified", "recording_unresolved", "deployment_unresolved")
ASSOCIATION_STATUS = ("provisional_recording_reference", "provisional_amplitude_match", "unresolved")
QUANTITY_STATUS = ("defined_by_source_label", "defined_by_method", "derived_by_rule", "undocumented")
PRECISION_STATUS = ("printed_text", "computed_from_samples", "stored_number_display_format_unknown", "not_numeric",
                    "printed_text_inconsistent", "printed_text_unavailable", "derived_precision_bound")
UNIT_STATUS = ("documented", "absent", "unrecognised", "dimension_mismatch")
RELATIONSHIPS = ("same_acquisition_derived", "same_acquisition_repeated_report", "transcription_of_report",
                 "repeated_transcription", "unresolved")
OUTCOMES = ("consistent", "inconsistent", "incompatible_quantities", "quantity_definition_unresolved",
            "incompatible_units", "unit_unresolved", "insufficient_association", "missing_numerical_evidence",
            "unresolved")
AUTOMATED = ("automated_consistent", "automated_inconsistent", "not_assessed")
RELATIVE_STATUS = ("computed", "no_reference_established", "reference_indistinguishable_from_zero", "not_applicable")
UNCERTAINTY_STATUS = ("not_performed_uncertainty_undocumented", "not_performed_dependence_undocumented", "performed")

MEASUREMENT_CHARACTERISTICS = TableSchema(
    name="measurement_characteristics",
    purpose="One row per measurement item (instrument-reported or waveform-derived measurement, engineering-document "
            "transcription of a measured value, or a value derived from reported values by a named rule): its physical "
            "quantity, printed precision, documented unit and canonical value, acquisition and evidence role. "
            "Instrument resolution and physical uncertainty are NULL unless documented; a comparison tolerance is "
            "never stored here.",
    grain="1 row per measurement item", primary_key=("item_id",), milestone=4,
    provenance="measurement.compare.build over deployment_measurements, field_assertions, waveform_registry, "
               "deployments (cm2).",
    columns=(
        NN("item_id", "string", pattern=r"mi1_[0-9a-f]{32}", desc="sha256(kind|key)[:32]"),
        NN("item_kind", "string", allowed=ITEM_KINDS),
        C("measurement_key", "string", desc="deployment_measurements key (cj1 array) for kind measurement"),
        C("assertion_id", "string", desc="field_assertions row that holds the printed text"),
        C("derived_from_json", "string", desc="item ids a derived value was computed from (kind derived)"),
        NN("event_id", "string"),
        C("deployment_id", "string"),
        C("recording_ref", "string"),
        C("source_id", "string"),
        C("waveform_id", "string"),
        NN("evidence_role", "string", allowed=EVIDENCE_ROLES),
        C("acquisition_key", "string",
          desc="cj1 [deployment_id, recording_ref]: a PROVISIONAL recording reference, not a verified identity"),
        NN("acquisition_status", "string", allowed=ACQUISITION_STATUS),
        NN("acquisition_basis", "string", desc="how the acquisition was (or could not be) identified"),
        NN("quantity_id", "string"),
        NN("quantity_status", "string", allowed=QUANTITY_STATUS),
        NN("quantity_family", "string"),
        NN("sensor_class", "string", allowed=("geophone", "microphone")),
        C("channel_native", "string"),
        C("quantity_qualifier_text", "string", desc="descriptive text printed with the value; not interpreted"),
        C("value_text", "string", desc="numeric token exactly as printed (decimal text); NULL for derived items"),
        C("printed_exponent", "int32", desc="printed resolution = 10**printed_exponent (original unit)"),
        NN("precision_status", "string", allowed=PRECISION_STATUS),
        C("value_original_f64", "float64", desc="numeric value as held by the source table (original unit)"),
        C("unit_original", "string"),
        NN("unit_status", "string", allowed=UNIT_STATUS),
        C("canonical_unit", "string"),
        C("conversion_rule", "string", desc="documented exact factor applied (num/den) or the reason none was"),
        C("value_canonical_text", "string", desc="exact decimal value in the canonical unit"),
        C("value_canonical", "float64"),
        C("printed_resolution_canonical_text", "string",
          desc="printed resolution converted with the same factor; for a derived item (precision_status "
               "derived_precision_bound) the derived numerical precision bound max(u_i) of its components - never an "
               "instrument resolution or a physical uncertainty"),
        C("instrument_resolution_value", "float64", desc="NULL unless documented (never estimated)"),
        C("instrument_resolution_unit", "string"),
        C("instrument_resolution_basis_ref", "string"),
        C("uncertainty_value", "float64", desc="physical measurement uncertainty; NULL unless documented"),
        C("uncertainty_unit", "string"),
        C("uncertainty_kind", "string", allowed=("standard", "expanded")),
        C("uncertainty_coverage_factor", "float64"),
        C("uncertainty_basis_ref", "string"),
        NN("method_set", "string"),
    ),
)

COMPARISON_METHODS = TableSchema(
    name="comparison_methods",
    purpose="Exact definition of every comparison rule and of the rule set a snapshot was computed with.",
    grain="1 row per method (and 1 row for the method set)", primary_key=("method_id",), milestone=4,
    provenance="measurement.compare (code), rule set cm2.",
    columns=(
        NN("method_id", "string"), NN("method_version", "string"), NN("method_set", "string"),
        NN("method_kind", "string", allowed=("method_set", "comparison", "diagnostic")),
        NN("definition_json", "string", desc="canonical (cj1) definition"),
        NN("definition_sha256", "string", pattern=r"[0-9a-f]{64}"),
        NN("description", "string"),
    ),
)

COMPARISONS = TableSchema(
    name="comparisons",
    purpose="Deterministic comparison of two measurement items. Original values are referenced, never altered; a "
            "discrepancy stays recorded whatever a human later decides. Numerical consistency never implies "
            "physical validity, independent verification, a correct event association or research eligibility; "
            "every association here is provisional (no verified physical recording identity exists before M4D).",
    grain="1 row per (method, item a, item b)", primary_key=("comparison_id",), milestone=4,
    provenance="measurement.compare.build (cm2); Milestone-2 rows adopted from measurement_reconciliation.",
    columns=(
        NN("comparison_id", "string", pattern=r"cmp1_[0-9a-f]{32}"),
        NN("event_id", "string"),
        NN("item_a_id", "string"), NN("item_b_id", "string"),
        NN("relationship", "string", allowed=RELATIONSHIPS),
        NN("association_status", "string", allowed=ASSOCIATION_STATUS),
        NN("association_basis", "string"),
        NN("association_depends_on_compared_values", "bool",
           desc="the association itself was established by matching these values (agreement is then circular)"),
        NN("quantity_a", "string"), NN("quantity_b", "string"),
        C("canonical_unit", "string"),
        NN("method_id", "string"), NN("method_version", "string"),
        C("value_a_text", "string"), C("value_b_text", "string", desc="exact canonical decimal values compared"),
        C("value_a", "float64"), C("value_b", "float64"),
        NN("difference_definition", "string", desc="sign convention: value_a - value_b, with the roles of a and b"),
        C("signed_difference", "float64"), C("absolute_difference", "float64"),
        C("relative_difference", "float64", desc="(a - b) / b, only when b is the established original"),
        NN("relative_difference_status", "string", allowed=RELATIVE_STATUS),
        C("tolerance_kind", "string", allowed=("printed_precision_sum", "m2_reconciliation")),
        C("tolerance_value", "float64", desc="numerical comparison tolerance - NOT a measurement uncertainty"),
        C("tolerance_basis", "string"),
        NN("outcome", "string", allowed=OUTCOMES),
        NN("reason_codes_json", "string"),
        NN("automated_status", "string", allowed=AUTOMATED),
        C("rounding_check_json", "string",
          desc="hypothetical rounding conventions (labelled assumptions); marked not applicable for derived items"),
        C("numerical_coincidence_json", "string",
          desc="for quantity_definition_unresolved only: numbers coincide or not - never an equivalence conclusion"),
        NN("uncertainty_comparison_status", "string", allowed=UNCERTAINTY_STATUS),
        C("source_reconciliation_key", "string", desc="measurement_reconciliation key of an adopted M2 row"),
        NN("requires_review", "bool"),
    ),
)

M4C_TABLES = (MEASUREMENT_CHARACTERISTICS, COMPARISON_METHODS, COMPARISONS)
M4C_TABLE_NAMES = tuple(t.name for t in M4C_TABLES)

M4C_PROVENANCE = {
    "known": ["table set", "columns", "types", "nullability", "allowed values", "patterns", "ranges", "primary keys",
              "foreign keys"],
    "method": "code",
    "notes": "DEVELOPMENT schema of M4C (not a production release) = 4.dev-m4b.1 unchanged + measurement_characteristics, "
             "comparison_methods, comparisons (derived from the schema-3 tables by measurement.compare, method set "
             "cm2). Supersedes the review candidate 4.dev-m4c.1. Used only in isolated development databases (abc_pipeline.devstore). Snapshot id algorithm "
             "sid-dev1 covers the governance manifest.",
    "source": "abc_pipeline/schemas.py (schema 3 tables, unchanged) + abc_pipeline/governance/tables.py (unchanged) + "
              "abc_pipeline/measurement/tables.py",
    "unknown": [],
}


def definition_m4c() -> dict:
    """The definition frozen as ``schema_history/dev/4.dev-m4c.2.json`` (regenerated from code; tested byte-exact)."""
    from .. import store
    from ..governance.tables import DEV_SCHEMA_ID as M4B, GOVERNANCE_TABLES
    from ..schema_history import freeze
    from ..schemas import TABLES
    intro = {**store.TABLE_INTRODUCED_IN, **{t.name: M4B for t in GOVERNANCE_TABLES},
             **{t.name: M4C_DEV_SCHEMA_ID for t in M4C_TABLES}}
    return freeze.definition_from_schemas(M4C_DEV_SCHEMA_ID, "development",
                                          list(TABLES.values()) + list(GOVERNANCE_TABLES) + list(M4C_TABLES),
                                          intro, M4C_PROVENANCE, "sid-dev1")
