# M7 R4 implementation report

Corrective implementation authorised in "M7 R4 - Corrective Implementation Authorization". It is **not** a new milestone,
**not** a production migration and **not** final M7 approval. Nothing is committed, merged or pushed; branch
`m7-r4-review`, baseline `main` at `769c7ef` (schema `4.dev-m7.2`, rule set `er4`). No production database or snapshot was
read or migrated. Checkpoint and plan: `M7_R4_CHECKPOINT.md`. The independent R3 corpus, its oracle, manifests and report were
not modified; everything R4 needed was built as separate synthetic fixtures or run from a copy.

## 1. Versions (what changed, what was preserved)

| Item | R3 | R4 | Notes |
|---|---|---|---|
| development schema | `4.dev-m7.2` | `4.dev-m7.3` | frozen `schema_history/dev/4.dev-m7.3.json`; only `eligibility_results.result_id` pattern `er5_...` differs |
| proposed production schema | `5` | `6` | frozen `schema_history/v6.json`; governed databases write only `6`; `4.dev-m7.2` and `5` stay frozen and readable |
| eligibility rule set | `er4` | `er5` | `er5` = `er4` + one gate (section 3.3); `er4` hash unchanged (`dc8dfcaa...`) |
| comparison method set | `cm4` | `cm5` | selected only when an item uses a R4 derivation; older snapshots rebuild without R4 additions |
| `instantel_pdf` | 2 | 4 | partial-row preservation, diagnostics, header assertion (-3); repeated rows/headers, extra values, Sensor Check slots, non-velocity units (-4, see `M7_R4_ADDENDUM_REPORT.md`) |
| `register_xlsx` | 2 | 3 | sheet cells, formula associations, diagnostics |
| `blast_report_pdf` | 1 | 2 | no angular unit on a text location label |

Result identifiers carry the rule set, so every eligibility-changing change re-evaluates; verification decisions whose
fingerprints cover changed evidence become stale through the existing fingerprint mechanism (the Sensor Check basis and text
of a derived maximum were deliberately **not** changed, so no earlier decision goes stale for that reason).

## 2. Resolution matrix F-01 ... F-15

