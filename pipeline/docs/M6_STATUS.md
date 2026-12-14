# M6 status - historical database integration and scientific population assessment

**State: IMPLEMENTATION APPROVED by the independent technical review of revision R2 (recorded 2026-12-14). All five
review findings are closed within the authorised M6 scope; no R3 is required.** The project owner authorised one commit
of the 48 M6 files on `m6-review`, its push, and a fast-forward of `main`; Git history is the record of it.

**The approval is of the implementation only.** It approves no historical measurement, no operational scientific rule and
nothing about engineering safety. `er2` is not approved for operational use, real scientific governance is not
initialised, production remains schema `3`, no production migration is authorised and M7 is not started.

Starting baseline: `180c909` (M5 closed).
Corrections: `M6_R2_CORRECTIONS.md`. Design: `M6_IMPLEMENTATION_REPORT.md`. Commands: `M6_OPERATOR_GUIDE.md`. History of
the work: `M6_CHECKPOINT.md`.

## 1. Versions
| Item | Value |
|---|---|
| Development schema | `4.dev-m6.2` (37 tables), new default; the ten earlier definitions are byte-identical |
| Comparison method sets | `cm4` (development) = `cm3` plus one method-set row; `cm3` unchanged |
| Frozen schema definitions | eleven |
| Eligibility | `er2` (new, `development_unapproved`); `er1` unchanged and still applied to `4.dev-m4e.1` and `4.dev-m6.1` snapshots |
| Identity / authority / lifecycle / fingerprint | `id2` / `am1` / `lc1` / `fp4`, unchanged |
| Extractor added | `register_xlsx-2` |
| Production | schema `3`, snapshot `52afa2fb49728ad2`; unchanged; real governance not initialised |

## 2. Acceptance criteria (instruction section 19)
"Met" is the implementer's own assessment; the independent review approved the implementation (section 4).

| # | Criterion | Self-assessment and evidence |
|---|---|---|
| 1 | Actual source structures inspected | Met: register copies, supplier memorandum, loose export, event folder (private findings) |
| 2 | Every in-scope record accounted | Met for register worksheets: private test; compilation rows are redundant or kept as unresolved |
| 3 | Originals unchanged | Met: hash, size and time comparison with the pre-M6 baseline |
| 4 | Source-level provenance | Met: worksheet and cell per value; private test compares each traced value with its cell |
| 5 | `in/s` only when justified | Met: unit only from the value's own header |
| 6 | Unknown units and quantities unresolved | Met |
| 7 | Direct maximum PPV without waveform | Met with synthetic evidence only: no extractor produces it from a real document |
| 8 | No inflation by duplicate assertions | Met for physical observations; documentary item counts count each assertion and are shown beside distinct row keys |
| 9 | Retained/superseded cannot silently inflate strict populations | Met in `er2` through `current_research_status`; a consumer reading only `status` still sees the historical qualification |
| 10 | Predictions separate from measurements | Met |
| 11 | Unsupported pairing and independence unresolved | Met |
| 12 | Existing eligibility requirements intact | Met: `er1` unchanged; `er2` only adds conditions |
| 13 | Assessment with correct grains, reproducible | Met: generated from a snapshot, deterministic |
| 14 | Regression and private integration tests executed | Met (section 4) |
| 15 | Frozen definitions and snapshot integrity | Met |
| 16 | Deterministic, M5-compatible ingestion | Met: synthetic and actual sources, incremental equals full rebuild |
| 17 | Production unchanged | Met |
| 18 | No fabricated authority or decision | Met: synthetic ledger with no engineer and no decision for real data |
| 19 | Review materials sufficient and free of private data | Met as far as string scanning can show |
| 20 | Open decisions identified for M7 | Met (sections 7 and 8) |

