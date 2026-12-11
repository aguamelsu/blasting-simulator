# Measurement comparison (M4C, rule set `cm3`)

Implements architecture revision 3 §1 (L3 comparisons), §6 (uncertainty), §8 (fingerprints) and Addendum A.7 (M4C).
Code: `abc_pipeline/measurement/` (`quantities.py`, `compare.py`, `tables.py`). Development schema `4.dev-m4c.2`.
Rule set `cm3` supersedes the review candidates `cm1` (schema `4.dev-m4c.1`) and `cm2`; see "Versions" below.

## Principles
* Instrument measurements are the primary empirical evidence. Engineering-document values are **transcriptions**, never
  new independent measurements. Supplier predictions are not handled here (M4E) and are never treated as measurements.
* Nothing is altered: `deployment_measurements`, `field_assertions` and the Milestone-2 `measurement_reconciliation`
  stay exactly as ingested; M4C rows reference them by key. A discrepancy stays recorded whatever a human decides.
* `build(dataset)` is a pure, deterministic function of the 16 schema-3 tables (order-independent, input not mutated).
* Numerical consistency is never physical validity, independent verification, proof of event association or research
  eligibility. `automated_status` is a numerical status only.
* Downstream research must respect this qualification: unresolved, provisional, `not_assessed` and
  `quantity_definition_unresolved` results (e.g. NOMIS values whose channel assignment is unreliable) are not verified
  measurements. Status: approved 2026-12-11 (`M4C_STATUS.md`).

## Reused (not duplicated)
| Existing | Use in M4C |
|---|---|
| `reconcile.py` + `measurement_reconciliation` (M2) | rows with a waveform counterpart are **adopted unchanged** (method `m2_reported_vs_waveform`): values, difference, tolerance and basis copied, status mapped (`match_within_precision` → `consistent`, `mismatch` → `inconsistent`) |
| `field_assertions` `reported.<metric>.<channel>` (M2/M3) | printed text (decimal precision) of every instrument-reported value |
| `field_assertions` `report.*` (M3 extractors) | engineering transcriptions; the M3 serial-mention link to a deployment |
| source-specific component evidence (M2/M3 extractors) | expected components of a maximum: NOMIS printed channel header (`channel_names`), Instantel waveform columns (`waveform_registry.channel_names`), Instantel PDF Sensor Check channels (see below). `deployments.component_scheme` is **not** used |
| `units.py` labels/factors | same labels and factors, restated as exact rationals with a physical dimension (consistency tested) |
| `waveform_registry.deployment_link_status` | association basis of waveform-derived values |
| governance (M4B) | decisions on comparisons, fingerprint `fp2`, lifecycle `lc1` and authority `am1` unchanged |

## Tables (development schema `4.dev-m4c.2` = `4.dev-m4b.1` + 3 tables)
* `measurement_characteristics` - one row per measurement item: instrument-reported or waveform-derived measurement,
  engineering transcription, or a maximum component PPV derived from one source's complete component set. Quantity,
  printed text and exponent, documented unit, exact canonical value, provisional acquisition reference, evidence role.
  Instrument resolution and physical uncertainty columns exist and are **NULL** (no source documents them).
* `comparison_methods` - exact canonical definitions (and SHA-256) of `m2_reported_vs_waveform` (v1),
  `printed_precision` (v2), `rounding_check` (v2) and the rule set `cm3`.
* `comparisons` - one row per compared pair (see below).

## Quantities (never interchangeable)
`component_ppv` (one native component), `max_component_ppv` (largest component PPV of one recording in one source),
`peak_vector_sum` (peak of sqrt(sum v_i^2); **not** max component PPV), `zero_crossing_frequency`,
`dominant_frequency`, `peak_air_overpressure`, `peak_sound_level`, `peak_acceleration`, `peak_displacement`,
`time_of_peak`, and the undocumented `vibration_velocity_unspecified`, `frequency_unspecified`,
`air_overpressure_unspecified`, `sound_level_unspecified`. NOMIS "Frequency" and every engineering transcription carry
an undocumented quantity: the documents do not say whether a "vibration reading" is a component PPV, the maximum
component PPV or the peak vector sum. An axis label printed next to a value is kept as raw text only.

