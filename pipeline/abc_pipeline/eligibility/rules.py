"""Eligibility rule set ``er1`` (M4E): explicit, versioned, DEVELOPMENT definitions awaiting scientific approval.

There is no universal eligibility flag. Every rule names one purpose (and profile), the analytical grain of its
observations, the evidence level each dimension must reach, and how missing values and repeated observations are
treated. The evaluator reads the levels from here, so a changed level is a changed definition (hashed into every
result); a threshold is never edited in place - a new rule set is created.

Levels: ``-`` not required; ``A`` documented by the source or automatically established is enough (a human rejection,
dispute or stale/review-required decision still blocks); ``R`` resolved (not unresolved, disputed, rejected or under
review); ``H`` an active human verification is required. Automatic extraction and numerical agreement are never
presented as human verification.

Nothing here is a statistical sample-size threshold, a physical validity threshold, a prediction-error threshold, a
safety limit, a measurement uncertainty or a rule for choosing among repeated recordings.
"""

from __future__ import annotations

from typing import Any

from ..governance import canonical
from .tables import RULE_SET

APPROVAL = "development_unapproved"

REASONS: dict[str, str] = {
    # populations / generic
    "source_registered": "the document is registered evidence", "source_included_in_inventory": "included in the source inventory",
    "no_numerical_value": "the item holds no numerical value", "numerical_value_present": "the item holds a numerical value",
    "not_vibration_velocity_quantity": "not a vibration-velocity quantity (outside this purpose)",
    "derived_value_not_an_independent_assertion": "a value derived by rule from components; it is not a separate documentary assertion",
    # document inventory limitations
    "no_numerical_measurement_in_document": "no numerical measurement was extracted from the document",
    "unit_absent_or_unrecognised_in_document": "a measured value of the document has no documented or recognised unit",
    "quantity_undocumented_in_document": "a measured value of the document has no documented quantity definition",
    "event_association_not_corroborated": "the document's event association is only the user-assigned folder",
    "event_association_conflicting_in_document": "the document's event association is conflicting",
    "recording_not_identified_in_document": "a value of the document does not identify its recording",
    "document_not_parsed": "the document was not parsed successfully",
    # quantity
    "quantity_defined": "the physical quantity is defined by the source or by a documented rule",
    "quantity_definition_undocumented": "the physical quantity definition is not documented",
    "peak_vector_sum_is_not_maximum_component": "only a peak vector sum is available; it is not a maximum component PPV",
    "peak_vector_sum_not_used": "a peak vector sum exists and was not used as a maximum component PPV",
    "component_set_incomplete_or_ambiguous": "the component PPV set is incomplete, ambiguous or not independently documented",
    "no_empirical_vibration_measurement": "no empirical vibration measurement of the required quantity exists",
    # units
    "unit_established": "the unit is documented", "unit_absent": "no unit is documented with the value",
    "unit_unrecognised": "the documented unit has no known rule", "unit_dimension_mismatch": "the unit does not match the quantity",
    "unit_not_established": "the unit is not established", "unit_human_verified": "the unit was verified by a human",
    "unit_not_human_verified": "a human verification of the unit is required and absent",
    "unit_rejected": "the unit was rejected by a human", "unit_disputed": "unit decisions conflict",
    "unit_verification_stale": "the unit verification no longer matches the evidence",
    "unit_review_required": "the unit decision requires review", "unit_marked_not_applicable": "the unit was marked not applicable",
    # physical validity
    "physical_validity_human_verified": "the physical validity was verified by a human",
    "physical_validity_not_human_verified": "a human verification of the physical validity is required and absent",
    "physical_validity_rejected": "the physical validity was rejected by a human",
    "physical_validity_disputed": "physical-validity decisions conflict",
    "physical_validity_verification_stale": "the physical-validity verification no longer matches the evidence",
    "physical_validity_review_required": "the physical-validity decision requires review",
    "physical_validity_marked_not_applicable": "the physical validity was marked not applicable",
    # event association
    "event_association_established": "the event association is corroborated by the documents' content",
    "event_association_human_verified": "the event association was verified by a human",
    "event_association_not_human_verified": "a human verification of the event association is required and absent",
    "event_association_not_established": "the event association is only the user-assigned folder or is not corroborated",
    "event_association_rejected": "the event association was rejected by a human",
    "event_association_disputed": "event-association decisions conflict",
    "event_association_verification_stale": "the event-association verification no longer matches the evidence",
    "event_association_review_required": "the event-association decision requires review",
    "event_association_marked_not_applicable": "the event association was marked not applicable",
    "event_association_conflicting": "the event association is conflicting",
    # identity
    "recording_identity_established": "the recording identity is established",
    "recording_identity_unestablished": "the candidate recording group's identity is not established",
    "recording_identity_conflicting": "the evidence for the recording identity conflicts",
    "identity_metadata_corroboration_only": "identity rests on agreeing acquisition metadata, not on human verification",
    "recording_not_identified": "the item does not identify a recording",
    "recording_link_provisional": "the item's recording link is provisional (single-reference transcription or amplitude match)",
    "repeated_documentary_assertions_of_candidate_group": "several documents state this candidate group: assertions are not observations",
    "waveform_content_identity_is_not_physical_equivalence": "identical waveform content in other documents is not proof of one acquisition",
    # deployment association
    "deployment_association_human_verified": "the receiver-deployment association was verified by a human",
    "deployment_association_gated_by_event_or_identity": "The recording-to-deployment association is not in effect because the event association or the recording identity (see their own reasons) is not established, rejected or in dispute.",
    "deployment_association_provisional": "the receiver-deployment association is the provisional single-recording rule",
    "deployment_association_not_human_verified": "a human verification of the deployment association is required and absent",
    "deployment_association_ambiguous_multiple_recordings": "several recordings of the instrument in the event are unresolved",
    "deployment_association_rejected": "the deployment association was rejected by a human",
    "deployment_association_disputed": "deployment-association decisions conflict",
    "deployment_association_review_required": "the deployment-association decision requires review",
    "deployment_selection_invalid": "the selected deployment is invalid for this recording",
    "deployment_association_marked_not_applicable": "the deployment association was marked not applicable",
    "no_recording_for_deployment": "no recording of the deployment is in effect",
    "repeated_recordings_no_selection_rule": "several established recordings of one deployment and no approved selection rule",
    "additional_unresolved_recordings_in_deployment": "other recordings of the deployment are unresolved; the observation is not unique",
    # repeated assertions / numerical
    "repeated_assertions_reconciled": "several documents of one established recording agree (numerical agreement only)",
    "repeated_assertions_unreconciled": "several documents state this recording and their agreement is not established",
    "repeated_assertions_disagree": "several documents of this recording state different values",
    "numerical_agreement_supported": "numerical agreement supported by the current identity (not human verification)",
    "numerical_agreement_not_supported_by_identity": "numerical agreement exists but current identity does not support a same-acquisition reading",
    "numerical_discrepancy_open": "a numerical discrepancy has no disposition",
    "numerical_verification_unsupported_by_identity": "a numerical verification rests on a same-acquisition reading the identity does not support",
    # distance
    "distance_documented": "a distance with an established unit is documented for this deployment",
    "distance_not_documented": "no distance is documented for this deployment",
    "distance_unit_not_established": "the documented distance has no established unit",
    "distance_assertions_conflicting": "documented distances of one definition conflict",
    "distance_association_unresolved": "a distance exists only at event level, not for this deployment",
    "geographic_human_verified": "the geographic evidence was verified by a human",
    "geographic_rejected": "the geographic evidence was rejected by a human",
    "geographic_disputed": "geographic decisions conflict",
    "geographic_verification_stale": "the geographic verification no longer matches the evidence",
    "geographic_review_required": "the geographic decision requires review",
    "primary_ppv_ineligible": "not eligible for primary event-receiver PPV research",
    "primary_ppv_unresolved": "primary event-receiver PPV eligibility is unresolved",
    "primary_ppv_eligible": "eligible for primary event-receiver PPV research",
    # waveform
    "waveform_content_available": "waveform samples are stored", "waveform_content_unavailable": "no waveform content",
    "channel_definitions_missing": "channel definitions are missing", "channel_definitions_documented": "channels are named",
    "waveform_sample_count_mismatch": "the stored sample count differs from the documented expectation",
    "sampling_rate_unknown": "the sampling rate is not established", "sampling_rate_established": "the sampling rate is documented",
    "amplitude_unit_unknown": "the amplitude unit of a channel is not established",
    "amplitude_units_established": "every channel amplitude unit is documented",
    "waveform_not_associated_with_a_deployment": "the waveform is not associated with a receiver deployment",
    "waveform_association_circular_amplitude_match": "the waveform was tied to a report only by matching amplitudes",
    "waveform_recording_identity_unestablished": "the waveform's candidate group has no established identity",
    # benchmarking
    "prediction_independent_supplier": "an independently supplied prediction",
    "internal_prediction_not_supplier_benchmark": "an internal prediction is not an independent supplier benchmark",
    "independence_not_documented": "the independence of the prediction from the measurement is not documented",
    "prediction_derived_from_measurement": "the prediction was derived from a measurement",
    "prediction_quantity_undocumented": "the predicted quantity is not defined",
    "prediction_quantity_incompatible": "the predicted quantity is not the measured maximum component PPV",
    "prediction_unit_not_established": "the unit of the predicted value is not established",
    "prediction_value_missing": "the prediction states no numerical value",
    "no_measured_counterpart": "no measured counterpart is paired with the prediction",
    "ambiguous_pairing": "the prediction is paired with several deployments",
    "duplicate_predictions_for_deployment": "several predictions of one provider, quantity and deployment",
    "pairing_documented": "the pairing is named in the prediction document",
    "pairing_provisional": "the pairing is only a note or a location description",
    "pairing_human_verified": "the pairing was verified by a human", "pairing_rejected": "the pairing was rejected by a human",
    "pairing_disputed": "pairing decisions conflict", "pairing_verification_stale": "the pairing verification no longer matches the evidence",
    "pairing_review_required": "the pairing decision requires review",
    "pairing_marked_not_applicable": "the pairing was marked not applicable",
    "geographic_marked_not_applicable": "the geographic evidence was marked not applicable",
    "no_qualifying_numerical_item": "no qualifying, non-provisional documented numerical item",
    "pairing_event_mismatch": "the prediction's event differs from the paired deployment's event",
    "measured_counterpart_ineligible": "the measured counterpart is not eligible for primary PPV research",
    "measured_counterpart_unresolved": "the measured counterpart's eligibility is unresolved",
    "no_supplier_prediction_for_deployment": "no independent supplier prediction is paired with this deployment",
}

