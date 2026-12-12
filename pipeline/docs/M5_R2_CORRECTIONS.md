# M5 R2 - targeted ingestion integrity and recovery corrections

Base: `433958c3e8108de61638a5e6c1f888406b1cd367` (M5 R1, committed on `m5-review`). `main` stays at `5259dbd`.
**Approved as part of M5 Revision 3 on 2026-12-12** (`M5_STATUS.md`); R2 alone was not approved. Results and git state
below are those at the time of R2. M6 is not begun.

The hybrid incremental architecture is unchanged, as are the schema (`4.dev-m4e.1`), all nine frozen definitions,
`cm3`, `id2`, `er1`, `am1`, `lc1`, `fp4`, production schema 3 and the extractor versions `nomis_pdf-2` and
`instantel_csv_full_header-2`. Operational behaviour is described in `INGESTION.md`.

## Findings, causes and corrections

### M5-01 - extraction was not bound to the discovered bytes
* **Cause:** `extract_source` read the original path, possibly long after discovery had hashed it, and cached whatever it
  found under the earlier SHA-256.
* **Correction:** `extract.verified_input` copies the file to `cache/staging/<sid>/<same name>`, hashing while copying. A
  mismatch or a vanished file raises `SOURCE_CHANGED`. Classification, parsing and asset bytes all read the copy, which is
  deleted afterwards (leftovers of a killed run are removed by the next one). The original is only read.
* A changed path is then treated like any file that changed during discovery: `ingest.defer_changed` marks it deferred
  (`CHANGED_DURING_READ`), so no new identity or path row is recorded for it in that run. If another path holds the same
  content, that copy is tried.
* A copy that is never opened (because an earlier copy was read successfully, or a stored extraction was reused) keeps its
  discovery-time record; the next run sees the change.

### M5-02 - stored files were checked by size and footer only
* **Cause:** `cache_status` and `build_dataset` called `verify_file(..., deep=False)`.
* **Correction:** both now verify content (waveform fingerprint, asset SHA-256) through `filechecks.FileChecks`, which
  remembers each verdict for the run while the file's size and modification time are unchanged. Damaged files are rebuilt
  from a verified source; available sources are processed first so that they repair files shared with unavailable ones.
  Without a source, nothing is published.
* **`verify`:** tables and referenced files are now reported separately. With `--all-snapshots` the files referenced by
  **each** historical snapshot are verified (R1 checked only the current snapshot's). The production `verify`, which
  checked no external file at all, now does the same and exits 3 on damage. `--structure-only` says files were not checked.
* **Not covered by the waveform fingerprint:** column names and `sample_index`.

### M5-03 - two writers could both take over a stale lock
* **Cause:** "read record, judge dead, rename" was not atomic, and release deleted whatever record was there.
* **Correction:** an operating-system lock on `.ingest.lock.guard` (`msvcrt.locking` / `flock`) is held for the whole run,
  so the record is only examined or replaced by one process. Release removes only a record with this run's token. Windows
  liveness uses `GetLastError` through `use_last_error=True` with typed handles: only `ERROR_INVALID_PARAMETER`, or an exit
  code other than `STILL_ACTIVE`, means absent; anything unexpected, and pid <= 0, is unknown and refused. Foreign hosts and
  unreadable records are refused as before.
* The guard file is persistent (one empty file per database directory). Deleting it while a run is active would reopen the
  race. Windows may free a killed process's lock a moment after it ends; a run started in that instant is refused and can
  simply be retried. Not distributed locking.

### M5-04 - a failed reprocessing was forgotten and reported as resolved
* **Cause:** the retained entry was still "valid", so the next run reused it and `apply_extraction` resolved the failure.
* **Correction:** a `reprocess_pending` mark is written into the stored entry before a forced attempt and after any failed
  reprocessing; only a successful extraction (which rewrites the entry) removes it. A pending entry is attempted on every
  run while its source is available. The failure is recorded as `REPROCESS_FAILED` in `ingestion_failures` (stage
  `parse`, no new table or column); a failed first extraction keeps its own code. Plan, status, report and execution
  agree.
* An explicit `--reprocess` of a source that is not available is, as before, only warned about and not queued.

### M5-05 - a missing cache silently erased published evidence
* **Cause:** a source with neither cache nor file simply had no entry, and derivation rebuilt the tables without it.
* **Correction:** `ingest.require_established_evidence` refuses to publish if any source the previous dataset records as
  `parsed` has no extraction (whatever the reason), naming each source and how to recover. A source that is available is
  read again. Registered-only content needs no stored file (its entry is rebuilt from the registry), and never-extracted
  content may be unavailable. The dry run shows `blocked`; `status` counts lost stored extractions.
* There is no reconstruction of a lost extraction from published tables: recovery is restoring the source or the file.
* This applies to the production `ingest` too.

### Instantel full-header `components_observed`
* It listed every channel with a PPV key. It now lists channels with a readable PPV, as NOMIS does. The expected scheme,
  the `not_reported.*` / `unreadable.*` assertions, measurements and M4C completeness rules are unchanged.
* The value is stored only in the extraction cache, not in any published table. The extractor version is deliberately not
  bumped (M5 is unreleased), so an entry written by R1 keeps the old list until reprocessed. No development database was
  found at the default location on this computer.

## Retained historical assertions
Conservative preservation is retained: assertions and measurements of modified, removed or superseded documents stay.
They are history and **must not be interpreted as current independent research observations**; an incremental history with
such documents is not equivalent to a rebuild from the documents currently available. Their research treatment belongs to
M6/M7.

## Behaviour changes to note
* A previously parsed source that cannot be re-read now stops the run. A database that was copied without its `cache/`
  folder needs its sources present.
* Production `verify` reads every referenced file and can now fail where it used to report OK.
* `IngestReport.source_plan` has a new key, `blocked`.
* `run_extraction` takes optional `previous` and `checks`, and returns `changed_paths` in its statistics.
* Very long source file names now also have to fit under `cache/staging/<16 hex>/` (Windows path length).

## Regression evidence
`tests/test_m5_r2.py` (36 cases). Before the fixes, run against the R1 code together with `test_m5_components.py`:
**36 failures = 35 of the 36 new cases plus the updated Instantel case.** The new case that already passed is the shared
waveform repair. Among the 35:

* the lock interleaving, the same-size asset, altered samples, changed input, forced retry and missing cache cases show
  the reported defects;
* the Windows liveness and process-state cases failed only because the functions they test did not exist yet;
* the never-extracted-unavailable case had a wrong first fixture (it produced a registered-only source, not a parse
  failure). Corrected, it guards behaviour that must keep working and reproduces no defect.

Three further expectations were corrected while implementing: which of two copies is read first, what `status` can know
without scanning, and how long Windows takes to release a killed process's lock (the venv `python.exe` is a launcher, so
the test now ends the real interpreter).