## Derived maximum component PPV (C01, C02)
**Expected components - independent of observed PPV availability (R3).** The expected component set of a maximum is
taken only from the **reporting source's own recorded evidence that does not depend on which PPV values are present**:
| Source (`source_registry.doc_type`) | Evidence of the expected geophone components |
|---|---|
| `nomis_event_report_pdf` | the printed channel header line, stored verbatim in field assertion `channel_names`; geophone components = the names printed before the microphone label `Air Overpressure` (a header not ending with that label is unresolved) |
| `instantel_csv_full_header` | the recorded sample columns of the source's waveform file (`waveform_registry.channel_names`, also via `duplicate_source_ids`), minus microphone columns (names beginning `Mic`, the extractor's own microphone rule) |
| `instantel_event_report_pdf` | the channel names printed in the "ISEE Triaxial Geophone" section header, as recorded per channel by the Sensor Check rows (`sensor_check_result` / `sensor_check_frequency` / `sensor_check_overswing_ratio .<channel>`) |
| any other source | none: no maximum |

`deployments.component_scheme` is **not** used: the NOMIS extractor builds it from the count of unit-bearing PPV values
and the Instantel CSV extractor from the `<channel>PPV` keys present, i.e. from the very values whose completeness is
being tested; it is also deployment-level, not recording-specific. A scheme is never inherited from another recording
or source. Evidence is never derived from the observed component values.

A maximum is derived for (deployment, recording reference, source) only when
1. the source's evidence names the expected components (non-empty, no repeated or case-equal names). No component
   count is assumed: a documented triaxial geophone requires all three, a documented two-component instrument two;
2. the source reports exactly those components, once each, and no other;
3. every component has a printed value, a known printed precision and a documented velocity unit (equivalent units are
   converted exactly);
4. all components carry the same stated recording reference (not `-`), the source reports only that recording, and no
   other instrument source of the same recording documents a different component set (conflict -> none derived);
5. for a NOMIS report, the channel labels are not possibly shifted (below).

**NOMIS channel assignment.** The NOMIS extractor (M3) assigns values to channel names by position among the
unit-bearing values; a missing (`N/A`) geophone value therefore truncates the geophone list and can shift every later
label (e.g. `0.011 in/s N/A 0.033 in/s` stores 0.033 as Transverse). When the printed header names more geophone
components than PPV values were extracted, or the header cannot be read, **every** value of that report keeps its
number and printed text, but its channel is not established: `quantity_status = undocumented`, qualifier
`channel assignment unreliable: ...`; its comparisons are `quantity_definition_unresolved` (reason
`channel_assignment_unreliable`), with no automated conclusion. The ingested records are not changed.

Otherwise nothing is derived; the component measurements remain as they are. No "partial maximum" quantity exists.

**Precision.** Value `max(v_i)` in in/s. Its precision is the **derived numerical precision bound**
`u_max = max(u_i)` over **all** components (canonical printed resolutions), not the resolution of the selected
component. If `|x_i − v_i| ≤ u_i` for every component then `|max(x_i) − max(v_i)| ≤ max(u_i)` (for the component j
attaining max(x_i): max(x_i) = x_j ≤ v_j + u_j ≤ max(v_i) + max(u_i), and symmetrically). The bound assumes only that
each printed value is within its own resolution of the value it represents (true for round-to-nearest, truncation and
ceiling). It is stored with `precision_status = derived_precision_bound`, `value_text` / `printed_exponent` NULL: it is
not a printed value, an instrument resolution or a physical uncertainty. Ties name every winning channel. References to
every contributing component are kept in `derived_from_json`.

## Units
A unit is taken only from the unit text documented with the value. Conversions use exact rational factors (mm/s ÷ 25.4,
ms ÷ 1000; label-only renames) evaluated with **finite-precision decimal arithmetic (34 significant digits)**: a factor
such as 1/25.4 is not a terminating decimal, so canonical values and resolutions converted from mm/s are rounded at the
34th significant digit. Absent or unrecognised units → `unit_unresolved`; a unit of the wrong dimension →
`incompatible_units`; `dB` (weighting undocumented) is not equated with `dB(L)`. Nothing is inferred from other rows,
magnitude or instrument convention.

