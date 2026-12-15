# M7 R3: corrections of the independent technical review

Reviewed archive: `ABC_Pipeline_M7_Review_R2.zip`, 881,135 bytes, 205 entries, SHA-256
`ed65ca04ed2766c90d28c6a607b3ddfe084f3dc4be34c1242cb5ae8d0d5d6602`.

**Status:** the R3 software implementation was independently accepted on 2026-12-15 (section 11); operational approval is a separate matter and has not been given. This revision corrects six findings and the targeted checks that came with them. It adds no
milestone, initializes no governance, records no human decision, approves no rule, migrates nothing and commits nothing.
All reproductions and tests use synthetic data only.

## 0. How "before" and "after" were measured

The six new test files (`tests/test_m7_r3_*.py`) use only interfaces that already existed, except where noted. They were
run against an untouched extraction of the reviewed R2 archive and against the corrected code. Results are in section 9.
A test that fails on R2 only because an interface or message did not exist is **not** counted as a demonstration of a
defect.

## M7-01: the approved quantity and the supporting evidence

| | |
|---|---|
| Root cause | `AnalysisSpec.invalid()` checked a quantity only against the vocabulary and its unit, never against the profile. Value selection is fixed in code, and `canonical_units` was copied from the specification. |
| Reproduced | An approved primary-PPV specification declaring `peak_vector_sum` was served `max_component_ppv` 0.200 in/s under metadata claiming `peak_vector_sum`. |
| Correction | Primary, distance and benchmark profiles require exactly `max_component_ppv` (`SpecificationError` otherwise, including no quantity). All other profiles refuse any quantity restriction (`UnsupportedRequest`). Every served row is checked against the declared quantity and unit. |
| Regression | `test_m7_r3_research.py`, first section. |
| Consequence | Metadata can no longer describe a quantity other than the one served. |
| Versioning | Research access only. No schema or rule change. |

**Additional verifications and variables** (inspection requested with M7-01) had the same kind of defect:

| Reproduced on R2 | Correction |
|---|---|
| A verification recorded on the **event** satisfied a requirement for the **receiver**: every dimension was looked up on the deployment, waveform, event and recordings of the row. | Each dimension is read only on the evidence that supports the row (`M7_RESEARCH_ACCESS.md`, table). A dimension without a defined scope for a profile is refused. |
| A unit requirement could never be met: unit decisions are recorded on measurements and assertions, which were not looked at, so verified rows were excluded. | The value items actually used are checked (a derived value: every component). |
| A blocking review flag on the **source** of a primary value was ignored: only the event and a row-level `source_id` were matched. | Flags apply to every source that supports the row. |
| `hole_count` was taken from superseded, missing or mixed sources, and from evidence a person had rejected. | The variable must be current and undisputed (`required_variable_not_current`, `required_variable_blocked`). |
| `10.5` became `10`; `-3` was served; `1e999` raised `OverflowError`. | A whole, non-negative number or `invalid_required_variable`. |

Consequence: a specification with extra requirements can now exclude rows that R2 served, and include rows R2 wrongly
excluded. The built-in specifications have no extra verification or `hole_count` requirement; the wider source-flag
match applies to them.

## M7-02: export integrity and present qualification

| | |
|---|---|
| Root cause | `check_export` hashed only the Parquet rows and compared only that hash. |
| Reproduced | With the schema version and governance state altered in `metadata.json`, an invalid `excluded.json`, and a different current snapshot and governance, it reported `content_intact=True`, `reproducible=True`, `current_status="current"`. |
| Correction | `metadata.json` records the hash of the exclusions and of itself. Five separate answers: data, exclusions, metadata, historical reproduction (rows, exclusions **and** scientific metadata), present qualification. New status `same_values_new_context` with the differing fields named. |
| Regression | `test_m7_r3_export.py` (real Parquet files). |
| Consequence | An altered or incomplete export is not reported as intact, and identical numbers under a different context are not reported as current. |
| Versioning | Export format 2. No schema change. An export in the earlier format is reported as not verifiable; none exists from real evidence (no dataset has been served from it). |

Canonical serialization: JSON with sorted keys and fixed separators. The generation time is informational and not
hashed; the pipeline version is hashed but ignored when datasets are compared. The hashes are **not signatures**.

## M7-03: waveform channel and unit compatibility

