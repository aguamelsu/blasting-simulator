# Milestone 4A - scientific reconciliation architecture (DESIGN ONLY, not implemented)

Status: proposal awaiting explicit approval. No schema, code, ledger or decision described here exists yet.
Stages: **M4A** architecture/schema design (this document) - M4B persistent review decisions and evidence -
M4C cross-document measurement reconciliation - M4D deployment and recording identity - M4E purpose-specific
research eligibility and validation. Only M4A is authorized.

## 1. Proposed Git checkpoint and exact file scope

Findings (read-only inspection, nothing staged):

* Remote `origin` = a GitHub repository (visibility unknown to me). Branch `main`, 4 commits.
* **Already tracked, in the initial commit:** a waveform CSV named after the validation event (857 KB, a real recording) and `data/vibrations_clean.csv` (historical company vibration data). They are in history (and
  possibly already on the remote). History must not be rewritten; options are in "Decision needed" below.
* `pipeline/` is entirely untracked: 206 files on disk, 67 not ignored (including this document). Ignored and therefore excluded: `raw_data/`,
  `data/`, `pipeline.toml`, `__pycache__`, all data/document formats. No `pipeline.zip`/review ZIP is present in the repo.
* Unrelated working-tree changes (never part of the checkpoint): `.gitignore` is the only related change;
  modified `notebooks/01_eda.ipynb`, `02_eda_historical.ipynb`; deleted `new_notes/*` (2 notebooks); untracked
  `machine_learning/` (2 notebooks, 5 MB, contains the moved `new_notes` notebooks) and `03_scientific_characterization.ipynb`.

**Proposed commit scope (67 pipeline files + `.gitignore`):**

| Group | Files |
|---|---|
| Source | `pipeline/abc_pipeline/**` (35 .py incl. `extractors/`) |
| Tests | `pipeline/tests/**` (15 .py: synthetic fixtures, builders, corruption tests, 2 real-data tests) |
| Examples | `pipeline/examples/*.py` (2) |
| Docs | `pipeline/docs/*.md` (11) incl. `reports/` |
| Config / install | `pipeline/README.md`, `requirements.txt`, `pyproject.toml`, `pipeline.example.toml` |
| Repo | `.gitignore` (+29 lines, only pipeline/confidentiality rules; adds `/pipeline.zip`, `/ABC_Pipeline_*_Review.zip`) |

**Excluded:** raw engineering documents, historical datasets, waveforms, generated databases, assets, extraction caches
(all under ignored `pipeline/data/` and `pipeline/raw_data/`), credentials (none found), `pipeline/pipeline.toml`,
review archives, `machine_learning/`, `03_scientific_characterization.ipynb`, the notebook modifications/deletions.

**Confidentiality status of the candidate files:** the repository copies were sanitized (option B approved): real event
identifiers, serials, measured values, coordinates, dates/times and site names were replaced by invented values in the
synthetic tests and docs; the real expectations of the two private integration tests live only in the git-ignored
`pipeline/tests/private/real_expectations.json` (template: `tests/real_expectations.example.json`). Without the private
fixture or the raw data those tests are skipped with an explicit reason. The two data CSVs already tracked in the initial
commit are handled by a separate remediation plan (no history rewrite, local files kept).

Proposed commit message (once approved): "Add ABC ingestion pipeline (milestones 1-3) with snapshot integrity
validation". Nothing is committed or pushed.

## 2. Evidence layers (what is immutable, what is derived, what is human)

| # | Layer | Nature | Stored as | Mutability |
|---|---|---|---|---|
| L0 | Source documents | bytes | raw files + `source_registry` (SHA-256) | immutable |
| L1 | Source assertions | what a document states, with locator | `field_assertions`, `deployment_measurements` (`instrument_reported`) | immutable per source; new extraction version = new rows, old kept |
| L2 | Waveform-derived measurements | computed from stored samples with a named method | `deployment_measurements` (`waveform_derived`) | recomputed deterministically each run |
| L3 | Automated comparisons | pairwise numeric/semantic comparison with explicit tolerance basis | `comparisons` (generalises `measurement_reconciliation`) | recomputed each run |
| L4 | Review flags | machine-raised "needs a human" markers | `review_flags` | regenerated; auto-clear never deletes history |
| L5 | Human review decisions | authority + evidence + reasoning about one target | `review_decisions` (append-only ledger) | **never edited or deleted**; superseded/withdrawn by new rows |
| L6 | Curated scientific values | the value we propose to use per field, with its basis | view `curated_values` = f(L1, L2, L3, L5) | derived; never written back over L1/L2 |
| L7 | Research eligibility | per deployment x purpose, with reasons | view `eligibility_results` = f(dimension states, rules) | derived; cannot be edited |

