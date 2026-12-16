# M7 R4 corrective addendum: report

Response to "M7 R4 - Independent Review Disposition and Final Corrective Addendum". Bounded corrective addendum on branch
`m7-r4-review` (base `main` `769c7ef`); not a new milestone. Nothing is committed, merged or pushed; the live production
database was not opened for migration (the existing `*_real_data` tests read it read-only; the pointer was checked after the
runs: snapshot `52afa2fb49728ad2`, `CURRENT.json` last written 2026-12-09). Checkpoint and plan: `M7_R4_ADDENDUM_CHECKPOINT.md`.
Earlier delivery: `M7_R4_IMPLEMENTATION_REPORT.md` (unchanged except where it points here).

## 1. Corrections (IR4-01 ... IR4-04), all reproduced and tested through the real PDF extraction path

| Finding | Behaviour before | Behaviour now (`instantel_pdf-4`) | Tests |
|---|---|---|---|
| IR4-01 extra tokens | a fourth valid velocity value on a three-channel row was silently dropped | a further value **with a velocity unit** makes the row ambiguous: kept verbatim (`unassigned_row.ppv`), `PPV_ROW_EXTRA_VALUES`, no measurement, no derived maximum; other extra text is kept (`unexplained_row_tokens.ppv`, `PPV_ROW_EXTRA_TOKENS`) and does not block a complete row; the printed chart title is not measurement evidence | `test_m7_r4_addendum` |
| IR4-02 repeated header / PPV row | the first header and the first PPV row were selected silently | every occurrence is preserved (later ones numbered `#2`...); identical repetition is harmless (`repeated_identical_row.ppv`, one component set); contradictory PPV rows: all kept verbatim, `PPV_ROW_CONFLICTING`, none used; contradictory headers: `GEOPHONE_HEADER_CONFLICTING`, no component set, no channel assignment; the comparison layer treats identical repeated headers as one set and different ones as no documentation. Other geophone rows that repeat with different content are not used (`GEOPHONE_ROW_CONFLICTING`) | `test_m7_r4_addendum`, `test_m7_r4_components` |
| IR4-03 Sensor Check slots | `Sensor Check N/A Failed Passed` gave Tran=Failed, Vert=Passed | positional slots: Tran=N/A (`sensor_check_not_available.Tran`), Vert=Failed, Long=Passed; a row that is not exactly one `Passed`/`Failed`/`N/A` per printed channel is kept verbatim (`SENSOR_CHECK_ROW_MALFORMED`) and maps nothing; the Frequency and Overswing rows are positional in the same way; an unavailable slot is still a positional component of the printed header and does not make the header contradictory | `test_m7_r4_addendum` |
| IR4-04 dimensions and numbers | a PPV row in `psi` created PPV measurement objects without a diagnostic | a recognised non-velocity unit is `PPV_UNIT_DIMENSION_MISMATCH`: original text and unit kept as raw assertions, no velocity measurement, partial-extraction flag; **cm5** requires finite, non-negative components on **every** derivation path including the legacy Sensor Check basis; `cm3`/`cm4` rebuilds keep their frozen behaviour (the derivation of a maximum beside an invalid component, rejected later by eligibility) | `test_m7_r4_addendum`, `test_m7_validity`, `test_m6_r2_corrections` |

Retained from R4: no measurement and no PPV is ever qualified from partial evidence; no eligibility rule was weakened.

## 2. Versioning consequences (decided in the checkpoint, reported here)

| Item | Result |
|---|---|
| `instantel_pdf` | `-3` -> `-4` (extraction results change for the cases above; cached extractions are reprocessed: in the migration rehearsal 10 reports were reprocessed `instantel_pdf-2 -> -4`, all identical in interpretation) |
| comparison method set `cm5` | **definition changed** (adds `numerical_validity`, the N/A-slot and repeated-header statements): hash now `d60017ceb9daf162...`. `cm5` was never approved or released. Consequence: R4 evidence snapshots published with the first `cm5` text (for example the isolated R4 re-run `83e3318bb6c61229`) are not readable by the corrected code ("comparison method set this code does not implement") and were re-created; no governance decision refers to them |
| `cm3`, `cm4`, `er1`...`er4`, schemas `4.dev-m7.2`, `5` | unchanged (hash tests) |
| rule set `er5`, schema `4.dev-m7.3` / `6` | unchanged (`HASHES.json` unchanged; `er5` rules hash `87271ceef738a02c...`) |
| reviewer manifests | name `cm5` only; no explicitly expected identifier changed, so no manifest update is requested |

## 3. Independent acceptance artifacts (unmodified, from the owner's folder)

| Artifact | Run | Result |
|---|---|---|
| `verify_pack_posix.py` (byte-identical to the R3 patched copy) | static, no pipeline import | PASS: 64 source hashes, 10 waveform files, 312320 rows, PPV/PVS, 60 transcriptions, manifest shape |
| `M7_R4_independent_manifest.json` (111 checks) | fresh pristine copy, fresh synthetic governance, no decisions, no approvals | **111 passed, 0 failed** |
| `M7_R4_manifest_after_approval.json` (5 checks) | fresh root, all eight analysis specifications approved by the synthetic engineering authority (policy adopted, re-ingested), no verification decisions | **5 passed, 0 failed** |
| original R3 `manifest.json` (30 checks), kept as before | baseline | 29 passed, 1 failed: the reviewer's F-03 manifest defect (`unverified-primary-population`), unchanged; R3 artifacts and earlier failed evidence are preserved |
| independent comparator (`compare_truth.py`) | baseline | 948 pass, 1 fail (its hard-coded rule-set label `er4`), 19 info |

## 4. Complete corpus, challenge scenarios and controls

