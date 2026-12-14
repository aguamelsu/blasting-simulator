# M6 implementation report - historical database integration and population assessment

**State: implementation APPROVED by the independent review of revision R2 (`M6_R2_CORRECTIONS.md`), recorded
2026-12-14. The approval is of the implementation only; nothing is approved for operational use and nothing is migrated.**
Summary, verification records and acceptance criteria: `M6_STATUS.md`. This report describes M6 including R2.

This report describes source code and behaviour only. Findings about the actual project data (counts, values, files,
identifiers) are confidential and are in the private assessment kept outside Git (section 14).

## 1. Starting checkpoint
`main` at `180c909` (M5 closed); work is on branch `m6-review`. Production schema `3`, snapshot `52afa2fb49728ad2`.
Development schema `4.dev-m4e.1` (37 tables), nine frozen definitions, `cm3` / `id2` / `er1` / `fp4` / `am1` / `lc1`.

## 2. Source formats investigated (actual files, read-only)
| Format | Observational grain found | Treatment |
|---|---|---|
| Multi-year vibration register (`.xlsx`): one worksheet per year, header row not in row 1 and not the same row on every sheet, hidden columns and sheets, summary rows, formula residue, placeholder and censored values | one row per blast; no receiver or instrument per row | new extractor `register_xlsx-2` |
| Worksheet inside a register that pastes the other sheets together under one header | none of its own (mostly repeats other rows; some rows may differ) | classified `derived_compilation`; redundant rows counted, differing rows kept as unresolved assertions |
| Reference / permissibility worksheets (tables of norms, images) | none | classified `not_a_record_sheet` |
| Supplier memorandum (`.pdf`) | predictions for hypothetical simulated shots, printed only as raster images | registered, not extracted (no deterministic text) |
| Instrument waveform export outside any event folder | one recording | extracted as a source; nothing derived without an event |
| Event documents already handled by M3 (instrument reports, waveform CSV, engineering documents) | unchanged | unchanged |

Register column conventions differ between periods: in some sheets the vibration header states a unit, in others it
does not; no header states a quantity definition; some sheets add a supplier prediction column with no unit.

## 3. Decisions and rationale
| Decision | Rationale |
|---|---|
| A separate, optional `register_dir` read only by development ingestion | a register belongs to no event folder; putting it under the raw root would assert an association |
| Evidence may belong to no event (`event_id` NULL in six tables) | inventing an event per row would fabricate events and identities |
| Register rows create no event, deployment, recording, instrument or pairing | nothing in the source states them; bank labels, dates and values are not identity |
| Units only from the value's own column header | magnitude, neighbouring sheets and earlier periods never supply a unit |
| Unqualified vibration headers are `vibration_velocity_unspecified` | the header does not say component, maximum component or vector sum |
| Rule set `er2` beside an unchanged `er1` | the review required stricter targets and a current-research qualification; see section 9 |
| Comparison set `cm4` = `cm3` unchanged plus one method-set row | redefining `cm3` would make every earlier decision stale although no evidence changed |
| Assessment computed from a snapshot, not hand-written | every figure is reproducible and states its grain |

