# Research eligibility (M4E)

Status: **implemented in development schema `4.dev-m4e.1`, rule set `er1` (`development_unapproved`; revision R2), fingerprint `fp4`.
Not scientifically approved and not published to production.** Production stays schema 3 (snapshot `52afa2fb49728ad2`);
real governance stays uninitialised. This document is the contract of the code in `abc_pipeline/eligibility/`.

## 1. Principles

* There is **no universal eligible flag**. Every result belongs to one *purpose* (a rule) and one *grain*; the same
  record legitimately has different outcomes under different purposes.
* Eligibility is **derived, never evidence**. It is computed from existing M4C measurement characteristics, M4C
  comparisons, M4D recording identity / effective deployment associations / comparison-identity applicability, and the
  governance lifecycle (`lc1`) evaluation. Nothing is stored that is not reproducible from those inputs, and
  `devstore.validate_snapshot` rebuilds all three eligibility tables from the stored evidence and ledger and compares them.
* There is **no manual override**. The only way a human influences an outcome is a governance decision on a
  *dimension* (`event_association`, `unit_verification`, ...), which is subject to the ordinary lifecycle (stale,
  superseded, withdrawn, retracted authority, review required never silently reactivate).
* The automated pipeline never authors a decision; automatic extraction and numerical agreement are never human
  verification.
* Nothing is selected, averaged or interpolated: repeated recordings are preserved and reported as unresolved.
* No statistics and no thresholds: no minimum sample sizes, physical validity limits, prediction error limits, safety
  limits, uncertainty values or completeness scores are defined anywhere.

## 2. Status, reason roles and evidence levels

| Status | Meaning |
|---|---|
| `eligible` | every required level is met and nothing excludes, is missing or conflicts (limitations may remain) |
| `ineligible` | at least one `exclusion` reason (e.g. human rejection, an incompatible quantity) |
| `unresolved` | no exclusion but at least one `missing_evidence` or `conflicting_evidence` reason; **never silently replaced** |
| `not_applicable` | the purpose does not concern this target (e.g. a non-velocity item for PPV descriptive statistics) |

Reason roles: `inclusion`, `exclusion`, `missing_evidence`, `conflicting_evidence`, `limitation`, `not_applicable`.
Several reasons per result are normal; **reason counts therefore overlap** and are never mutually exclusive.
A `limitation` never changes the status.

Required levels per dimension (`rules.LEVELS`): `-` not required; `A` documented or automatically established evidence is
enough (a human rejection, dispute, stale or review-required decision still blocks); `R` resolved (the M4D effective state
must be established, by evidence or by a decision); `H` an active human verification is required (for the primary rule: unit and physical validity of every contributing component, event association and deployment association; for benchmarking: the pairing).
Observed evidence states (`actual_state`): `documented_source_assertion`, `automatically_extracted`, `numerical_compatibility`, `provisional_association`, `metadata_corroboration`, `human_verified`, `human_rejected`, `conflicting_evidence`, `stale_verification`, `review_required`, `missing`, `not_applicable`.

## 3. Grains and cardinalities

| Grain (`target_kind`) | One row is | Used by |
|---|---|---|
| `source_document` | one registered original document | populations of sources, source inventory |
| `measurement_item` | one documentary measurement / transcription / derived value (M4C item) | numeric, unit, quantity populations; descriptive statistics of assertions |
| `recording` | one **candidate group or source candidate in effect** (M4D); not a verified acquisition unless its identity is established | event / deployment association populations; descriptive statistics of physical observations |
| `receiver_deployment` | one event-receiver deployment | primary event-receiver PPV; distance-related; benchmarking `not_applicable` rows |
| `waveform` | one waveform content record | waveform purposes |
| `prediction` | one documented supplier prediction | supplier benchmarking |

Multiple documentary assertions of one candidate group are *one* physical observation (`physical_observation_key`);
a candidate-group count is not a verified acquisition count; an established candidate group does **not** establish its
provisional waveform members (members with a provisional or amplitude-matched link are limitations, never qualifying items).

## 4. Rule definitions (`er1`)

The authoritative text is `rules.RULES` (stored verbatim in `eligibility_rule_sets.definition_json` with its sha256).

### `pop.sources`

* **Kind / purpose / profile / grain:** population / population / all_source_documents / `source_document`
* **Intent:** Population 1: every registered source document (original historical evidence).
* **Levels:** none
* **Requires:** registered document
* **Missing values:** not applicable
* **Repeated observations:** each document counts once
* **Governance:** none

