# ABC ingestion pipeline

ETL pipeline for industrial seismology data (blast events, seismograph reports, raw waveforms).
Everything lives in `pipeline/`; the research notebooks in the repository root are untouched.

**Release `m7-release-1` (2026-12-16): milestones M0-M7 are technically complete. See `docs/M7_RELEASE.md`.** The production
store is still schema version 3; migrating it to schema 6 is a separate, not yet authorized step.

**Milestone 3 (NOMIS, engineering PDF / Excel / Word extraction and engineering asset
preservation; schema version 3).** On top of M1-M2 it adds: NOMIS PDF, engineering blast-report PDF,
workbook (all worksheets) and Word extractors; embedded images and native engineering files preserved
byte-for-byte as content-addressed assets (`engineering_assets` + `engineering_asset_occurrences`, view
`engineering_templates`); event-level curation with explicit source conflicts, a time model that never
assumes a time zone or an unsupported hour, targeted discrepancy flags, and configurable OneDrive profiles
(`--profile local|shared_onedrive`). The event time is curated conservatively: transcribed times never count as
independent corroboration and a disputed time stays provisional (`events.detonation_time_status`, `docs/TIME.md`).
The views `event_quality` / `event_research_eligibility` keep separate quality dimensions and make provisional
events `exploratory_only` by default (`docs/RESEARCH_ELIGIBILITY.md`). **Not yet implemented:** comprehensive reconciliation of report values
against waveforms (M4; since delivered, below), incremental enhancements beyond what the extractors need (M5; since
delivered, below), historical workbook import (M6, below), final notebooks (M7). Documentation: `docs/` (`SCHEMA.md`, `ENGINEERING_ASSETS.md`,
`DOCUMENT_EXTRACTORS.md`, `TIME.md`, `IDENTITY.md`, `RECONCILIATION.md`, `RESEARCH_ELIGIBILITY.md`,
`MILESTONE4_PROPOSAL.md`).

**M4B (approved 2026-12-10):** frozen historical schemas, governance storage, recovery and backup, and a
development database (schema `4.dev-m4b.1`). Production remains schema 3 and no real governance record exists.
See `docs/M4B_STATUS.md`, `docs/GOVERNANCE.md` and `docs/SCHEMA_HISTORY.md`.

**M4C (approved 2026-12-11, revision R3):** measurement characteristics and deterministic
comparisons (development schema `4.dev-m4c.2`, rule set `cm3`, fingerprint `fp2`). Production unchanged. See `docs/MEASUREMENT_COMPARISON.md`
and `docs/M4C_STATUS.md`.
**M4D (approved 2026-12-11, revision R3):** physical recording and receiver-deployment identity (development
schema `4.dev-m4d.2`, identity rule set `id2`, fingerprint `fp3`; recordings are candidate groups until established).
Production unchanged. See `docs/M4D_STATUS.md`.
**M4E (approved by the independent reviewer, Revision R2, development stage):** purpose-specific research eligibility (development schema
`4.dev-m4e.1`, rule set `er1` - development-only, not final scientific approval, fingerprint `fp4`). There is no universal eligible flag; every
result belongs to one purpose and grain. See `docs/ELIGIBILITY.md` and `docs/M4E_STATUS.md`. **Milestone 4 is complete.**
**M5 (approved by the independent reviewer 2026-12-12, Revision R3, development stage):** incremental ingestion, controlled
reprocessing, publication retry (D08) and synchronization reporting for an isolated development database, content
verification of stored files, protection of previously established evidence, and the NOMIS positional-assignment and
component-scheme corrections. No schema change; production not migrated. See `docs/INGESTION.md` and `docs/M5_STATUS.md`.
**M6 (implementation approved by the independent reviewer 2026-12-14, Revision R2, development stage):** historical vibration registers and
documents belonging to no event, ingested into a development database (schema `4.dev-m6.2`, method set `cm4`, rule set
`er2`), with a reproducible population assessment (`assess`). Production unchanged. See `docs/M6_STATUS.md` and
`docs/M6_OPERATOR_GUIDE.md`. No rule is approved for operational use; M7 is not begun and must first meet the
descriptive numerical validity requirement of `docs/M6_STATUS.md`.

**Validation status of the Instantel full-header CSV extractor:** both CSV variants are supported, but the
full-header variant has been validated on *synthetic* files only. It is not validated on real data until a
real full-header recording has been tested.
### Milestone 2 essentials

* **Waveforms** live in `data/waveforms/<fp[:2]>/<fingerprint>.parquet` (immutable, content-addressed,
  raw samples only: `sample_index` + native channels). Time is computed at load time from registry
  metadata (`sample_rate_hz`, `trigger_sample_index`) and only when documented. Nothing is filtered,
  resampled or baseline-corrected.
* **Identity:** `instrument_id = <vendor>:<serial>`, `deployment_id = <event_id>__<instrument_id>`,
  `waveform_id = <event_id>__<fingerprint[:16]>`. Identical numbers in different events are never merged.
* **Linking:** a stripped CSV is attached to a deployment only when exactly one reported recording in the
  event has peaks matching the waveform within printed precision (`corroborated_by_report`); otherwise
  `unresolved` and flagged. A full-header CSV names its own instrument (`documented_in_file`) and is canonical.
* **Reported and calculated values are separate rows** (`origin` = `instrument_reported` / `waveform_derived`);
  `measurement_reconciliation` compares them with a stated tolerance basis. Mismatches are reported, never forced.
* **Failure safety:** waveform files are written atomically before publication; a run refuses to publish
  if the registry would reference a missing/corrupt waveform file whose source is no longer available.
