# M7 implementation and local verification report (R3, 2026-12-15)

Labels: **observed** (read from files or command output), **computed** (produced by the pipeline), **interpretation**.
Everything here is **local verification by the implementer**. The independent reviewer has since accepted the R3
software implementation (`M7_R3_CORRECTIONS.md`, section 11); that acceptance covers the reviewed scope only, and M7 is
**not operationally complete** (ten-event acceptance, approvals and production migration are open). State of each gate: `M7_STATUS.md`. This is revision **R3**: it corrects the six findings of the independent
review of `ABC_Pipeline_M7_Review_R2.zip` (`M7_R3_CORRECTIONS.md`). Where this report and R2 figures differ, this report
applies; the R2 figures are kept only where marked.

## 1. Summary

R3 corrects findings M7-01 to M7-06 and two further defects found on review (an unrepresentable `1e-999` served as
`0.0`, and a synthetic marker at the root of the raw or database directory that a production migration did not see).
It adds a scientific rule set `er4` (waveform channel and unit compatibility, finite positive sampling rate,
representable numbers) with development schema `4.dev-m7.2` and proposed production schema `5`. On the final code:
**1240 synthetic tests passed** in one process (1071 of R2 plus 169 R3 tests), 21 private integration tests passed, and the
migration, backup and recovery were rehearsed again (33 of 33 additional checks). The 169 R3 tests fail 130 times on the
R2 code and pass 169 times on R3. No real observation qualifies for primary research and no analysis is approved, so
validated access refuses all eight specifications on real evidence. That is the expected result.

## 2. Repository state (observed)

Branch `m7-review` at `ef5c74d` (the approved baseline, no commit on top). 18 modified and 40 new files (the new
`research/` directory counted as its four files), nothing staged, committed, pushed or merged.

## 3. Validity corrections

`eligibility/validity.py` and rule set `er3`: negative, non-finite and unparseable magnitudes leave every population that
serves values; a documentary zero is not an established measurement; signed quantities stay valid; original values are
kept and listed with a reason code. `er1` and `er2` are unchanged. Two guards added during implementation: `migrate`
accepts only a schema-3 source, and a backup manifest cannot name a part outside the backup. Both have a test and were
exercised in the rehearsal.

## 4-6. Eligibility, historical compatibility, validated access

`M7_SCIENTIFIC_ELIGIBILITY.md`, `M7_RESEARCH_ACCESS.md`.

* **Historical compatibility (computed, actual evidence):** the snapshots of the private development databases
  (`4.dev-m4e.1`, `m6.1`, `m6.2`, `m7.1`, `m7.2`) and of the governed databases made by the reviewed R2 code (schema 4)
  re-verified by the R3 code under their own definitions, unchanged (the only failure is the rehearsal copy that was
  damaged on purpose; databases unchanged by verification); all four production snapshots (schemas 1, 2, 3) readable. `er3` against `er4` on the
  same evidence: the same status and reasons for all 7684 results, none added or removed, 30 of 30 evidence tables
  identical; the one waveform stays eligible (Tran/Vert/Long in/s, MicL psi, 2048 Hz). `er1`, `er2`, `er3` definitions,
  hashes and results are unchanged (`er2` against `er3`, from R2: 1513 `pop.value_assertions` results added, no status
  changed).
* **Against the reviewed R2 build of the same originals:** the evidence tables differ only in run identifiers and
  first-seen times (8 of 30 tables, one or two columns each); no value differs.
* **Validated access, synthetic:** each of the eight specifications serves the expected rows, keys, associations, values,
  units, grain, snapshot, rule hash, governance positions, approval, exclusions and a reproducible dataset hash. Refused:
  missing or non-engineering approval, changed specification, retroactive revocation, governance changed since
  ingestion, damaged snapshot, missing or altered waveform, pinned database. A stale verification and invalid values
  serve no row. Empty population, missing evidence and "no candidate qualified" are reported differently.
* **Validated access, actual evidence:** 8 of 8 refused with `ApprovalMissing`, both current and reproduced; exploration
  returns 1513 items labelled `exploratory_not_validated`.

## 7-8. Governance readiness and remaining approvals

`M7_GOVERNANCE_GUIDE.md`. No real ledger, authority, decision or approval exists. The ledgers used for actual-data
checks hold a synthetic bootstrap and **no decision** (observed).

## 9. Historical assessment (computed; counts only)

Regenerated from read-only copies of the originals; the sanitized aggregate is identical to the earlier M7 build.

| Figure | Value | Grain |
|---|---|---|
| registered sources | 10 (9 parsed, 1 registered only) | content identity |
| register row keys / row assertions | 266 / 532 | worksheet, date, time, bank label / row of a source |
| numeric / zero / marker / missing keys | 242 / 8 / 15 / 1 | row key |
| unit documented / not stated | 82 / 160 | numeric row key |
| compilation rows differing from period sheets | 123 | compilation row |
| represented numbers / valid / with established unit / with quantity and unit | 1513 / 1513 / 1193 / 51 | measurement item |
| established recordings / deployments / human-verified event associations | 2 / 2 / 0 | recording |
| historically and currently qualified primary observations | 0 | receiver deployment |
| supplier predictions / independently documented / eligible benchmarks | 84 (42 row keys) / 0 / 0 | prediction |