## 4. Module changes
| Module | Change |
|---|---|
| `extractors/register_xlsx.py` (new) | content-based detection and cell-level extraction of registers |
| `historical.py` (new) | `historical_measurements` and `predictions` rows; definitions of `4.dev-m6.1` and `4.dev-m6.2` |
| `eligibility/er2.py`, `currency.py` (new), `rules.py` | rule set `er2` and currency of evidence |
| `assessment.py` (new) | population assessment (JSON and Markdown) |
| `classify.py`, `extract.py`, `extractors/` | register classification and registration; extraction records; cache profile |
| `config.py`, `discovery.py`, `registry.py`, `syncplan.py`, `flags.py` | `register_dir` and event-less sources |
| `derive.py`, `ingest.py` | historical derivation step when a development schema is given; validation against that definition |
| `devingest.py`, `devstore.py` | include registers; refuse if a previously read register directory is missing or not configured; schema and method-set selection |
| `measurement/compare.py`, `quantities.py` | register transcriptions and a directly reported maximum component PPV (`cm4`) |
| `eligibility/evaluate.py` | primary PPV accepts a maximum reported by an instrument, not only one derived from components; `er1` refuses a negative stated number; hooks for `er2` |
| `cli.py` | `ingest --register-dir`, `assess` |
| tests | `m6_fixtures.py`, seven `test_m6_*.py` files; `office_builder.py` writes formulas; `test_m4e_real_data.py` now pins `4.dev-m4e.1` as the schema it tests (four lines) and `test_m4e_governance_devstore.py` pins it for its snapshot reproduction test |

## 5. Extraction semantics
* Each vibration, frequency and sound-level value is a `field_assertion` with the source SHA-256, worksheet and cell
  (`xlsx:'<sheet>'!<cell>`), the value as written, the unit of its own header and the extractor version.
* Cell status is one of: numeric, zero placeholder, negative, qualified (`>100`), marker, malformed, formula error,
  formula without cached value, missing. Only numeric cells become measurement assertions. All are preserved.
* A formula is preserved with the value the file cached for it. Nothing is recalculated.
* Every row below a record header is a record or an exclusion with a reason (`summary_row`, `formula_residue`,
  `no_observation_content`); every worksheet is classified.
* A malformed date is preserved and not repaired; a date outside the year in the sheet name is flagged.
* A supplier prediction column yields `predictions`, never measurements.

## 6. Schema and version changes
* New frozen development definition `schema_history/dev/4.dev-m6.1.json` (no new table, column, type or key):
  `event_id` nullable in `source_paths`, `ingestion_failures`, `field_assertions`, `measurement_characteristics`,
  `recording_evidence_links`, `predictions`; `evidence_role` adds `historical_register_transcription`;
  `deployment_measurements.metric` adds `max_component_ppv`.
* R2 adds `4.dev-m6.2` (the default): `eligibility_results` gains `evidence_currency` and `current_research_status` and
  result identifiers `er2_`; `predictions.prediction_origin` adds `unidentified`.
* The nine pre-M6 definitions and `4.dev-m6.1` are byte-identical; `HASHES.json` gained two entries in M6. Earlier
  development snapshots are still read and verified under their own definition and rule set.
* Method set `cm4` (development, M6 schemas only). `er1`, `id2`, `am1`, `lc1`, `fp1`-`fp4` definitions unchanged.
* Extraction cache: the profile of `spreadsheet_xlsx` changed, so stored spreadsheet extractions are re-extracted once
  (same result).
* No production schema change. Schema 4 is not published.

## 7. Record mapping
| Source | Destination |
|---|---|
| register file | `source_registry`, `source_paths` (`@register/...`, `event_id` NULL) |
| record row | `historical_measurements` (typed columns plus every original cell and header) |
| value cell | `field_assertions` -> `measurement_characteristics` |
| supplier prediction cell | `predictions` (origin `supplier_independent` or `unidentified`, `independence_status=not_documented`) |
| worksheet / excluded row | `register.sheet_classification` / `register.excluded_row` assertions |
| compilation row not reproduced by a year sheet | `register.unresolved_compilation_row` assertion |
| repeated or unrecognised column | `register.repeated_column` / `register.unresolved_*_column` / `register.unrecognised_column` |

## 8. Units, quantities, physical association and direct PPV
* `vibration_unit_status` is `documented` only when the value's own header states a velocity unit. A standardised PPV
  is filled only for a documented unit AND a documented maximum component PPV.