# gate reasons that are reachable only through some purposes' levels; defined so no level change can produce an undefined code
REASONS.update({
    "physical_validity_established": "the physical validity is established without a human decision",
    "physical_validity_not_established": "the physical validity is not established",
    "geographic_established": "the geographic evidence is documented",
    "geographic_not_established": "the geographic evidence is not established",
    "pairing_established": "the pairing is established by the documents",
    "pairing_not_established": "the pairing is not established",
    "no_established_recording_in_deployment": "no recording is in effect with an established identity and association for this deployment (it may be unresolved, rejected or reassigned elsewhere)",
    "physical_validity_partially_verified": "only some contributing components have an active physical-validity verification and no deployment-level verification covers the set",
    "multiple_distinct_numerical_values": "the recording's assertions give several distinct canonical values; no value is chosen, averaged or ranked",
    "pairing_claims_conflicting": "several claims for this prediction and deployment carry incompatible decisions",
    "prediction_value_malformed": "the predicted value is not a finite number",
    "prediction_value_negative": "a maximum component PPV cannot be negative",
    "prediction_value_inconsistent": "the textual and numerical forms of the predicted value (or its embedded unit) disagree",
    "distance_representations_inconsistent": "the original and standardised representations of one distance assertion give different values",
    "distance_value_invalid": "a documented distance is malformed, non-finite or negative and is not used",
    "distance_definitions_differ": "distinct distance definitions give different values; an analysis must choose one explicitly",
    "distance_definitions_not_proven_equivalent": "several distance definitions give the same value but are not proven to define the same distance",
    "distance_consolidated_value_not_independent": "the consolidated deployment distance is not independent evidence for the assertions",
    "distance_placeholder_ignored": "a zero instrument GPS distance looks like an unset field and is not used as a distance",
    "geographic_not_human_verified": "the geographic evidence is not verified by a human",
    "pairing_not_human_verified": "the pairing is not verified by a human",
})