| Finding | Resolution | Where | Tests |
|---|---|---|---|
| F-01 component evidence | The printed geophone header of an Instantel report (`geophone_channel_header` assertion) is admissible component evidence when no Sensor Check rows exist; Sensor Check stays separate quality information. Math derivation and scientific qualification stay separate. | `instantel_pdf.py`, `compare.py::_derived_max_items` | `test_m7_r4_components` |
| F-02 maximum component PPV | Derived only for a complete, distinctly labelled, vocabulary-checked, unit-compatible, finite and non-negative set; contradictory header/Sensor Check, a header recorded twice, incomplete/duplicate/negative/non-finite/unit-incompatible sets derive nothing; a peak vector sum never substitutes. NOMIS report without recording reference: REPORT-LOCAL derivation (method `cm5`, `acquisition_status=recording_unidentified`, no acquisition key, no recording group, no promotion). The identity layer links it as `recording_not_stated`. | `compare.py`, `identity/recordings.py` | `test_m7_r4_components` (incl. identity layer) |
| F-11 circular waveform association | `er5` gate `waveform_association` on `sampled_signal` and `physical_amplitude` for waveforms whose link is only `corroborated_by_report`: unresolved until an authorised human verification (`deployment_identity`) exists; rejected -> ineligible; stale with the evidence. Content profile, exploratory access, own-header waveforms and independent instrument measurements unchanged. | `eligibility/er5.py`, `rules.py` | `test_m7_r4_waveform` |
| F-07 partial Instantel extraction | Field-level preservation: raw numeric assertions with locators, explicit missing unit, diagnostics `PPV_UNIT_MISSING`, `PPV_UNIT_UNRECOGNISED`, `PPV_ROW_INCOMPLETE`, `PPV_ROW_UNREADABLE`; event flag `PARTIAL_EXTRACTION`; no measurement, no PPV. A report with no PPV row stays unreadable (`PDF_NO_PPV`); retry/incremental semantics unchanged. | `instantel_pdf.py`, `common.py`, `derive.py` | `test_m7_r4_partial`, `test_m5_components` |
| F-06 historical compilation evidence | Non-record sheets keep every cell, formula text, cached-value availability, header/unit context and association status; a formula that is exactly one direct single-cell reference gives a documentary relationship; never evaluated, no position/number association; C17 constants in formula columns flagged; adds no independent observation. | `register_xlsx.py`, `derive.py` | `test_m7_r4_register`, `test_m6_register_pipeline` |
| F-05 schema reference link | Spec cites `python -m abc_pipeline schema`, the frozen definitions and `SCHEMA_HISTORY.md`; a test scans docs for dangling links. | docs | `test_m7_r4_secondary` |
| F-08 wording | No "conflicting measurements" when quantity equivalence is unresolved; the comparison diagnostic is reused. | `M7_R4_STATUS_SEMANTICS.md`, assessment | `test_m7_r4_secondary` |
| F-09 ambiguous measurement columns | Review diagnostic `REGISTER_AMBIGUOUS_MEASUREMENT_COLUMNS`; all assertions preserved. | `register_xlsx.py`, `derive.py` | `test_m7_r4_register` |
| F-10 | Deferred as authorised. | - | - |
| F-12 angular units on text | `blast_report_pdf-2` writes `deg` only for a numeric location. | `blast_report_pdf.py` | `test_m7_r4_secondary` |
| F-13 authorization | Fail-closed behaviour kept; "policy adopted" vs "authorised validated access" documented. | `M7_R4_STATUS_SEMANTICS.md` | doc only |
| F-14 exit codes | Documented and tested (command success vs database integrity vs open extraction failures vs acceptance success). **CLI exit codes unchanged.** | `M7_R4_STATUS_SEMANTICS.md` | `test_m7_r4_secondary` |
| F-15 event association | Cause proven, no change: `identity/recordings.py::_event_association` returns `corroborated` only if every source of the recording group is corroborated; a stripped CSV is folder-only (`not_assessed`) -> `user_assigned_folder` -> `event_association_not_established`. | `M7_R4_STATUS_SEMANTICS.md` | `test_m7_r4_secondary` |

## 3. Scientific eligibility before / after

### 3.1 Rule/behaviour differences
See `M7_SCIENTIFIC_ELIGIBILITY.md` section 5a and `SCHEMA_HISTORY.md`.

### 3.2 Before/after on the independent R3 corpus (isolated copy, pristine package)
`r4_run` (outside the repository): fresh governance, ingest of the 65 occurrences, snapshot `83e3318bb6c61229` (schema
`4.dev-m7.3`, `er5`) against the R3 snapshot `d01b0f1f7148bd3b` (`4.dev-m7.2`, `er4`). Evidence: `review_only/R4_BEFORE_AFTER.json`,
`review_only/R4_TRUTH_AFTER.json`.

* Results: 3560 -> 3660. The 100 added are `measurement_item` results of the 20 new derived maxima (5 rules x 20).
* **Status changes on shared targets: exactly 20**, all in `waveform_signal`: the ten stripped CSVs' `sampled_signal` and
  `physical_amplitude` profiles go eligible -> unresolved (`waveform_association_not_established`; the circular-amplitude
  limitation code stays). Nothing else changes status: `physical_vibration`, `primary_event_receiver_ppv`, supplier,
  historical and engineering results are identical.
* `max_component_ppv` items: 0 -> 20 (10 Instantel from the printed header; 10 NOMIS report-local). The independent
  comparator: `ppv_reconciliation` 90 pass / 1 fail -> **91 pass / 0 fail**; total 948 pass; the one remaining FAIL is the
  comparator's own hard-coded expectation of rule set `er4` (now `er5`, by design).
