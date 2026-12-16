# M7 scientific eligibility: rule set `er4`

**Proposed. Not approved for operational use.** Builds on `ELIGIBILITY.md` (`er1`) and the current-qualification rule of
M6 (`er2`); only the differences and the final picture are given here. `er3` is the reviewed form of M7; `er4` adds the
corrections of its independent review (section 2a). There is no universal "eligible" flag: every
purpose has its own profile.

## 1. Kept apart

| Level | What it is | Where |
|---|---|---|
| documentary assertion | what a document states | `field_assertions`, `pop.value_assertions` |
| numerical representation | the number parsed from it | `measurement_characteristics` |
| established unit / quantity definition | documented, never inferred | `pop.established_units`, `pop.established_quantity` |
| mathematically valid value | finite, parseable, sign allowed for the quantity | `pop.numerical_measurements` |
| physically valid value | also not an unconfirmed documentary zero | `descriptive_vibration/...` |
| scientifically qualified observation | the purpose profile is met | `primary_event_receiver_ppv`, ... |
| operationally approved observation | qualified **and** the analysis is approved under real governance | `research.validated` with `operational_status = operational` |

Human verification cannot make an invalid value valid.

## 2. Value validity

| Quantity | Negative | Non-finite or unparseable | Zero |
|---|---|---|---|
| component PPV, maximum component PPV, peak vector sum, frequencies, peak air overpressure, acceleration, displacement | invalid (excluded) | invalid | instrument or derived: valid; transcribed from a document: not established |
| velocity or air pressure of undocumented definition | unresolved (its sign cannot be judged) | invalid | same |
| decibel levels, time relative to trigger, waveform samples | valid (signed) | invalid | valid / same |

* A derived value is no better than its components; an invalid component is not dropped to obtain a maximum.
* Original text, number and unit are kept in every case; placeholders (`0`, `-`, `>100`, `N/A`) stay as written and
  register zeros and markers are not numerical measurements at all.
* A documentary zero stays unresolved: no governance target can verify a document assertion as a physical measurement.
* Invalid values are listed with their status in `pop.value_assertions`, and flag their source
  (`invalid_value_in_document`) and recording (`recording_has_invalid_value`).

Correction closed by this rule set: under `er2` a negative, `NaN` or infinite maximum PPV was refused for the primary
target but still counted in the descriptive, numerical and unit populations.

Reason codes added: `value_non_finite`, `value_negative_magnitude`, `value_sign_not_interpretable`, `value_unparseable`,
`value_zero_unconfirmed`, `value_assertion_listed`, `invalid_value_in_document`, `recording_has_invalid_value`.

## 2a. Corrections in `er4`

| Subject | `er3` | `er4` |
|---|---|---|
| physical waveform amplitude | a recognised unit on every channel, of any quantity | a documented definition for every channel and a unit **of that channel's quantity** |
| sampled signal | a positive rate, including infinity | a finite positive rate |
| a number outside the range of the output type (e.g. `1e-999`) | valid; served as `0.0` | not usable (`value_not_representable`); the stated text is kept |

Documented channels (the supported waveform export): `Tran`, `Vert`, `Long` measure ground velocity; `Mic`, `MicL`
measure air pressure; names are compared without case and each may appear once. Nothing is inferred from sample
values. Outcomes for physical amplitude: `channel_definition_unknown` (unknown or repeated name),
`amplitude_unit_unknown` (missing, too few, too many or unrecognised units), `amplitude_unit_incompatible`
(a unit of another quantity; conflicting evidence). All three leave it *unresolved*; content and sampled-signal
eligibility are not affected. Samples are signed and no sign condition applies.

