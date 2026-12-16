# M7 released (2026-12-16)

**Current state: `M7_RELEASE.md`.** M7 is committed, merged into `main` and tagged `m7-release-1`. Production is not migrated.
Everything below describes the state before the release and is kept as history.

---

# M7 checkpoint and handoff (2026-12-15): state before the release

**Superseded by the section above; it supersedes the R2/R3 notes further down.**
It contains no confidential data and no personal details. The confidential rehearsal report, the production data and the real
registers are **not** in Git or in the handoff archive (section 9).

## 1. Where the work stands

| Item | State |
|---|---|
| repository | the private remote `origin` (URL: `git remote -v`); project folder `simulador - voladura - proyecto`, code under `pipeline/` |
| branch / commit | local branch `m7-r4-review`, **HEAD = `main` = `origin/main` = `origin/m7-review` = `769c7ef53dcb40f59582aedaed264790a78bb848`** (M7 R3). The branch has **no upstream and no commits of its own** |
| uncommitted work | 34 modified tracked files + 20 untracked files (54 entries, plus this checkpoint file): all of M7 R4, the R4 addendum and D-1. **Nothing was committed, merged, tagged or pushed** |
| production | schema 3, `pipeline/data/CURRENT.json` snapshot `52afa2fb49728ad2` (last written 2026-12-09), unchanged by every rehearsal; `pipeline/governance/` empty (no real governance ledger exists) |
| status | R4 + addendum + D-1 implemented and verified; **waiting for final operational authorization** |

## 2. What is implemented (all uncommitted)

* **M7 R4** (corrective implementation, findings F-01..F-15 of the ten-event synthetic acceptance): rule set `er5` (`eligibility/er5.py`), schema `4.dev-m7.3` /
  production `6` (`schema_history/dev/4.dev-m7.3.json`, `v6.json`), comparison method set `cm5`, component evidence from the printed geophone header, report-local maxima,
  partial extraction (`PARTIAL_EXTRACTION`), register formula-column handling, waveform association gate (a circular amplitude match is not an association),
  status semantics, `release.py` / `devstore.py` changes. Reports: `M7_R4_CHECKPOINT.md`, `M7_R4_IMPLEMENTATION_REPORT.md`, `M7_R4_STATUS_SEMANTICS.md`.
* **R4 addendum** (IR4-01..04): extra PPV tokens, repeated headers / PPV rows, Sensor Check positional slots (`N/A Failed Passed` = Tran/Vert/Long),
  dimensional and numerical validation; `instantel_pdf-4`, `cm5` definition text corrected. Reports: `M7_R4_ADDENDUM_CHECKPOINT.md`, `M7_R4_ADDENDUM_REPORT.md`.
* **D-1** (`instantel_pdf-5`): the genuine Instantel report prints a check mark before each Sensor Check status; a closed list of check / cross marks directly before
  a status word and consistent with it is formatting; everything else stays verbatim evidence; Frequency / Overswing rows are not normalised.
  Report: `M7_D1_CORRECTION.md`. Tests: `test_m7_d1_status_markers.py` (33), fixture `marked_pdf.py`.
* **Docs updated**: `M7_MIGRATION_PLAN.md` (operational text = schema 6 / `er5` / `cm5`; the schema-5 rehearsal kept as historical evidence; section 8 = production-backup
  rehearsal), `M7_SYNTHETIC_ACCEPTANCE_SPEC.md`, `SCHEMA_HISTORY.md`, `M7_GOVERNANCE_GUIDE.md`, `M7_RESEARCH_ACCESS.md`, `M7_SCIENTIFIC_ELIGIBILITY.md`.

## 3. Versions in force

| Component | Version |
|---|---|
| production schema (proposed, approved by the reviewer) | `6`, `schema_definition_sha256` `e82136cb...eb16d`; frozen files `schema_history/v6.json`, `HASHES.json` |
| development schema | `4.dev-m7.3`, hash `eed070fd...b9e5eb`. Earlier ids `4` (`v4.json`) and `5` (`v5.json`) are frozen and superseded |
| eligibility rule set | `er5` (rules hash `87271ceef738a02c...`); `er4` (`dc8dfcaa...`) frozen |
| comparison method sets | `cm5` (hash `d60017ceb9daf162...`, corrected definition), `cm4` (`88baaeff2ae3f461`), `cm3` (`86a4e0c0f8bb2f08`) |
| extractors | `instantel_pdf-5`, `nomis_pdf-2`, `blast_report_pdf-2`, `register_xlsx-3`, `instantel_csv_stripped-1`, `docx_report-1`, `xlsx_report-1`, `prediction_transcription-1` |
| migration confirmation text | `MIGRATE PRODUCTION SCHEMA 3 TO 6` (production kind only; never used so far) |
| interpreter | CPython 3.15.1, packages pinned in `pipeline/requirements.txt` |

