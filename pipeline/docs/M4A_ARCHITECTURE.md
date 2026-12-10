# Milestone 4A - scientific reconciliation architecture, revision 3 (DESIGN ONLY, not implemented)

| | |
|---|---|
| Status | **Approved** with the corrections in Addendum A. M4B implemented and approved on 2026-12-10 (`M4B_STATUS.md`). No real ledger, authority record or decision exists. |
| Baseline | commit `3408572` (local), project snapshot `52afa2fb49728ad2`, schema version 3 |
| Supersedes | revision 2 (archived byte-exact in `docs/archive/M4A_ARCHITECTURE_rev2.md`, which also contains revision 1, sections 1-15) |
| Governing text | this document. Where it differs from revisions 1-2, revision 3 governs; every earlier requirement that is not changed below is retained (traceability in section 0.2). |
| Authorised work | M4A design and M4B (development schema `4.dev-m4b.1`, approved 2026-12-10). M4C-M4E, production schema 4, production migration and any real governance record are **not** authorised. |

Stages: **M4A** architecture (this document) - **M4B** frozen historical schemas, governance storage, review decisions
and evidence - **M4C** cross-document measurement reconciliation - **M4D** deployment and recording identity - **M4E**
purpose-specific research eligibility and validation. Each stage needs separate approval.

Scope limit (unchanged): no operational explosive design, firing-sequence simulation or optimisation. Engineering
documents and templates are preserved evidence only; no undocumented engineering parameter is inferred.

---

## 0. Change log and traceability

### 0.1 Revision 2 -> revision 3

| # | Area | Revision 2 | Revision 3 | Section |
|---|---|---|---|---|
| 1 | Deployment ids for split deployments | minted as `event__instrument#<n>` (sequential, permanent) | immutable internal id `dep_<hash of minting decision>`; `#<n>` is only a display label | 3.3 |
| 2 | Recording id | `deployment_id + "__rec_" + sha1(...)`: encodes the deployment, so correcting the association would change the id | `rec_<hash of event, instrument, instrument-own recording reference>`: independent of the deployment | 3.3 |
| 3 | Recording-to-deployment link | implicit column `recording_id -> deployment_id` | explicit association table with origin, status and decision references; corrections add rows, never replace | 3.4 |
| 4 | Scientific observation / pooling | "no pooling while unresolved" | defined unit of observation; aggregation only by a named, versioned method declared by the analysis | 3.5 |
| 5 | Eligibility targets | deployment only | deployment, recording, measurement, measurement-prediction pair, historical workbook row, analysis specification | 7 |
| 6 | Supplier benchmarking | no prediction entity | `predictions` and `measurement_prediction_pairs`; new dimension `prediction_pairing` | 3.2, 5, 7 |
| 7 | Validated statistical research | generic "H" | per declared analysis specification: verified target and every used feature; geographic/timestamp only if used | 7.3 |
| 8 | Uncertainty | tolerance vs uncertainty only | six distinct quantities with separate storage and rules | 6 |
| 9 | Authority evaluation | at `recorded_at_utc` | at the authority-registry **position** named by the decision, cross-checked against the grant's validity interval; retroactive revocation explicit, never silent | 9.4 |
| 10 | Bootstrap / single administrator | "no self-grant; bootstrap entry" (contradicted the proposed owner holding two roles) | multi-role bootstrap entry with external approval evidence; later grants need a second administrator **or** recorded external approval | 9.3, 9.4 |
| 11 | Ledger location | `pipeline/decisions/*.jsonl` + `pipeline/decisions/authorities.jsonl` | `pipeline/decisions/review_decisions.jsonl`, `pipeline/governance/authorities.jsonl`, `pipeline/governance/policy.toml`; Git-ignored; outside the output directory | 10.1 |
| 12 | Policy file | not covered | `policy.toml` is adopted by a registry entry carrying its hash; an unadopted policy is refused | 10.3 |
| 13 | Append, recovery, backup | "one writer assumed" | full protocol: lock, atomic append, head file, quarantine-based explicit recovery, versioned verified backups | 11 |
| 14 | Snapshot vs governance | ledger copied into snapshot | governance manifest (ledger/registry head, policy hash, all method/rule versions) is part of the snapshot id; byte-exact ledger lines stored | 12.1 |
| 15 | Stored vs derived states | open question | `decision_effects`, `dimension_states`, `eligibility_results` are **materialised in the snapshot** (reproducible inspection under the code and rules that produced them) and exposed through views | 12.1 |
| 16 | Historical schemas | technical debt | frozen definitions v1-v4, reconstructed v1/v2 from existing snapshots, exact validation, migration test design (M4B prerequisite) | 13 |
| 17 | Rollback | "keep pointing CURRENT.json at the old snapshot" | explicit rollback with pin, governance-lag reporting, inspection vs rebuild modes | 12.3-12.5 |
| 18 | Assertion id hash | `sha1(...)` | `sha256(...)`, first 32 hex, versioned with the fingerprint algorithm | 8.2 |
| 19 | Lifecycle precedence | statuses listed | total evaluation order, `reaffirm`, supersession eligibility, stale-conservatism rule, cycle handling | 4 |
| 20 | Confidentiality checkpoint | commit scope proposal (now executed) | current Git state, push status, tracked CSV status | 14 |

### 0.2 Requirements retained from revisions 1-2 (unchanged in substance)

Evidence layers L0-L7 and their mutability (2); nothing auto-approved, the pipeline never writes ledger decisions (4, 9.1);
original values, units and discrepancies are never altered by a decision (2, 4.6); separate quality dimensions with
`automated_status` / `human_status` / `effective_status` (5); numerical consistency never raises physical validity,
installation, calibration or association (5, 6); roles are scopes not ranks (9.1); identity vs claimed vs granted role
(9.2); no self-grant except the flagged bootstrap (9.3); revocation is a new entry (9.4); ledger order, never time,
determines processing and never resolves conflicts (4); backward-only references make cycles impossible (4.3); stale
superseding / withdrawn superseding decisions never reactivate a predecessor (4.5); evidence items with stable ids and
content hashes, canonical serialisation, versioned fingerprints re-evaluated under their own version (8); in/s primary
unit, no inferred units or time zones, comparison tolerance is not uncertainty (6); existing identifiers preserved (3.3);
missing waveform does not invalidate a reported value (7); validated access requires full integrity verification (7.4);
thresholds are data in versioned rule files (7.5); synthetic-only automated tests (15); the read-only real-event
validation plan (16).

---

## 1. Evidence layers

| # | Layer | Nature | Stored as | Mutability |
|---|---|---|---|---|
| L0 | Source documents | bytes | raw files + `source_registry` (SHA-256) | immutable |
| L1 | Source assertions | what a document states, with locator | `field_assertions`, `deployment_measurements` (`instrument_reported`), `predictions` | immutable per source; a new extraction version adds rows, old rows kept |
| L2 | Waveform-derived measurements | computed from stored samples with a named method | `deployment_measurements` (`waveform_derived`) | recomputed deterministically each run |
| L3 | Automated comparisons | numeric/semantic comparison with an explicit tolerance basis | `comparisons` | recomputed each run |
| L4 | Review flags | machine-raised "needs a human" markers | `review_flags` | regenerated; auto-clear never deletes history |
| L5 | Human review decisions | authority + evidence + reasoning about one target | ledger -> `review_decisions` | **never edited or deleted**; superseded/withdrawn by new entries |
| L5g | Governance | who may decide what; adopted policy | authority registry -> `authority_events` | append-only; revocation/amendment by new entries |
| L6 | Curated scientific values | proposed value per field with its basis | view `curated_values` = f(L1, L2, L3, L5) | derived; never written over L1/L2 |
| L7 | Research eligibility | per target x purpose, with reasons | `eligibility_results` (materialised per snapshot) | derived; cannot be edited |

Rules (retained): L1-L3 are never altered by L5; the original discrepancy stays queryable (`comparisons` keeps
`inconsistent` after a human accepts one side); L6/L7 are reproducible from a snapshot; `human_verified` exists only as a
consequence of a valid, active ledger decision.

## 2. Entities and relationships