Rows have different grains and are not added.

**Why zero is supported (computed).** Both primary candidates are blocked only by the four missing human verifications
(event association, deployment association, unit, physical validity). Distance-vibration: both inherit that, and one also
has an invalid distance value. All 84 predictions lack a documented independence, a unit, a defined quantity and a
measured counterpart; there is no pairing claim.

## 10. Engineering evidence needed

A private request (nine items): units and quantity of the register columns, zeros and markers, three dates to check,
compilation differences, receiver and instrument identity of register rows, event association and the one-hour difference
between the loose waveform export and the instrument report (**interpretation: unexplained**; no time zone, clock or entry
error is assumed), verification of units and physical validity, supplier definitions and independence.

## 11. Supplier evidence

A strict manual transcription format exists; transcribed values stay unverified, unpaired and without assumed
independence. **No real supplier image value was transcribed**: whether to is the engineer's choice.

## 12-13. Migration, backup and recovery

`M7_MIGRATION_PLAN.md` section 7 holds the rehearsal of the final R3 code: 33 of 33 additional checks passed (including
an altered rule hash, a removed empty part, a restore into the backup and a synthetic marker, each refused); source schema
3 `52afa2fb49728ad2`, destination schema 5 `859685c1e86bf93d`, deterministic (two migrations, one id). Not exercised: a
real `production`-kind migration and restore on another computer.

## 14. Test results

Environment: Windows 11, Python 3.15.1, pytest 9.2.0, duckdb 2.0.1, pyarrow 26.0.1, pandas 3.1.2, numpy 2.5.5,
openpyxl 3.1.5, pdfplumber 0.11.11, pypdfium2 5.15.2, python-docx 1.2.0. No parallel test plugin.

**Synthetic suite, R3 final run** (one process, sequential, from `pipeline/`, in the background, not interrupted):
`python -m pytest -q -p no:cacheprovider -m "not integration" --junitxml=<log>`: **1240 passed**, 0 failed, 0 errors,
0 skipped, 20 private tests deselected, 1 warning (openpyxl cannot read an image of a synthetic workbook), 565 s. No code
file changed between the start of this run and the end of the verification. Per-test outcomes: `review_only/TEST_RESULTS.tsv`.
1240 = 1071 (R2) + 169 (`tests/test_m7_r3_*.py`). The full run before the last test edits had 1234 passed and 1 failed
(`test_schema_history` used `5` as an unknown id; it uses `6`).