### `pop.numerical_measurements`

* **Kind / purpose / profile / grain:** population / population / numerical_measurements / `measurement_item`
* **Intent:** Population 2: measurement items holding a numerical value (a documentary assertion, not a physical observation).
* **Levels:** none
* **Requires:** a numerical value
* **Missing values:** an item without a numerical value is ineligible for membership
* **Repeated observations:** each documentary assertion counts once; several assertions are not several observations
* **Governance:** none

### `pop.established_units`

* **Kind / purpose / profile / grain:** population / population / established_units / `measurement_item`
* **Intent:** Population 3: numerical items whose unit is documented (and not rejected by a human).
* **Levels:** unit=A
* **Requires:** numerical value; documented, recognised unit of the right dimension
* **Missing values:** absent or unrecognised unit: unresolved (kept); dimension mismatch: ineligible
* **Repeated observations:** each assertion counts once
* **Governance:** active human decisions are applied by the lifecycle (lc1): verified satisfies a level H; rejected excludes; disputed, stale, review-required and retracted-authority decisions block; withdrawn and superseded decisions are inactive and never reactivate; a decision never overrides missing automatic evidence it does not cover

### `pop.established_quantity`

* **Kind / purpose / profile / grain:** population / population / established_quantity / `measurement_item`
* **Intent:** Population 4: items whose physical quantity definition is documented by the source or by a rule.
* **Levels:** quantity=A
* **Requires:** a documented quantity definition (not *_unspecified)
* **Missing values:** undocumented definition: unresolved (kept)
* **Repeated observations:** each assertion counts once
* **Governance:** none

### `pop.event_association`

* **Kind / purpose / profile / grain:** population / population / established_event_association / `recording`
* **Intent:** Population 5: recordings in effect whose event association is corroborated by content or verified by a human.
* **Levels:** event=A
* **Requires:** event association corroborated or human verified, no blocking decision
* **Missing values:** folder-only association: unresolved (kept)
* **Repeated observations:** counts recordings in effect, never documents
* **Governance:** active human decisions are applied by the lifecycle (lc1): verified satisfies a level H; rejected excludes; disputed, stale, review-required and retracted-authority decisions block; withdrawn and superseded decisions are inactive and never reactivate; a decision never overrides missing automatic evidence it does not cover

### `pop.deployment_association`

* **Kind / purpose / profile / grain:** population / population / established_deployment_association / `recording`
* **Intent:** Population 6: recordings in effect with an established identity and a resolved receiver-deployment association (confirmed, or the provisional single-recording rule).
* **Levels:** deployment=R, identity=A
* **Requires:** established recording identity; effective deployment association confirmed or automatic_single
* **Missing values:** unresolved association: unresolved (kept)
* **Repeated observations:** counts recordings in effect
* **Governance:** active human decisions are applied by the lifecycle (lc1): verified satisfies a level H; rejected excludes; disputed, stale, review-required and retracted-authority decisions block; withdrawn and superseded decisions are inactive and never reactivate; a decision never overrides missing automatic evidence it does not cover

### `source_inventory`

* **Kind / purpose / profile / grain:** purpose / source_inventory_data_quality / default / `source_document`
* **Intent:** Purpose A: assess completeness, provenance and documentation quality of ALL collected evidence. Every document is included; missing units, unknown quantities, unresolved and conflicting associations are reported as limitations, never as exclusions.
* **Levels:** none
* **Requires:** registered document
* **Missing values:** reported as limitations (missingness is the subject of the inventory)
* **Repeated observations:** each document counts once
* **Governance:** not used: inventory does not depend on decisions
* **Limitations:** no completeness score is computed
* **Outstanding scientific decisions:** whether a document-level quality score is wanted (deliberately not invented)

### `descriptive_vibration/documentary_assertion`

* **Kind / purpose / profile / grain:** purpose / descriptive_vibration_statistics / documentary_assertion / `measurement_item`
* **Intent:** Purpose B (assertion grain): descriptive statistics of documented vibration-velocity values as DOCUMENTARY ASSERTIONS. Not a count of physical observations.
* **Levels:** quantity=A, unit=A
* **Requires:** numerical value; documented quantity definition; documented compatible unit; a measurement, not a prediction
* **Missing values:** undocumented quantity or unit: unresolved (kept)
* **Repeated observations:** repeated documentary assertions of one candidate group are all listed and flagged; none is selected
* **Governance:** active human decisions are applied by the lifecycle (lc1): verified satisfies a level H; rejected excludes; disputed, stale, review-required and retracted-authority decisions block; withdrawn and superseded decisions are inactive and never reactivate; a decision never overrides missing automatic evidence it does not cover
* **Limitations:** documentary assertions are not physical observations
* **Outstanding scientific decisions:** which quantity families beyond vibration velocity