# ----------------------------------------------------------------------------------------------------------------
LEVELS_NONE: dict[str, str] = {}
RULES: dict[str, dict[str, Any]] = {}


def _rule(rule_id: str, kind: str, purpose: str, profile: str, grain: str, intent: str, levels: dict[str, str],
          requires: list[str], missing: str, repeated: str, governance: str, limitations: list[str],
          outstanding: list[str]) -> None:
    RULES[rule_id] = {"rule_id": rule_id, "rule_kind": kind, "purpose": purpose, "profile": profile, "grain": grain,
                      "intent": intent, "levels": levels, "requires": requires, "missing_values": missing,
                      "repeated_observations": repeated, "governance": governance, "limitations": limitations,
                      "outstanding_decisions": outstanding}


_GOV = ("active human decisions are applied by the lifecycle (lc1): verified satisfies a level H; rejected excludes; "
        "disputed, stale, review-required and retracted-authority decisions block; withdrawn and superseded decisions "
        "are inactive and never reactivate; a decision never overrides missing automatic evidence it does not cover")
_POP = "population (a descriptive membership, not a purpose)"

_rule("pop.sources", "population", "population", "all_source_documents", "source_document",
      "Population 1: every registered source document (original historical evidence).", {}, ["registered document"],
      "not applicable", "each document counts once", "none", [], [])