* A decimal comma is normalised in the machine form only when a unit is documented; the original is kept.
* Physical identity and event/deployment association are those of M4D; register rows take no part in them.
* A maximum component PPV **reported directly by an instrument** can be eligible for primary PPV research with no
  waveform and no component values, after the same human verifications (unit, physical validity, event and deployment
  association). Tested with synthetic evidence only: **no current extractor produces this metric from a real document**,
  because the real instrument reports print components.
* A documentary transcription (register or engineering document) is never a primary value.

## 9. Eligibility behaviour
`er1` is unchanged (same definition hash) and still evaluates `4.dev-m4e.1` and `4.dev-m6.1` snapshots. `er2` evaluates
`4.dev-m6.2`: it adds the target conditions, reason codes, unidentified-origin gate and currency qualification of
`M6_R2_CORRECTIONS.md`. Both remain `development_unapproved`. Two evaluator readings of `er1` were applied in M6:
* er1 already says "derived from a complete component set (or reported as such)", so an instrument-reported maximum is
  now accepted;
* a maximum component PPV cannot be negative (er1 states this for predictions). A negative number is preserved but is
  never a primary target: alone it gives `no_empirical_vibration_measurement` (ineligible); beside another value of the
  same recording it gives `repeated_assertions_disagree` (unresolved). `er2` replaces this with explicit reasons and
  also covers non-finite and derived values.

Register items enter the `pop.*` populations and the documentary descriptive rule; they create no recording, deployment
or primary result.

## 10. Retained, superseded and repeated evidence
* Every source is `current`, `retained_missing` or `superseded` from its occurrence history. Superseded and retained
  evidence is never added to a current figure; a newer file is not treated as a correction.
* Register rows that several sources assert are grouped by worksheet, date, time and bank label as written. The
  grouping counts repeated assertions; it is not an identity. Differing values are reported as competing.
* A corrected instrument report replacing an earlier one keeps both; the deployment then holds two values and the
  primary result is `unresolved`. Nothing selects the newer one.
* Eligible benchmarks and qualified primary observations are counted by the currency of their evidence.
* A register directory that is absent, unconfigured or empty while the database holds historical sources stops the run
  (`--allow-empty-root` states a deliberate removal), so a wrong folder cannot turn current evidence into retained.
* `er2` keeps `status` historical and adds `current_research_status`. Excluding, retiring or ranking superseded
  evidence would be a new scientific policy (M7).

## 11. Supplier predictions
Every numeric prediction cell is stored apart from measurements, with the provider only when the header names one, the
header as quantity description and no unit unless stated. A value
on the same row as a measurement is only a candidate counterpart; no pairing is created. Every register prediction is
`unresolved` in `supplier_benchmarking`. Predictions printed as images are not extracted. No prediction is reproduced,
modelled or simulated.

## 12. Verification
Python 3.15.1, Windows 11, repository `.venv`; run from `pipeline/` with `PYTHONDONTWRITEBYTECODE=1`. Counts and the
full command table are in `M6_STATUS.md` section 4; R2 regression evidence in `M6_R2_CORRECTIONS.md` section 8. Test counts describe what was executed, not scientific validity.

Synthetic tests: register extraction; register pipeline (incremental, full rebuild, superseded, removed, failed
reprocessing, truncated file, missing or empty directory, command line); eligibility of direct PPV; the assessment; and
the cases of the instruction's test list (negative and non-finite values, unit conversion, reused and partly filled
references, several recordings, corrected reports, currency of observations and benchmarks, pairing claims, changed
predictions).

Private integration tests (`test_m6_real_data.py`, no data embedded): every register row is extracted or excluded with a
reason; extracted cells, assertions, derived rows and predictions match the workbook cell they name; ingesting the
actual sources one at a time equals a full rebuild and an unchanged re-run publishes nothing; existing production
evidence gives identical items and recordings and the same eligibility verdicts under `4.dev-m4e.1` and the current
development schema.

Executed separately (2026-12-12, not repeated): a `4.dev-m4e.1` snapshot written before M6 verifies with the M6 code.