| | |
|---|---|
| Root cause | Physical amplitude required one *recognised* unit per channel name, of any dimension. |
| Reproduced | Three velocity channels and a microphone with units `psi\|psi\|psi\|in/s` were eligible for physical amplitude. |
| Correction | Rule set `er4`: documented channel definitions and a unit of each channel's quantity (`M7_SCIENTIFIC_ELIGIBILITY.md`, 2a). Unknown or repeated names stay unresolved. A sampled signal also needs a finite positive rate (an infinite rate was accepted). |
| Regression | `test_m7_r3_waveform.py`. |
| Consequence | Content and sampled-signal eligibility are unchanged by units. Signed samples are kept. No human verification was added to the profiles; a specification that requires one is enforced on the waveform's receiver deployment. |
| Versioning | **Persisted eligibility semantics changed**: new evaluator `er4`, development schema `4.dev-m7.2`, proposed production schema `5`. |

## M7-04: the acceptance harness could pass what it had not checked

| | |
|---|---|
| Root cause | Column names were taken from the first matching table row, or from the filter itself on an empty table; a reason-only assertion passed with no result; unknown fields were ignored. |
| Reproduced | Case A: a nonexistent rule with only prohibited reasons reported no failure. Case B: a count of 0 on an empty table with a nonexistent column passed. |
| Correction | The whole manifest is validated against the snapshot's frozen schema and rule set before any check runs; a reason-only check with no matched result fails; `{}` statuses still asserts an empty population. `changes` keys must identify one row. |
| Regression | `test_m7_r3_acceptance.py`; specification updated (`M7_SYNTHETIC_ACCEPTANCE_SPEC.md`, section 7). |
| Consequence | A manifest R2 accepted may now be refused (exit 2). The harness stays generic. |
| Versioning | Checker only. Manifest format number unchanged. |

## M7-05 and M7-06: backup verification

| | |
|---|---|
| Root cause | `verify` never read the recorded rule hashes (05) and only listed files, so a part with no file left no trace (06). |
| Reproduced | An altered `er3` hash in the manifest, and a removed empty directory part, each verified with no problem. A restore into a directory inside the backup was accepted. |
| Correction | Every recorded schema and rule-set hash must be held by the running code; every definition the stored snapshots were written with must be recorded and available; every part must exist and have its type; nothing may lie outside the parts; manifest structure and paths are validated; a restore destination must be separate. |
| Regression | `test_m7_r3_backup.py`, including a backup that predates the newest definitions, which still verifies and restores. |
| Consequence | `restore` refuses on any problem and says to use the version that made the backup. |
| Versioning | Verification only. Backup format unchanged. |

Limits: the manifest is not signed; a consistent rewrite (or relabelling a one-file part as a directory) is not
detected. Empty sub-directories inside a part are not recorded.

## Additional targeted checks

| Question | Result |
|---|---|
| Synthetic markers on migration, including schema-3 inputs | **Gap.** `SYNTHETIC_DATA.txt` at the root of the raw or database directory is in no registered source path, so a production migration did not see it. Now refused before anything is read further. |
| Can a synthetic database become operational by changing directory configuration? | No: the kind is stored in the database directory, and synthetic identities keep it non-operational even if the marker is rewritten (already so in R2). Synthetic **source paths** are now labelled too. Not protected against someone who removes every marker and flag. |
| Values the output type cannot hold | **Defect found beyond the six.** A stated `1e-999` was served as a validated primary PPV of **0.0**. `er4` excludes it (`value_not_representable`); the assessment counts it the same way. `1e999` was already excluded. A supplier prediction of `1e-999` was already refused. |
| Text-only `1e999` that standalone validity calls valid | No extractor path produces one (the number becomes infinite and is excluded); `er4` treats it as not representable in any case. |
| Documentary zeros | Stay distinct from invalid values (unchanged). |
| Transcribed supplier predictions | Stay unverified and unpaired (unchanged; `test_m7_transcription.py`). |
| Extra requirements met by irrelevant or superseded evidence | Yes in R2; corrected under M7-01. |

## Versioning

| Change | Kind | Successor needed |
|---|---|---|
| quantity, verification scope, variables, flags, operational label | research access | no |
| export integrity | export format | export format 2 |
| harness validation | acceptance checker | no |
| backup verification | operational check | no |
| waveform compatibility, sampling rate, unrepresentable numbers | persisted eligibility | `er4`, `4.dev-m7.2`, `5` |