## 4. Decisions already taken (do not reopen)

* Reviewer approved: schema 6, `er5`, corrected `cm5`, `instantel_pdf-4` and the R4 corrective implementation, the existing governance architecture and the earlier scientific
  restrictions. The owner authorized D-1 (`instantel_pdf-5`); the reviewer confirmed the check marks are in the original report (the synthetic corpus lacked them:
  an acceptance-coverage limitation).
* `er5` methodology; F-13 fail-closed validated access without approvals; a maximum PPV derived from the report alone (report-local) is for documentary or explicitly scoped
  exploratory use and is conservatively excluded from qualified event-receiver research; **F-10 is deferred**.
* No new infrastructure, simulation or predictive modelling; the next major milestone is scientific research (not started, not authorized).
* Standing rules: no real governance initialisation and no real human decisions by the assistant; no operational approval of `er4` / `er5` analyses; no production
  migration or `CURRENT` switch without a separate written authorization; never `git add .` or `-A`; confidential data and personal details never in Git or external services;
  never generate the independent fictional corpus; never modify the independent corpus, oracle or reviewer manifests.

## 5. Latest results (all on the final tree)

| Check | Result |
|---|---|
| full suite (single process; the real-data tests ran with `ABC_PIPELINE_M6_REGISTER_DIR` pointing at read-only register copies) | **1384 passed, 0 failed, 0 skipped**. Without the private registers: 1381 passed, 3 skipped (all in `test_m6_real_data.py`) |
| reviewer baseline manifest (111 checks, fresh synthetic governance, no decisions) | 111 / 111 |
| reviewer post-approval manifest (all eight specifications approved, no decisions) | 5 / 5 |
| original R3 manifest (unmodified) | 29 / 30 (reviewer's own F-03 hypothesis defect, expected) |
| 24 challenge scenarios, C04 / C17, supplemental C11x / C12x (4), positive controls, incremental changes | all pass |
| production-backup rehearsal (read-only backup of snapshot `52afa2fb49728ad2`, restored copy, `--kind rehearsal`) | first run 13/14 (found D-1); **repeat with `instantel_pdf-5`: 14/14** |
| live production | byte-identical (81 database + 6 raw files) after every run |

## 6. Outstanding (nothing technical is open)

1. **Final operational authorization** from the owner (waiting): (a) Git integration, (b) production migration.
2. Git integration plan (not executed): two commits on `m7-r4-review`, fast-forward merge into `main`, annotated tag `m7-release-1`, push only after written authorization.
3. Production gates: real governance ledger with real people; organisational acceptance of schema 6 / `er5` / `cm5`; written production authorization naming source, destination
   and backup; no ingestion running; destination on a local disk outside cloud sync. After the production ingestion a person reviews `evidence changes`.
4. Verification of scientific evidence by authorised people is a separate, later activity: today 0 validated primary-PPV rows exist and none may be invented.
5. Known, accepted limitations: only one real Instantel layout has been seen (check real reports whenever a parser changes); the independent comparator `compare_truth.py`
   has a hard-coded `er4` label (1 expected fail); the first-R4 evidence snapshot `83e3318bb6c61229` is unreadable by corrected code (never approved or released).

## 7. Resume (new computer)

```powershell
# 1. code (history only; confidential data is not in the handoff)
git clone <origin URL> "simulador - voladura - proyecto"
cd "simulador - voladura - proyecto"
git switch -c m7-r4-review 769c7ef53dcb40f59582aedaed264790a78bb848

# 2. restore the uncommitted work from the handoff archive (extracted to $H)
Copy-Item "$H\uncommitted\overlay\*" . -Recurse -Force
powershell -File "$H\verify_overlay.ps1" -Handoff $H -Repo .          # hashes of the changed files + git status must match

# 3. environment
py -3.15 -m venv .venv
.venv\Scripts\python.exe -m pip install -r pipeline\requirements.txt

# 4. verify
cd pipeline
..\.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider      # expect 1381 passed, 3 skipped without private data
```

The fallback patch route, the complete commands and the continuation prompt are in the handoff archive (`RESUME_COMMANDS.md`, `CONTINUATION_PROMPT.md`).

## 8. Where each result lives

Per-step reports: `M7_R4_*`, `M7_D1_CORRECTION.md`. Migration procedure and rehearsal summary: `M7_MIGRATION_PLAN.md`. Test logs and acceptance evidence: handoff archive
`verification/` (non-confidential). Reviewer artifacts: handoff `acceptance_artifacts/` and the separate synthetic dataset archive.

## 9. Not in Git and not in the handoff archive (transfer separately only if needed, by private means)

`pipeline/data/` (production snapshots), `pipeline/raw_data/`, the historical register workbooks, `pipeline/tests/private/` and any `real_expectations.json`, `pipeline/governance/`,
`pipeline/decisions/`, `pipeline.toml`, the confidential rehearsal folders and reports, the earlier review ZIPs. Without them the private integration tests skip, which is expected.

---

# Earlier checkpoint notes (R2 / R3), kept as history

# M7 — implementation plan and continuation notes

Spec: the M7 instruction ("Final Scientific Qualification, Validated Research Access and Production Acceptance").
Branch `m7-review` from `main` `ef5c74d`. Nothing is committed. Status of each gate: see `M7_STATUS.md`.

**The design table below is the reviewed (R2) design.** The corrections of the independent review (R3: rule set `er4`,
schemas `4.dev-m7.2` and proposed `5`, evidence-scoped research access, export, harness and backup checks) are in
`M7_R3_CORRECTIONS.md`; where they differ, that document applies.

## Constraints that apply to every task

- Production (`pipeline/data`, schema 3, snapshot `52afa2fb49728ad2`), original documents, research notebooks and
  `machine_learning/` are read-only. No real governance, no verification decision, no rule approval, no commit, no push.
- Synthetic governance only in isolated test directories, never applied to real evidence.
- `er1`/`er2`/`er3` definitions, hashes and behaviour do not change. Frozen schema definitions are never edited.
- Invalid originals are kept. Nothing is selected, averaged or ranked between competing values.
- Private evidence, databases and outputs stay outside Git and outside the review archive.

## Design

| Part | Decision |
|---|---|
| Validity (§5) | `eligibility/validity.py`: `value_status(item)`. Rule set `er3` = `er2` + validity gating in every value population, plus `pop.value_assertions` (documentary numerical inventory that keeps invalid values with their status). Documented magnitudes (PPV, PVS, frequency, peak pressure / acceleration / displacement): negative or non-finite → excluded. Undocumented velocity / overpressure: negative → unresolved. Signed quantities (decibel levels, time of peak, waveform samples): negative is valid. Zero from a documentary transcription → unresolved unless physical validity is human-verified; instrument or derived zero → valid. |
| Schemas | `4.dev-m7.1` = `4.dev-m6.2` + `er3_` result ids + `prediction_transcriptions`. Proposed production schema `4` = the same tables. `store.py` (schema 3) refuses `4`. |
| Production database | A *governed database* is a directory marked `GOVERNED_DATABASE.json` (`kind`: `production` or `rehearsal`), written by `devstore` with schema `4`. Kind `production` refuses synthetic identities and synthetic-marked sources. Config `database_dir` / CLI `--database`. |
| Approval (§9.2) | Optional policy key `approved_analyses` (name, spec hash, rules hash, approving engineering authority, reference), adopted through the existing registry `adopt_policy` action. No new governance system. |
| Research access (§11) | `abc_pipeline.research`: fixed-field `AnalysisSpec`, `explore()` (labelled, unrestricted), `validated()` (verifies snapshot, files, governance, approval; fails closed), export with metadata and content identity, historical reproduction. |
| Supplier images (§8) | Source file with `abc_prediction_transcription: 1` naming the document by SHA-256, page and image; rows are unverified, never paired automatically, quantity left unresolved. |
| Migration (§13) | `migration.py`: side-by-side 3 → 4 into a new directory (pure table migration + derived tables + content-addressed files), source never written, atomic rename, provenance file. `dbbackup.py`: manifest-verified backup and restore. Publication = setting `database_dir`; rollback = removing it. |
| Acceptance (§14) | `acceptance.py` compares a database with an expected-results manifest; formats documented in `M7_SYNTHETIC_ACCEPTANCE_SPEC.md`. |

## Tasks

- [x] 1. Validity and `er3` — `tests/test_m7_validity.py`
- [x] 2. Schemas `4.dev-m7.1` and `4`, store dispatch, governed databases — `tests/test_m7_schema.py`
- [x] 3. Specs, approval and research access — `tests/test_m7_research.py`
- [x] 4. Supplier transcription — `tests/test_m7_transcription.py`
- [x] 5. Migration, backup, recovery, CLI — `tests/test_m7_migration.py`
- [x] 6. Assessment extension — `tests/test_m7_assessment.py`
- [x] 7. Acceptance harness and specification with tested examples — `tests/test_m7_acceptance.py`
- [x] 8. Private: assessment, discrepancy inventory, evidence request, rehearsal on a copy of production
- [x] 9. Documentation, full suites, frozen-schema and production checks, confidentiality scan, review archive (results: `M7_IMPLEMENTATION_REPORT.md`)
- [x] 10. R3: findings M7-01 to M7-06 and the targeted checks — `tests/test_m7_r3_*.py`

## Review focus

1. A policy approves a spec, then the rules or the spec change: access must refuse (hash mismatch).
2. A decision, grant or revocation is recorded after the last ingestion: current validated access must refuse as stale.
3. A rehearsal or synthetic database presented as production: refused or labelled non-operational.
4. Migration or restore interrupted half-way: source unchanged, no usable partial destination, rerun works.
5. A waveform or asset file altered after publication: validated access refuses.

## Running the tests

From `pipeline/`: `$env:PYTHONDONTWRITEBYTECODE="1"; $env:PYTHONIOENCODING="utf-8"`, then
`..\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider -m "not integration"`.
Private tests additionally need `ABC_PIPELINE_M6_REGISTER_DIR`.

## R3 status (2026-12-15): implementation and local verification complete; stopped at the independent review gate

The interruption of 2026-12-14 (work left mid-verification) was resumed on 2026-12-15 from the checkpoint and the
unchanged repository (no file had changed since the checkpoint archive).

**Done and verified on the final code** (details: `M7_R3_CORRECTIONS.md` section 9, `M7_IMPLEMENTATION_REPORT.md`):

* findings M7-01 to M7-06, the targeted checks, `er4`, `4.dev-m7.2`, proposed `5`;
* full synthetic suite, one process: 1240 passed; private integration suite: 21 passed;
* the 169 R3 tests: 130 failed on the untouched R2 archive, 169 passed on R3;
* migration, backup and recovery rehearsal on a copy of production (schema 3 to 5): all steps and 33 of 33 extra checks;
* production and original sources: 95-entry baseline unchanged; frozen definitions (11 earlier byte-identical to `HEAD`,
  15 held), `er1`/`er2`/`er3` hashes unchanged;
* `ABC_Pipeline_M7_Review_R3.zip` built, scanned and run from its extraction (figures reported with the archive).

**Not done, by instruction:** commit, push, merge, real governance, human decisions, rule or analysis approval, production
migration, switching CURRENT, notebooks. Pending: independent review of R3, the ten-event acceptance, organisational and
scientific approvals, migration authorization.

## Independent acceptance and integration (2026-12-15)

The independent reviewer accepted the R3 software implementation (`ABC_Pipeline_M7_Review_R3.zip`, 922,603 bytes, 216 entries,
SHA-256 `525cacdfd9a8b997924b9eadcbfa18f052492109afdf6f4cef93c164b00ca372`). No R4. Record and limits:
`M7_R3_CORRECTIONS.md`, section 11. The accepted implementation was committed on `m7-review` byte-identical to that
archive (only the four status documents were updated afterwards) and integrated into `main` by fast-forward.

Next gates, none authorized yet: the independent ten-event corpus (isolated synthetic directories only; contract in
`M7_SYNTHETIC_ACCEPTANCE_SPEC.md`; the harness is not to be changed to anticipate it), real governance and human
verification, operational approval of `er4`, production migration. The notebooks are outside this checkpoint.