_rule("pop.numerical_measurements", "population", "population", "numerical_measurements", "measurement_item",
      "Population 2: measurement items holding a numerical value (a documentary assertion, not a physical observation).",
      {}, ["a numerical value"], "an item without a numerical value is ineligible for membership",
      "each documentary assertion counts once; several assertions are not several observations", "none", [], [])
_rule("pop.established_units", "population", "population", "established_units", "measurement_item",
      "Population 3: numerical items whose unit is documented (and not rejected by a human).", {"unit": "A"},
      ["numerical value", "documented, recognised unit of the right dimension"],
      "absent or unrecognised unit: unresolved (kept); dimension mismatch: ineligible", "each assertion counts once",
      _GOV, [], [])
_rule("pop.established_quantity", "population", "population", "established_quantity", "measurement_item",
      "Population 4: items whose physical quantity definition is documented by the source or by a rule.",
      {"quantity": "A"}, ["a documented quantity definition (not *_unspecified)"],
      "undocumented definition: unresolved (kept)", "each assertion counts once", "none", [], [])
_rule("pop.event_association", "population", "population", "established_event_association", "recording",
      "Population 5: recordings in effect whose event association is corroborated by content or verified by a human.",
      {"event": "A"}, ["event association corroborated or human verified, no blocking decision"],
      "folder-only association: unresolved (kept)", "counts recordings in effect, never documents", _GOV, [], [])
_rule("pop.deployment_association", "population", "population", "established_deployment_association", "recording",
      "Population 6: recordings in effect with an established identity and a resolved receiver-deployment association "
      "(confirmed, or the provisional single-recording rule).", {"deployment": "R", "identity": "A"},
      ["established recording identity", "effective deployment association confirmed or automatic_single"],
      "unresolved association: unresolved (kept)", "counts recordings in effect", _GOV, [], [])
_rule("source_inventory", "purpose", "source_inventory_data_quality", "default", "source_document",
      "Purpose A: assess completeness, provenance and documentation quality of ALL collected evidence. Every document "
      "is included; missing units, unknown quantities, unresolved and conflicting associations are reported as "
      "limitations, never as exclusions.", {}, ["registered document"],
      "reported as limitations (missingness is the subject of the inventory)", "each document counts once",
      "not used: inventory does not depend on decisions", ["no completeness score is computed"],
      ["whether a document-level quality score is wanted (deliberately not invented)"])
_rule("descriptive_vibration/documentary_assertion", "purpose", "descriptive_vibration_statistics",
      "documentary_assertion", "measurement_item",
      "Purpose B (assertion grain): descriptive statistics of documented vibration-velocity values as DOCUMENTARY "
      "ASSERTIONS. Not a count of physical observations.", {"quantity": "A", "unit": "A"},
      ["numerical value", "documented quantity definition", "documented compatible unit", "a measurement, not a prediction"],
      "undocumented quantity or unit: unresolved (kept)",
      "repeated documentary assertions of one candidate group are all listed and flagged; none is selected",
      _GOV, ["documentary assertions are not physical observations"], ["which quantity families beyond vibration velocity"])
