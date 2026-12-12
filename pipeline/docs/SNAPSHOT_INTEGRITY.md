# Snapshot integrity

One implementation (`abc_pipeline/store.py`: `validate_snapshot`, `validate_current`, `current_pointer`) is shared by
the writer (`publish`), the ingest reader (`load_current`), DuckDB access (`query.connect`, `access.connect`) and the
`verify` command. A damaged snapshot raises `SnapshotIntegrityError` listing every problem. Nothing is repaired,
overwritten or deleted automatically.

## What is checked

| Check | structure (cheap) | full (deep) |
|---|---|---|
| `CURRENT.json` exists, is a JSON object, has `snapshot_id` (16 hex) and `schema_version` | yes | yes |
| `CURRENT.json` missing while snapshot directories exist = corruption (only a truly empty output directory is "uninitialised") | yes | yes |
| snapshot directory and `manifest.json` exist and are valid (`snapshot_id`, `schema_version`, `row_counts`, `table_hashes`) | yes | yes |
| manifest `snapshot_id` = directory/pointer id; manifest schema version = pointer's; id = hash of the manifest's table hashes | yes | yes |
| schema version is supported (`SUPPORTED_SCHEMA_VERSIONS`), otherwise fail safely | yes | yes |
| every table required by that version is declared and its Parquet file exists | yes | yes |
| Parquet readable (footer), columns/types equal the schema (current version) or compatible (historical) | yes | yes |
| Parquet row count equals the manifest | yes | yes |
| table content hash recomputed from the stored rows equals the manifest | no | yes |

Cost: *structure* reads only Parquet footers (milliseconds). *Full* reads every table (the dataset tables are small;
waveform sample files are not part of a snapshot and are verified separately by ingestion). Defaults:

* `ingest` (`load_current`, `publish`): **full**, always - a scientific run must not build on a damaged snapshot.
* `query.connect` / `access.connect`: **structure** by default, `verify="full"` on request (also `verify="none"`, not
  recommended). Structure cannot detect altered values inside an intact file; use `full` before publishing results,
  after copying/restoring a database, or run `python -m abc_pipeline verify [--all-snapshots] [--structure-only]`
  (exit 0 intact, 3 damaged). A test documents this limit explicitly.

## Publication

`publish` validates (full) the current snapshot **before** deciding "unchanged"; a matching identifier alone proves
nothing. An already existing directory with the computed identifier is reused only after it passes full validation.
A newly written snapshot is validated (full) in its temporary directory before it is renamed and before `CURRENT.json`
is swapped. On any failure the temporary directory is removed, the previous pointer and snapshots stay untouched, and
an actionable error is raised.

## Schema migration vs corruption

* `required_tables(version)` = tables whose introduction (`TABLE_INTRODUCED_IN`; default schema 1) is not later than
  the snapshot's schema. A required table that is missing is **always** an integrity error.
* A table introduced after the snapshot's schema (`engineering_assets`, `engineering_asset_occurrences`, schema 3) is
  initialised empty in memory by `load_current` (explicit migration) and written by the next publication, which creates
  a new snapshot; the old one is untouched.
* Historical snapshots keep their own columns. Shared columns must have identical types; columns added later read as
  NULL; columns that no longer exist (e.g. schema 1 `deployments.firmware_version`, `measurement_reconciliation.precision`)
  are reported as `retired_columns`, logged, and not carried into a migrated snapshot (the old snapshot keeps them).
* `query.connect` refuses a snapshot of an older schema (views need the current columns) and says to run `ingest`.
* Unknown schema versions are refused everywhere, including `publish`.

## Limitations

* Historical column definitions are not stored in code, so a historical file is checked against the *current* column
  types where names coincide; its own content hash is verified using the file's stored columns.
* The manifest and the data live in the same directory: someone able to rewrite both consistently could forge a
  snapshot. The check detects accidental damage and inconsistent edits, not an adversary.
* Waveform and asset files referenced by tables are verified by ingestion (`asset_store.verify_file`, waveform
  registry checks), not by `verify`.

## Snapshot tables and referenced files (M5)

A snapshot's tables and the waveform/asset files they refer to are verified separately. `verify` reports
`referenced files: ...` for the current snapshot, and with `--all-snapshots` for each historical one, by content
(waveform fingerprint, storage layout and `sample_index` = 0 .. n-1; asset SHA-256). `--structure-only` checks no external file and says so.