* Package baseline manifest (30 checks): 9 pass / 21 fail -> **29 pass / 1 fail**. The one failure,
  `unverified-primary-population`, is the reviewer's F-03 manifest defect (10 unresolved Instantel + 10 ineligible NOMIS,
  `no_recording_for_deployment`) and is identical before and after; the expectation was not rewritten.
* Open review flags 103 before and after with identical codes (no flag deltas on this corpus), open failures 0, `verify` OK,
  smoke manifest exit 0. The historical register now also preserves **30** `register.sheet_cell` assertions (formula and
  compilation sheets); historical measurements (10) and waveforms (10) are unchanged, i.e. the sheet cells add no
  observation.
* The NOMIS deployments stay ineligible for `primary_event_receiver_ppv`: a report-local derivation never becomes an
  event-receiver observation.

### 3.3 The `er5` gate
`gate(res, "waveform_association", "deployment_identity", "A", human("waveform", wid, "deployment_identity"), False)` on the two
profiles above, only when `deployment_link_status == "corroborated_by_report"`.

## 4. Positive control (mandatory) - `tests/m7_r4_positive_control.py`, `test_m7_r4_positive_control.py`
Separate synthetic experiment through the REAL extractors into an isolated development database; no identifier is
hard-coded and no rule is weakened. Expected values are computed from the generated waveform samples.

1. EV1: Instantel report **without Sensor Check rows** (header documents the components) + full-header CSV. EV2: report + stripped CSV.
2. Derived maxima (`cm5`, basis "printed geophone section header") 0.0701 and 0.0552 in/s = independently calculated sample maxima.
3. Authorised synthetic verifications (`verify_primary`) and approved specifications -> `research.validated(primary_ppv)`
   returns both rows: `quantity max_component_ppv`, `value_in_s` equal to the independent maximum, unit `in/s`, provenance
   (`recording_ids_json`, `item_ids_json`) and event-receiver identity (`deployment_id = <event>__<vendor>:<serial>`); metadata
   schema `4.dev-m7.3`, rule set `er5`.
4. `waveform_physical`: EV1 (own header) included without any amplitude-only qualification; EV2 excluded
   (`waveform_association_not_established`) until an authorised `deployment_identity` verification on the waveform; then included.
5. Supersession: the supporting report is removed -> EV1 leaves validated research (`not_current`); restored -> returns;
   replaced by a changed report -> `event_association_verification_stale`, leaves; unchanged re-ingestion publishes nothing.

## 5. Acceptance coverage completion - `tests/test_m7_r4_acceptance_coverage.py`
C11/C12 through the real transcription extractor (unidentified provider; no receiver; ambiguous receiver: values kept as
transcribed, event/quantity unestablished, no pairing, supplier results unresolved); the `changes` manifest kind with
expectations written independently (and a deliberately wrong expectation that fails; "no previous snapshot" fails);
replacement / missing / restoration / idempotency; verification staleness when evidence is replaced; a parser version change
reprocesses with identical interpretation; the er4 -> er5 rule-set change alters only the circular waveform profiles.
A smoke manifest alone is not claimed as full acceptance.

## 6. Verification
Single-process full suite on the final tree (`pytest tests -q -p no:cacheprovider`): **1324 passed, 2 skipped, 0 failed**
(770 s). The 2 skips need private data or a local raw folder (by design). An earlier full run (before the identity-layer
fix and the final fixtures) had one failure, `test_schema_history::test_unknown_identifiers_are_refused`, because `6` became
a known id; the test now uses `7`. The suite includes the pre-existing `*_real_data` tests, which read the local production
snapshot **read-only**; the pointer was checked afterwards: `52afa2fb49728ad2`, `CURRENT.json` last written 2026-12-09, unchanged.
Isolated procedure: section 8. Standalone positive control: `review_only/R4_POSITIVE_CONTROL_EVIDENCE.json`.

