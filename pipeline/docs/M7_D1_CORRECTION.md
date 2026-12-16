# M7 D-1: graphical status marks in the Instantel Sensor Check row (`instantel_pdf-5`)

Status: implemented and verified on the branch `m7-r4-review`; not committed. Authorised after the production-backup rehearsal
reported the defect (the rehearsal itself is confidential and kept outside Git; this document contains no real evidence).

## 1. Defect

The genuine Instantel event report prints its Sensor Check row with a graphical check mark before each status
(`Sensor Check <mark> Passed <mark> Passed <mark> Passed`; the marks reach the text layer as Unicode symbols). `instantel_pdf-4`
(IR4-03) accepted only `Passed|Failed|N/A` tokens, counted the marks as extra tokens, kept the row as `unassigned_row.sensor_check`,
raised `SENSOR_CHECK_ROW_MALFORMED` / `PARTIAL_EXTRACTION` and dropped the three original `sensor_check_result.*` assertions that
`instantel_pdf-2` had extracted. No measurement, derived maximum or eligibility outcome was affected. The ten-event synthetic corpus
and the reviewer manifests print the row without marks (an acceptance coverage limitation confirmed by the reviewer).

## 2. Rule (`instantel_pdf-5`)

* Formatting marks are a **closed list**: check marks U+2714, U+2713, U+2705, U+2611 and cross marks U+2718, U+2717, U+2715, U+2716,
  U+274C. No other symbol is ever removed.
* A mark is formatting only **directly before a status word** (attached or separated by white space) and only when it **agrees**
  with the word: check mark with `Passed`, cross mark with `Failed`, no mark with `N/A`.
* The row must still hold exactly one status per printed channel. The result of slot *k* is the *k*-th status word, so a mark never
  shifts a result to another channel (the IR4-03 guarantee is unchanged). `N/A`, `Failed` and `Passed` keep their positions.
* The assertion identities are those of `instantel_pdf-2`: `sensor_check_result.<channel>` = `Passed`/`Failed`,
  `sensor_check_not_available.<channel>` = `N/A`, locator `pdf:p1:Sensor Check`.
* When a mark was read as formatting, the printed row is kept verbatim as `decorated_row.sensor_check` (same locator).
* Contradictory marks (check on `Failed`, cross on `Passed`, any mark on `N/A`): the row is kept verbatim as
  `unassigned_row.sensor_check`, nothing is mapped, diagnostic `SENSOR_CHECK_MARKER_CONTRADICTORY` (partial extraction).
* Unknown symbols, a mark without a word, two marks before one word, a trailing mark, a missing or an additional status:
  `unassigned_row.sensor_check`, `SENSOR_CHECK_ROW_MALFORMED`, nothing mapped.
* Frequency and Overswing rows are **not** normalised: the genuine report prints no marks there; a mark in those rows stays
  unexplained evidence, verbatim and flagged.

## 3. Versioning and cache

* `instantel_pdf-4` to `instantel_pdf-5`. Schema 6 (`e82136cb...eb16d`), rule set `er5` and method set `cm5` (`d60017ceb9daf162...`)
  are **unchanged** (their hashes are checked by the test suite).
* A changed extractor version makes an unchanged document be extracted again at the next ingestion; the evidence written under the
  earlier version stays in its own snapshot, readable and unchanged; the current snapshot carries the new evidence; a further
  unchanged run publishes nothing (`tests/test_m7_d1_status_markers.py`).

## 4. Regression coverage

`tests/test_m7_d1_status_markers.py` (33 tests), fixture `tests/marked_pdf.py` (a synthetic PDF with a symbol font and a
`ToUnicode` map; fictional content), all through the real PDF text layer and, where stated, ingestion: the genuine layout;
identity of the three original assertions; mixed Passed/Failed/N/A in every position; attached and separated marks and partly
decorated rows; unmarked rows unchanged; missing, additional, unknown, trailing and doubled marks; contradictory marks; the
IR4-03 positional guarantee; Frequency/Overswing not normalised; PPV row and header unaffected; ingestion without
`PARTIAL_EXTRACTION` and with the same derived maximum; cache invalidation with preservation of the earlier snapshot.

## 5. Implementation diff

`abc_pipeline/extractors/instantel_pdf.py`: version, constants `CHECK_MARKS`, `CROSS_MARKS`, `STATUS_SLOT`, `DECORATED_ROW_FIELD`,
helpers `_status_slots` and `_marker_agrees`, and the `result` branch of `slot_row`. Tests: `test_m7_d1_status_markers.py` and
`marked_pdf.py` (new), one version assertion in `test_m7_r4_components.py`. Documentation: this file, `M7_SYNTHETIC_ACCEPTANCE_SPEC.md`,
`SCHEMA_HISTORY.md`, `M7_MIGRATION_PLAN.md`.

## 6. Verification (2026-12-15)

| Check | Result |
|---|---|
| full regression suite, single process, private register copies available read-only | **1384 passed, 0 failed, 0 skipped** (previous final run 1348 passed + 2 skipped; +33 D-1 tests, +3 tests that need the private registers and now run) |
| independent baseline manifest (111 checks, fresh governance, no decisions, no approvals) | 111 passed, 0 failed |
| independent post-approval manifest (5 checks, all eight specifications approved, no verification decisions) | 5 passed, 0 failed |
| original R3 manifest (unchanged expectations) | 29 passed, 1 failed (the same reviewer-hypothesis item F-03 as before) |
| ten-event corpus, 24 challenge scenarios | all ingest/status/verify/smoke exit 0; every table equals the previous addendum run except fresh-governance rows and parser version labels (`instantel_pdf-4` -> `-5`); 3660 eligibility results, identical status counts |
| C04 / C17 | C04: 3 `reported_unverified.ppv.*` assertions, `PARTIAL_EXTRACTION`, 57 instrument PPV measurements, 19 maxima; C17: 30 sheet cells, `REGISTER_FORMULA_COLUMN_HAS_CONSTANT`, 20 maxima |
| supplemental supplier-transcription variants (baseline, C11x, C12x missing, C12x ambiguous) | 4 of 4 pass through the real transcription extraction |
| positive scientific controls (primary PPV, waveform physical, removal / restoration / replacement of supporting evidence, `changes`, idempotent re-run) | pass (in the suite; scripted run kept as evidence) |
| production-backup rehearsal repeated from a fresh verified restore | 14 of 14: three Sensor Check assertions preserved, 0 assertions removed, measurements, derived maxima and eligibility outcomes unchanged |