* The 13 earlier frozen definitions are byte-identical; `4.dev-m7.2` and `5` are added (15).
* `er1`, `er2` and `er3` have the same definitions, hashes and evaluator results as before.
* `4.dev-m7.1` and `4` stay readable and reproducible and are no longer written. A rehearsal database created with
  schema `4` takes no further publication: migrate again from its schema-3 source.
* **Proposed for final acceptance: production schema `5` with rule set `er4`.** The production confirmation text is
  now `MIGRATE PRODUCTION SCHEMA 3 TO 5`.
* Specifications now name `er4`, so their hashes differ. No approval exists, so none is invalidated.
* Reproducing an `er3` snapshot uses the `er3` specification (same hash as reviewed) with a note that the rules are
  superseded; the current access checks apply to it, so a row may be excluded that R2 served.

## Changed tests

Expected values that moved with the successors: schema ids and rule set in `test_m7_schema.py`, `test_m7_research.py`,
`test_m7_cli.py`, `test_m7_migration.py`, `test_m7_assessment.py`; the exact result of `check_export` in
`test_m7_research.py`; `test_m7_validity.py` now pins the `er3` hash. No assertion was removed or relaxed.

## 9. Results (2026-12-15, implementer's local verification; not independent)

**Before and after.** The six `tests/test_m7_r3_*.py` files (169 tests) were copied unchanged into an untouched extraction of
`ABC_Pipeline_M7_Review_R2.zip` and run there with the repository's interpreter (the extraction's own `abc_pipeline` was
the imported package), then run against the corrected code.

| File | Tests | Failed on R2 | Passed on R3 |
|---|---|---|---|
| `test_m7_r3_research.py` (M7-01, scope, flags, variables) | 41 | 32 | 41 |
| `test_m7_r3_export.py` (M7-02) | 31 | 27 | 31 |
| `test_m7_r3_waveform.py` (M7-03) | 21 | 9 | 21 |
| `test_m7_r3_acceptance.py` (M7-04) | 49 | 41 | 49 |
| `test_m7_r3_backup.py` (M7-05, M7-06) | 23 | 18 | 23 |
| `test_m7_r3_synthetic.py` (marker, unrepresentable number) | 4 | 3 | 4 |
| **Total** | **169** | **130** | **169** |

The tests that pass on R2 are controls (behaviour that had to stay the same). Of the 130 R2 failures, 126 are a missing
refusal or a wrong value; 4 (three `KeyError`, one in the backup tests and two in the export tests, and one `AttributeError` in the export tests) may only reflect a field or
interface that did not exist in R2 and are **not** claimed as demonstrations of a defect (section 0).

**Status of each finding (all fully implemented and locally verified).**

| Finding | Implementation | Regression | Other evidence |
|---|---|---|---|
| M7-01 | done | `test_m7_r3_research.py` | 8 of 8 specifications refused on the actual evidence (`ApprovalMissing`) |
| M7-02 | done | `test_m7_r3_export.py` | export format 2, five separate answers |
| M7-03 | done | `test_m7_r3_waveform.py` | actual waveform (Tran/Vert/Long in/s, MicL psi, 2048 Hz) stays eligible; `er3` and `er4` agree on all 7684 results |
| M7-04 | done | `test_m7_r3_acceptance.py` | `M7_SYNTHETIC_ACCEPTANCE_SPEC.md`, section 7 |
| M7-05 | done | `test_m7_r3_backup.py` | rehearsal: altered `er4` hash refused by verify and restore |
| M7-06 | done | `test_m7_r3_backup.py` | rehearsal: removed empty part refused; restore into the backup refused |

**Verification of the final code** (logs in the private verification folder; the code did not change after these runs):