_rule("descriptive_vibration/physical_observation", "purpose", "descriptive_vibration_statistics",
      "physical_observation", "recording",
      "Purpose B (physical grain): one result per recording row in effect with an established identity and at least "
      "one qualifying, non-provisional vibration-velocity assertion. Provisional members never qualify the group.",
      {"quantity": "A", "unit": "A", "identity": "A"},
      ["established recording identity", "a qualifying documented numerical item with a non-provisional link"],
      "unestablished identity or no qualifying item: unresolved/ineligible (kept)",
      "documents of one established recording are one observation", _GOV,
      ["an established candidate group does not establish the identity of its provisional members"], [])
_rule("primary_event_receiver_ppv", "purpose", "primary_event_receiver_ppv", "default", "receiver_deployment",
      "Purpose C: one event-receiver deployment with a defensible maximum component PPV in in/s.",
      {"quantity": "A", "unit": "H", "physical": "H", "event": "H", "deployment": "H", "identity": "A", "numerical": "R"},
      ["maximum component PPV derived by rule from a complete, independently documented component set (or reported "
       "as such), in in/s", "exactly one established recording in effect for the deployment", "event association verified",
       "deployment association verified by a human (an automatic single-recording association is not enough)",
       "unit verified by a human for every contributing component",
       "physical validity verified by a human for every contributing component, or by an active verification of the "
       "effective deployment covering the whole measurement set (one component never verifies the others)",
       "no open numerical discrepancy", "exactly one distinct canonical numerical value (several distinct values stay "
       "unresolved; no value is chosen, averaged or ranked)"],
      "missing or ambiguous evidence: unresolved; a peak vector sum is never a maximum component PPV",
      "several established recordings: unresolved, recordings preserved, nothing averaged or selected; several documents "
      "of one recording must agree, and a human disposition of a numerical discrepancy does not select a value: while "
      "distinct canonical values remain the target is unresolved (identical values establish one target and keep every "
      "assertion's provenance)",
      _GOV, ["a raw waveform is not required", "metadata-corroborated identity is not human verification"],
      ["final approval of the human-verification levels per dimension", "a rule for selecting among repeated recordings "
       "or among distinct numerical values of one recording (none is approved; no selection mechanism is implemented)"])
_rule("distance_vibration/default", "purpose", "distance_vibration", "default", "receiver_deployment",
      "Purpose D: primary PPV eligibility plus a documented source-receiver distance with an established unit, "
      "associated with the same event and deployment. Coordinates are not required and are never invented.",
      {"geographic": "A"}, ["primary_event_receiver_ppv eligible", "documented distance with established unit, converted "
                            "exactly once from one consistent representation", "distance stated for the deployment",
                            "no conflicting distance of one definition", "no differing values among distinct definitions"],
      "missing, malformed, non-finite or negative distance, missing unit or association: unresolved", "as the primary rule", _GOV,
      ["distance definitions are kept distinct and never converted into one another; distinct definitions with different "
       "values stay unresolved until an analysis explicitly chooses one", "a consolidated deployment distance is not "
       "independent evidence for the assertion it may derive from", "no geodetic comparison"],
      ["which distance definitions are acceptable, and how an analysis states its choice"])
_rule("waveform_signal/content", "purpose", "waveform_signal_characterization", "content", "waveform",
      "Purpose E (content): stored samples with documented channels and a consistent sample count. No event or "
      "deployment association is required.", {}, ["stored samples", "named channels", "sample count consistent"],
      "missing channels: unresolved", "identical content in several documents is one waveform", "waveform integrity is automatic only",
      ["association limitations are reported, not required"], [])
_rule("waveform_signal/sampled_signal", "purpose", "waveform_signal_characterization", "sampled_signal", "waveform",
      "Purpose E (time and frequency domain): content plus an established sampling rate.", {},
      ["profile content", "documented sampling rate"], "unknown sampling rate: unresolved", "as content", "as content", [], [])
_rule("waveform_signal/physical_amplitude", "purpose", "waveform_signal_characterization", "physical_amplitude",
      "waveform", "Purpose E (physical amplitude): content plus an established amplitude unit for every channel.", {},
      ["profile content", "recognised unit for every channel"], "unknown unit: unresolved", "as content", "as content", [], [])