Rules: (1) L1-L3 are never altered by L5; a decision *adds* a judgement next to the discrepancy. (2) The original
discrepancy remains queryable forever (`comparisons` still says `mismatch` after a human accepts one side). (3) L6/L7 are
computed on read or at publish from immutable inputs, so they cannot drift and are reproducible from a snapshot.
(4) Nothing is auto-approved: the pipeline may only produce `automated_*` states; `human_verified` exists solely as a
consequence of a ledger decision.

## 3. Proposed entity relationship diagram

```mermaid
erDiagram
  events ||--o{ deployments : "has receiver positions"
  instruments ||--o{ deployments : "used in"
  deployments ||--o{ recordings : "captured as"
  recordings ||--o| waveforms : "stored as"
  recordings ||--o{ measurements : "yields (derived)"
  deployments ||--o{ measurements : "reported for"
  source_registry ||--o{ field_assertions : "states"
  source_registry ||--o{ measurements : "states (reported)"
  measurements ||--o{ comparisons : "compared in"
  comparisons ||--o{ review_flags : "raises"
  review_decisions }o--|| decision_targets : "concerns"
  review_decisions ||--o{ decision_evidence : "cites"
  review_decisions ||--o| review_decisions : "supersedes"
  decision_evidence }o--o| source_registry : "references"
  decision_targets }o--|| events : "or deployment/recording/comparison/assertion"
  dimension_states }o--|| decision_targets : "per target & dimension"
  eligibility_rules ||--o{ eligibility_results : "version applied"
  dimension_states ||--o{ eligibility_results : "inputs"
```

Entities: *physical event* (`events`), *instrument* (`instruments`: vendor:serial), *receiver deployment*
(`deployments`: an instrument placed at one position/configuration for an event), *instrument recording*
(`recordings`, new: one trigger record stored in the instrument), *waveform* (`waveform_registry`: a file of samples, content
fingerprint), *reported measurement* (`deployment_measurements` rows with `origin = instrument_reported`).

## 4. Proposed database schemas (names and columns; additive, schema version 4)

New tables (all with provenance `first_run_id`); existing tables are unchanged except two nullable columns (section 8).

**`review_decisions`** (append-only ledger; PK `decision_id` = SHA-256 of canonical content)
`decision_id`, `target_kind` (event|deployment|recording|measurement|comparison|assertion|flag), `target_key` (natural key,
never a row index), `dimension` (one of the 8, or `value_selection`), `action` (verify | reject | accept_value |
select_value | mark_not_applicable | note | same_deployment | distinct_deployments), `outcome_value_json` (nullable,
only for value selections; original value untouched), `authority_name`, `authority_role`, `authority_basis` (e.g. site
engineer, instrument owner, supplier), `reasoning` (required text), `evidence_basis_fingerprint` (hash of the L1-L3 rows
the decision was made against), `decided_at` (as stated by the decider), `recorded_at_utc`, `supersedes_decision_id`
(nullable), `withdraws` (bool, for a retraction that has no replacement), `ledger_prev_hash` (hash chain for tamper evidence).

**`decision_evidence`** (`decision_id`, `ordinal`, `evidence_kind` source_document|external_reference|instrument_record|
calibration_certificate|field_log|statement, `source_id` nullable FK, `locator`, `external_reference`, `description`).
A decision with no evidence row is rejected unless `action = note`.

**`decision_effects`** (derived each run; `decision_id`, `effective_status` active|superseded|withdrawn|stale,
`stale_reason`, `current_basis_fingerprint`).

**`recordings`** (new identity layer): `recording_id`, `deployment_id`, `recording_ref` (instrument's own id/serial+counter
or documented timestamp), `recording_ref_origin`, `instrument_timestamp_text` (as printed), `trigger_kind`,
`identity_status` (single | repeated_same_deployment | unresolved), `first_run_id`.

**`comparisons`** (supersedes `measurement_reconciliation`, which stays for compatibility): `comparison_id` (hash of the
two measurement ids + method id), `left_measurement_id`, `right_measurement_id`, `quantity`, `left_value/unit`,
`right_value/unit`, `difference_abs/rel`, `method_id`, `tolerance_value`, `tolerance_basis`, `tolerance_kind`
(`printing_precision` | `sample_interval` | `declared_instrument_accuracy` | ...), `outcome` (`consistent_within_tolerance` |
`inconsistent` | `not_comparable` | `not_assessed`), `uncertainty_left/right` (NULL unless documented), `uncertainty_basis`.