Defects found by the added tests and corrected: a verified negative directly reported maximum was `eligible`; an empty
register directory would have marked every historical source missing; eligible benchmarks were not separated by
currency; the assessment omitted some required figures (rows examined, malformed entries, verified pairings, unread
documents, distinct row keys beside doubled counts, research limitations).

## 13. Limitations
1. Register rows cannot reach physical or primary eligibility: no governed way exists to associate a row with an event,
   deployment or recording (`verified_event_id` is never set).
2. No reconciliation between a directly reported maximum and a maximum derived from components of the same recording:
   the observation stays `unresolved`.
3. Predictions printed as images are not extracted.
4. An instrument export outside an event folder contributes no measurement.
5. Register detection needs bank, date and vibration headers; another layout is read as an ordinary spreadsheet.
6. A register placed in an event folder is flagged `HISTORICAL_REGISTER_IN_EVENT_FOLDER` and none of its values is
   attributed to that event. In production ingestion such a file is now classified as a register and not derived.
7. A value or event count in the assessment is documentary; it is not a count of blasts or observations.
8. The `pop.*` and descriptive rules accept negative and non-finite stated values (mandatory M7 requirement, section 18).
9. The finding-specific limitations of `M6_R2_CORRECTIONS.md` sections 2 to 6.

## 14. Private assessment
Generated locally, outside Git and outside the review archive, by `assess` (see `M6_OPERATOR_GUIDE.md`). It holds the
population figures, the per-source and per-period counts and the open items for the responsible engineer. Real
governance was not initialised: the private run used a synthetic, non-operational ledger with no engineer and no
decision.

## 15. Outstanding decisions (owner / responsible engineer)
1. Units and quantity definitions of register columns that state none, from a primary record.
2. Whether, how and by whom a register row may be associated with an event and deployment, and whether a documented
   transcription may ever qualify for physical or primary research.
3. Whether a later file version is a correction of an earlier one, and the access and retirement policy.
4. Meaning of zero and dash entries.
5. Supplier predictions: unit, quantity, independence, receiver and pairing.
6. A reconciliation rule between direct and derived maxima.
7. Approval of `er2` / a successor before operational research use.

## 16. Production integrity
The 95 files recorded before M6 (production data and pointer, raw event folder, data tables, original sources) have
identical SHA-256, size and modification time; no file appeared in the production or raw directories. Real governance
was not initialised; notebooks and `machine_learning/` were not touched.

## 17. Staging paths of the M6 checkpoint
```
pipeline/abc_pipeline/{classify,cli,config,derive,devingest,devstore,discovery,extract,flags,ingest,registry,syncplan}.py
pipeline/abc_pipeline/{assessment,historical}.py
pipeline/abc_pipeline/eligibility/{currency,er2,evaluate,rules}.py
pipeline/abc_pipeline/extractors/{__init__,common,register_xlsx}.py
pipeline/abc_pipeline/measurement/{compare,quantities}.py
pipeline/abc_pipeline/schema_history/HASHES.json
pipeline/abc_pipeline/schema_history/dev/{4.dev-m6.1,4.dev-m6.2}.json
pipeline/tests/{office_builder,m6_fixtures}.py
pipeline/tests/{test_m4e_real_data,test_m4e_governance_devstore}.py
pipeline/tests/test_m6_{assessment,eligibility,instruction_cases,r2_corrections,real_data,register_extraction,register_pipeline}.py
pipeline/docs/{M6_IMPLEMENTATION_REPORT,M6_STATUS,M6_OPERATOR_GUIDE,M6_CHECKPOINT,M6_R2_CORRECTIONS}.md
pipeline/docs/{INGESTION,SCHEMA_HISTORY,DOCUMENT_EXTRACTORS,ELIGIBILITY}.md
pipeline/{README.md,pipeline.example.toml}
```

## 18. Mandatory M7 acceptance requirement - descriptive numerical validity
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