_rule("supplier_benchmarking", "purpose", "supplier_prediction_benchmarking", "default", "prediction",
      "Purpose F: an independently supplied prediction, a measured maximum component PPV of the paired deployment "
      "and an established pairing. Predictions are benchmarks, never ground truth. Numerical similarity is never "
      "evidence of pairing.", {"pairing": "H"},
      ["supplier origin and documented independence", "documented maximum component PPV prediction with a unit and a "
       "finite, non-negative value whose textual and numerical forms agree",
       "pairing verified by an authorised human (a pairing named in the prediction document is candidate evidence only)",
       "every claim of the prediction is examined: a rejected claim to a different deployment does not by itself invalidate an "
       "independently verified pairing to the correct deployment, but contradictory decisions on claims for the same "
       "deployment (or any disputed, stale or review-required claim) leave the pairing unresolved or ineligible",
       "exactly one paired deployment", "paired deployment eligible for primary PPV research"],
      "missing counterpart, independence, unit, quantity or value: unresolved; malformed or contradictory values never qualify",
      "several predictions for one deployment: unresolved",
      _GOV, ["no benchmark calculation, error threshold or ranking is implemented"],
      ["the complete provenance and independence verification procedure (organisational approval, M7)"])

RULE_IDS = tuple(RULES)


def level(rule_id: str, dimension: str) -> str:
    return RULES[rule_id]["levels"].get(dimension, "-")


def definition(rule_set: str = RULE_SET) -> dict[str, Any]:
    reasons, rules = _tables(rule_set)
    extra = {"current_research_rule": CURRENT_RESEARCH_RULE} if rule_set != RULE_SET else {}
    if rule_set == RULE_SET_3:
        extra["value_validity"] = VALUE_VALIDITY_RULE
    if rule_set == RULE_SET_5:
        extra["waveform_association"] = _WAVEFORM_ASSOCIATION
    if rule_set in (RULE_SET_4, RULE_SET_5):
        extra["value_validity"] = VALUE_VALIDITY_RULE + "; a number the 64-bit floating-point output cannot hold " \
                                                        "(it would become zero or infinity) is not usable"
        extra["channel_definitions"] = CHANNEL_QUANTITY
    return {**extra, "rule_set": rule_set, "approval_status": APPROVAL, "reason_codes": dict(sorted(reasons.items())),
            "rules": {k: rules[k] for k in rules},
            "status_rule": "exclusion reasons -> ineligible; missing or conflicting evidence -> unresolved; a "
                           "not_applicable reason -> not_applicable; otherwise eligible; limitations never change it",
            "never": ["a universal eligible flag", "pooling, averaging or selecting among repeated recordings",
                      "numerical similarity as evidence of identity or pairing", "a manual override of a rule"]}


# ----------------------------------------------------------------------------------------------------------------
# er2 = er1 with the corrections of the independent M6 review. er1 above is frozen: snapshots written under it are
# re-evaluated with it.
RULE_SET_2 = "er2"

REASONS_2: dict[str, str] = {**REASONS, **{
    "target_value_invalid": "the stated maximum component PPV, or a component it was computed from, is negative or not a finite number",
    "component_value_invalid": "a component PPV of the recording is negative or not a finite number; none is dropped to obtain a maximum",
    "competing_target_invalid": "a valid maximum is contradicted by an invalid value of the same recording; neither is discarded",
    "target_not_qualified": "a value labelled maximum component PPV is neither an instrument-reported value nor a derivation by rule",
    "no_canonical_target": "no canonical numerical value of the maximum component PPV exists",
    "prediction_origin_unidentified": "the document does not say who made the prediction",
    "evidence_superseded": "the content holding the evidence has been replaced at every path that held it",
    "evidence_retained_missing": "the files holding the evidence are no longer present",
    "evidence_mixed_currency": "current and replaced or removed evidence support this result together",
    "evidence_currency_unresolved": "no occurrence record establishes whether the evidence is current",
}}

RULES_2: dict[str, dict[str, Any]] = dict(RULES)
_primary = RULES["primary_event_receiver_ppv"]
RULES_2["primary_event_receiver_ppv"] = {**_primary, "requires": _primary["requires"] + [
    "every candidate target is an instrument-reported value or a derivation by rule, finite and non-negative, and so is "
    "every contributing component: no invalid value is dropped, repaired or replaced",
    "exactly one canonical numerical value exists (an empty set never qualifies)"]}
_bench = RULES["supplier_benchmarking"]
RULES_2["supplier_benchmarking"] = {**_bench, "requires": _bench["requires"] + [
    "a prediction of unidentified origin is preserved and unresolved, never a supplier benchmark"]}

