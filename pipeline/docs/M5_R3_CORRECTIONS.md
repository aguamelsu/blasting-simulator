# M5 R3 - final localized integrity corrections

Base: `433958c3e8108de61638a5e6c1f888406b1cd367` (M5 R1) plus the R2 corrections (`M5_R2_CORRECTIONS.md`). `main` stays at
`5259dbd`. **Approved by the independent reviewer on 2026-12-12** (`M5_STATUS.md`). Results and git state below are those at the time
of submission. M6 is not begun.

No schema, fingerprint definition or version identifier changed: `4.dev-m4e.1`, the nine frozen definitions, `cm3`, `id2`,
`er1`, `am1`, `lc1`, `fp4`, `nomis_pdf-2`, `instantel_csv_full_header-2`.

## M5-06 - the stored sample index was not verified
* **Cause:** deep verification compared the row count and the numerical fingerprint, which excludes `sample_index`, while
  `access.load_waveform` computes time from it. A scaled or reordered index passed every check.
* **Correction:** `waveforms.verify_file` (deep) also requires `sample_index` as the first column, stored as int32, holding
  exactly 0 .. n_samples-1 with no nulls, followed by float64 channel columns. The number of channels is bound by the
  fingerprint, which hashes the array shape. Column names are not checked, so recordings with the same numbers still share
  one file and get their native names from `waveform_registry`.
* **Reach:** this one function serves cache reuse, stored-file reuse, ingestion validation (development and production)
  and both `verify` commands. A bad file is rewritten from a verified source; without one, nothing is published.

## M5-05 completion - an entry without an extraction satisfied the guard
* **Cause:** the guard asked only whether an `Entry` existed. A registered-only entry (`extraction=None`) counted, and
  `extract_source` had already written it over the earlier extraction.
* **Correction:**
  * `extract_source` does not replace a stored entry that holds an extraction with one that holds none. It raises
    `EXTRACTION_LOST`, which takes the existing path: intact entry retained, `REPROCESS_FAILED`, reprocessing pending.
  * For content recorded as `parsed` with no usable stored extraction, a reading that yields none is a failure and the
    empty entry is not kept, so a later corrected reading recovers without manual steps.
  * A registered-only entry left by earlier code counts as `invalid` for parsed content (ingestion, dry run, `status`).
  * `require_established_evidence` requires an actual extraction.
* Genuinely registered-only and never-extracted content behaves as before.

## Instantel entries written by R1
The R1 and R2 convention for `components_observed` differ under the same extractor version. The extraction profile now
records `instantel_components_observed` **for full-header CSV entries only**. An R1 entry lacks it, is reported as outdated
and is reprocessed when its source is available; without the source it is retained and reported. Entries of other document
types are not affected. No manual step and no version change. The value is not stored in any published table.

## Behaviour changes and limitations
* The guard checks that an extraction exists, not that a new one is as complete as the old one.
* A deliberate software change that stops extracting a previously parsed document type now leaves that content pending
  (or stops the run if its stored extraction is also gone). Deciding to retire such evidence is outside M5.
* Waveform files whose layout differs from the writer's (index not first or not int32, channels not float64) are now
  rejected. Every file on this computer passes.
* The R2 limitations are unchanged.

## Regression evidence
`tests/test_m5_r3.py`, 27 cases, all on real Parquet files and the real build. Against the R2 code: **22 failed, 5
passed**. The five that passed guard behaviour that already held (the unmodified file, renamed channel columns, an extra
or retyped column already caught by the fingerprint, and reprocessing registered-only content). The reviewer's
reproduction failed with the reported figures (10 -> 0 assertions, 5 -> 0 measurements, 1 -> 0 deployments).

## Verification results
Development computer, 2026-12-12, Python 3.15.1 with the pinned requirements.

| Check | Outcome |
|---|---|
| Synthetic suite (`-m "not integration"`) | **805 passed**, 17 deselected, 1 warning (third-party `openpyxl`, known), no failures, no skips |
| Private integration suite (`-m integration --tb=no`) | **17 passed**, 805 deselected, no failures, no skips |
| Frozen schema definitions | `test_schema_history.py` 36 passed; no diff of `schema_history/`, `.gitattributes` or `schemas.py` |
| Production `verify --all-snapshots` (R3 code) | 4 of 4 snapshots: tables OK and referenced files intact (current: 1 waveform, 9 assets) |
| Production byte baseline | 87 files, 0 missing, 0 differences (SHA-256, size, last-write time) |
| Real governance | uninitialised |

Performance was not measured again: the added check reads the table that the fingerprint already required.

## Git status
Branch `m5-review`, HEAD `433958c` = `origin/m5-review`; `main` = `origin/main` = `5259dbd`. Nothing staged, committed or
pushed.
