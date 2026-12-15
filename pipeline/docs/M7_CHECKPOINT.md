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