**`comparison_methods`** (versioned, data not code): `method_id`, `version`, `description`, `formula_text`, `parameters_json`.

**`dimension_states`** (derived; one row per target x dimension): `target_kind`, `target_key`, `dimension`,
`automated_status`, `human_status`, `effective_status`, `reasons_json` (rows/flags/decisions it comes from).

**`eligibility_rules`** (versioned): `rule_set_version`, `purpose`, `dimension`, `required_level`, `condition_text`;
the rule set is also stored as a checked-in file whose hash is the version, so a result names the exact rules used.

**`eligibility_results`** (derived): `deployment_id`, `purpose`, `eligible` (bool), `rule_set_version`,
`reasons_json` (per dimension: required, actual, blocking decision/flag ids), `computed_at_run_id`.

`curated_values` is a view (no table): per (target, field) the chosen value + `basis` (`single_source`, `all_sources_agree`,
`decision:<id>`) + a list of the competing values that remain in L1.

## 5. Review decision lifecycle

1. **Creation.** A person (or an authorised import file) appends a decision: authority, evidence, reasoning, target,
   timestamp. The pipeline never creates `verify`/`accept` decisions. Validation rejects: missing authority/reasoning,
   unknown target, evidence referencing an unknown `source_id`.
2. **Storage and re-ingestion.** The ledger is a human-authored *input* like raw data: `pipeline/decisions/*.jsonl`
   (append-only files, git-ignored by default because reasoning may be confidential). Each ingest reads it, verifies the
   hash chain, and copies it into the snapshot as `review_decisions`. Therefore a decision survives every re-ingestion,
   and the snapshot id covers decisions (the same data + ledger = same snapshot).
3. **Targets are stable natural keys** (event_id, deployment_id, comparison_id as a content hash, assertion key), not
   row numbers, so they survive rebuilds.
4. **Supersession.** A new decision with `supersedes_decision_id` replaces the effective one; the old row stays,
   `effective_status = superseded`. Only the latest in a chain is effective.
5. **Withdrawal.** `withdraws = true` removes effect without replacement (e.g. "decision made in error").
6. **Invalidation (stale).** Each decision stores the fingerprint of the evidence it saw. If re-ingestion changes that
   evidence (new document, new extractor version, changed value), the decision becomes `stale`: it is **not applied**, the
   related flag re-opens, and the decision is kept visibly with the reason. A person must re-confirm (new decision superseding).
7. **Preservation of the discrepancy.** `comparisons` and `field_assertions` are unaffected by any decision; views show
   "discrepancy + decision" side by side. A decision can change a *dimension state* or select a *curated value*, never an input.
8. **Conflicts between decisions** (two active decisions on one target+dimension) are an integrity error surfaced in
   `verify` and block eligibility for that target (state `disputed`).
9. **Integrity.** The ledger is part of `validate_snapshot` (hash chain + counts); a broken chain fails verification.

## 6. Quality dimensions (separately resolvable)

Each dimension is evaluated per applicable target with two independent layers: `automated_status` (machine, from L1-L4)
and `human_status` (from active L5 decisions only). `effective_status` is `human_verified`, `human_rejected`,
`disputed`, `automated_consistent`, `automated_inconsistent` or `not_assessed`. A human decision never overwrites the
automated status; both are shown.

| Dimension | Target | Automated can establish | Only a human/document can establish |
|---|---|---|---|
| Event association | document / deployment -> event | consistent date/instrument/location text across sources (already: corroboration) | that the recording belongs to this physical blast |
| Deployment identity | deployment / recording | same serial, same setup text; conflict detection (`DEPLOYMENT_SETUP_CONFLICT`) | same vs distinct physical deployments |
| Measurement validity | measurement | **numerical consistency** (report vs instrument vs waveform within tolerance), range plausibility | **physical validity**: correct installation, coupling, calibration, sensor orientation, trigger settings |
| Unit verification | measurement/field | unit text present and consistent with the instrument report | that the documented unit is the true unit of the stored number |
| Geographic verification | event / deployment | coordinate format/range, placeholder detection, internal consistency | that positions and distances are real |
| Timestamp verification | event / recording | agreement between independent instrument clocks | which clock/zone is authoritative; the physical event time |
| Waveform integrity | waveform | file hash, parse validity, sample count/rate consistency, channel completeness | - (automated is sufficient; a human may only add a note) |
| Source provenance | source / assertion | hash, path history, extractor version, locator | independence of the source (e.g. supplier transcription vs instrument original) |