## Precision, tolerance, rounding, uncertainty (kept distinct)
| Quantity | Where | Rule |
|---|---|---|
| Printed precision | `printed_exponent`, `printed_resolution_canonical_text` | 10^exponent of the printed decimal text ("0.0250" → 1e-4); spreadsheet numbers whose display format is not captured have unknown precision |
| Derived precision bound | `printed_resolution_canonical_text` with `precision_status = derived_precision_bound` | max(u_i) of the components (above) |
| Instrument resolution | `instrument_resolution_*` | NULL (undocumented) |
| Comparison tolerance | `comparisons.tolerance_*` | `printed_precision` v2: u_a + u_b in the canonical unit, inclusive; M2 rows keep their M2 tolerance. A method parameter, **not** an uncertainty |
| Physical uncertainty | `uncertainty_*` | NULL (undocumented); never filled from a tolerance |
| Statistical uncertainty | — | analyses only |
| Prediction uncertainty | — | M4E |

The printed-precision bound assumes **no** rounding convention. `rounding_check` (v2, diagnostic) additionally evaluates
two explicitly **hypothetical** conventions for directly printed values:
* round-half-to-nearest: closed interval `[v − u/2, v + u/2]`. Both tie boundaries are included because the tie
  convention is not documented: a conservative hypothetical diagnostic;
* truncation toward zero (C03): `[v, v + u)` for v > 0, `(v − u, v]` for v < 0 and `(−u, u)` for v = 0. Values are
  treated as signed; no physical-domain restriction is imposed (for two non-negative printed values the result is the
  same as when the true values are restricted to x ≥ 0). Open bounds are respected when intersecting.

For a pair involving a derived maximum the diagnostic is `not_applicable` (the maximum was not itself rounded by an
instrument). Rounding compatibility is not physical agreement. An uncertainty-based test
`|a−b| ≤ k·sqrt(u_a²+u_b²)` runs only with documented standard uncertainties **and** documented independence; values
from one acquisition are never treated as independent, so no combined uncertainty is computed.

## Provisional associations (C04)
`deployment_id + recording_ref` is a legacy, **provisional** recording reference (`acquisition_status =
provisional_reference`): a reused recording counter or a matching reference alone does not establish a verified
physical recording identity. No M4C status means "verified": verified recording identity is M4D, research eligibility
M4E. Association statuses:
| `association_status` | Meaning |
|---|---|
| `provisional_recording_reference` | both items carry the same provisional recording reference |
| `provisional_amplitude_match` | waveform-derived value of a waveform tied to the deployment only by matching its amplitudes to the report (`corroborated_by_report`) |
| `unresolved` | an item's recording or deployment is not stated; nothing numerical is compared |

A transcription takes a recording reference only when M3 linked its document to a deployment (instrument serial
mention) **and** that deployment has exactly one stated recording reference (provisional single association).
Event-level transcriptions (e.g. spreadsheet cells) stay `deployment_unresolved`.

M4D (`4.dev-m4d.2`) adds `recording_evidence_links` (every measurement, waveform, transcription and derived value ->
candidate recording group and document, or why none) and `comparison_identity_applicability` (whether a comparison's
items may be read as one acquisition given the identity in effect). cm3 and its numerical results are unchanged: the
applicability is a separate, current scientific judgement. M4E consumes the effective identity and this applicability, not merely numerical verification decisions (an inconsistent comparison is dispositioned only by a rejection, a not-applicable decision, or a verification the current identity supports; `ELIGIBILITY.md` section 7). Established recording identity may still require an
engineering decision (`M4D_STATUS.md`).

## Pairing and dependence
Pairs are formed only within one event and never between two different stated recording references; identical values
never cause a pairing, merge or pooling.
| Relationship | Pair | Dependence |
|---|---|---|
| `same_acquisition_derived` | instrument-reported vs waveform-derived (adopted M2 row) | same acquisition, not independent |
| `same_acquisition_repeated_report` | two instrument documents, same deployment, recording reference, channel, metric | same acquisition |
| `transcription_of_report` | engineering transcription vs instrument-reported / derived max | a copy, not a measurement |
| `repeated_transcription` | two transcriptions, different documents | unknown origin |
| `unresolved` | any of the above whose recording is not stated | not compared numerically |

**Circularity and conditional association (C05).** When a waveform was linked to a deployment by matching its ppv /
peak-pressure peaks to the report (`corroborated_by_report`), agreement on those metrics is circular
(`association_depends_on_compared_values = true`). Every other metric of that waveform rests on the same amplitude
match (`association_status = provisional_amplitude_match`, reason `association_supported_only_by_amplitude_match`). In
both cases the numbers and the M2 outcome are kept, but `automated_status = not_assessed` and review is required: such
agreement is never presented as independent physical corroboration. The M2 rows themselves are unchanged.