An identity-layer defect was found by the isolated corpus re-run and fixed in R4: the report-local NOMIS derivation aborted
ingestion (`derived value ... combines components of 1 candidate groups`) because the identity layer required a recording
group for every derived value. It now links such a value as `recording_not_stated` (no group), and a regression test runs the
identity layer over it (`test_the_report_local_maximum_passes_the_identity_layer_attributed_to_no_recording`).

## 7. New and modified tests
New: `test_m7_r4_components` (13 + parametrised), `test_m7_r4_waveform` (7), `test_m7_r4_register` (7), `test_m7_r4_partial` (8),
`test_m7_r4_secondary` (7), `test_m7_r4_positive_control` (5), `test_m7_r4_acceptance_coverage` (7) and the module
`m7_r4_positive_control.py`. Modified to the new versions or semantics: `test_m4c_r3_components`, `test_m5_components`
(a short PPV row is now a partial extraction), `test_m6_register_pipeline`, `test_m7_schema`, `test_m7_migration`,
`test_m7_cli`, `test_m7_assessment`, `test_m7_research`, `test_schema_history` (id `6` is now known),
`m4d_fixtures.py` (a derived value may have no recording only when it is a report-local derivation of a recording-less document).

## 8. Reproducible isolated acceptance (no production access)
```
# 1. a fresh root from the PRISTINE package (raw, registers, config, manifests) and governance initialised by the package tool
#    (scripts: review_only/r4_run_scripts/mkroot.ps1 and run.ps1; paths are the reviewer's, edit the first lines)
mkroot.ps1 <new empty dir>
python -m abc_pipeline ingest --config <root>/acceptance.toml           # schema 4.dev-m7.3, er5
python -m abc_pipeline verify --config <root>/acceptance.toml
python -m abc_pipeline assess --config <root>/acceptance.toml --out <root>/reports/population_assessment
python -m abc_pipeline accept --config <root>/acceptance.toml --manifest <root>/manifest_smoke.json
python compare_truth.py <package> <root> <out.json> <root>/dev           # independent comparator
python compare_before_after.py <R3 dev dir> <R4 dev dir> <out.json>
python tests/m7_r4_positive_control.py <empty dir>                       # positive control, writes evidence.json
python -m pytest tests -q -p no:cacheprovider                            # single process
```
A manifest written for `4.dev-m7.2`/`er4` is validated against the frozen definition of the snapshot it is run on; the
original manifests are used unmodified and their results interpreted, never rewritten.

## 9. Remaining limitations and unresolved decisions
* **Owner decisions** (unchanged, not made here): approval of `er5`/schema `6`/`cm5` for production, analysis specifications,
  roles; the real production migration; whether a report-local NOMIS maximum may ever support research beyond documentary use
  (currently never primary: `no_recording_for_deployment`); the governance policy to adopt (F-13).
* F-10 deferred. A new manifest version for `er5` is needed to express the new expectations independently; the existing
  original manifest cannot be run against `er5` for rule-set checks and is not edited.
* Flags of a superseded source stay open and belong to the superseded content (existing behaviour, now also for
  `PARTIAL_EXTRACTION`).
* (Superseded by the addendum, IR4-01) extra PPV tokens beyond the header's channel count are no longer ignored: see
  `M7_R4_ADDENDUM_REPORT.md`.
* The R3 rehearsal of the production migration (schema 3 -> 5) was **not** repeated for schema 6; the frozen definitions,
  rule/method mappings and backup/restore paths are covered by tests only. A rehearsal on a copy is part of any production
  approval.
* `waveform_association` verification is a human decision; no human decision was made or simulated outside synthetic tests.
* Registers: sheet cells are evidence only; unresolvable/unsupported formulas are preserved, never evaluated.
* Windows file-lock `PermissionError` during an atomic rename was observed once when two pytest processes ran at the same
  time; every test passes when run alone (suite is single-process by design).