Measurement validity is split into `numerical_consistency` (automated) and `physical_validity` (human). **Agreement
between a waveform and a report never raises installation, calibration or association status**; it can only make
`numerical_consistency` `automated_consistent`. The existing M3 views map as: `event_association`, `measurement_validity`
(= numerical only), `unit_verification`, `geographic_verification`, `timestamp_verification` retained and refined.

## 7. Deployment and recording identity strategy

Concept ladder (each level has its own id and provenance): **physical event** -> **instrument** (`vendor:serial`) ->
**receiver deployment** (instrument at one place/configuration in one event) -> **recording** (one trigger record held
by the instrument) -> **waveform** (one stored sample file, content fingerprint) -> **reported measurement** (a number a
document attributes to a recording or a deployment).

Problems today: `deployment_id = event__instrument` conflates (a) repeated recordings of one deployment and (b) distinct
deployments of the same instrument (moved/re-armed). `DEPLOYMENT_SETUP_CONFLICT` only flags it.

Proposal:

* **Preserve every existing identifier** (`event_id`, `instrument_id`, `deployment_id`, `waveform_id`, measurement keys).
* Add `recordings` (section 4). For every existing deployment, backfill one recording per distinct `recording_ref`
  (deterministic `recording_id = deployment_id + "__rec_" + sha1(recording_ref or fingerprint)[:10]`); measurements
  and waveforms get a nullable `recording_id`.
* A second recording of an instrument in an event gets `identity_status = unresolved` and its measurements are **never
  pooled or compared as one** until a decision `same_deployment` (-> `repeated_same_deployment`) or `distinct_deployments`
  is recorded with evidence.
* On `distinct_deployments`, a new deployment id is minted as `event__instrument#<n>` **by the decision**, never by the
  pipeline; the original `deployment_id` stays attached to the first recording. No silent renumbering.
* Evidence that may support the decision: independent GPS/position per recording, sensor/setup file differences,
  installation notes, operator log, trigger-time gap larger than the event, serial/recording counter.

## 8. Schema migration strategy (explained before implementation)

* Schema version becomes **4**; all changes are additive: new tables (`review_decisions`, `decision_evidence`,
  `decision_effects`, `recordings`, `comparisons`, `comparison_methods`, `dimension_states`, `eligibility_rules`,
  `eligibility_results` as stored or as views - to be decided in M4B/E) and nullable `recording_id` on
  `deployment_measurements` and `waveform_registry`.
* Uses the existing mechanism: `SUPPORTED_SCHEMA_VERSIONS` gains "4"; `TABLE_INTRODUCED_IN` marks the new tables "4";
  `load_current` initialises them empty for v3 snapshots; the first v4 publication writes a new snapshot. v1-v3 snapshots
  remain untouched and verifiable.
* Backfill is deterministic from existing rows (recordings), idempotent, and verified by a migration test that compares
  every pre-existing id and value before/after. `measurement_reconciliation` is kept and filled alongside `comparisons`
  until M4C is accepted.
* The decision ledger is not part of the migration; it starts empty.
* Rollback = keep pointing `CURRENT.json` at the previous snapshot (never deleted).
* The frozen-historical-schema work (technical debt) should be done before or with M4B so that v1-v3 are checked against
  exact definitions rather than the current ones.

## 9. Research eligibility rule matrix (deployment-level, versioned)

Levels: **H** = human_verified required; **A** = at least automated_consistent; **A\*** = automated consistent *when the
item exists* (absence does not invalidate); **-** = not required. "Resolved" = no unresolved/`disputed` state.

| Dimension | Exploratory waveform | Historical PPV | Geospatial environmental | Independent supplier benchmarking | Validated statistical |
|---|---|---|---|---|---|
| Source provenance | A | A | A | **H** (independent source) | H |
| Waveform integrity | **A** (required) | A\* (missing raw waveform does **not** invalidate an instrument-reported value) | - | A\* (required only if waveform-derived values are used) | A\* |
| Measurement validity - numerical | A\* | A\* (mismatch blocks until a decision) | - | A\* | A\* |
| Measurement validity - physical | - | H (or documented instrument report accepted by a decision) | - | **H** | H |
| Unit verification | - | **H** | H (distances) | H | H |
| Event association | any (label shown) | corroborated + H | corroborated + H | **H** | H |
| Deployment identity | any (label shown) | resolved | resolved | **H** | H |
| Geographic verification | - | - | **H** | H (distance) | H (if used) |
| Timestamp verification | - | date level only | date level | H | H (authoritative; time zone documented if absolute time used) |
| Open review flags on used variables | allowed | none | none | none | none |