CURRENT_RESEARCH_RULE = (
    "status is the historical scientific qualification; current_research_status equals it only while every source of the "
    "selected evidence and of its supporting evidence is present, and is otherwise unresolved where status is eligible. "
    "Nothing is invalidated, retired, ranked or selected because a file was replaced or removed")


# ----------------------------------------------------------------------------------------------------------------
# er3 = er2 with value validity gated in every population that serves values (M7). er1 and er2 are frozen.
RULE_SET_3 = "er3"

REASONS_3: dict[str, str] = {**REASONS_2, **{
    "value_non_finite": "the stated value is not a finite number",
    "value_negative_magnitude": "a peak magnitude cannot be negative",
    "value_sign_not_interpretable": "a negative value of a quantity whose definition is not documented is not "
                                    "established as a magnitude",
    "value_unparseable": "the stated value cannot be parsed as a number",
    "value_zero_unconfirmed": "a zero transcribed from a document may be a placeholder; it is not an established "
                              "physical measurement",
    "value_assertion_listed": "a represented value listed in the documentary numerical inventory",
    "invalid_value_in_document": "the document states at least one value that is not usable as a measurement",
    "recording_has_invalid_value": "the recording has at least one value that is not usable as a measurement",
}}

VALUE_VALIDITY_RULE = (
    "documented magnitudes must be finite and non-negative; a negative value of an undocumented velocity or pressure "
    "is unresolved; decibel levels, times relative to the trigger and waveform samples are signed; a zero transcribed "
    "from a document is not an established physical measurement (no governance target can verify it); a "
    "derived value is no better than its components; no value is repaired, replaced or removed")

RULES_3: dict[str, dict[str, Any]] = dict(RULES_2)
RULES_3["pop.value_assertions"] = {
    "rule_id": "pop.value_assertions", "rule_kind": "population", "purpose": "population",
    "profile": "value_assertions", "grain": "measurement_item",
    "intent": "Documentary numerical inventory: every represented value, valid or not, with its status.",
    "levels": {}, "requires": ["a represented value"],
    "missing_values": "an item without a represented value is not a member",
    "repeated_observations": "each documentary assertion counts once", "governance": "none",
    "limitations": ["membership says nothing about validity: the status is stated as a limitation"],
    "outstanding_decisions": []}
for _id, _extra in (
        ("pop.numerical_measurements", ["a mathematically valid value: finite, parseable, non-negative for a "
                                        "documented magnitude"]),
        ("pop.established_units", ["a mathematically valid value"]),
        ("descriptive_vibration/documentary_assertion", ["a physically valid value; a documentary zero is not one"]),
        ("descriptive_vibration/physical_observation", ["a qualifying item with a physically valid value"])):
    RULES_3[_id] = {**RULES_2[_id], "requires": RULES_2[_id]["requires"] + _extra}


# ----------------------------------------------------------------------------------------------------------------
# er4 = er3 with the waveform and value corrections of the independent M7 review. er3 is frozen: snapshots written
# under it are re-evaluated with it.
RULE_SET_4 = "er4"
RULE_SET_5 = "er5"
RULE_SETS = ("er1", "er2", "er3", "er4", "er5")   # every implemented rule set, oldest first
CURRENT_RULE_SET = RULE_SET_5

REASONS_4: dict[str, str] = {**REASONS_3, **{
    "channel_definition_unknown": "a channel name is not a documented channel definition, or names a channel twice",
    "amplitude_unit_incompatible": "a channel unit does not measure the quantity of its channel",
    "sampling_rate_invalid": "the sampling rate is not a finite positive number",
    "value_not_representable": "the stated number is outside the range of the 64-bit floating-point output",
}}

# the documented channels of the supported waveform export (Instantel); nothing is inferred from samples
CHANNEL_QUANTITY = {"tran": "velocity", "vert": "velocity", "long": "velocity", "mic": "pressure", "micl": "pressure"}

RULES_4: dict[str, dict[str, Any]] = dict(RULES_3)
RULES_4["waveform_signal/sampled_signal"] = {
    **RULES_3["waveform_signal/sampled_signal"],
    "requires": ["profile content", "documented sampling rate, finite and positive"]}