* **Ten-event corpus** (fresh root): ingest 65 occurrences, 62 parsed, 3 registered only, 0 failed; `verify` OK; smoke manifest exit 0;
  3660 eligibility results; the 20 derived maxima equal the earlier R4 run item for item.
* **24 challenge scenarios** (C01..C19, R3_01..R3_05) each: ingest, status, verify exit 0. **C04** (units removed from the
  standalone PPV row): the report is now parsed, three `reported_unverified.ppv.<channel>` assertions keep the numbers with an
  explicit missing unit, no PPV measurement for that report, `PARTIAL_EXTRACTION` flag, 0 open failures (R3: the whole report failed
  with `PDF_NO_PPV`). **C17** (compilation conflict): 30 `register.sheet_cell` assertions, 29 unambiguous direct formula references
  and 1 `constant_in_formula_column` with `REGISTER_FORMULA_COLUMN_HAS_CONSTANT`; 10 historical measurements unchanged.
* **C11 / C12**: the original variants delete the transcription, so they do not exercise it. Supplemental, separately versioned
  variants keep the real transcription and image table and change one thing (`supplemental_c11_c12.py`, expectations written from
  the scenario): provider unidentified, receiver missing, receiver ambiguous, and the unmodified baseline. All four: 60 values
  extracted by the real extractor, values and labels preserved as transcribed, all `unverified`, no event/quantity/pairing,
  all 60 supplier-benchmark results unresolved; origin `unidentified` for the first variant. In-repository equivalents:
  `test_m7_r4_acceptance_coverage`.
* **Governance flow** (synthetic people only): unapproved access refused; approval by a person without engineering authority refused;
  engineer approval then re-ingest; an outsider's decision refused; engineer decisions on one recording leave one validated
  `primary_ppv` row and 19 excluded.
* **Incremental changes** (corpus-level): unchanged re-runs publish nothing (twice); removing a file keeps its evidence (marked missing), restoring it
  needs no re-extraction, a rename is a rename, an in-place modification supersedes the old content, an added file is registered; `verify` OK.
* **`changes` manifest kind**: `test_m7_r4_acceptance_coverage` (independent expectations, a wrong expectation fails, no previous snapshot fails).
* **Positive controls**: `test_m7_r4_positive_control` and `m7_r4_positive_control.py` (independently calculated maxima enter
  validated `primary_ppv`; waveform physical qualification without the circular match; removal, restoration, replacement; idempotency).

## 5. Schema 3 -> 6 migration rehearsal

**What was performed: a rehearsal on a SYNTHETIC schema-3 database** built by production ingestion of the synthetic corpus (its
Instantel parser labelled `instantel_pdf-2` so that it behaves like a database written by earlier code). **It is not equivalent to a
rehearsal on a representative production backup**: no immutable production backup copy was authorised or used, and the live
database was not opened. Result 11 of 11 (`rehearse_migration.py`):

1. source built (schema 3, 16 tables, 10 waveform, 40 asset, 60 cache files);
2. pre-migration backup creates, verifies, restores; the restored schema-3 database verifies and is byte-identical;
3. `migrate --kind rehearsal`: schema `6`, rule set `er5`, method sets `cm3 cm4 cm5`, provenance (`3 -> 6`, 16 preserved tables, files copied 10/40/60);
4. source tree unchanged; all 16 original evidence tables identical in content; none lost;
5. `verify` reads the migrated database; waveform, asset and extraction-cache files present and intact; a second migration gives the same snapshot id;
6. production kind without confirmation and a non-empty destination are refused, nothing written;
7. post-migration backup creates, verifies and restores the same snapshot;
8. first incremental ingestion under the final parser versions: 50 reused, 5 extracted, **10 reprocessed (`instantel_pdf-2` -> `instantel_pdf-4`, 10 identical)**, published; the second ingestion publishes nothing;
9. validated research access is refused while no approval exists (`ApprovalMissing`);
10. rollback pins a snapshot (ingestion and access refused), unpinning by rebuild works;
11. removing `database_dir` returns to the schema-3 database; its files are unchanged after every step.

A rehearsal on an authorised immutable production backup copy remains open and is a condition for any production decision.

## 6. Verification totals

Single-process full suite on the final tree (`pytest tests -q -p no:cacheprovider`): **1348 passed, 2 skipped, 0 failed, 0 blocked**
(796 s). The 2 skipped tests need private data or a local raw folder (by design); nothing was blocked: the reviewer files were
supplied and run. Progression kept as evidence: first R4 delivery 1324 passed / 2 skipped (after an earlier run with 1 failure,
`test_schema_history`); addendum run with 3 failures (the legacy negative-component tests: derivation now withheld under `cm5`),
fixed by stating the cm5 behaviour and keeping the cm3/cm4 behaviour under test; final run above. New or changed tests in the addendum:
`test_m7_r4_addendum` (24), `test_m7_r4_components` (one test replaced, one added), `test_m7_validity`, `test_m6_r2_corrections`,
`m4d_fixtures` (earlier). The pre-existing `*_real_data` tests read the local production snapshot read-only; its pointer after
all runs: `52afa2fb49728ad2`, file last written 2026-12-09.

## 7. Remaining limitations

* The migration rehearsal used a synthetic source (section 5).
* `cm5`/`er5`/schema `6` approval for production stays an owner decision; the corrected `cm5` definition must be the one approved.
* A non-velocity extra token or a chart-adjacent number on a PPV row is preserved and flagged but does not block the row; if a real
  report prints a further value without a unit as a real component, the row would be complete in the printed channels only.
* Flags of a superseded source stay open and belong to the superseded content.
* Sensor Check, Frequency and Overswing rows with trailing chart numbers are tolerated only for the Frequency/Overswing rows (extra
  tokens ignored there); a Sensor Check row with any other word is malformed by design.