Rules: (1) eligibility is computed from `dimension_states` by a **versioned rule file**; the result names the rule-set
version; it is never edited. (2) Only the dimensions listed for the purpose are evaluated. (3) The result is a list of
reasons per deployment and purpose (`required`, `actual`, blocking decision/flag ids) - eligible *and* ineligible. (4) The
default purpose when none is named is the most restrictive. (5) Different deployments of one event may differ. (6) Access
for any purpose other than exploratory goes through `query.connect(verify="full")` (or an equivalent verified-this-session
check) - eligibility never bypasses integrity verification. (7) Thresholds above are a proposal for scientific review;
they are data in the rule file, not code.

## 10. Mathematical comparison methodology

* **Units:** inches per second (in/s) is the primary velocity unit. Original value and unit are always kept. Conversion is
  applied only with a documented factor (e.g. 25.4 mm/in, a definition), is recorded in the comparison, and never
  replaces the original. Units that are not stated are not inferred (`not_comparable`).
* **Comparison tolerance (not uncertainty):** a rule for deciding whether two *recorded numbers* are consistent:
  `|a - b| <= tol`, where `tol` comes from a named basis: printing precision (half unit of the last printed digit of the
  less precise value, already used, tie-aware), sample interval for times, or a declared threshold. It says nothing about
  the true value.
* **Measurement uncertainty:** only from documented sources (instrument accuracy, resolution, calibration certificate,
  sensor specification). Stored as `uncertainty_*` with basis; **NULL when undocumented, never estimated**. When both
  sides have documented standard uncertainties, an additional test is reported:
  `|a - b| <= k * sqrt(u_a^2 + u_b^2)` with the coverage factor `k` stated. A pass of the tolerance test does not imply
  this one, and neither is a validity proof.
* **Outputs:** absolute and relative difference, tolerance kind and value, `outcome`, method id and version. A
  disagreement is recorded, never forced to agree.
* **Waveform-derived quantities:** peak, peak time (to the sample interval), zero-crossing frequency, vector sum, with
  the method named and versioned; derived with no filtering/resampling/baseline correction unless a method says so and is
  versioned.
* **Time:** instrument recording timestamps are readings of a clock; they are compared by minute with the existing
  independence rules; they are not physical event times until a timestamp decision exists. No time zone is inferred.
* **Scope limit:** no operational explosive design, firing-sequence simulation or optimisation; engineering documentation
  remains preserved evidence only.

## 11. Automated testing strategy

* All synthetic (no raw data, no confidential values); corruption tests only on temporary databases.
* Ledger: append-only enforcement, hash chain break detection, missing authority/reasoning/evidence rejected, unknown
  target rejected, supersede chains, withdrawal, two active decisions = `disputed`.
* Re-ingestion: decisions survive; unchanged evidence keeps them active; changed evidence makes them `stale` and
  re-opens the flag; same inputs + ledger give the same snapshot id.
* Immutability: after any decision, L1/L2/L3 rows are byte-identical.
* Quality dimensions: a table of (automated state x decision) -> effective state; waveform agreement never changes
  physical validity, deployment identity or event association.
* Identity: repeated recording and distinct deployment scenarios; no pooling while `unresolved`; existing ids unchanged by
  migration (golden before/after comparison).
* Eligibility: golden tests of the rule matrix per purpose; rule-set version recorded; a missing waveform with a verified
  reported value stays eligible for historical PPV; reasons are complete; `verify="full"` required path.
* Comparison maths: precision/tie cases, unit conversion with documented factor, undocumented unit = not comparable,
  uncertainty NULL handling, uncertainty test only with both documented.
* Migration v3 -> v4 on a synthetic copy; old snapshots still validate; v4 integrity validator tests (new tables
  missing = corruption; legitimately absent in v3).

## 12. Real-event validation plan (the validation event, read-only)

1. Run the v4 pipeline on a copy of the output directory; the project database is not touched until approval.
2. Show for the event: the unresolved timestamp dispute, the microphone-frequency discrepancy, the unverified distance, the
   NOMIS-vs-Instantel association status and the deployment identity as the *original discrepancies plus the states they
   produce* - with **no human decisions invented**.
3. Show the eligibility results per purpose with reasons (expected today: exploratory waveform eligible; historical PPV
   ineligible until unit/association decisions exist; the others ineligible).
4. Exercise the decision workflow only with clearly marked synthetic decisions in a scratch copy; real decisions are
   recorded only when ABC supplies an authority and evidence.