| Entity | Meaning | Identifier (permanent) | Human label |
|---|---|---|---|
| physical event | one blast | `event_id` (existing, user-assigned folder name, verbatim) | same |
| instrument | one physical device | `instrument_id` = `vendor:serial` (existing) | same |
| receiver deployment | one instrument placed at one position/configuration for one event | `deployment_id`: existing `<event_id>__<instrument_id>` kept verbatim; new ones `dep_<16 hex>` | `deployment_label` (e.g. `<instrument> #2`) |
| recording | one trigger record held by the instrument | `recording_id` = `rec_<16 hex>` (new) | instrument's own reference as printed |
| waveform | one stored sample file | `waveform_id` (existing, `<event_id>__<fingerprint16>`) | file name history |
| reported measurement | a number a document attributes to a recording or deployment | existing measurement key + `assertion_id` | - |
| waveform-derived measurement | computed from a waveform with a named method | existing measurement key | - |
| prediction (new) | a documented predicted value (e.g. supplier vibration prediction) | `prediction_id` = assertion-based content id | - |
| measurement-prediction pair (new) | a claimed correspondence between a measurement and a prediction | `pair_id` = hash of both ids | - |

```mermaid
erDiagram
  events ||--o{ deployments : "1 to 0..n"
  instruments ||--o{ deployments : "1 to 0..n (many events, or several in one event)"
  instruments ||--o{ recordings : "recorded by"
  recordings ||--o{ recording_deployment_associations : "linked via (history kept)"
  deployments ||--o{ recording_deployment_associations : "linked via"
  recordings ||--o{ waveform_registry : "1 to 0..n"
  recordings ||--o{ reported_measurements : "1 to 0..n (no waveform required)"
  recordings ||--o{ waveform_derived_measurements : "1 to 0..n (needs waveform)"
  deployments ||--o{ reported_measurements : "recording unknown"
  source_registry ||--o{ field_assertions : "states"
  source_registry ||--o{ predictions : "states"
  reported_measurements ||--o{ measurement_prediction_pairs : "paired"
  predictions ||--o{ measurement_prediction_pairs : "paired"
  reported_measurements ||--o{ comparisons : "compared in"
  comparisons ||--o{ review_flags : "raises"
  review_decisions ||--o{ decision_evidence : "cites"
  review_decisions }o--o{ review_decisions : "supersedes (list, backward only)"
  authority_events ||--o{ review_decisions : "authorises (by registry position)"
  dimension_states ||--o{ eligibility_results : "inputs"
  eligibility_rule_sets ||--o{ eligibility_results : "version applied"
```

| Relationship | Cardinality | Rule |
|---|---|---|
| event -> deployment | 1 to 0..n | a deployment belongs to exactly one event, permanently |
| instrument -> deployment | 1 to 0..n | across events, and several in one event (moved / re-armed) |
| instrument -> recording | 1 to 0..n | a recording is always produced by exactly one instrument; known from the source |
| recording -> deployment | 0..1 **effective**, any number of historical association rows | may be `unresolved`; never guessed (3.4) |
| recording -> waveform | 1 to 0..n | a waveform belongs to at most one recording; unlinked waveforms stay `unresolved` |
| recording -> reported measurement | 1 to 0..n | **a reported measurement may exist with no waveform**; it remains a valid instrument-reported value |
| recording -> waveform-derived measurement | 1 to 0..n | only when a waveform exists |
| deployment -> reported measurement (recording unknown) | 1 to 0..n | `recording_id` NULL when the document does not identify the recording |
| measurement <-> prediction | n to m via pairs | a pair is a claim; it needs `prediction_pairing` verification for benchmarking |

## 3. Deployment and recording identity

### 3.1 Problem (unchanged)

`deployment_id = <event_id>__<instrument_id>` conflates (a) repeated recordings of one deployment and (b) distinct
deployments of the same instrument in one event. `DEPLOYMENT_SETUP_CONFLICT` only flags it.

### 3.2 Principles

1. Permanent identifiers are **immutable internal identifiers**; they never encode a sequence position or a mutable
   association. Sequential numbers (`#1`, `#2`) are human-readable labels only and may be re-labelled without any id change.
2. **Every existing identifier is preserved** verbatim: `event_id`, `instrument_id`, `deployment_id`, `waveform_id`,
   measurement keys, `source_id`. Existing deployment ids are already non-sequential natural keys and remain the
   permanent id of those deployments (`deployment_origin = legacy_natural_key`).
3. Historical associations are preserved: the association that existed in schema 3 (every recording of instrument *i* in
   event *e* belongs to deployment `e__i`) is backfilled as an explicit association row of origin
   `legacy_schema3`, kept forever even if later corrected.
4. Repeated recordings are never silently pooled (3.5). An unresolved association stays explicitly `unresolved`.
5. Only a valid decision (engineering authority, section 9) can create a deployment, split, merge or re-associate.
   The pipeline proposes, never decides.

### 3.3 Identifier construction

* `recording_id = "rec_" + sha256("rec1|" + event_id + "|" + instrument_id + "|" + canonical_recording_ref)[:16]`, where
  `canonical_recording_ref` is the instrument's own reference (event/recording counter, file serial) as printed, NFC,
  trimmed; when the instrument provides none, `"wf:" + waveform content fingerprint`; when neither exists (a report-only
  value without any recording reference) no recording is minted and the measurement keeps `recording_id = NULL`.
  The id does **not** contain the deployment, so correcting the association never changes it.
* `deployment_id` for a deployment created by a decision = `"dep_" + sha256("dep1|" + decision_id + "|" + ordinal)[:16]`.
  `decision_id` is itself a content hash (section 10.2), so the id is immutable and is reproduced identically by every
  rebuild from the same ledger. `deployment_label` (e.g. `<instrument> #2`) is assigned by the decision and is display-only.
* `pair_id = "pair_" + sha256(measurement key | prediction_id)[:16]`; `prediction_id` from the prediction's `assertion_id`.
* The `rec1`/`dep1` prefixes version the construction; a future construction gets a new prefix and never re-ids existing rows.

### 3.4 Recording-to-deployment associations and corrections

Table `recording_deployment_associations` (one row per *claim*, never updated):
`association_id` (hash of recording_id, deployment_id, origin, decision_id), `recording_id`, `deployment_id`, `origin`
(`legacy_schema3` | `automatic_single` | `decision`), `decision_id` (NULL unless origin = decision), `first_run_id`.

The **effective** association is derived (table `recording_deployment_effective`, materialised per snapshot):

| Situation | Effective status | Effective deployment |
|---|---|---|
| exactly one recording of the instrument in the event, one deployment, no decision | `automatic_single` | the legacy deployment |
| two or more recordings of the instrument in the event, no decision | `unresolved` | NULL (the legacy row stays as history) |
| active `same_deployment` decision covering the recordings | `confirmed_same_deployment` | the named deployment |
| active `distinct_deployments` / `reassign_recording` decision | `confirmed` | the deployment(s) the decision names or mints |
| decision stale, withdrawn without replacement, or disputed | `unresolved` (with reason) | NULL; the earlier association is **not** reinstated |

Corrections: a wrong association is corrected by a new decision that supersedes the earlier one and names the new
target. Nothing is deleted: the `legacy_schema3` row, the superseded decision and its association row stay queryable, and
`recording_deployment_effective.history_json` lists every claim in ledger order. A merge of two deployments is a
`same_deployment` decision; the absorbed deployment id remains (status `merged_into:<id>`) so old references resolve.

### 3.5 Scientific observation and pooling

* The **unit of observation** is one recording with an effective, non-`unresolved` association (or, for report-only values,
  one reported measurement of one deployment).
* Measurements of different recordings are never combined (mean, max, union of channels) by the pipeline. An analysis
  may aggregate repeated recordings only by declaring an aggregation method id/version in its analysis specification
  (7.3); the eligibility result records it.
* `unresolved` recordings are excluded by default from every purpose except exploratory waveform analysis, where they
  are included and labelled.

### 3.6 Evidence that may support identity decisions (unchanged)

Independent position/GPS per recording, sensor/setup file differences, installation notes, operator log, trigger-time gap
larger than the event, instrument recording counter.