RULES_4["waveform_signal/physical_amplitude"] = {
    **RULES_3["waveform_signal/physical_amplitude"],
    "intent": "Purpose E (physical amplitude): content plus, for every channel, a documented channel definition and a "
              "unit of that channel's quantity.",
    "requires": ["profile content", "every channel is one of the documented definitions, each named once",
                 "a recognised unit for every channel", "the unit measures the channel's quantity (geophone channel: "
                 "velocity; microphone channel: pressure)"],
    "missing_values": "unknown channel or unit, or a unit of another quantity: unresolved"}


# ----------------------------------------------------------------------------------------------------------------
# er5 = er4 with the waveform-association correction of the independent M7 R4 review (F-11). er4 is frozen: snapshots
# written under it are re-evaluated with it.
REASONS_5: dict[str, str] = {**REASONS_4, **{
    "waveform_association_not_established": "the waveform's sampling and unit metadata were inherited from an "
        "instrument report associated with it only by matching the waveform's own amplitudes; that association is "
        "circular and does not qualify the waveform's physical metadata without independent documentary evidence or "
        "an authorised verification",
    "waveform_association_human_verified": "an authorised human verified the association of the waveform with the "
        "instrument report that supplied its metadata",
    "waveform_association_rejected": "an authorised human rejected the association of the waveform with the "
        "instrument report that supplied its metadata",
    "waveform_association_disputed": "decisions on the association of the waveform with the instrument report that "
        "supplied its metadata contradict each other",
    "waveform_association_verification_stale": "the verification of the waveform's association rests on evidence "
        "that has since changed",
    "waveform_association_review_required": "the verification of the waveform's association must be reviewed",
    "waveform_association_marked_not_applicable": "the waveform's association was marked not applicable",
}}

RULES_5: dict[str, dict[str, Any]] = dict(RULES_4)
_WAVEFORM_ASSOCIATION = (
    "a waveform whose sampling and unit metadata were inherited from an instrument report through the match of the "
    "waveform's own amplitudes (deployment_link_status corroborated_by_report) is qualified only through independent "
    "documentary evidence of the association or an authorised human verification of the waveform's association "
    "(dimension deployment_identity, target kind waveform); a waveform documenting its own metadata is unchanged")
for _id in ("waveform_signal/sampled_signal", "waveform_signal/physical_amplitude"):
    RULES_5[_id] = {**RULES_4[_id], "levels": {**RULES_4[_id]["levels"], "association": "A"},
                    "requires": RULES_4[_id]["requires"] + [_WAVEFORM_ASSOCIATION],
                    "limitations": RULES_4[_id]["limitations"] + [
                        "the content profile and the exploratory research access keep the waveform, its channels and "
                        "the provisional association"]}


def _tables(rule_set: str) -> tuple[dict[str, str], dict[str, dict[str, Any]]]:
    tables = {RULE_SET: (REASONS, RULES), RULE_SET_2: (REASONS_2, RULES_2), RULE_SET_3: (REASONS_3, RULES_3),
              RULE_SET_4: (REASONS_4, RULES_4), RULE_SET_5: (REASONS_5, RULES_5)}
    if rule_set not in tables:
        raise ValueError(f"eligibility rule set {rule_set!r} is not implemented")
    return tables[rule_set]


def rule_sha256(rule_id: str, rule_set: str = RULE_SET) -> str:
    return canonical.sha256_hex(canonical.dumps(_tables(rule_set)[1][rule_id]))


def rules_sha256(rule_set: str = RULE_SET) -> str:
    return canonical.sha256_hex(canonical.dumps(definition(rule_set)))


def rule_rows(rule_set: str = RULE_SET) -> list[dict[str, Any]]:
    rules = _tables(rule_set)[1]
    rows = [{"rule_id": rule_set, "rule_set": rule_set, "rule_kind": "rule_set", "purpose": None, "profile": None,
             "grain": None, "approval_status": APPROVAL, "definition_json": canonical.dumps(definition(rule_set)),
             "definition_sha256": rules_sha256(rule_set),
             "description": f"Eligibility rule set {rule_set}: development definitions awaiting scientific approval."}]
    for k, r in rules.items():
        rows.append({"rule_id": k, "rule_set": rule_set, "rule_kind": r["rule_kind"], "purpose": r["purpose"],
                     "profile": r["profile"], "grain": r["grain"], "approval_status": APPROVAL,
                     "definition_json": canonical.dumps(r), "definition_sha256": rule_sha256(k, rule_set),
                     "description": r["intent"]})
    return sorted(rows, key=lambda r: r["rule_id"])