| Verification | Result |
|---|---|
| synthetic suite, one process, sequential | **1240 passed**, 0 failed, 20 private tests deselected, 1 warning (openpyxl image), 565 s |
| private integration suite (register directory set) | 21 passed (run 17:53 on 2026-12-14, after the last code change at 17:50) |
| the same 169 R3 tests on the untouched R2 extraction | 130 failed, 39 passed |
| frozen definitions | 11 earlier byte-identical to `HEAD`; `4.dev-m7.1` and `4` byte-identical to the R2 archive; `4.dev-m7.2` and `5` added; 15 held, hashes in `HASHES.json` |
| rule sets | `er1` `4700c966`, `er2` `9d34afdd`, `er3` `4e03cf5b` (all unchanged), new `er4` `dc8dfcaa` |
| `er3` against `er4` on the actual evidence | the same status and reasons for all 7684 results; 30 of 30 evidence tables identical |
| historical snapshots and R2 backup | 8 development databases and 6 governed R2 databases verify under their own definitions; the backup made by the R2 code verifies and restores |
| migration, backup, recovery rehearsal on a copy of production | main script: every step exited as expected; extra script: 33 of 33 checks (`M7_MIGRATION_PLAN.md`, section 7) |
| production and original sources | 95-entry baseline: 0 content changed, 0 missing, 0 mtime-only, 0 new files |
| validated access on actual evidence | 8 of 8 refused (`ApprovalMissing`); 0 eligible primary observations, 0 benchmarks |

The earlier full run (1234 passed, 1 failed) was caused by a test that used `5` as an unknown schema id; it now uses `6`.
Memory during this run was again low (about 0.7 GB free); one process at a time was used and nothing was interrupted.

## 10. Limits that remain

* Governance, human verification, approvals and the engineering evidence do not exist; validated access has only served
  synthetic evidence.
* The backup manifest is not signed; exports carry hashes, not signatures.
* Schema `5` and rule set `er4` are *proposed* for production; nothing was migrated.
* The ten fictional-event packages were not received; the harness contract is documented, not exercised on them.
* The independent reviewer has not seen R3.

## 11. Independent acceptance (2026-12-15)

**Decision.** The R3 software implementation is independently approved. The six R2 findings (M7-01 to M7-06) are closed
within the reviewed scope. No M7 R4 is required.

**Reviewed archive:** `ABC_Pipeline_M7_Review_R3.zip`, 922,603 bytes, 216 entries, SHA-256
`525cacdfd9a8b997924b9eadcbfa18f052492109afdf6f4cef93c164b00ca372`. Preserved unchanged.

**Independently established:** ZIP integrity; all 215 manifest hashes; all 15 frozen schema definitions verified, the 13
earlier ones byte-identical to R2 and the generated M7 definitions equal to their frozen forms; 96 selected regression
tests executed and passed; six incompatible fixed-quantity specifications and five unsupported quantity restrictions
refused and three valid controls accepted; a correct synthetic 0.200 in/s maximum-component PPV observation produced by
the actual measurement, identity, governance, eligibility and dataset functions, labelled non-operational; export
verification detecting malformed exclusions and altered scientific metadata, with identical rows under a changed context
reported as `same_values_new_context`; incompatible waveform units, unknown or repeated channel definitions and an
infinite sampling rate prevented from qualifying; malformed acceptance expectations rejected and explicitly empty
populations accepted; an altered scientific rule hash and a missing empty directory detected in a file-backed backup,
and an empty directory restored; unrepresentable magnitudes prevented from qualifying; synthetic markers in source and
raw-data directories preventing production migration before any storage operation; identical complete eligibility output
hashes for five synthetic cases under each of `er1`, `er2` and `er3` (15 comparisons).

**Limits of the independent verification (retained).** The reviewer's environment lacked PyArrow and DuckDB. Minimal
import and type substitutes and controlled database or Parquet-reader substitutes were used where necessary, and two
additional migration integration tests could not complete because Parquet writing was unavailable. The reviewer did
**not** independently execute the complete database-backed regression suite, the private integration suite or the
migration rehearsal. Those results are the implementer's local results: 1,240 synthetic and 21 private integration tests
passed (1,261), 169 corrective regression tests passed, 33 supplementary migration, backup and recovery checks passed,
the isolated migration snapshot `859685c1e86bf93d` is deterministic, and all 95 production and original-source baseline
entries are unchanged.

**Final technical baseline.** Development schema `4.dev-m7.2`; proposed production schema `5`; `er4`; `cm4`; `id2`;
`fp4`; `am1`; `lc1`; `register_xlsx-2`; export format 2; acceptance manifest format 1; 15 frozen definitions; actual
production schema 3, snapshot `52afa2fb49728ad2`.

**Not granted by this acceptance:** independent ten-event acceptance (pending), real governance, operational scientific
approval of `er4` or any analysis, human verification decisions, production migration. The research notebooks are outside
this checkpoint.