## 4. Decision lifecycle (deterministic)

### 4.1 Decision actions

`verify`, `reject`, `accept_value`, `select_value`, `mark_not_applicable`, `note`, `same_deployment`,
`distinct_deployments`, `reassign_recording`, `confirm_pairing`, `reject_pairing`, `withdraw`, `reaffirm`.
The pipeline can create none of them.

### 4.2 Inputs and determinism

States are a pure function of (ledger prefix, authority-registry prefix, adopted policy, current evidence, fingerprint
versions, rule-set versions). Entries are processed in **ledger order** (`seq`); timestamps never order or resolve anything.

### 4.3 Evaluation order per entry (first failure fixes an inert status; the entry is always kept)

1. **Malformed** (`malformed`): fails the documented JSON schema. Appending refuses such entries, so finding one in the
   file is an integrity error reported by `verify` (it may indicate manual editing).
2. **Invalid reference** (`invalid_reference`): unknown target key, unknown evidence `source_id`, unknown or *later*
   referenced decision (supersedes / withdraws / reaffirm references must point to a smaller `seq`), a referenced decision
   with another target or dimension, or a reference to an entry that is itself `malformed`, `invalid_reference` or
   `unauthorized`. **Circular supersession** cannot be created through the append tool (backward-only references); if a
   cycle is found (edited file), every member of the cycle is `invalid_reference` and `verify` fails with
   `ledger_cycle`.
3. **Insufficient authority** (`unauthorized`): no grant in the referenced registry prefix covering person, role,
   dimension and scope whose validity interval contains `recorded_at_utc` (9.4), or no evidence item of an allowed type
   (9.5), or a withdrawal by someone who is neither the author nor a research administrator acting for procedural error.
4. Otherwise **valid**, then one effective status is assigned, in this precedence:

| Precedence | Status | Definition | Effect on the dimension |
|---|---|---|---|
| 1 | `withdrawn` | a valid `withdraw` entry references it | none |
| 2 | `superseded` | a valid later decision lists it in `supersedes` | none (history) |
| 3 | `stale` | current fingerprint (computed with the decision's own fingerprint version) differs from the stored one | none; dimension `review_required` |
| 4 | `conflicting` | two or more valid, non-withdrawn, non-superseded, non-stale decisions on the same target + dimension with different outcomes, or two decisions superseding the same predecessor (fork) | dimension `disputed` |
| 5 | `active` | none of the above | its outcome is the human status |

### 4.4 Dimension state derivation (conservative, deterministic)

For each target + dimension, in this order: any `conflicting` decision -> `disputed`; else any non-withdrawn,
non-superseded `stale` decision, or a withdrawn/stale decision that had superseded another -> `review_required`; else
the outcome of the active decision(s) (several active with the same outcome corroborate); else the automated status.
`effective_status` values: `human_verified`, `human_rejected`, `human_not_applicable`, `disputed`, `review_required`,
`automated_consistent`, `automated_inconsistent`, `not_assessed`. Automated and human statuses are both always shown.

### 4.5 Rules retained and made explicit

(a) Supersession must name the earlier decision(s) explicitly in `supersedes` (a list); a decision that does not name a
predecessor never replaces it, whatever its time or position. (b) A later timestamp or ledger position **never** resolves
a conflict; only a valid decision whose `supersedes` names **all** conflicting decisions does. (c) The superseding
decision needs authority sufficient for the dimension. (d) A **stale superseding decision does not reactivate** its
predecessor: the predecessor stays `superseded`, the dimension becomes `review_required`, and the report lists both.
(e) Withdrawing a superseding decision likewise does not restore the predecessor (`review_required`). (f) Restoring an
earlier judgement requires an explicit `reaffirm` decision that references it (and the stale/withdrawn one), carries a
fresh fingerprint and passes authority checks. (g) A withdrawal cannot be withdrawn; a new decision is required.
(h) Nothing is deleted or rewritten; inert entries are states, not corruption; a broken hash chain, malformed entry or
cycle is corruption. (i) Original evidence and every decision stay queryable regardless of status.

## 5. Quality dimensions

Each dimension is evaluated per applicable target with `automated_status`, `human_status` and `effective_status` (4.4).

| Dimension | Target | Automated can establish | Only a human/document can establish |
|---|---|---|---|
| Event association | source / deployment / recording -> event | corroborated date/instrument/location text across sources | that the recording belongs to this physical blast |
| Deployment identity | recording -> deployment | same serial/setup; conflict detection | same vs distinct deployment; correct association |
| Measurement validity - numerical | measurement | consistency of report vs instrument vs waveform within a named tolerance; range plausibility | - (a data reviewer disposes of mismatches) |
| Measurement validity - physical | measurement / deployment | **nothing** | installation, coupling, calibration state, orientation, trigger settings |
| Unit verification | measurement / field | unit text present and consistent across documents | that the documented unit is the true unit of the stored number |
| Geographic verification | event / deployment | format, range, placeholder detection, internal consistency | that positions and distances are real |
| Timestamp verification | event / recording | agreement between independent instrument clocks; date-level agreement | authoritative clock/zone; physical event time |
| Waveform integrity | waveform | hash, parse validity, sample count/rate, channel completeness | - (automated suffices; humans may add notes) |
| Source provenance | source / assertion | hash, path history, extractor version, locator | independence of the source |
| Prediction pairing (new) | measurement-prediction pair | same event, same receiver label/distance text in both documents | that the prediction was made for this blast and this receiver position, before the blast, by the stated party |

Numerical agreement only raises `measurement_validity_numerical`. It never raises physical validity, event association,
deployment identity, geographic or timestamp verification.

## 6. Scientific uncertainty

| Quantity | Meaning | Source | Stored where | May the pipeline estimate it? |
|---|---|---|---|---|
| Numerical precision | resolution of the **printed** number (decimals as printed) | the document text | `field_assertions.value_text`, `printed_decimals` | derived exactly from the text (not an estimate) |
| Instrument resolution | smallest increment the instrument can record/report | instrument specification or configuration printout | `measurement_characteristics.resolution_*` + `resolution_basis_ref` | **no**; NULL if undocumented |
| Comparison tolerance | rule for deciding whether two recorded numbers agree | a named method (printing precision, sample interval, declared threshold) | `comparisons.tolerance_*`, `comparison_methods` | yes, it is a method parameter, explicitly **not** an uncertainty |
| Physical measurement uncertainty | doubt about the true physical value (accuracy, calibration, coupling) | calibration certificate, manufacturer accuracy statement | `measurement_characteristics.uncertainty_*` (value, unit, kind standard/expanded, coverage factor `k`, basis ref) | **no**; **NULL when undocumented, never estimated, never filled from a tolerance** |
| Statistical uncertainty | uncertainty of an estimate across observations (CI, prediction interval of a fitted model) | the analysis | analysis outputs, which must cite snapshot id, governance manifest and rule versions; not stored in snapshots | computed by analyses only |
| Prediction uncertainty | band or confidence stated with a prediction | the predicting party's document | `predictions.uncertainty_*` + basis ref | **no**; NULL when undocumented |

Rules: (1) original value text and unit are always kept; in/s is the primary velocity unit; conversion only with a
documented factor (25.4 mm/in by definition), recorded in the comparison, never replacing the original; undocumented
units are not inferred (`not_comparable`). (2) Tolerance columns and uncertainty columns are separate and no code path
copies one into the other (tested). (3) When both sides have documented standard uncertainties an additional test
`|a - b| <= k * sqrt(u_a^2 + u_b^2)` is reported with `k` stated; neither test is a validity proof. (4) Instrument
resolution is not physical uncertainty and is not used as such unless a documented method says so (and that method is
versioned). (5) Uncertainty basis references point to L0 documents, so they are covered by fingerprints.

## 7. Purpose-specific research eligibility

### 7.1 Targets and levels

Eligibility is evaluated for the target kind appropriate to each purpose:

| Purpose | Primary target | Also evaluated |
|---|---|---|
| Exploratory waveform analysis | recording (with its waveform) | deployment (label only) |
| Historical PPV analysis | reported measurement; historical workbook row | recording, deployment |
| Geospatial environmental research | deployment | event |
| Independent supplier benchmarking | measurement-prediction pair | measurement, deployment |
| Validated statistical research | observation x analysis specification | every target supplying a used variable |

Levels: **H** = `human_verified` required; **A** = at least `automated_consistent`; **A\*** = automated consistent *when
the item exists* (absence does not invalidate); **R** = resolved (not `unresolved`, `disputed` or `review_required`);
**C** = conditional on the analysis specification; **-** = not required (shown as information).

### 7.2 Eligibility matrix (rule set `er1`, proposal for scientific review)

| Dimension | Exploratory waveform | Historical PPV | Geospatial environmental | Independent supplier benchmarking | Validated statistical |
|---|---|---|---|---|---|
| Source provenance | A | A | A | **H** (independence of measurement source from predicting party) | H |
| Waveform integrity | **A** (required) | A\* (missing waveform does **not** invalidate a reported value) | - | A\* (only if waveform-derived values are used) | A\* / C |
| Measurement validity - numerical | A\* | A\* (an open mismatch blocks until a data-reviewer disposition) | - | A\* | A\* |
| Measurement validity - physical | - | H | C (H if vibration values are used) | **H** | H (target and used measured features) |
| Unit verification | - | **H** | H (distances, vibration if used) | H | H |
| Event association | label shown | H | H | **H** | H |
| Deployment identity | label shown | R | R | **H** | H |
| Geographic verification | - | - | **H** | H (distance used in pairing) | C (H if any location/distance feature) |
| Timestamp verification | - | A at date level | A at date level | H at date level; C for time of day | C (H if time-of-day or absolute time used; time zone documented) |
| Prediction pairing | - | - | - | **H** | C (H if a prediction is a feature) |
| Open review flags on used variables | allowed, listed | none | none | none | none |
| Integrity verification of the snapshot | structure | **full** | **full** | **full** | **full** |

### 7.3 Analysis specification (validated statistical research and conditional cells)

An analysis declares a specification file (`analysis_spec`: id, version, target variable, feature list, aggregation method
for repeated recordings, time resolution needed, purpose). Its hash is part of the eligibility result. Conditional
requirements (C) are resolved from it: e.g. geographic verification is required only if a distance or coordinate is a
feature; timestamp verification at time-of-day level only if time of day is used. The target and every feature must have
`human_verified` status on every dimension relevant to that variable. Undeclared variables cannot be used against a
validated result.

### 7.4 Results

`eligibility_results`: `target_kind`, `target_key`, `purpose`, `rule_set_version`, `analysis_spec_hash` (nullable),
`eligible`, `reasons_json` = list of `{dimension, required_level, actual_status, outcome pass|fail|not_required,
blocking_decision_ids, blocking_flag_ids}`, `missing_requirements_json` (what would have to change: dimension + required
level + who may establish it), `integrity_level_required`, `computed_in_snapshot`. Both eligible and ineligible targets
are listed with reasons.

Access rule: any purpose other than exploratory requires that the session verified the snapshot **fully** (tables, plus
ledger/registry hash chains and governance manifest consistency, section 12.2) through `query.connect(verify="full")` or
an equivalent check performed in the same session. A structurally verified session can read eligibility results but the
access layer refuses to return a validated dataset.

### 7.5 Rule sets

Rule sets are data (`pipeline/rules/eligibility/er<N>.toml`, tracked, no confidential values); the version id is the file
name plus SHA-256 of its canonical content; the text is copied into the snapshot (`eligibility_rule_sets`). Several rule
sets may coexist; a result always names its rule set. The default purpose when none is given is the most restrictive.
Changing a threshold = a new rule set adopted through `policy.toml` (10.3), never an edit of an existing file (a hash
mismatch with the snapshot copy is reported).

## 8. Evidence fingerprints

### 8.1 Evidence items

A decision stores (i) the list of evidence items it relied on and (ii) their combined fingerprint, so a change can be
explained, not only detected. Item = `{kind, stable_id, content_hash}`:

| Kind | stable_id | content_hash covers | Excludes |
|---|---|---|---|
| assertion | `assertion_id` | `value_text` as printed (decimal string, never a float), unit text, printed decimals, channel/metric | path, file name, run id, extraction time |
| reported measurement | `assertion_id` of its value | as assertion | - |
| waveform-derived value | measurement key | waveform content fingerprint + method id + method version (not the float result) | file location, registry row order |
| comparison | `comparison_id` | both item hashes, method id/version, tolerance kind/value, outcome | run id |
| source document | `source_id` | `source_id` (bytes unchanged) | paths, `office.*` metadata, modified dates |
| prediction | `prediction_id` | value text, unit, uncertainty text, stated basis | - |
| association / identity claim | `association_id` | recording id, deployment id, origin | - |

### 8.2 Stable assertion identifier

`assertion_id = "as1_" + sha256(source_id + "|" + canonical_field_name + "|" + canonical_locator + "|" + ordinal)[:32]`.
`source_id` is the content hash, so relocation or renaming never changes it. Canonical locators: PDF `p<page>:<anchor
label>#<n>`, workbook `<sheet name NFC>!<A1 cell>`, DOCX `<part>:<paragraph or table index>`, CSV `<header field>`. The
`ordinal` distinguishes repeated labels within one locator. An extractor change that moves a locator for identical
content is a **locator migration**: the new extractor version ships a mapping table (old id -> new id) that is part of
the fingerprint version, so decisions do not go stale merely because the extractor improved; without a mapping the
affected decisions become `stale` (visible) rather than silently re-matched.

### 8.3 Relevant evidence set (selector, versioned per dimension and target kind)

* measurement validity of *m*: *m*, every comparison containing *m*, the waveform fingerprint if used, uncertainty basis refs.
* event association of a document/recording: the assertions used for corroboration plus all assertions **of the same
  event-level fields for the same event** from other documents (so a new *relevant* conflicting document changes it).
* deployment identity: all association claims for the recordings concerned and the setup/position assertions of those recordings.
* timestamp verification: all timestamp readings of the event with origin kind.
* prediction pairing: the prediction assertion, the measurement, and the receiver-identity assertions of both documents.

Never relevant: an unrelated newly discovered document, an unrelated field, a moved or renamed file, a new run or ingestion
timestamp, extractor version bumps that leave the items identical, `office.*` metadata, row order.

### 8.4 Canonical serialisation

Items sorted by `(kind, stable_id)`; JSON with sorted keys, separators `,` and `:` without whitespace, UTF-8, strings
Unicode NFC, dates ISO-8601, numbers as the printed decimal **text** (not normalised: "2.50" and "2.5" differ because
precision differs), explicit `null`, no floats anywhere. Root fingerprint = `"fp1:" + sha256(serialised)`.

### 8.5 Versioning

The prefix (`fp1`) names the algorithm, the selectors and the locator-migration tables. Every released version is kept;
a decision is always re-evaluated with the version it was created under, so a new version never mass-invalidates
decisions. New decisions use the version named in the adopted policy. Synthetic golden test vectors (inputs + expected
fingerprint) are tracked for every version.

## 9. Governance: roles, authority matrix, registry

### 9.1 Roles (a role is a scope of what may be verified, never a rank)

| Role | May decide | May NOT decide |
|---|---|---|
| Research administrator | authority registry entries for others, policy adoption, rule-set adoption, ledger housekeeping (withdraw a mistaken entry for procedural error, run recovery), source-provenance and documentary-completeness decisions | any undocumented physical condition (installation, coupling, calibration state, true position, true unit, true event time); administrative rank does **not** imply it |
| Data reviewer | numerical-consistency dispositions, unit verification **from documentation**, source independence, prediction pairing **when the pairing is stated in the documents**, notes | physical validity, deployment identity, geographic truth, timestamp authority (may only recommend via `note`) |
| Engineering authority | deployment identity and recording association, physical measurement validity, geographic verification, physical event association, timestamp authority, unit of the stored number when documented by the instrument, prediction pairing that depends on physical receiver identity | anything outside the dimensions and scope of their grant |
| Automated pipeline | `automated_*` states, comparisons, flags, derived values, fingerprints | any human verification; an entry whose author is the pipeline is `unauthorized` |

### 9.2 Authority matrix (dimension x role x evidence)

| Dimension | Research admin | Data reviewer | Engineering authority | Acceptable evidence types |
|---|---|---|---|---|
| Source provenance | yes | yes | - | source document with hash, transmittal record, instrument export metadata |
| Waveform integrity | note | note | note | automated only |
| Unit verification | - | yes (documented) | yes | instrument report/specification, configuration printout, calibration sheet |
| Measurement validity - numerical | - | yes | yes | comparison rows (L3), method id |
| Measurement validity - physical | - | - | yes | installation record, photos/field log, calibration certificate, setup file, operator statement |
| Event association | - | - | yes | blast log, trigger time vs blast time, site record |
| Deployment identity / association | - | - | yes | position per recording, setup differences, operator log |
| Geographic verification | - | - | yes | survey record, coordinates with documented reference, site plan |
| Timestamp verification | - | - | yes | clock settings, field log, synchronisation record, documented time zone |
| Prediction pairing | - | yes (documented pairing) | yes | supplier report identifying blast and receiver, issue date before the blast, transmittal record |
| Registry / policy / rule sets | yes | - | - | appointment letter, procedure, approval record |

An administrator may record an engineering authority's statement only as a `note` that references that person's own
entry; it never changes a physical dimension.

### 9.3 Proposed initial assignments (proposal only - no record is created)

| Party | Proposed roles | Condition before any registry entry exists |
|---|---|---|
| Project owner | research administrator + data reviewer | a `bootstrap` entry listing both roles, with an external approval reference (organisational approval outside the system); flagged in every report |
| Responsible engineer | engineering authority (scope: dimensions in 9.2, sites/events to be defined) | **pending organisational approval**; until a grant with approval evidence exists, every physical dimension stays unverifiable and the corresponding eligibility stays false |
| Automated pipeline | none (calculation, comparison, flagging) | - |

No names, approvals or engineering confirmations are invented. With one administrator, the "granted by a different
administrator" rule cannot be met: any grant after the bootstrap must carry `external_approval_ref` (who approved, where
recorded) and is flagged `single_administrator_grant`. Combining administrator and data reviewer in one person is allowed
but removes independent review of documentary decisions; reports show `same_person_admin_and_reviewer` (see risks).