* Examples: `python pipeline/examples/example_python.py`, `python pipeline/examples/example_duckdb.py`.
## Quick start

**Supported / tested interpreter:** CPython 3.15.1 (Windows, 64-bit) with exactly the versions pinned in
`requirements.txt` (pyarrow 26.0.1, duckdb 2.0.1, pytest 9.2.0, pdfplumber 0.11.11, numpy 2.5.5, pandas 3.1.2,
openpyxl 3.1.5, python-docx 1.2.0). Other Python versions have not been tested; do not assume compatibility.

```powershell
# reproducible installation (from the repository root)
py -3.15 -m venv .venv
.venv\Scripts\python.exe -m pip install -r pipeline\requirements.txt
.venv\Scripts\python.exe -m pip freeze     # compare with requirements.txt (the venv may hold extra research packages)
cd pipeline
python -m abc_pipeline ingest          # scan pipeline/raw_data and update pipeline/data
python -m abc_pipeline verify --all-snapshots   # snapshot integrity (docs/SNAPSHOT_INTEGRITY.md)
python -m abc_pipeline ingest --dev-dir dev_data --dry-run   # M5: incremental ingestion into a development database (docs/INGESTION.md)
python -m abc_pipeline status --dev-dir dev_data
python -m abc_pipeline inspect         # tables, dimensions, columns, sample rows
python -m abc_pipeline schema          # schema reference (Markdown)
python -m pytest                       # unit tests + real-data integration test (if raw_data present)
```

Snapshots are validated before every ingest and every publication (full) and before DuckDB access (structure by
default, `verify="full"` optional); a damaged snapshot raises `SnapshotIntegrityError` and is never silently repaired
or treated as empty. See `docs/SNAPSHOT_INTEGRITY.md`.

Add an event by creating a folder in the raw directory (folder name = `event_id`), copying its
documents in, and running `ingest` again. Re-running is safe: unchanged input publishes nothing.

## Configuration

Precedence: command line > environment variable > `pipeline/pipeline.toml` > default.

| Option | CLI | Environment | Default |
|---|---|---|---|
| Raw data directory (read-only) | `--raw-dir` | `ABC_PIPELINE_RAW_DIR` | `pipeline/raw_data` |
| Output directory | `--output-dir` | `ABC_PIPELINE_OUTPUT_DIR` | `pipeline/data` |
| Require READY marker | `--require-ready` | `ABC_PIPELINE_REQUIRE_READY_MARKER` | off |
| Marker file name | `--ready-marker` | `ABC_PIPELINE_READY_MARKER_NAME` | `READY.txt` |
| Settle time (s) | `--settle-seconds` | `ABC_PIPELINE_SETTLE_SECONDS` | 5 |
| Allow empty raw root (or register directory) | `--allow-empty-root` | `ABC_PIPELINE_ALLOW_EMPTY_ROOT` | off |
| Historical registers, development only | `--register-dir` | `ABC_PIPELINE_REGISTER_DIR` | not set |

The raw directory can be a locally synchronised OneDrive folder; spaces, accents, `~` and
environment variables in paths are supported. The output directory must not be inside the raw
directory. No Microsoft Graph access is used.

## Key design decisions

* **event_id = folder name**, verbatim (Unicode NFC-normalised so macOS/Windows sync agree).
  Two folders that normalise to the same id are never merged: both are skipped and flagged.
* **source_id = SHA-256 of the file bytes.** Identity survives renames and moves; identical files in
  several folders/events are one `source_registry` row with several `source_paths` and
  `source_event_associations` rows. A folder association is `user_assigned_folder` /
  `not_assessed` until an extractor can corroborate it from the document's own content.
* **Nothing is deleted.** Vanished files/folders are marked `missing`, changed files leave a
  `superseded` row. If the raw root itself is unavailable (or unexpectedly empty) the run aborts
  without changing anything.
* **Partially synchronised files are deferred, not registered.** Cloud-only placeholders,
  zero-byte files, files modified within `settle_seconds`, truncated PDFs, corrupt Office/zip
  containers, unreadable files and files that change while being hashed are recorded in
  `ingestion_failures` and retried on every run; the row is marked `resolved` when the file passes.
* **Atomic publishing.** A run writes every table into a temporary snapshot directory, verifies it,
  renames it into `data/snapshots/<id>/` and then swaps `data/CURRENT.json` (`os.replace`). An
  interrupted run cannot leave a half-published, inconsistent dataset.
* **Scientific idempotency vs run logs.** `snapshot_id` hashes table contents only. Unchanged input
  gives the same id and publishes nothing. `data/logs/runs.jsonl` records every run (timestamps,
  counts, errors) and legitimately differs each time.
* **Read-only raw data.** Files are opened `rb` only; tests assert the raw tree is bit- and
  mtime-identical after ingestion.
* **No fabrication.** Event attributes stay NULL until a source document supplies them.

## Confidentiality

`.gitignore` excludes `pipeline/raw_data/`, `pipeline/data/`, `pipeline/pipeline.toml` and data/document
formats anywhere under `pipeline/`. Unit tests generate synthetic files in a temporary directory;
no real engineering data is committed. See the Milestone 1 report for already-tracked files in the
older research notebooks/data.

## Layout

```
pipeline/
  abc_pipeline/   config, discovery, integrity, hashing, registry (merge), flags, store, ingest, query, cli, schemas
  tests/          unit tests (synthetic) + real-data integration test
  docs/SCHEMA.md  generated schema reference
  raw_data/       inputs (git-ignored, read-only)
  data/           outputs (git-ignored): CURRENT.json, snapshots/, logs/
```