## 3. Readings of the rules in the approved implementation
1. `primary_event_receiver_ppv` accepts a maximum component PPV reported directly by an instrument (`er1`: "or reported
   as such"). `er2` requires the matching evidence role and quantity status.
2. Zero is an acceptable maximum component PPV (R2 requirement).
3. `current_research_status` is conservative: any replaced or removed supporting source, including a re-issue with
   identical values, leaves a result `unresolved`.
4. The `pop.*` and descriptive rules still accept negative and non-finite stated values: accepted as a development
   limitation, with a mandatory M7 requirement (section 7).

## 4. Verification record
Two records of different strength; do not merge them.

### 4.1 Independent review (selected tests and controlled experiments)
Reviewed archive: `ABC_Pipeline_M6_Review_R2.zip`, 726,510 bytes, 173 entries, SHA-256
`05949d983105246a72d8327db83a31890dcba22d6116e78c6f6b0d89adb65318`.

| Check | Result |
|---|---|
| Historical register extraction tests | 24 passed |
| Existing M4E eligibility regression tests | 58 passed |
| M6 R2 corrective regression tests (44 of the 54) | 44 passed |
| Selected tests in total | 126 passed |
| Frozen schema checksums | eleven verified; the ten earlier definitions byte-identical to the first M6 archive |
| Generated `4.dev-m6.2` definition | equals the frozen JSON |
| Historical `er1`, `cm3`, `cm4` definition hashes | equal to the first M6 archive |
| Controlled historical `er1` evaluations | three outputs identical between the first archive and R2 |
| Further controlled experiments | unidentified prediction providers, evaluator dispatch, invalid descriptive values |
| Archive integrity and confidentiality | integrity checked; confidentiality inspection was limited |

The review environment lacked PyArrow and DuckDB: minimal import and type substitutes and an in-memory evaluation
adapter executed the actual scientific functions. **Not independently reproduced:** Parquet publication, database
integrity, the private integration tests and the production verification.

### 4.2 Local verification (implementer)
Python 3.15.1, Windows 11, repository `.venv`, from `pipeline/` with `PYTHONDONTWRITEBYTECODE=1`, 2026-12-14.

| Check | Result |
|---|---|
| `python -m pytest -m "not integration" -q -rfEs -p no:cacheprovider` | 958 passed, 0 failed, 0 skipped, 20 deselected (integration), 1 third-party `openpyxl` warning |
| `python -m pytest -m integration -q -rfEs -p no:cacheprovider` (register directory set) | 21 passed, 0 failed, 0 skipped, 958 deselected, 6 third-party `openpyxl` warnings |
| Total | 979 passed |
| `python -m abc_pipeline.schema_history.freeze check` | eleven definitions verified |
| `python -m abc_pipeline verify --all-snapshots` (production) | all four snapshots and referenced files OK |
| Production and originals against the pre-M6 baseline (95 files) | 0 changed, 0 missing, 0 time-only, 0 new |

## 5. Accepted limitations
1. `status` ignores currency by design; current research must read `current_research_status`.
2. Register rows name no receiver or instrument and there is no governed operation that associates one, so they can
   reach neither physical nor primary eligibility.
3. A directly reported maximum and a component-derived maximum of one recording are never reconciled (`unresolved`).
4. No current extractor produces `max_component_ppv` from a real document.
5. Supplier memorandum: registered with provenance only. Supplier, date and printed predictions are not structured data.
6. An instrument export outside an event folder contributes no measurement.
7. Register detection needs bank, date and vibration headers; another layout is read as an ordinary spreadsheet. A sheet
   copying only one other sheet is read as a record sheet.
8. In production ingestion a register placed in an event folder is now classified as a register and not derived.
9. The `spreadsheet_xlsx` cache profile changed: stored spreadsheet extractions are redone once (same result).
10. The register directory safeguard covers an empty or absent directory, not a wrong non-empty one (the same holds for
    the raw directory).
11. The independent environment lacked PyArrow and DuckDB; database-backed behaviour is verified locally only.
12. Negative and non-finite values remain eligible in descriptive and numerical populations (section 7).

## 6. Actual historical population assessment - findings
Qualitative only; counts, values and identifiers stay in the private assessment outside Git.
* No register column defines the vibration quantity, and the register columns of some periods state no unit. Both stay
  unresolved.
* The register names no receiver or instrument per row. No register row takes part in physical identity or association,
  and no actual observation reaches primary or benchmarking eligibility.
* Register predictions have no unit, quantity, documented independence or verified pairing. The predictions printed as
  images in the supplier memorandum are not structured data.
* One register version holds a compilation worksheet that differs from its year worksheets in many rows, mostly in
  non-vibration cells; no vibration entry differs. Which version is right is open. The differing rows are preserved as
  unresolved evidence.
* No competing vibration entry between the current register files, and no repeated or unrecognised column, was found.
* Some register rows carry malformed or out-of-year dates; they are preserved, not repaired.

## 7. Mandatory M7 acceptance requirement - descriptive numerical validity
The independent reviewer confirmed this limitation and accepts it as a documented **development** limitation of M6, not
as scientifically correct operational behaviour. Under `er2` a negative, NaN or infinite directly reported PPV cannot
qualify for primary PPV research, but it can still be `eligible` in `descriptive_vibration/documentary_assertion`,
`descriptive_vibration/physical_observation` and `pop.numerical_measurements`, including
`current_research_status` = `eligible` for current evidence. The implementer's own probe observed the same for
`pop.established_units`.

Before M7 operational acceptance, all of the following are required:
1. invalid numerical representations remain preserved as documentary evidence;
2. invalid physical magnitudes do not qualify for validated physical vibration statistics;
3. the inventory of numerical assertions is distinguished from populations of physically valid numerical measurements;
4. validated descriptive research access does not rely exclusively on the present descriptive eligibility flags;
5. any incompatible eligibility correction uses appropriately versioned definitions and preserves historical evaluator
   behaviour.

This is a requirement, not an optional enhancement. It is **not implemented** in M6.

## 8. Outstanding evidence and decisions (none implemented)
**Evidence the owner or responsible engineer can supply**
* Unit of the register columns that state none, from a primary record.
* Quantity definition of every register vibration column.
* Meaning of placeholder entries; correct values of malformed or out-of-year dates.
* Which version is correct where compilation rows differ from their year sheets.
* Whether register rows may be associated with events and receivers, by whom and on what evidence.
* Supplier predictions: unit, quantity, independence, receiver and pairing.
* The header-time discrepancy of the loose instrument export, and which event folder it belongs to.

**Scientific and organisational decisions**
* Whether a documented transcription may ever qualify for physical or primary research.
* Retirement, access and correction-versus-revision policy for replaced or removed evidence.
* Reconciliation rule between direct and derived maxima.
* Operational approval of `er2` or a successor, including the readings of section 3.
* Real scientific authorities; production migration to a released schema 4; analysis-specific variable, timestamp,
  provenance and open-flag requirements carried from M4E and M5.

**Proposed M7 scope (recommendation, needs authorisation):** first close the evidence gaps above for the smallest set of
blasts that have instrument reports and register rows; then define the governed register-row association and the
evidence access and retirement policy, and meet section 7; only then final rule approval and migration.

## 9. Outstanding, outside M6
The two previously tracked confidential CSVs under the root `data/` folder remain tracked; notebook history remains
potentially sensitive.