### 9.4 Authority registry and authority at the time of a decision

`pipeline/governance/authorities.jsonl`, append-only, hash-chained (record format in 10.2). Entry types:
`bootstrap`, `register_person`, `correct_identity` (display data only; `person_id` never changes), `grant`, `revoke`,
`adopt_policy`, `adopt_rule_set`, `recovery` (10.5). A grant: `grant_id`, `person_id`, `roles`, `scope` (dimensions;
optional events/sites), `valid_from_utc`, `valid_to_utc` (nullable), `granted_by`, `external_approval_ref`,
`grant_evidence`. Changing a scope = `revoke` + new `grant` (never an edit). `revoke` has `effective_from_utc` and
`retroactive` (bool, default false) with mandatory reasoning.

Evaluation of authority for a decision (deterministic, no wall-clock at evaluation time):
1. The decision records `registry_seq` and `registry_head_hash`, the registry position visible when it was appended.
   The registry prefix up to that position must exist and match the hash; otherwise `invalid_reference`.
2. In that prefix there must be a non-revoked grant covering person, role, dimension and scope whose
   `[valid_from_utc, valid_to_utc)` contains the decision's `recorded_at_utc`.
3. Later registry entries never make an earlier unauthorised decision authorised (re-confirmation needed), and an
   ordinary (non-retroactive) revocation never invalidates decisions recorded before `effective_from_utc`.
4. A `retroactive` revocation (e.g. a grant obtained by mistake) is the only way to affect earlier decisions. It does not
   delete or mark them unauthorised silently: affected decisions get effective status `authority_retracted`, their
   dimensions become `review_required`, and the report lists them. This is evaluated against the **current** registry
   during rebuilds and is therefore a governance-lag item for older snapshots (12.4).
5. `decided_at` (user-supplied) is informational; `recorded_at_utc` is assigned by the append tool. Backdating is
   visible, not prevented (retained risk).

### 9.5 Evidence requirement

Every decision except `note` and `withdraw` must cite at least one evidence item of a type allowed for its dimension
(9.2); `withdraw` requires reasoning; `reaffirm` requires fresh evidence items.

## 10. Ledger and governance storage

### 10.1 Locations

| Path | Content | Git |
|---|---|---|
| `pipeline/decisions/review_decisions.jsonl` | operational decision ledger | ignored |
| `pipeline/decisions/review_decisions.head.json` | last committed `seq`, `record_hash`, byte length | ignored |
| `pipeline/governance/authorities.jsonl` (+ `.head.json`) | authority registry | ignored |
| `pipeline/governance/policy.toml` | adopted policy: fingerprint version for new decisions, rule sets in force, backup target, lock settings | ignored |
| `pipeline/governance/.lock` | single-writer lock | ignored |
| `pipeline/governance/quarantine/` | preserved damaged files (10.5) | ignored |
| `pipeline/docs/governance/` | JSON schemas of record types, synthetic example ledgers/registries (clearly fake persons) | tracked |
| `pipeline/rules/eligibility/` | eligibility rule sets | tracked |

Proposed `.gitignore` additions (at implementation time): `pipeline/decisions/`, `pipeline/governance/`,
`pipeline/**/*.jsonl` (defence in depth, with an explicit exception for `pipeline/docs/governance/examples/`).

Both directories are **outside the output directory** (`pipeline/data`), so deleting or rebuilding the database can never
remove governance records. Configuration (`decisions_dir`, `governance_dir`) is validated at start-up: refused if inside
the output or raw-data directory, or inside a cloud-synchronised folder (detected by the known sync-root environment
variables and folder markers), because a sync client can create conflict copies or partial files.

### 10.2 Record format and identifiers

One JSON object per line, canonical serialisation (8.4), LF terminated. Envelope:
`{ "ledger_id", "seq", "prev_hash", "record_type", "body", "recorded_at_utc", "record_hash" }`.
* `ledger_id`: random UUID fixed by the genesis record; prevents splicing records from another ledger.
* `prev_hash`: `record_hash` of `seq - 1`; genesis uses `sha256("abc-governance-genesis|" + kind + "|" + ledger_id)`.
* `record_hash = sha256(canonical(envelope without record_hash))`.
* `decision_id = "dec_" + sha256(canonical(body + recorded_at_utc + author person_id))[:32]` (content identity,
  independent of position). For registry entries, `grant_id`/`event_id` are built the same way.
* Decision body: target kind/key, dimension, action, outcome (value selection as text, original untouched),
  `person_id`, `claimed_role`, reasoning, evidence items, `evidence_fingerprint` + version, `supersedes` (list),
  `withdraws` / `reaffirms` (decision ids), `decided_at`, `registry_seq`, `registry_head_hash`, `policy_hash`.

### 10.3 Policy adoption

`policy.toml` is used only if an `adopt_policy` registry entry by a research administrator carries its canonical hash.
An edited, unadopted policy file is refused (the pipeline reports the hash difference) instead of being applied.

## 11. Single-writer operation, recovery and backup

### 11.1 Concurrent writer protection

* One writer at a time per governance directory: the append/recovery/backup tool creates `.lock` with exclusive create
  (`O_CREAT|O_EXCL`), containing host, process id, tool version, start time. A lock is **never broken automatically**;
  `governance unlock --force` requires confirmation and writes a note to the operator log.
* Ingestion does not lock the ledger; it reads the head file, then reads exactly that many bytes and verifies the chain up
  to that head, so a concurrent append is simply not included (it appears as governance lag).
* A fork (two records claiming the same `seq` or `prev_hash`) is an integrity error (`ledger_fork`), never resolved by order.

### 11.2 Atomic append

1. Validate the new record (schema, references, authority) against the verified current ledger and registry.
2. Acquire the lock; re-read the head and verify the file tail (last record hash and byte length equal the head file;
   full chain verification on `--paranoid` and at least once per process).
3. Refuse if `decision_id` already exists (duplicate submission) - reported, never deduplicated silently.
4. Write the single line (record + LF) with one write call in append mode; flush; fsync the file; on Windows
   `FlushFileBuffers`.