Four levels stay separate: the numbers exist (content); they are a sampled signal (rate); their amplitudes have a
documented physical unit (physical amplitude, not a human statement); a person verified it for a research use (an
analysis specification with `required_verifications`, verified on the waveform's receiver deployment).

Reason codes added: `channel_definition_unknown`, `amplitude_unit_incompatible`, `sampling_rate_invalid`,
`value_not_representable`.

## 3. Profiles

Primary target: **maximum component PPV in in/s**; grain: one physical event-receiver deployment with exactly one
defensible canonical value.

| Profile | Grain | Requires | Does not require |
|---|---|---|---|
| source inventory | source | registered document | anything else |
| documentary value inventory | measurement item | a represented value | validity |
| numerical / unit / quantity populations | measurement item | a mathematically valid value; then unit; then definition | human verification |
| descriptive, documentary | measurement item | physically valid value, defined velocity quantity, compatible unit, not a prediction | identity, association |
| descriptive, physical observation | recording | established recording identity, a physically valid documented item | human verification of physical validity |
| **primary event-receiver PPV** | receiver deployment | maximum PPV derived from a complete documented component set or reported as such; one established recording; human verification of event association, deployment association, unit and physical validity; one distinct canonical value; no open discrepancy | waveform, coordinates, timestamp verification |
| distance-vibration | receiver deployment | primary; one documented distance with unit, one definition or agreeing definitions | charge weight (no scaled-distance law is applied) |
| waveform content | waveform | samples, named channels, consistent count | units, rate |
| sampled signal | waveform | content and a documented sampling rate | amplitude units |
| physical amplitude | waveform | content, a documented definition and a unit of its quantity on every channel | human verification (open question, section 6) |
| supplier benchmarking | prediction | supplier origin, documented independence, maximum PPV with unit and valid value, human-verified pairing to exactly one qualified deployment | - |

Current research use additionally requires current evidence (`er2`, unchanged): the selected values, contributing
components, associations, supporting documents, decisions, predictions and counterparts. A benchmark needs both sides
current. Replaced or removed evidence stays historical; a newer file is not assumed to correct an older one.

Never selected automatically: among several recordings, several distinct maxima, conflicting reports, direct against
derived values, distance definitions or document versions.

## 4. Analysis specifications

`abc_pipeline.research.AnalysisSpec`: name, purpose, profile (`rule_id`), grain, quantity, canonical unit, required
variables, extra verifications, blocking review flags, rule set, version. It can only add requirements. Its identity is
the hash of those fields; approval names that hash and the rule hash (`M7_GOVERNANCE_GUIDE.md`).

## 5. Historical compatibility

`er1`, `er2` and `er3` are unchanged (hashes asserted by test). A snapshot is always verified and reproduced with the rules it
was published under: `er3` for schemas `4.dev-m7.1` and `4`, `er4` for `4.dev-m7.2` and `5`, `er5` for `4.dev-m7.3` and `6`
(M7 R4). Validated access requires `er5`: publish a new snapshot to evaluate older evidence under it. `er3` and `er4`
snapshots remain reproducible and are labelled as superseded rules. Result identifiers carry the rule set (`er5_...`).

## 5a. Rule set `er5` (M7 R4)

`er5` is `er4` plus one gate, so `er4` stays frozen (hash starts `dc8dfcaa`).

| Subject | `er4` | `er5` |
|---|---|---|
| `waveform_sampled` / `waveform_physical` of a waveform whose deployment link is only `corroborated_by_report` (metadata inherited through an amplitude match) | eligible on the circular association alone | **unresolved** (`waveform_association_not_established`) until an authorised human verification of dimension `deployment_identity` on the waveform exists; rejected -> ineligible; stale when the evidence changes |
| waveform with its own header (`documented_in_file`), `waveform_content`, exploratory access, `physical_observation` rows | unchanged | unchanged |

`waveform_association_circular_amplitude_match` remains a limitation: it records that the association depends on the compared
values and is never evidence of independence. Independent documentary evidence (the file names its own instrument) or an
authorised human verification qualifies the waveform; nothing is excluded indiscriminately. Instrument measurements that
are independent of the association are not touched.

Derived maximum component PPV (comparison method set `cm5`): a complete component set may be documented by the printed
geophone header of an Instantel report (Sensor Check stays separate quality information), and a NOMIS report that
identifies no recording yields a REPORT-LOCAL derivation (no recording group, no acquisition key, never promoted to an
event-receiver observation). Under `cm5` every derivation (Sensor Check basis, printed-header basis, report-local) requires finite,
non-negative, unit-compatible values and a single documented component set (identical repeated headers count once, different
ones document nothing); a peak vector sum never substitutes the maximum component. `cm3`/`cm4` keep their frozen behaviour. See `M7_R4_IMPLEMENTATION_REPORT.md`.

## 6. Open scientific decisions (not made here)

* Whether physical waveform amplitude should require human physical-validity or unit verification.
* Whether, and how, a documentary zero can ever be established as a measured zero.
* Source priority, conflict tolerances, selection among repeated recordings, equivalence of distance definitions.
* Sample sizes, error statistics, outlier handling, any safety or compliance threshold.