The reviewer's lock interleaving is reproduced deterministically in
`test_m503_a_contender_interleaved_with_stale_lock_recovery_cannot_also_acquire`.

## Verification results
All run on the development computer on 2026-12-12 with Python 3.15.1 and the pinned requirements.

| Check | Outcome |
|---|---|
| Synthetic suite (`-m "not integration"`) | **778 passed**, 17 deselected, 1 warning (third-party `openpyxl`, known), no failures, no skips |
| Private integration suite (`-m integration --tb=no`) | **17 passed**, 778 deselected, no skips |
| Incremental / full-rebuild equivalence | passed (inside both suites) |
| Historical development snapshot compatibility | passed (synthetic test; no other development database exists here) |
| Frozen schema definitions | `test_schema_history.py` 36 passed; no diff of `schema_history/` or `.gitattributes` against `main` |
| Production `verify --all-snapshots` (R2 code) | 4 of 4 snapshots: tables OK and referenced files intact (current: 1 waveform, 9 assets) |
| Production byte baseline | 87 files, 0 differences (SHA-256, size, last-write time) against the baseline recorded before M5 |
| Real governance | uninitialised |

## Performance
`examples/measure_ingestion.py --events 30` (124 synthetic documents), R1 (`433958c`, exported) and R2 run back to back,
twice each. Wall seconds, run 1 / run 2:

| Stage | R1 | R2 |
|---|---|---|
| Dry run | 0.46 / 0.44 | 0.44 / 0.40 |
| Initial ingestion | 6.09 / 6.18 | 6.83 / 6.79 |
| Unchanged re-run | 5.18 / 5.24 | 5.44 / 5.07 |
| One new event (4 sources) | 6.89 / 6.84 | 7.37 / 6.75 |
| Reprocess everything | 9.48 / 7.59 | 9.88 / 8.51 |

Only initial ingestion is consistently slower (about 0.7 s, 11 percent). The other differences are within the spread
between runs. This population has 30 small waveform files; the cost of content verification grows with the number and
size of stored files. Timings on the real documents were not measured again.

## Git status
Branch `m5-review`, HEAD `433958c` = `origin/m5-review`; `main` = `origin/main` = `5259dbd`. The R2 changes are in the
working tree only: nothing staged, committed or pushed.