5. Write the new head to a temporary file, fsync, `os.replace` over the head file.
6. Re-read the appended line and verify its hash; release the lock.

### 11.3 Detected states at read time (reading never writes)

| State | Detection | Treatment |
|---|---|---|
| clean | file ends with LF; chain verifies; head = last record | normal |
| `head_behind` | file has complete, valid, chained records after the head position (crash between steps 4 and 5) | reported; ingestion uses only the head prefix; `governance recover` (explicit) advances the head after verification |
| `partial_tail` | final bytes after the last LF do not form a complete valid record (crash during step 4) | ledger **read-only**; ingestion refused; explicit recovery (11.5) |
| `broken_chain` / `malformed` / `ledger_cycle` / `ledger_fork` / duplicate `seq` or `decision_id` | verification | integrity error; ingestion refused; explicit recovery from backup or snapshot (11.6) |
| `missing` | file absent but the CURRENT snapshot's governance manifest references a ledger | integrity error; ingestion refused (never rebuilt with an empty ledger, which would silently drop decisions) |
| `head_ahead` | head names a position beyond the file | integrity error (truncation or restore of an older file) |

### 11.4 Never silently truncate, repair or discard

No read path, ingestion or verify command modifies a governance file. Every change other than an append goes through
the explicit recovery command, which preserves the original bytes.

### 11.5 Explicit recovery of a partial tail

`governance recover --ledger <kind>` (research administrator, confirmation required):
1. Copy the damaged file byte-exact to `quarantine/<utc>_<sha256>.jsonl` and verify the copy.
2. Write a new file = the verified valid prefix + one `recovery` record stating the quarantined file hash, the byte
   offset and length of the discarded tail and the reason; fsync; `os.replace`.
3. Report that the interrupted entry (if any) was not recorded and must be re-submitted by its author.

### 11.6 Loss and restoration

* **Sources of a lost ledger/registry**: (1) the latest verified backup; (2) any snapshot, which stores the byte-exact
  ledger and registry lines up to its governance head (12.1) - this lets the files be regenerated byte-identically and
  chain-verified.
* `governance restore --from <backup|snapshot>`: verifies the source (chain, `ledger_id`, manifest hashes), compares
  with every snapshot's governance head: the restored ledger must contain the head of the CURRENT snapshot as a prefix.
  If it is shorter (backup older than the last ingestion), restore from the CURRENT snapshot instead, or accept explicitly
  that decisions after the backup are lost; the gap (seq range, decision ids from snapshot copies) is reported.
  Decisions appended after the last snapshot and after the last backup are unrecoverable by design and must be
  re-entered; this is why backups follow every append session (11.7).
* Registry loss is handled identically. A restored registry shorter than the `registry_seq` referenced by any decision
  makes those decisions `invalid_reference` (visible) until the registry is restored completely.

### 11.7 Backups (designed, not implemented, no cloud connection)

* Target: a separate, restricted, company-approved location (possibly a OneDrive folder). The synchronised folder only
  ever receives finished backup sets; it is **never** the operational ledger and never written to in place.
* `governance backup --to <target>`: creates an immutable set
  `<target>/<kind>/<seq>_<head_hash16>/{<file>.jsonl, manifest.json}` where the manifest holds `ledger_id`, `seq`, head
  hash, byte length, SHA-256 of the file, tool and schema versions, creation time. Written to a temporary name, verified
  by re-reading from the target, then renamed. Existing sets are never overwritten or auto-deleted (retention is a manual
  administrative decision).
* `governance verify-backup <set>`: recompute file hash, chain and `ledger_id`; check that the set is a prefix of the
  current ledger (or report divergence = fork or tampering).
* Recommended cadence: after every append session and before every ingestion that publishes a snapshot.

## 12. Snapshot consistency, migration and rollback

### 12.1 Governance manifest (part of each schema-4 snapshot)

`manifest.json` gains a `governance` block covered by the snapshot id:
`ledger_id`, `ledger_seq`, `ledger_head_hash`, `registry_id`, `registry_seq`, `registry_head_hash`, `policy_hash`,
`fingerprint_versions`, `eligibility_rule_set_versions`, `comparison_method_versions`, `identity_construction_versions`
(`rec1`, `dep1`), `code_version` (package version + commit when available).
Tables copied into the snapshot: `governance_ledger_lines` (kind, seq, exact line text, record hash),
parsed `review_decisions`, `decision_evidence`, `authority_events`, `eligibility_rule_sets`, plus materialised
`decision_effects`, `dimension_states`, `recording_deployment_effective`, `eligibility_results`.
Same raw data + same governance prefix + same versions = same snapshot id.

### 12.2 Verification additions

`verify` (full) additionally: re-hash `governance_ledger_lines`; verify both chains in the snapshot; check the governance
manifest against them; if the operational files are present, check that they contain the snapshot's heads as prefixes
(`ledger_diverged` = error; `ledger_ahead` = information: decisions not yet ingested).

### 12.3 Two modes

* **Historical inspection** (`inspect --snapshot <id>`): reads the snapshot exactly as stored, validated against its own
  frozen schema definition (13), with its own embedded governance prefix and materialised states. No recomputation, no
  current ledger. Results are labelled with snapshot id, schema version and governance manifest.
* **Current rebuild** (`ingest`): current raw data + full current ledger + current registry + adopted policy -> new
  snapshot (or reuse of an identical one). This is the only mode that applies new decisions, retroactive revocations or
  new rule sets.

### 12.4 Repointing CURRENT.json and rollback

* `rollback --to <snapshot_id> --reason <text>`: validates the target fully, writes CURRENT.json with
  `rolled_back_from`, `reason`, `pinned = true`. Readers then see the older snapshot **with its own governance state**;
  every query result and eligibility report carries `governance_lag` = number of ledger/registry entries newer than
  the snapshot's heads, and the list of retroactive revocations not reflected. Nothing silently mixes the old snapshot's
  data with the current ledger.
* While pinned, `ingest` refuses to publish unless `--unpin` is given (prevents an accidental forward move that undoes a
  deliberate rollback).
* A rollback never edits the ledger. If the reason was a wrong decision, the remedy is a new `withdraw`/superseding
  entry followed by a normal rebuild.
* Re-ingestion after rollback = current rebuild (12.3): it uses the full current ledger; if the result equals an existing
  snapshot, that snapshot is reused (content addressing).
* Code rollback: schema-3 code (commit `3408572`) can read only v1-v3 snapshots; a v4 snapshot is refused by old code
  ("unsupported schema"), never misread. Rolling code back therefore also requires pointing CURRENT.json at a v3 snapshot.

### 12.5 Schema 3 -> 4 migration

Additive only: new tables (2, 3.4, 6, 7, 10, 12.1), new nullable columns `recording_id` and `assertion_id` on
`deployment_measurements`, `waveform_registry` (`recording_id`), `field_assertions` (`assertion_id`), and
`deployment_label`, `deployment_origin`, `minted_by_decision_id`, `merged_into` on `deployments`. Backfill
(recordings, `legacy_schema3` associations, assertion ids) is deterministic and idempotent. The ledger is not part of
the migration and starts empty (no real records are created by the migration). v1-v3 snapshots are never modified;
the first v4 publication writes a new snapshot. `measurement_reconciliation` is kept and populated in parallel with
`comparisons` until M4C is accepted.

## 13. Frozen historical schema definitions (M4B prerequisite)

### 13.1 Design

* `abc_pipeline/schema_history/v1.json ... v4.json`: one immutable definition per released schema version: tables,
  column names, Arrow types, nullability, primary keys, foreign keys, allowed values, `TABLE_INTRODUCED_IN`, retired
  columns, and a `provenance` field.
* `schema_history/HASHES.json` lists the SHA-256 of each definition; a test fails if any released definition changes.
  The current `schemas.py` must equal the newest frozen definition (test), so code and definition cannot drift.