## Outcomes (precedence; every applicable reason listed in `reason_codes_json`)
1 `missing_numerical_evidence` - 2 `insufficient_association` - 3 `incompatible_units` - 4 `incompatible_quantities`
(different quantities or components) - 5 `quantity_definition_unresolved` - 6 `unit_unresolved` - 7 `unresolved`
(no usable printed precision) - 8 `consistent` / `inconsistent`.
`automated_status`: `automated_consistent` / `automated_inconsistent` only for 8 and only when the association is not
`provisional_amplitude_match`; otherwise `not_assessed`. For `quantity_definition_unresolved` with a stated association,
`numerical_coincidence_json` states whether the numbers coincide within printed precision, explicitly **not** an
equivalence conclusion.

## Differences
`signed_difference = value_a − value_b`, with the roles in `difference_definition`: reported − waveform-derived (M2
convention); transcribed − instrument original; otherwise items ordered by id (no reference). Relative difference
`(a−b)/b` only for `transcription_of_report` (b is the original) and only when |b| > tolerance
(`reference_indistinguishable_from_zero` otherwise); `no_reference_established` for every other relationship.

## Governance
* Fingerprint `fp2` = `fp1` unchanged + measurement characteristics, comparisons and comparison methods; adds the target
  kind `comparison` for `measurement_validity_numerical`. Its definition is static: a rule change enters every affected
  fingerprint as evidence (the `comparison_method` items and the `method_set` column) and makes decisions stale; it
  never redefines fp2. Relevant changes (printed text and precision, also of a non-winning component of a derived
  maximum, unit, quantity qualifier, derived value, rule definition) change fp2; administrative changes (file names,
  paths, run ids, parser versions, explanation texts, row order) do not. `fp1` decisions are evaluated by `fp1` forever.
* A new decision may not use a fingerprint version older than the adopted policy's (no fp1 bypass of the M4C evidence
  once the policy names fp2); recorded decisions are not affected.
* **Actual M4C scientific decisions must be taken under an adopted policy naming `fp2`.** Under an `fp1` policy a new
  decision on a measurement may legitimately use `fp1`, whose evidence omits the M4C characteristics and comparisons.
  Historical `fp1` decisions keep their `fp1` interpretation.
* A human disposition of a comparison is an ordinary decision (data reviewer / engineering authority, evidence type
  `comparison_record`, am1). An outcome decision is refused for a comparison whose outcome is
  `quantity_definition_unresolved`, `unit_unresolved` or `insufficient_association`: a `measurement_validity_numerical`
  decision cannot establish an undocumented quantity definition, a unit or an association (notes remain possible).
  The pipeline cannot author a decision.

## Versions
| Identity | Status |
|---|---|
| `4.dev-m4c.1`, rule set `cm1` | first review candidate; frozen, unchanged, **superseded**; never published to a persistent database or referenced by a governance record; not read or written by `devstore` (its rule set is no longer implemented) |
| `4.dev-m4c.2`, rule set `cm2` | second candidate (R2); schema retained, rule set superseded |
| `4.dev-m4c.2`, rule set `cm3` | current: table definitions unchanged (no new schema identity; the per-row `method_set` column records the rule set), component evidence rule changed |
| `fp2` | not released before this correction (no governance record uses it); corrected to a static definition and pinned by its hash in `tests/test_m4c_corrections.py` |

## Limitations
* Quantity definitions of transcriptions stay unresolved; a dedicated authority dimension is deferred until the
  research-eligibility requirements establish its necessity.
* All associations are provisional until M4D (`recording_id`).
* Extractor debt (not changed, production not reingested): the NOMIS extractor's positional channel assignment and the
  `component_scheme` built from available values by the NOMIS and Instantel CSV extractors. M4C does not rely on
  either; correcting the extractors belongs to a later reingestion (M5).
* Waveform-derived values have no printed text in the tables; their precision enters only through adopted M2 rows.
* Printed text of instrument-reported values is the M2/M3 rendering of the parsed number with its printed decimals.
* `historical_measurements` is empty (M5/M6); historical workbook rows are not compared.