5. Confirm originals unchanged, repeat runs unchanged, `verify --all-snapshots` clean.

## 13. Implementation sequence (each stage needs separate approval)

* **M4B persistent review decisions and evidence:** ledger format and location, `review_decisions`/`decision_evidence`/
  `decision_effects`, hash chain, supersede/withdraw/stale logic, integrity validator extension, CLI to append and list
  decisions (no auto-approval), tests. Prerequisite: frozen historical schemas (technical debt) and schema v4 skeleton.
* **M4C cross-document measurement reconciliation:** `comparisons`, `comparison_methods`, unit handling, tolerance vs
  uncertainty, report-vs-instrument-vs-waveform for all documents, flags linked to comparisons.
* **M4D deployment and recording identity:** `recordings`, `recording_id` columns, backfill migration, identity decisions,
  no-pooling guarantees.
* **M4E purpose-specific eligibility and validation:** `dimension_states`, versioned rule files, `eligibility_results` with
  reasons, verified-access path, real-event validation report.

## 14. Risks, assumptions, unresolved decisions

* Who counts as an **authority** (roles, who may verify which dimension) - needs ABC input; the ledger stores it, it does not decide it.
* **Ledger location/format** (JSONL files vs a table written by a CLI), confidentiality of reasoning text, and backup.
* **Stable target keys** for assertions (confirm the existing `field_assertions` keys suffice or add `assertion_id`).
* **Stored vs derived** `dimension_states`/`eligibility_results` (derived views are safer; stored tables are faster to audit).
* **Thresholds in the matrix** (what "H" means for historical PPV, whether an instrument's own report is accepted evidence
  of physical validity) are scientific/governance decisions to be approved, not defaults.
* Decision timestamps are user-supplied (`decided_at`) plus system `recorded_at_utc`; backdating is visible but not prevented.
* Concurrency: one writer assumed (the existing run lock); multi-user decision entry is out of scope.
* Hash chains detect accidental or inconsistent edits, not a determined forger with write access to the ledger.
* Assumption: `inches per second` data from ABC documents is as documented; units are never inferred.
* Already tracked confidential CSVs in history (section 1) are an existing exposure risk outside this design.

## 15. Technical debt retained in the roadmap (not part of M4A)

Frozen historical schema definitions; comprehensive verification of referenced waveform and asset files; dependency
portability (only CPython 3.15.1 tested); performance benchmarking of full integrity verification; additional real-event
integration tests; validation of a real full-header Instantel CSV.

---

# Revision 2 (after the M4A architecture review) - supersedes conflicting text above

Status: design only. Where this revision differs from sections 1-15 (for example `supersedes` becoming a list, the
authority registry, assertion identifiers, the explicit recording relations), this revision governs.

## 16. Review authority

**Roles** (a role is a *scope of what may be verified*, never a rank):

| Role | May decide | May NOT decide |
|---|---|---|
| Research administrator | administers the authority registry, rule-set versions, ledger housekeeping (withdraw a mistaken entry on behalf of its author), source-provenance and documentary-completeness decisions | any undocumented physical condition (installation, coupling, calibration state, true position, true unit, true event time); administrative rank does **not** imply this |
| Engineering authority (site blast engineer / instrument operator / owner of the measurement) | deployment identity, physical measurement validity, geographic verification, event association (physical), timestamp authority (which clock/zone is correct), unit of the stored number when documented by the instrument | decisions outside the dimensions and targets named in their grant |
| Data reviewer | numerical-consistency dispositions (accept a comparison outcome, explain a mismatch), unit verification *from documentation*, source-independence judgement, notes | physical validity, deployment identity, geographic truth, timestamp authority (they may only recommend via `note`) |
| Automated pipeline | produces `automated_*` states, flags, comparisons, derived values | **any** human verification: it never writes ledger decisions; a ledger entry whose authority is the pipeline is invalid and inert |

**Identity vs claimed role vs granted role.** A decision names `person_id` (identity), `claimed_role` (informational) and
nothing else about power. What a person may do comes only from the **authority registry**
(`pipeline/decisions/authorities.jsonl`, append-only, hash-chained like the ledger): each grant has `person_id`, display
identity (name, organisation, contact reference), `role`, `scope` (dimensions and, optionally, events/sites),
`valid_from/valid_to`, `granted_by` (a different research administrator), `grant_evidence` (appointment letter,
procedure, e-mail reference), `recorded_at_utc`. Rules: no self-grant; the first administrator is an explicit, flagged
`bootstrap` entry approved outside the system and visible in every report; revocation is a new entry, never an edit.
Authority is evaluated at the decision's `recorded_at_utc` (not the user-supplied `decided_at`), so a later grant cannot
retroactively legitimise an earlier decision (a re-confirmation by the newly authorised person is needed). A
`claimed_role` that does not match the grant is stored, but the grant decides.