* v3 is generated from the current `schemas.py` at commit `3408572` (provenance `code`). v1 and v2 code was never
  committed, so they are **reconstructed** from the existing historical snapshots (Parquet schemas and manifests of the
  schema-1 and schema-2 snapshots present in the project output directory) and the documented retired columns
  (provenance `reconstructed_from_snapshots`, listing the snapshot ids). Properties that a Parquet file cannot prove
  (allowed values, foreign keys) are recorded as `unknown` rather than guessed, and validation does not enforce them.
* v4 is frozen when M4B/M4D are accepted and never edited afterwards; any later change is schema 5.

### 13.2 Validation of historical snapshots

`validate_snapshot` dispatches on the manifest's `schema_version` to its frozen definition: exact table set (required
tables for that version), exact column names and types (no longer "compatible with current"), row counts and content
hashes as today, plus primary-key uniqueness and the constraints the definition marks as known. Validation is read-only;
a test asserts that file hashes and modification times of every snapshot are unchanged after `verify --all-snapshots`.
Existing snapshots are not modified, re-written or re-hashed in place.

### 13.3 Migrations and their tests

* Migrations are pure functions `migrate_vN_to_vN+1(dataset) -> dataset`, chained for older snapshots (v1 -> v2 -> v3 -> v4).
* Synthetic fixture snapshots are generated from each frozen definition (tracked, no confidential values).
* Tests per migration: every pre-existing identifier and value is identical before/after (golden comparison); new columns
  are NULL or deterministically backfilled; idempotence (migrating twice = once); the migrated output validates against
  the next frozen definition; the source snapshot files are byte-identical afterwards.
* A private, read-only test (skipped without local data) validates every real snapshot against its frozen definition.

## 14. Confidentiality checkpoint (read-only inspection, 2026-12-10)

* `main` at `3408572`; `origin/main` = `b596cd6` (confirmed with `git ls-remote`): **commit `3408572` is local only, not pushed.**
* Two confidential data files remain **tracked at HEAD and present in history** since the initial commit `7d27840`,
  which is on the remote: the validation-event waveform CSV (`data/<validation-event>.CSV`) and
  `data/vibrations_clean.csv` (historical company vibration data). The root `data/` directory is not covered by any
  ignore rule (only `pipeline/data/` is). They are therefore already available to anyone with access to the remote;
  the remote's visibility has not been verified. Notebooks committed earlier at the repository root and in `notebooks/`
  may contain rendered outputs of these data; not inspected.
* Remediation options (not executed; history is not rewritten, nothing is force-pushed or deleted): (A) stop tracking
  both files in a future commit (`git rm --cached`, keep local files, add `/data/` to `.gitignore`) - removes them from
  future trees only; (B) confirm the remote is private and restrict access; (C) removing them from history requires a
  coordinated rewrite of the remote and is outside current authorisation.
* Unrelated working-tree changes are untouched: modified `notebooks/01_eda.ipynb`, `notebooks/02_eda_historical.ipynb`;
  deleted `new_notes/*` (moved into the untracked `machine_learning/`); untracked `03_scientific_characterization.ipynb`.
* M4A revision 3 changes only `pipeline/docs/M4A_ARCHITECTURE.md` and adds `pipeline/docs/archive/M4A_ARCHITECTURE_rev2.md`.
  Nothing is staged, committed or pushed.

## 15. Automated testing strategy (all synthetic)

* Ledger: append-only enforcement; chain break, fork, cycle, duplicate seq/decision id detection; crash simulation by
  truncating a synthetic ledger at **every byte offset** of the last record (each must be classified `clean`,
  `head_behind` or `partial_tail`, never accepted silently); lock contention (second writer refused); stale lock not
  broken automatically; recovery preserves the quarantined bytes; restore from backup and from snapshot copy reproduces
  the file byte-identically.
* Authority: registry-prefix evaluation; grants outside validity; non-retroactive revocation keeps earlier decisions;
  retroactive revocation -> `authority_retracted` + `review_required`; pipeline-authored entries unauthorised;
  administrator cannot verify physical dimensions; unadopted policy refused.
* Lifecycle: the full precedence table (4.3-4.4) as a golden matrix, including stale superseding, withdrawn superseding,
  reaffirm, forks, conflicts resolved only by explicit supersession.
* Fingerprints: invariance under relocation, renaming, run timestamps, row order, unrelated documents and identical
  extractor bumps; change under relevant new documents; golden vectors per version; locator migration.
* Identity: repeated recordings stay separate; unresolved stays unresolved; corrections keep history; legacy ids unchanged;
  minted ids reproducible across rebuilds; merged ids resolve.
* Eligibility: golden tests per purpose and target kind; missing waveform with verified reported value stays eligible
  for historical PPV; conditional requirements from analysis specs; full verification enforced; reasons and missing
  requirements complete; rule-set version recorded.
* Uncertainty: tolerance never written into uncertainty columns; undocumented uncertainty stays NULL; conversions
  documented; original values preserved.
* Schemas and migration: frozen definition hashes; current code = newest definition; v1->v4 chain on fixtures; real
  snapshots unchanged after verification; rollback/pin/governance-lag behaviour.

## 16. Real-event validation plan (unchanged, read-only)

Run v4 on a copy of the output directory; show the existing discrepancies (timestamp dispute, microphone frequency,
unverified distance, cross-vendor association, deployment identity) as original evidence plus the states they produce,
with **no human decisions invented**; show eligibility per purpose with reasons (expected: exploratory waveform eligible,
others ineligible pending decisions); exercise decisions only with clearly marked synthetic entries in a scratch copy;
confirm originals unchanged, repeat runs identical, `verify --all-snapshots` clean.

## 17. Implementation sequence (each needs separate approval)

* **M4B**: (0) frozen historical schemas v1-v3 and validator dispatch (section 13); (1) governance storage, record
  formats, lock/append/recovery/backup tooling, registry and ledger readers, policy adoption - tested only with synthetic
  records; (2) schema-4 skeleton with governance manifest and decision tables; (3) lifecycle evaluation and
  `decision_effects`. No real authority record until the organisational approvals in 9.3 exist.
* **M4C**: `comparisons`, `comparison_methods`, `measurement_characteristics`, unit handling, tolerance vs uncertainty.
* **M4D**: `recordings`, associations, identity decisions, backfill migration, no-pooling guarantees.
* **M4E**: `dimension_states`, rule sets, analysis specifications, `predictions` and pairs, `eligibility_results`,
  verified-access path, real-event validation report.

## 18. Contradictions found and how revision 3 resolves them

| Contradiction | Resolution |
|---|---|
| Rev 2 minted `event__instrument#<n>` ids vs requirement of non-sequential permanent ids | `dep_<hash>` ids; `#n` labels (3.3) |
| Rev 2 recording id embedded the deployment vs correctable associations | recording id independent of deployment (3.3) |
| "No self-grant / granted by a different administrator" vs one project owner holding admin + reviewer | multi-role bootstrap with external approval; later grants need second admin or external approval, flagged (9.3) |
| Rev 2 evaluated authority at `recorded_at_utc` only vs "authority changes must not silently invalidate" | registry-position binding + validity interval; retroactive revocation explicit (9.4) |
| Rev 1 "derived views are safer" vs reproducible historical inspection | materialised states in snapshots, views on top (12.1) |
| Rev 1 historical PPV row "H (or documented instrument report accepted by a decision)" vs "numerical agreement is not physical validity" | physical validity H always for historical PPV; an instrument report can be cited as evidence by an engineering authority, never by agreement alone (7.2) |
| Rev 2 ledger location under `decisions/` for both files vs required split | `decisions/` and `governance/` (10.1) |
| Snapshot id covered decisions (rev 1) but rollback reused CURRENT pointer without governance context | governance manifest + lag reporting + pin (12.4) |

## 19. Unresolved design decisions (need owner/scientific approval)

1. Organisational approval of the proposed initial assignments (9.3) and the scope (events/sites) of the engineering grant.
2. Whether a single person may hold administrator and data-reviewer roles for validated research, or whether validated
   purposes require a second, independent reviewer.
3. Thresholds of rule set `er1` (7.2), especially: physical validity for historical PPV (what evidence an engineering
   authority must cite for old events where only the instrument report exists); date vs time-of-day level for each purpose.