**R3 tests on the R2 code** (untouched extraction of the reviewed archive, the six R3 test files copied in, imported
package confirmed to be the extraction's): 130 failed, 39 passed of 169; on R3, 169 passed. Per file and per finding:
`M7_R3_CORRECTIONS.md`, section 9; per test: `review_only/R3_BEFORE_AFTER.tsv`.

**Private integration suite** (`-m integration`, with the historical registers; run 2026-12-14 after the last code
change): **21 passed**, 0 failed, 0 skipped, 6 openpyxl warnings about the real workbooks (20 are collected without the
register directory: one test makes one case per register file). No decision or approval is created for real evidence.

**Private checks on the actual evidence** (scripts outside the repository): section 4-6 above and section 15-16 below.

**R2 figures, kept as history:** 1071 synthetic tests (seven batches 156/171/198/164/152/151/79, then one process, 545 s)
and 21 private tests passed on the R2 code. The first R2 full run had 986 passed and 4 failed; the second was stopped by
the system for low memory without a result.
### R2 history: the four failures of its first full run

Reproduced in an isolated copy (old expectations or the fix removed), then passing in the R2 final runs.

| Test | Failure | Cause | Correction | Consequence |
|---|---|---|---|---|
| m4c: superseded candidate schema refused | wrong error message | the new database-kind check answered before the unknown-schema check | `devstore.publish` refuses unknown ids first (code) | message only; the write was refused either way |
| m6: register rows stored | snapshot is `4.dev-m7.1`, test expected `m6.2` | M7 writes a new development schema | expectation follows `DEV_SCHEMA_ID` (test) | none |
| m6: R2 schema adds only its columns | same, asserted inside this test | same | that one assertion removed; the schema comparison is unchanged (test) | none |
| m6: successor schema changes nothing | 44 extra results | `er3` adds the documentary value inventory | the comparison leaves out only `pop.value_assertions` (test) | none; other verdicts identical |

## Memory investigation

Observed: 0.7-0.95 GB physical memory free of 7.77 GB (commit headroom about 3 GB of 20 GB), used mainly by browsers and
the editor, which were left running. A test process peaked at 198 MB working set and 470 MB commit (private tests 339 MB
and 768 MB). Private memory rose from about 300 MB to at most 461 MB within a batch without steady accumulation; handles
stayed between 194 and 242; one Python thread; no parallel workers. **Interpretation:** the earlier stop was the machine's
overall memory load while the session was idle, not a defect, a leak or a particular test. No code was changed for it.

## 15-16. Frozen schemas and production integrity (observed)

11 earlier definitions byte-identical to `HEAD`; `4.dev-m7.1` and `v4` (added in R2) byte-identical to the R2 archive; added `4.dev-m7.2` and `v5` (15 held; their hashes are in `HASHES.json`).
Rule hashes: `er1` `4700c966`, `er2` `9d34afdd`, `er3` `4e03cf5b` (unchanged), `er4` `dc8dfcaa` (new). Production `verify`: snapshot `52afa2fb49728ad2`,
schema 3, 16 tables, 1 waveform and 9 assets intact. Baseline of production data and original sources: 95 entries, no
content, time or file-count change after all verification. Notebooks and `machine_learning/` untouched.

## 17. Confidentiality

**Scan of the staged archive content (private script, 216 files).** Searched for: e-mail addresses, personal or user-account
paths, the account and person names of this work environment, names of the private source files, every full source
identifier, and the names, places, serial numbers, job numbers, titles and coordinates read from the actual evidence
fields. Result: **no e-mail address, personal path, source identifier, person name, place name, serial number or job
number**. Residual matches, all reviewed and explained: ordinary Spanish and English words that also occur in private titles or
field names (the project word for blasting, a form-title word, a vibration-title word, a "no GPS" placeholder, an all-zero
coordinate placeholder, the word for a place), a source-file name already present in an existing, tracked test (a baseline
finding, unchanged), and 64-character hexadecimal hashes (schema, rule, snapshot and file hashes of synthetic or public artefacts, and the content manifest).
The archive holds no private data, database, waveform, workbook, image or assessment other than the sanitized aggregate
(counts only; identical to the R2 aggregate apart from the rule set and schema labels). The previously tracked confidential
CSV files remain a separate, unresolved issue; nothing was deleted or rewritten.

## 18. Synthetic acceptance

`M7_SYNTHETIC_ACCEPTANCE_SPEC.md` and the `accept` command. The ten-package corpus **has not been received or run**.

## 19. Proposed staging list (nothing staged)

Modified: `abc_pipeline/{assessment,classify,cli,config,derive,devingest,devstore,historical,ingest,store}.py`,
`abc_pipeline/eligibility/{evaluate,rules}.py`, `abc_pipeline/extractors/__init__.py`,
`abc_pipeline/governance/definitions.py`, `abc_pipeline/schema_history/{__init__.py,HASHES.json}`,
`tests/{test_m6_register_pipeline,test_schema_history}.py`.

New: `abc_pipeline/{acceptance,dbbackup,migration,release}.py`, `abc_pipeline/eligibility/{er3,er4,validity}.py`,
`abc_pipeline/extractors/prediction_transcription.py`, `abc_pipeline/research/{__init__,database,export,specs}.py`,
`abc_pipeline/schema_history/{v4.json,v5.json,dev/4.dev-m7.1.json,dev/4.dev-m7.2.json}`,
`docs/M7_{CHECKPOINT,GOVERNANCE_GUIDE,IMPLEMENTATION_REPORT,MIGRATION_PLAN,R3_CORRECTIONS,RESEARCH_ACCESS,SCIENTIFIC_ELIGIBILITY,STATUS,SYNTHETIC_ACCEPTANCE_SPEC}.md`,
`tests/m7_fixtures.py`, `tests/test_m7_{acceptance,assessment,cli,migration,research,schema,transcription,validity}.py`,`tests/test_m7_r3_{acceptance,backup,export,research,synthetic,waveform}.py`.

## 20. Review archive

`ABC_Pipeline_M7_Review_R3.zip`. `ABC_Pipeline_M7_Review_R2.zip` (SHA-256 `ed65ca04...6602`, unchanged) and the first
archive are kept. Path, size, entry count, SHA-256, the confidentiality scan and the run from the extracted archive are
reported alongside it (a file cannot state its own archive's hash). It contains no private test module for M3-M4E or
raw-data integration and no private fixture, data or assessment; `review_only/` holds the per-test results, a
before/after table, the verification summary, the sanitized aggregate assessment and `CONTENT_MANIFEST.sha256`.
## 21. Known limitations

* No command line to initialize governance, roll back a snapshot or resume after a rollback (Python functions only).
* A documentary zero cannot be verified by any governance target.
* Physical waveform amplitude requires a recognised unit, not a human verification (open scientific question).
* Predictions printed as images contribute nothing until transcribed by a person.
* Successful validated access has only ever been exercised with synthetic evidence.
* The backup manifest is not signed (a consistent rewrite is not detected); export hashes are not signatures; empty
  sub-directories inside a backup part are not recorded.
* Production schema `5` with rule set `er4` is proposed, not adopted. A rehearsal database made with schema `4` takes no
  further publication: migrate again from its schema-3 source.
* The R3 tests on R2 show 4 failures that may only reflect an interface absent from R2 (section 9 of the corrections).
* The checks on actual evidence beyond the 21 private tests are private scripts, not part of the repository.

## 22. Remaining gates

B independent technical acceptance, C fictional-event acceptance, D organisational and scientific acceptance, E
production migration authorization.