**Which roles and evidence can support each dimension:**

| Dimension | Roles allowed to verify (human) | Acceptable evidence types |
|---|---|---|
| Source provenance | research administrator, data reviewer | source document with hash, transmittal e-mail/record, instrument export metadata |
| Waveform integrity | automated only (a data reviewer may add a note) | file hash, parse checks |
| Unit verification | data reviewer (documented), engineering authority | instrument report/specification page, device configuration printout, calibration sheet |
| Measurement validity - numerical | data reviewer | comparison rows (L3), method id |
| Measurement validity - physical | engineering authority | installation record, photos/field log, calibration certificate, sensor setup file, operator statement |
| Event association | engineering authority | blast log, instrument trigger time vs blast time, site record |
| Deployment identity | engineering authority | position/GPS per recording, setup file differences, operator log |
| Geographic verification | engineering authority | survey record, coordinates with documented reference, site plan |
| Timestamp verification | engineering authority | instrument clock settings, field log, time-synchronisation record, documented time zone |

A decision lacking an allowed role for its dimension, or with no evidence of an allowed type, is **inert** (see 17).
Administrative authority never substitutes: an administrator may *record* an engineering authority's decision only as a
`note` pointing to that person's own entry.

## 17. Decision lifecycle (deterministic)

Ordering: decisions are processed in **ledger order** (`ledger_seq`, append position), never by timestamp. The outcome is a
pure function of (ledger, authority registry, current evidence, rule versions): the same inputs always give the same states.

Validation pipeline per decision, in order; the first failure sets the inert status and processing of that decision stops
(the entry is always kept, never edited):

1. **Invalid reference** (`invalid_reference`): target key, evidence source id, or any referenced decision id does not exist;
   `supersedes`/`withdraws` points to the same or a *later* ledger position, to another target or another dimension.
   Because references may only point backwards, circular supersession is impossible by construction; if a cycle is ever
   found (tampering), every member is `invalid_reference` and `verify` reports it.
2. **Insufficient authority** (`unauthorized`): no grant covering role/dimension/scope at `recorded_at_utc`, or no allowed
   evidence type. Kept, visible, inert; the target's state does not change.
3. Otherwise **valid**, then assigned one effective status:

| Status | Definition | Effect on the dimension |
|---|---|---|
| `active` | valid, not superseded/withdrawn, evidence unchanged | its outcome is the human status |
| `superseded` | a *valid* decision lists it in `supersedes` | none (history only) |
| `withdrawn` | a valid `withdraw` entry references it (same author, or a research administrator for procedural error) | none; the dimension returns to "no human decision" |
| `stale` | recomputed evidence fingerprint differs from the stored one (section 18) | none; dimension = `review_required` |
| `conflicting` | two or more valid, non-superseded decisions for the same target+dimension with different outcomes, or two decisions superseding the same predecessor (a fork) | dimension = `disputed` |
| `invalid_reference`, `unauthorized` | see above | none |

Rules: (a) a later timestamp or later ledger position **never** resolves a conflict; only a new valid decision whose
`supersedes` list names *all* conflicting decisions does. (b) Two active decisions with the *same* outcome do not
conflict (they corroborate). (c) A `supersedes` entry must carry the same target and dimension and authority at least
sufficient for that dimension; otherwise it is `unauthorized`/`invalid_reference` and the predecessor stays in force.
(d) **Stale superseding decision:** it does not reactivate the older one. The predecessor stays `superseded`, the dimension
becomes `review_required` and the report lists both. Restoring an earlier judgement needs an explicit new `reaffirm`
decision that references it (and the stale one) and carries a fresh fingerprint. (e) Withdrawing a superseding decision
likewise does not silently restore its predecessor (same `review_required` outcome). (f) Nothing is ever deleted or
rewritten; `verify` fails on a broken hash chain but reports invalid/inert entries as states, not as corruption.
(g) Original evidence (L1-L3) and every decision stay queryable regardless of status.

## 18. Evidence fingerprints

A decision stores (i) the **list of evidence items** it relied on and (ii) their combined fingerprint, so a change can be
explained, not only detected.