4. Approved backup location, retention and access list (11.7); backup cadence.
5. Whether `predictions` should include only supplier documents or also internal predictions (both kept separate from
   measurements either way), and the minimum evidence that a prediction pre-dates the blast.
6. Whether historical workbook rows (`historical_measurements`) can ever reach validated purposes, and with which decisions.
7. Remediation choice for the tracked confidential CSVs (14).
8. Whether `inspect` should also allow evaluating an old snapshot under a newer rule set (as a clearly labelled
   counterfactual) - proposed: yes, never stored, always labelled.

## 20. Implementation risks

* **Single administrator**: governance cannot be fully independent; mitigated by flags and external approval references only.
* **Locator instability**: extractor changes can move locators and stale many decisions; mitigated by locator migration
  tables, at the cost of extra work per extractor release.
* **Reconstructed v1/v2 definitions** cannot prove allowed values/foreign keys; validation of those snapshots is weaker
  than for v3/v4 (documented, not hidden).
* **Clock dependence**: grant validity intervals use system time at append; a wrong clock affects authority checks (recorded,
  visible, not preventable).
* **Hash chains** detect accidental damage and inconsistent edits, not a determined forger with write access to both files
  and backups; backups in a separately controlled location are the mitigation.
* **Windows durability**: fsync semantics on Windows/NTFS and on network or synchronised drives are weaker; operational
  files are therefore restricted to a local disk (10.1).
* **Confidentiality**: reasoning text and evidence descriptions may contain confidential engineering information; they are
  stored in Git-ignored files, in snapshots under the ignored output directory, and in restricted backups only; review
  exports must be sanitised as for M3.
* **Scope growth**: predictions, analysis specifications and measurement characteristics add tables beyond revision 2;
  M4E may need to be split.
* **Single-machine assumption**: multi-user concurrent decision entry remains out of scope.
* **Existing exposure**: the tracked confidential CSVs on the remote (14) are outside this design and unresolved.

---

## Addendum A — M4B approval corrections and deferred requirements (approved for M4B implementation)

This addendum records the corrections attached to the approval of revision 3. Where it differs from the sections above,
the addendum governs. Implementation status refers to M4B (see `GOVERNANCE.md`, `SCHEMA_HISTORY.md`).

### A.1 Schema versioning
* Schemas **1, 2, 3 are frozen** (`abc_pipeline/schema_history/v1.json`, `v2.json`, `v3.json`, sealed by `HASHES.json`).
  A frozen definition can never be rewritten; tests fail if its hash changes.
* The M4B–M4E schema is a **development schema** with an explicit identity `4.dev-<milestone>.<n>` (M4B: `4.dev-m4b.1`,
  `schema_history/dev/`). A development id is never accepted by production code and is never "schema 4"; the released
  schema 4 will be frozen only at the end of M4E under a production id.
* Development schemas live only in **isolated development databases** (marker `DEVELOPMENT_DATABASE.json`), never under
  `pipeline/data/`. Production stays at schema 3; production code refuses a development database and the development
  store refuses the production output directory.

### A.2 Lifecycle precedence (lc1, supersedes §4 where different)
Entry status (static): `invalid_reference` > `unauthorized` > `valid`. Effective status of a valid decision:
`withdrawn` > `superseded` > `authority_retracted` > `stale` > `conflicting` > `active`.
* Supersession and withdrawal are permanent: nothing is ever reactivated (not by withdrawing the superseding decision,
  not by retracting its author, not by evidence reverting).
* A decision whose every authorising grant is revoked **retroactively** (effective at or before the decision) is
  `authority_retracted`; non-retroactive revocation never affects earlier decisions.
* `review_required` blockers: a non-superseded outcome decision that is stale or authority-retracted, or that was
  withdrawn after superseding others; a non-superseded withdrawal whose authority was retracted.
* A blocker is cleared only by a later **valid explicit resolution** naming it in `supersedes` (verify / reject /
  not-applicable / select-value, or `reaffirm` with fresh evidence). Every entry keeps its row and status.
* A missing target makes a decision `stale` (`target_missing`), never invalid. Dimension state: `disputed` >
  `review_required` > human outcome > `no_human_decision`.

### A.3 Concurrency
* Every write (decision, registry entry, policy adoption, recovery, restore, backup) takes the exclusive lock, **re-reads
  ledger, registry and adopted policy under the lock**, and validates authority and references against that state.
* Consistent read protocol: snapshot construction reads under the lock (`read_state(lock=True)`), from one committed
  `HEAD.json`; an uncommitted tail is a hard error there. Lock-free readers see only the committed prefix and a warning.
* Tested: concurrent appends from four processes; crash between line append and head publication; torn writes.

### A.4 Fingerprints (fp1)
* Evidence items include relevant evidence rows, calculation inputs, acquisition metadata, method parameters and derived
  results (including derived counterparts and reconciliation results). Field sets are frozen in `FP1_DEFINITION`.
* Numbers are canonical (`int:N`, `f64:<IEEE hex>`, `-0` normalised); no dependence on float formatting, file paths,
  row order, run ids or timestamps; `office.*` metadata excluded. The root binds the target and dimension.
* A selector exists for every (dimension, target kind) pair; `prediction_pairing` has none until M4E (decisions refused).

### A.5 Backups
* A bundle contains ledger, registry, `HEAD.json`, the exact adopted policy text, the referenced rule and method
  definitions (am1, lc1, fp1) and an integrity manifest. Bundles are created under the lock, verified before
  publication, restored only after verification, and restoration is tested from total loss. No cloud connection.
* A development snapshot embeds the exact governance lines and can be exported as a bundle (last-resort restoration).

### A.6 Governance decisions
* Storage: `pipeline/decisions/` and `pipeline/governance/`, excluded from Git; never inside the output or raw directory
  or a synchronised cloud folder (enforced by configuration validation).
* Proposed: project owner = research administrator and data reviewer; responsible engineer = engineering authority.
  **Both pending organisational approval. No real authority record exists**; all tests use synthetic identities.
* With one administrator/reviewer the absence of independent review is **disclosed** (registry disclosures, embedded in
  every development snapshot).

### A.7 Deferred requirements (recorded, not implemented)
**M4C — measurement uncertainty.** Numerical comparison (agreement of reported and derived numbers) stays separate from
physical measurement uncertainty. Any uncertainty-based comparison documents its covariance or independence assumptions.
Instrument-reported and waveform-derived values from the same acquisition are **not independent physical measurements**.

**M4D — recording identity.** Waveform content identity is separate from physical recording identity: identical samples
or reused instrument counters never establish recording identity. Unresolved associations are preserved. The unit of
observation is analysis-specific; for primary historical PPV research it remains the event–receiver deployment, with
repeated recordings handled explicitly.

**M4E — eligibility.** Purpose-specific thresholds are finalised from the actual documentation quality of the history.
Separate analytical populations: numerical measurements, verified units, verified physical quantities, verified events,
verified deployments, experiment-specific eligibility; no universal eligibility criterion. Supplier predictions, internal
predictions and actual measurements remain distinct categories; independent supplier benchmarking requires verified
measurement–prediction pairing.

### A.8 Review corrections R2 (B01, B02)
* **B01 — restoration.** `backup.restore` compares the bundle with the existing committed state under the lock (log
  identity and record hashes), distinguishes identical / newer / older / divergent histories and an unverifiable
  existing state, automatically protects heads witnessed by configured development databases and backup targets
  (`governance_witness_dirs`), and refuses any loss of committed history unless the loss is explicitly accepted and
  recorded. Restoration installs the exact verified bundle bytes.
* **B02 — recovery transaction.** Every recovery, missing-head reconstruction and restoration builds and validates the
  complete candidate state (including its audit record) before any persistent change, quarantines originals, writes a
  durable plan, and commits state and audit together with one HEAD publication. An interrupted recovery is reported as
  `recovery_incomplete` and can only be completed deterministically (`complete_interrupted_recovery`).
Details: `GOVERNANCE.md` (Recovery transaction, Restoration protection, Durability limits).
* **B03 (R3) — policy-only recovery.** `restore_policy_file` is refused, with nothing changed, while either log has
  an uncommitted tail; interrupted writes are resolved only by the explicit tail actions, which quarantine and audit
  the tail bytes.