### `descriptive_vibration/physical_observation`

* **Kind / purpose / profile / grain:** purpose / descriptive_vibration_statistics / physical_observation / `recording`
* **Intent:** Purpose B (physical grain): one result per recording row in effect with an established identity and at least one qualifying, non-provisional vibration-velocity assertion. Provisional members never qualify the group.
* **Levels:** quantity=A, unit=A, identity=A
* **Requires:** established recording identity; a qualifying documented numerical item with a non-provisional link
* **Missing values:** unestablished identity or no qualifying item: unresolved/ineligible (kept)
* **Repeated observations:** documents of one established recording are one observation
* **Governance:** active human decisions are applied by the lifecycle (lc1): verified satisfies a level H; rejected excludes; disputed, stale, review-required and retracted-authority decisions block; withdrawn and superseded decisions are inactive and never reactivate; a decision never overrides missing automatic evidence it does not cover
* **Limitations:** an established candidate group does not establish the identity of its provisional members

### `primary_event_receiver_ppv`

* **Kind / purpose / profile / grain:** purpose / primary_event_receiver_ppv / default / `receiver_deployment`
* **Intent:** Purpose C: one event-receiver deployment with a defensible maximum component PPV in in/s.
* **Levels:** quantity=A, unit=H, physical=H, event=H, deployment=H, identity=A, numerical=R
* **Requires:** maximum component PPV derived by rule from a complete, independently documented component set (or reported as such), in in/s; exactly one established recording in effect for the deployment; event association verified; deployment association verified by a human (an automatic single-recording association is not enough); unit verified by a human for every contributing component; physical validity verified by a human for every contributing component, or by an active verification of the effective deployment covering the whole measurement set (one component never verifies the others); no open numerical discrepancy; exactly one distinct canonical numerical value (several distinct values stay unresolved; no value is chosen, averaged or ranked)
* **Missing values:** missing or ambiguous evidence: unresolved; a peak vector sum is never a maximum component PPV
* **Repeated observations:** several established recordings: unresolved, recordings preserved, nothing averaged or selected; several documents of one recording must agree, and a human disposition of a numerical discrepancy does not select a value: while distinct canonical values remain the target is unresolved (identical values establish one target and keep every assertion's provenance)
* **Governance:** active human decisions are applied by the lifecycle (lc1): verified satisfies a level H; rejected excludes; disputed, stale, review-required and retracted-authority decisions block; withdrawn and superseded decisions are inactive and never reactivate; a decision never overrides missing automatic evidence it does not cover
* **Limitations:** a raw waveform is not required; metadata-corroborated identity is not human verification
* **Outstanding scientific decisions:** final approval of the human-verification levels per dimension; a rule for selecting among repeated recordings or among distinct numerical values of one recording (none is approved; no selection mechanism is implemented)

### `distance_vibration/default`

* **Kind / purpose / profile / grain:** purpose / distance_vibration / default / `receiver_deployment`
* **Intent:** Purpose D: primary PPV eligibility plus a documented source-receiver distance with an established unit, associated with the same event and deployment. Coordinates are not required and are never invented.
* **Levels:** geographic=A
* **Requires:** primary_event_receiver_ppv eligible; documented distance with established unit, converted exactly once from one consistent representation; distance stated for the deployment; no conflicting distance of one definition; no differing values among distinct definitions
* **Missing values:** missing, malformed, non-finite or negative distance, missing unit or association: unresolved
* **Repeated observations:** as the primary rule
* **Governance:** active human decisions are applied by the lifecycle (lc1): verified satisfies a level H; rejected excludes; disputed, stale, review-required and retracted-authority decisions block; withdrawn and superseded decisions are inactive and never reactivate; a decision never overrides missing automatic evidence it does not cover
* **Limitations:** distance definitions are kept distinct and never converted into one another; distinct definitions with different values stay unresolved until an analysis explicitly chooses one; a consolidated deployment distance is not independent evidence for the assertion it may derive from; no geodetic comparison
* **Outstanding scientific decisions:** which distance definitions are acceptable, and how an analysis states its choice

### `waveform_signal/content`

* **Kind / purpose / profile / grain:** purpose / waveform_signal_characterization / content / `waveform`
* **Intent:** Purpose E (content): stored samples with documented channels and a consistent sample count. No event or deployment association is required.
* **Levels:** none
* **Requires:** stored samples; named channels; sample count consistent
* **Missing values:** missing channels: unresolved
* **Repeated observations:** identical content in several documents is one waveform
* **Governance:** waveform integrity is automatic only
* **Limitations:** association limitations are reported, not required

### `waveform_signal/sampled_signal`

* **Kind / purpose / profile / grain:** purpose / waveform_signal_characterization / sampled_signal / `waveform`
* **Intent:** Purpose E (time and frequency domain): content plus an established sampling rate.
* **Levels:** none
* **Requires:** profile content; documented sampling rate
* **Missing values:** unknown sampling rate: unresolved
* **Repeated observations:** as content
* **Governance:** as content

### `waveform_signal/physical_amplitude`

* **Kind / purpose / profile / grain:** purpose / waveform_signal_characterization / physical_amplitude / `waveform`
* **Intent:** Purpose E (physical amplitude): content plus an established amplitude unit for every channel.
* **Levels:** none
* **Requires:** profile content; recognised unit for every channel
* **Missing values:** unknown unit: unresolved
* **Repeated observations:** as content
* **Governance:** as content

### `supplier_benchmarking`

* **Kind / purpose / profile / grain:** purpose / supplier_prediction_benchmarking / default / `prediction`
* **Intent:** Purpose F: an independently supplied prediction, a measured maximum component PPV of the paired deployment and an established pairing. Predictions are benchmarks, never ground truth. Numerical similarity is never evidence of pairing.
* **Levels:** pairing=H
* **Requires:** supplier origin and documented independence; documented maximum component PPV prediction with a unit and a finite, non-negative value whose textual and numerical forms agree; pairing verified by an authorised human (a pairing named in the prediction document is candidate evidence only); every claim of the prediction is examined: a rejected claim to a different deployment does not by itself invalidate an independently verified pairing to the correct deployment, but contradictory decisions on claims for the same deployment (or any disputed, stale or review-required claim) leave the pairing unresolved or ineligible; exactly one paired deployment; paired deployment eligible for primary PPV research
* **Missing values:** missing counterpart, independence, unit, quantity or value: unresolved; malformed or contradictory values never qualify
* **Repeated observations:** several predictions for one deployment: unresolved
* **Governance:** active human decisions are applied by the lifecycle (lc1): verified satisfies a level H; rejected excludes; disputed, stale, review-required and retracted-authority decisions block; withdrawn and superseded decisions are inactive and never reactivate; a decision never overrides missing automatic evidence it does not cover
* **Limitations:** no benchmark calculation, error threshold or ranking is implemented
* **Outstanding scientific decisions:** the complete provenance and independence verification procedure (organisational approval, M7)

## 5. Reason codes

| Code | Description |
|---|---|
| `additional_unresolved_recordings_in_deployment` | other recordings of the deployment are unresolved; the observation is not unique |
| `ambiguous_pairing` | the prediction is paired with several deployments |
| `amplitude_unit_unknown` | the amplitude unit of a channel is not established |
| `amplitude_units_established` | every channel amplitude unit is documented |
| `channel_definitions_documented` | channels are named |
| `channel_definitions_missing` | channel definitions are missing |
| `component_set_incomplete_or_ambiguous` | the component PPV set is incomplete, ambiguous or not independently documented |
| `deployment_association_ambiguous_multiple_recordings` | several recordings of the instrument in the event are unresolved |
| `deployment_association_disputed` | deployment-association decisions conflict |
| `deployment_association_gated_by_event_or_identity` | The recording-to-deployment association is not in effect because the event association or the recording identity (see their own reasons) is not established, rejected or in dispute. |
| `deployment_association_human_verified` | the receiver-deployment association was verified by a human |
| `deployment_association_marked_not_applicable` | the deployment association was marked not applicable |
| `deployment_association_not_human_verified` | a human verification of the deployment association is required and absent |
| `deployment_association_provisional` | the receiver-deployment association is the provisional single-recording rule |
| `deployment_association_rejected` | the deployment association was rejected by a human |
| `deployment_association_review_required` | the deployment-association decision requires review |
| `deployment_selection_invalid` | the selected deployment is invalid for this recording |
| `derived_value_not_an_independent_assertion` | a value derived by rule from components; it is not a separate documentary assertion |
| `distance_assertions_conflicting` | documented distances of one definition conflict |
| `distance_association_unresolved` | a distance exists only at event level, not for this deployment |
| `distance_consolidated_value_not_independent` | the consolidated deployment distance is not independent evidence for the assertions |
| `distance_definitions_differ` | distinct distance definitions give different values; an analysis must choose one explicitly |
| `distance_definitions_not_proven_equivalent` | several distance definitions give the same value but are not proven to define the same distance |
| `distance_documented` | a distance with an established unit is documented for this deployment |
| `distance_not_documented` | no distance is documented for this deployment |
| `distance_placeholder_ignored` | a zero instrument GPS distance looks like an unset field and is not used as a distance |
| `distance_representations_inconsistent` | the original and standardised representations of one distance assertion give different values |
| `distance_unit_not_established` | the documented distance has no established unit |
| `distance_value_invalid` | a documented distance is malformed, non-finite or negative and is not used |
| `document_not_parsed` | the document was not parsed successfully |
| `duplicate_predictions_for_deployment` | several predictions of one provider, quantity and deployment |
| `event_association_conflicting` | the event association is conflicting |
| `event_association_conflicting_in_document` | the document's event association is conflicting |
| `event_association_disputed` | event-association decisions conflict |
| `event_association_established` | the event association is corroborated by the documents' content |
| `event_association_human_verified` | the event association was verified by a human |
| `event_association_marked_not_applicable` | the event association was marked not applicable |
| `event_association_not_corroborated` | the document's event association is only the user-assigned folder |
| `event_association_not_established` | the event association is only the user-assigned folder or is not corroborated |
| `event_association_not_human_verified` | a human verification of the event association is required and absent |
| `event_association_rejected` | the event association was rejected by a human |
| `event_association_review_required` | the event-association decision requires review |
| `event_association_verification_stale` | the event-association verification no longer matches the evidence |
| `geographic_disputed` | geographic decisions conflict |
| `geographic_established` | the geographic evidence is documented |
| `geographic_human_verified` | the geographic evidence was verified by a human |
| `geographic_marked_not_applicable` | the geographic evidence was marked not applicable |
| `geographic_not_established` | the geographic evidence is not established |
| `geographic_not_human_verified` | the geographic evidence is not verified by a human |
| `geographic_rejected` | the geographic evidence was rejected by a human |
| `geographic_review_required` | the geographic decision requires review |
| `geographic_verification_stale` | the geographic verification no longer matches the evidence |
| `identity_metadata_corroboration_only` | identity rests on agreeing acquisition metadata, not on human verification |
| `independence_not_documented` | the independence of the prediction from the measurement is not documented |
| `internal_prediction_not_supplier_benchmark` | an internal prediction is not an independent supplier benchmark |
| `measured_counterpart_ineligible` | the measured counterpart is not eligible for primary PPV research |
| `measured_counterpart_unresolved` | the measured counterpart's eligibility is unresolved |
| `multiple_distinct_numerical_values` | the recording's assertions give several distinct canonical values; no value is chosen, averaged or ranked |
| `no_empirical_vibration_measurement` | no empirical vibration measurement of the required quantity exists |
| `no_established_recording_in_deployment` | no recording is in effect with an established identity and association for this deployment (it may be unresolved, rejected or reassigned elsewhere) |
| `no_measured_counterpart` | no measured counterpart is paired with the prediction |
| `no_numerical_measurement_in_document` | no numerical measurement was extracted from the document |
| `no_numerical_value` | the item holds no numerical value |
| `no_qualifying_numerical_item` | no qualifying, non-provisional documented numerical item |
| `no_recording_for_deployment` | no recording of the deployment is in effect |
| `no_supplier_prediction_for_deployment` | no independent supplier prediction is paired with this deployment |
| `not_vibration_velocity_quantity` | not a vibration-velocity quantity (outside this purpose) |
| `numerical_agreement_not_supported_by_identity` | numerical agreement exists but current identity does not support a same-acquisition reading |
| `numerical_agreement_supported` | numerical agreement supported by the current identity (not human verification) |
| `numerical_discrepancy_open` | a numerical discrepancy has no disposition |
| `numerical_value_present` | the item holds a numerical value |
| `numerical_verification_unsupported_by_identity` | a numerical verification rests on a same-acquisition reading the identity does not support |
| `pairing_claims_conflicting` | several claims for this prediction and deployment carry incompatible decisions |
| `pairing_disputed` | pairing decisions conflict |
| `pairing_documented` | the pairing is named in the prediction document |
| `pairing_established` | the pairing is established by the documents |
| `pairing_event_mismatch` | the prediction's event differs from the paired deployment's event |
| `pairing_human_verified` | the pairing was verified by a human |
| `pairing_marked_not_applicable` | the pairing was marked not applicable |
| `pairing_not_established` | the pairing is not established |
| `pairing_not_human_verified` | the pairing is not verified by a human |
| `pairing_provisional` | the pairing is only a note or a location description |
| `pairing_rejected` | the pairing was rejected by a human |
| `pairing_review_required` | the pairing decision requires review |
| `pairing_verification_stale` | the pairing verification no longer matches the evidence |
| `peak_vector_sum_is_not_maximum_component` | only a peak vector sum is available; it is not a maximum component PPV |
| `peak_vector_sum_not_used` | a peak vector sum exists and was not used as a maximum component PPV |
| `physical_validity_disputed` | physical-validity decisions conflict |
| `physical_validity_established` | the physical validity is established without a human decision |
| `physical_validity_human_verified` | the physical validity was verified by a human |
| `physical_validity_marked_not_applicable` | the physical validity was marked not applicable |
| `physical_validity_not_established` | the physical validity is not established |
| `physical_validity_not_human_verified` | a human verification of the physical validity is required and absent |
| `physical_validity_partially_verified` | only some contributing components have an active physical-validity verification and no deployment-level verification covers the set |
| `physical_validity_rejected` | the physical validity was rejected by a human |
| `physical_validity_review_required` | the physical-validity decision requires review |
| `physical_validity_verification_stale` | the physical-validity verification no longer matches the evidence |
| `prediction_derived_from_measurement` | the prediction was derived from a measurement |
| `prediction_independent_supplier` | an independently supplied prediction |
| `prediction_quantity_incompatible` | the predicted quantity is not the measured maximum component PPV |
| `prediction_quantity_undocumented` | the predicted quantity is not defined |
| `prediction_unit_not_established` | the unit of the predicted value is not established |
| `prediction_value_inconsistent` | the textual and numerical forms of the predicted value (or its embedded unit) disagree |
| `prediction_value_malformed` | the predicted value is not a finite number |
| `prediction_value_missing` | the prediction states no numerical value |
| `prediction_value_negative` | a maximum component PPV cannot be negative |
| `primary_ppv_eligible` | eligible for primary event-receiver PPV research |
| `primary_ppv_ineligible` | not eligible for primary event-receiver PPV research |
| `primary_ppv_unresolved` | primary event-receiver PPV eligibility is unresolved |
| `quantity_defined` | the physical quantity is defined by the source or by a documented rule |
| `quantity_definition_undocumented` | the physical quantity definition is not documented |
| `quantity_undocumented_in_document` | a measured value of the document has no documented quantity definition |
| `recording_identity_conflicting` | the evidence for the recording identity conflicts |
| `recording_identity_established` | the recording identity is established |
| `recording_identity_unestablished` | the candidate recording group's identity is not established |
| `recording_link_provisional` | the item's recording link is provisional (single-reference transcription or amplitude match) |
| `recording_not_identified` | the item does not identify a recording |
| `recording_not_identified_in_document` | a value of the document does not identify its recording |
| `repeated_assertions_disagree` | several documents of this recording state different values |
| `repeated_assertions_reconciled` | several documents of one established recording agree (numerical agreement only) |
| `repeated_assertions_unreconciled` | several documents state this recording and their agreement is not established |
| `repeated_documentary_assertions_of_candidate_group` | several documents state this candidate group: assertions are not observations |
| `repeated_recordings_no_selection_rule` | several established recordings of one deployment and no approved selection rule |
| `sampling_rate_established` | the sampling rate is documented |
| `sampling_rate_unknown` | the sampling rate is not established |
| `source_included_in_inventory` | included in the source inventory |
| `source_registered` | the document is registered evidence |
| `unit_absent` | no unit is documented with the value |
| `unit_absent_or_unrecognised_in_document` | a measured value of the document has no documented or recognised unit |
| `unit_dimension_mismatch` | the unit does not match the quantity |
| `unit_disputed` | unit decisions conflict |
| `unit_established` | the unit is documented |
| `unit_human_verified` | the unit was verified by a human |
| `unit_marked_not_applicable` | the unit was marked not applicable |
| `unit_not_established` | the unit is not established |
| `unit_not_human_verified` | a human verification of the unit is required and absent |
| `unit_rejected` | the unit was rejected by a human |
| `unit_review_required` | the unit decision requires review |
| `unit_unrecognised` | the documented unit has no known rule |
| `unit_verification_stale` | the unit verification no longer matches the evidence |
| `waveform_association_circular_amplitude_match` | the waveform was tied to a report only by matching amplitudes |
| `waveform_content_available` | waveform samples are stored |
| `waveform_content_identity_is_not_physical_equivalence` | identical waveform content in other documents is not proof of one acquisition |
| `waveform_content_unavailable` | no waveform content |
| `waveform_not_associated_with_a_deployment` | the waveform is not associated with a receiver deployment |
| `waveform_recording_identity_unestablished` | the waveform's candidate group has no established identity |
| `waveform_sample_count_mismatch` | the stored sample count differs from the documented expectation |

## 6. Tables (development schema `4.dev-m4e.1`, 37 tables)

| Table | Kind | Grain |
|---|---|---|
| `predictions` | evidence input (empty in production; filled only by explicit prediction evidence, synthetic in tests) | one documented prediction |
| `prediction_pairings` | evidence input | one claimed prediction-to-deployment pairing |
| `eligibility_rule_sets` | derived | one rule (plus the rule-set row `er1`) |
| `eligibility_results` | derived | one (rule, target) |
| `eligibility_reasons` | derived | one (result, reason, role, dimension) |

Result ids are `er1_` + sha256(`er1|rule|target_kind|target_key`)[:32]. `inputs_sha256` hashes the rule hash, target, status,
characteristics, identity, decisions, the reasons **and the scientific evidence the rule consumed** (items with their
printed value, unit, quantity and link status; comparisons and their identity applicability; predictions and pairing claims;
each distance representation; waveform facts; the measured counterpart of a benchmark or distance result). Administrative
metadata (first-seen times, run ids, file names, storage paths) is deliberately excluded. The evidence is hashed, not stored,
so the table definitions are unchanged. The snapshot hash remains a separate integrity mechanism.

## 7. Governance and identity integration

* Every consumed fact comes from existing tables: effective identity status and `recording_deployment_effective`
  (`effective_status`, `status_reason`, basis and blocking decisions), `recording_evidence_links` (provisional or
  value-dependent links), `comparison_identity_applicability` (`same_acquisition_supported`), and the lifecycle
  evaluation per `(target_kind, target_key, dimension)`.
* **fp4** (new): decisions on the existing `prediction_pairing` dimension for the target kind `prediction_pair`, whose
  evidence is the pairing, its prediction, the paired deployment and instrument, every recording of that deployment with
  the identity rule set, and the other pairings of the prediction. fp1-fp3 hashes, selectors and decisions are unchanged;
  a policy at fp4 refuses older fingerprint versions (the standing `engine.new_decision_guard` rule). This successor
  was needed because predictions did not exist as evidence before M4E, so no earlier fingerprint can bind a pairing
  decision to its evidence.
* A human numerical verification of an **inconsistent** comparison counts as a disposition only when the current identity
  supports a same-acquisition reading; otherwise it is reported as `numerical_verification_unsupported_by_identity` and
  the discrepancy stays open. Historical numerical decisions never override current identity restrictions.
* Amplitude-matched links stay circular (`waveform_association_circular_amplitude_match`); identical waveform content is
  never physical equivalence; M4D limitations (no partial regrouping, general reassignment, geodetic comparison, clock
  reconciliation) leave the affected observations unresolved.

## 8. Reporting

`abc_pipeline.eligibility.report`: `grain_counts`, `population_summary`, `reason_counts` (overlapping across reasons; a result counts once per reason and role, however many dimensions carry it),
`repeated_recording_cases`, `population_differences` (refuses rules of different grains), and `connect(snapshot_dir)`
which opens a development snapshot in DuckDB with views `eligibility_population_summary`, `eligibility_reason_counts`
and `analytical_grain_counts` over the Parquet tables. Every count names its grain.

## 9. Revision R2 decisions (primary PPV, distances, benchmarking)

* **Strict primary PPV (E01-E03).** An `automatic_single` deployment association is not enough: the deployment association must be
  confirmed by a human (level H). Physical validity needs an active verification of **every contributing component**, or an
  active verification of the **effective deployment** covering the whole measurement set; one verified component never
  verifies the others, a broader verification never overrides a rejected, disputed, stale or review-required component, and a
  deployment verification is not inherited by a recording reassigned to another deployment. A human disposition of a
  numerical discrepancy is not the selection of a numerical target: while several distinct canonical PPV values remain the
  result is `unresolved` (`multiple_distinct_numerical_values`); identical canonical values give one target and keep every
  assertion. No selection mechanism exists or is approved, nothing is averaged, chosen or ranked.
* **Distances (E05).** Each assertion is read once, either from the original value with its original (or embedded) unit or from the
  standardised value with its standardised unit; both are compared when both exist and a disagreement is conflicting evidence.
  Malformed, non-finite, negative or unit-less values are unresolved (never dropped); a zero instrument GPS distance is a
  placeholder. Every field name and the consolidated deployment distance are separate *definitions*; definitions that give
  different values stay unresolved until an analysis explicitly chooses one, and a consolidated deployment value is never
  independent evidence for the assertion it may derive from.
* **Benchmarking (E04).** Pairing is level H: a pairing named in the prediction document is candidate evidence only. Every claim
  of a prediction is examined; duplicate claims to one deployment with incompatible decisions are `pairing_claims_conflicting`; a rejected claim to a *different* deployment does not by itself invalidate an independently verified pairing to the correct deployment;
  predicted values must be finite, non-negative for a maximum component PPV, and consistent in text, number and unit.
  Independence is documented or unresolved, never inferred from a differing value.

## 10. Operational acceptance requirements carried forward (M7 research integration)

M4E supplies eligibility populations; the following M4A requirements are not implemented here and are carried to M7
(no analysis-specification engine and no new governance architecture is built now): analysis-specific variable and feature
requirements; applicable timestamp verification; source provenance and independence (the complete procedure needs
organisational approval); open review flags affecting used variables; full snapshot integrity verification before validated
dataset access; final scientific approval of the operational rule definitions. Historical workbook integration and direct
historical PPV qualification remain part of M6. The descriptive scope remains vibration velocity; no document completeness score exists.

## 11. M6: historical evidence under `er1` (`4.dev-m6.1` snapshots)

The `er1` definition (rules, reason codes and hash) is unchanged. The evaluator applies it to the evidence M6 adds:

* **Directly reported maximum.** A maximum component PPV stated by an instrument is a primary target, as the rule already
  says ("or reported as such"). It needs the same human verifications and no waveform or component set. No current
  extractor produces this metric from a real document, so the path is proven with synthetic evidence only.
* **Negative number.** A maximum component PPV cannot be negative: such a value is preserved but is never a target
  (`no_empirical_vibration_measurement` when it is the only one; `repeated_assertions_disagree` beside another value of
  the same recording). The documentary populations still list it as an assertion. This reading needs approval with
  `er1`.
* **Register transcriptions** enter the `pop.*` populations and the documentary descriptive rule. They name no
  deployment or recording, so they never produce a primary, distance or benchmarking observation.
* **Currency.** No rule looks at whether a source is current, retained or superseded. The population assessment reports
  them apart; an exclusion or ranking rule would be a new scientific policy (M7).

## 12. Rule set `er2` (M6 R2, `4.dev-m6.2`; implementation approved, not approved for operational use)

`er1` is unchanged and still evaluates its own snapshots. `er2` (`development_unapproved`) is `er1` plus:

* **Primary target.** Finite and non-negative stated and canonical values, for the target and every item it was computed
  from; an instrument-reported value or a derivation by rule; exactly one canonical value. Invalid values are never
  dropped or repaired. Reasons `target_value_invalid`, `component_value_invalid`, `competing_target_invalid`,
  `target_not_qualified`, `no_canonical_target`.
* **Prediction origin.** `unidentified` is `unresolved` (`prediction_origin_unidentified`), never a benchmark.
* **Currency.** `status` is the historical qualification. `evidence_currency` (`current`, `superseded`,
  `retained_missing`, `mixed`, `unresolved`) covers the selected and the supporting sources;
  `current_research_status` turns `eligible` into `unresolved` unless it is `current`. Nothing is invalidated, retired or
  ranked.

**Mandatory before M7 operational acceptance.** Negative and non-finite values are still `eligible` in the descriptive
vibration rules and `pop.numerical_measurements`. They must stay preserved as evidence but must not enter validated
physical vibration statistics, and validated descriptive access must not rely only on these flags (`M6_STATUS.md`
section 7).

Details and limitations: `M6_R2_CORRECTIONS.md`.