* **Evidence item** = `{kind, stable_id, content_hash}`:
  * *assertion*: `stable_id = assertion_id`, a new deterministic column on `field_assertions`/reported measurements:
    `sha1(source_id | canonical_field_name | canonical_locator | ordinal)` where `source_id` is the content hash (so
    relocation or renaming never changes it), the locator is page/cell/part/anchor in canonical form, and ordinal
    distinguishes repeated labels. `content_hash` covers `value_text` as printed (decimal string, never a float),
    `unit`, printed decimals, and channel/metric.
  * *waveform-derived value*: `stable_id = measurement key`, `content_hash` of (waveform content fingerprint, method id,
    method version) - not the floating-point result.
  * *comparison*: `stable_id = comparison_id`, `content_hash` of (both item hashes, method id/version, tolerance
    kind/value, outcome).
  * *source document*: `stable_id = source_id`, `content_hash = source_id` (bytes unchanged).
* **Relevant evidence set (selector, versioned, per dimension and target):** e.g. for measurement validity of measurement
  *m*: *m*, every comparison containing *m*, and the waveform fingerprint if used; for event association of document *d*:
  the assertions of *d* that were used to corroborate plus all assertions from other documents about the same
  event-level fields (so a *new conflicting* document changes the set); for timestamp verification: all timestamp
  readings of the event with their origin kind. An **unrelated new document, an unrelated field, a moved file, a new run
  or ingestion timestamp, extractor version bumps that leave outputs identical, `office.*` metadata and row order never
  change it.**
* **Canonical serialization:** items sorted by `(kind, stable_id)`; JSON with sorted keys, no whitespace, UTF-8,
  Unicode NFC strings, dates as ISO-8601, numbers as the printed decimal text, `null` explicit; root fingerprint =
  `"fp1:" + sha256(serialized)`.
* **Versioning:** the prefix names the algorithm *and* its selector definitions. The pipeline keeps every released
  version; a decision is always re-evaluated with the version it was created under, so changing the algorithm never
  mass-invalidates decisions. New decisions use the latest version.
* **When relevant evidence changes:** the decision becomes `stale` (not applied), the related flag reopens, and
  `decision_effects.stale_reason` lists the changed/added/removed items. The original decision, evidence list and
  fingerprint stay as written. Re-confirmation is a new decision (section 17d).

This resolves the earlier open question: `field_assertions` needs the additive `assertion_id` column (schema 4).

## 19. Deployment and recording identity - explicit relationships

| Relationship | Cardinality | Notes |
|---|---|---|
| physical event -> deployment | 1 to 0..n | a deployment belongs to exactly one event |
| instrument -> deployment | 1 to 0..n | one instrument can have several deployments, in one event or across events |
| deployment -> recording | 1 to 0..n | repeated recordings (re-trigger, re-arm) stay separate until an identity decision; no pooling |
| recording -> waveform | 1 to 0..n | a waveform (content fingerprint, per event) belongs to at most one recording; unlinked waveforms stay `unresolved`; the same bytes in two events are two waveform ids |
| recording -> reported measurement | 1 to 0..n | a reported measurement may exist **with no waveform at all**; it remains a valid instrument-reported historical value |
| recording -> waveform-derived measurement | 1 to 0..n | exists only when a waveform exists; derived from it with a named method |
| deployment -> reported measurement (recording unknown) | 1 to 0..n | `recording_id` is NULL when the document does not identify the recording |

Consequences: eligibility for historical PPV is evaluated on (deployment, recording, reported measurement) and does not
require a waveform (section 9); a waveform-based purpose requires the waveform branch only. All existing identifiers
(`event_id`, `instrument_id`, `deployment_id`, `waveform_id`, measurement keys) are preserved; `recording_id` and
`assertion_id` are additive (schema 4); the recording backfill is deterministic and covered by the migration test.

```mermaid
erDiagram
  events ||--o{ deployments : "1 to 0..n"
  instruments ||--o{ deployments : "1 to 0..n"
  deployments ||--o{ recordings : "1 to 0..n"
  recordings ||--o{ waveforms : "1 to 0..n"
  recordings ||--o{ reported_measurements : "1 to 0..n (waveform not required)"
  recordings ||--o{ waveform_derived_measurements : "1 to 0..n (needs waveform)"
  deployments ||--o{ reported_measurements : "recording unknown"
```

## 20. Addendum to risks and open items

* The review message supplying this revision was cut off in the middle of its section 5 and had no later sections; if
  further requirements exist (for example the remainder of the identity section), they are not reflected here.
* The grant registry and ledger need a decision on storage location and backup (as in section 14).
* Who may act as the first research administrator is organisational, not technical (bootstrap entry).