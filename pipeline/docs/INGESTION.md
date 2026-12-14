# Incremental ingestion, controlled reprocessing and synchronization (M5)

Operational guide. Everything here runs against an isolated **development database** (`--dev-dir`); the production
store (schema 3, `pipeline/data`) keeps its existing `ingest` behaviour and is not reingested or migrated by M5.

## Where things live

| What | Where | Notes |
|---|---|---|
| Source documents ("raw") | `raw_dir` (`pipeline/raw_data` by default; one sub-folder per event) | Read-only. Never modified, moved or deleted by the pipeline. |
| Development database | `dev_dir` | Created on the first real run. Contains `CURRENT.json`, `snapshots/`, `cache/extractions/`, `waveforms/`, `assets/`, `logs/`. |
| Governance (decisions, authorities) | `decisions_dir`, `governance_dir` | Must be initialised and **outside** `dev_dir`. M5 never initialises it. |

`dev_dir` is configured like the other paths: `--dev-dir`, the environment variable `ABC_PIPELINE_DEV_DIR`, or
`dev_dir = "..."` in `pipeline.toml` (relative paths are relative to the file). Nothing is hardcoded; the directories
must not nest inside each other. Without a `dev_dir`, `ingest` is the unchanged production command.

### Historical sources (M6)

`register_dir` (`--register-dir`, `ABC_PIPELINE_REGISTER_DIR`, or `register_dir` in `pipeline.toml`) holds registers and
documents that belong to **no event**. It is optional, read-only, separate from the raw, output and database
directories, and read by development ingestion only; production `ingest` refuses the option. Its occurrences are
recorded as `@register/<path>` with no `event_id`. A register (recognised by content: a worksheet with bank, date and
vibration headers) is read into `historical_measurements`, `predictions` and source-level assertions; it creates no
event, deployment, recording, instrument or pairing. Ingestion refuses to run when a database holds historical sources
and the directory is not configured, not reachable, or holds no file (`--allow-empty-root` states that the files really
were removed). Details: `M6_OPERATOR_GUIDE.md`.

## Commands

```
python -m abc_pipeline ingest  --dev-dir DIR --dry-run             # plan only; writes nothing
python -m abc_pipeline ingest  --dev-dir DIR                       # incremental ingestion + validated snapshot
python -m abc_pipeline ingest  --dev-dir DIR --reprocess SELECTOR  # controlled reprocessing (repeatable)
python -m abc_pipeline status  --dev-dir DIR                       # state of the database (no raw scan)
python -m abc_pipeline verify  --dev-dir DIR [--all-snapshots] [--structure-only]
python -m abc_pipeline assess  --dev-dir DIR --out OUTDIR          # M6 population assessment (real data: keep private)
```

`SELECTOR` is `source:<sha256 prefix, at least 8 hex>`, `doc-type:<document type>` or `all`. A selector that matches
nothing, is ambiguous or is malformed is refused (exit 2) before anything is changed. `--reprocess` needs a development
database. There is no separate "retry failed" switch: **sources whose extraction failed are retried on every run**
(failures are never cached), and a failure that now succeeds is marked resolved.

Without `--dev-dir`, `ingest --dry-run` previews the production layout read-only (no lock, log, cache or snapshot).
Exit codes: 0 success, 2 configuration/selector error, 3 failure (the previous snapshot is untouched).

### A normal session

```
python -m abc_pipeline ingest --dev-dir dev --dry-run     # what would happen?
python -m abc_pipeline ingest --dev-dir dev               # do it
python -m abc_pipeline status --dev-dir dev
python -m abc_pipeline verify --dev-dir dev --all-snapshots
```

## What a run does

1. **Discovery** – every file is hashed (SHA-256 of its bytes; modification time is never the criterion). Each file
   path is an *occurrence*; identical content in several places is one *source content*.
2. **Plan** – occurrences are classified against the published snapshot, and each content gets a disposition:

   | Occurrence | Meaning |
   |---|---|
   | unchanged | same path, same content |
   | new | content not seen before |
   | modified | same path, different content (the earlier content and its evidence are kept) |
   | renamed / relocated | known content at a new name (same folder) / another folder |
   | duplicate-content | known content at an additional path (every occurrence is preserved) |
   | restored | a missing path whose file returned |
   | missing | in the database but not on disk now – marked, **never deleted**, evidence kept |
   | deferred / ignored / awaiting READY | existing discovery rules (retried next run / not a source / event not ready) |

   | Content disposition | Meaning |
   |---|---|
   | reuse | a stored extraction is valid: extractor id/version, relevant settings, parser dependencies and the integrity digest all match, and the CONTENT of its waveform/asset files is verified (for waveforms: numbers, storage layout and `sample_index`) |
   | extract | new content |
   | reprocess | stored extraction is stale (extractor, classifier, setting or dependency changed; entry predates M5), invalid (unreadable, digest mismatch, missing or altered file) or lost for previously processed content; or the content was selected with `--reprocess`; or an earlier reprocessing is still pending |
   | retry (failed before) | the previous first extraction failed |
   | retained | the file is absent: the stored interpretation and its evidence stay as they are |
   | blocked | the file is absent AND previously established evidence cannot be read: a real run refuses to publish |
3. **Extraction** only for extract/reprocess/retry, always from a private copy whose SHA-256 has been verified to be the
   content identified at discovery (`cache/staging/`, deleted after each file). A file that changed or disappeared in
   between is not extracted: it is deferred (`CHANGED_DURING_READ`, retried next run) and reported as `SOURCE_CHANGED`.
   A reprocessing that fails keeps the previous intact entry and stays **pending** (see below). A stale extraction of a
   source that is currently unavailable is retained and reported as outdated.
4. **Derivation and publication** – reconciliation, M4C comparison (cm3), M4D identity (id2) and M4E eligibility (er1)
   are deterministic functions and are **rebuilt from the complete evidence on every publication**; governance
   decisions are re-evaluated by the existing fingerprint rules (fp4). The snapshot is validated and published by one
   atomic pointer swap. If nothing changed, nothing is published ("unchanged").

### Incremental versus rebuilt

| Stage | Behaviour |
|---|---|
| File discovery, hashing | every run, every file (no quick mode) |
| Extraction | incremental: reused unless stale/invalid/selected |
| Waveform and asset files | content-addressed, written once, verified before reuse |
| Registry, paths, assertions, measurements | merged with history (append/mark; nothing deleted) |
| Reconciliation, cm3, id2, er1, governance effects | rebuilt in full every publication |

## The report

Each run prints, with explicit grains: **occurrences** (discovered; new / unchanged / modified / renamed / relocated /
duplicate-content / restored; missing, deferred, ignored), **distinct contents**, the **extraction plan** and what was
**done** (extracted, reused = extractions avoided, reprocessed identical/changed, retained outdated, failed),
waveform files written/reused, registry status (parsed / unsupported / failed), each failure and warning, the evidence
changes per table (`+added/-removed/~changed`), the publication outcome, **decisions that became stale**,
eligibility result changes, transient publication retries, and the seconds per stage plus total.
`--dry-run` prints the same plan with "not published" and no execution section.

A decision becomes stale only when the evidence its fingerprint covers changes. Renames, relocations, duplicates,
unrelated new events and reprocessing that reproduces the same interpretation leave decisions active.

## Failed or interrupted reprocessing

A first extraction that fails and a reprocessing that fails are different things. A failed first extraction has no
evidence (`parse_status = parse_failed`). A failed reprocessing keeps the earlier interpretation (`parse_status` stays
`parsed`) and leaves an open `ingestion_failures` row with code `REPROCESS_FAILED`; reusing the old entry does not count
as success. The request is recorded in the stored extraction before the first attempt, so an interrupted
`--reprocess` also stays pending. Every ordinary run tries again while the source is available; the dry run lists it as
`reprocess` with the reason, `status` counts it, and only a successful attempt clears it and resolves the row.

## Evidence is never dropped because a stored file is gone

Before publishing, every source that the published dataset records as parsed must still have an actual extraction (a
registered-only entry is not one), and every
stored waveform and asset it uses must pass content verification. A lost or damaged file is rebuilt from the source when
the source is available. Otherwise the run stops with an error naming each source (hash prefix and last known path), and
`CURRENT.json` does not move. To recover, put the source file back anywhere under the raw directory, or restore the
stored file (`cache/extractions/<sha256>.json`, `waveforms/...`, `assets/...`) from your own copy, and run again.
Content that was never extracted, or is registered only, may be unavailable without blocking anything.

If content that was extracted before is now classified as something without an extractor, the stored extraction is not
replaced. With an intact entry this is a failed reprocessing (`REPROCESS_FAILED`, `EXTRACTION_LOST` in the detail):
the earlier interpretation stays and the reprocessing is pending until the software reads the content again. Without one,
the run stops. The check is that an extraction exists, not that it is as complete as the earlier one.

The pipeline cannot rebuild a lost extraction from the published tables. Keep `cache/`, `waveforms/` and `assets/`
together with `snapshots/` when copying or backing up a database.

## Retained evidence is history, not a current observation

Assertions and measurements from modified, removed or superseded documents stay in the dataset. **They must not be read as
current, independent research observations.** Check `source_paths.path_status` (`present`, `missing`, `superseded`)
before using a row. Rule set `er2` records `evidence_currency` and `current_research_status` beside the historical
`status` (`ELIGIBILITY.md` section 12); excluding, retiring or ranking superseded evidence remains an M7 decision.

## Failure and recovery

* **Any failure before the pointer swap** leaves the previous snapshot current. Running the command again is always safe:
  finished extractions are reused, no evidence is duplicated.
* **Interrupted run (Ctrl-C, crash)**: running the command again is enough. Temporary snapshot, waveform, asset and
  staging files left behind are removed under the lock.
* **One writer per database**: an operating-system lock on `.ingest.lock.guard` is held for the whole run and released by
  the system when the process ends, however it ends (on Windows possibly a moment after). The guard file stays on disk;
  do not delete it. `.ingest.lock` records the holder. A record left by a process of this computer that is confirmed not
  to exist is moved aside as `.ingest.lock.stale-*` and the run proceeds. A live holder, one whose state cannot be
  determined, a holder on another computer or an unreadable record is refused; delete `.ingest.lock` only when you know no
  run is active. This is not distributed locking: it does not coordinate two computers sharing a folder.
* **Transient Windows file-sharing violations (WinError 32/33)** while publishing a snapshot, pointer, waveform or asset
  are retried a bounded number of times (6 attempts, 0.05 s doubling to 1 s, 5 s budget). Other errors are never retried.
  If the retries are exhausted, the original error is chained, every attempt is listed in the message and in
  `logs/publication_failures.jsonl`, nothing is published, `CURRENT.json` does not move and temporary files are removed.
  An identical already-published waveform/asset is reused only after it passes full verification. The cause of the
  earlier failures was not established; the pipeline does not assume one and does not touch antivirus settings.
* **Damaged stored files**: `verify` reports them (non-zero exit); the next `ingest` re-extracts from the source when it is
  available, and otherwise publishes nothing.
* **What `verify` covers**: for each snapshot it examines it reports two separate things, the snapshot's own tables and
  the waveform/asset files it refers to (by content). Historical snapshots are examined only with `--all-snapshots`, and
  `--structure-only` checks no external file and says so. The waveform fingerprint covers the numbers only; the check also
  requires the stored layout (`sample_index` int32 first, then float64 channels) and `sample_index` = 0 .. n-1, from which
  time is computed. Column names are not checked: recordings with the same numbers share a file, and each recording's
  native names come from `waveform_registry`.

## Source preservation guarantees

Originals are only read. A document that changes keeps its earlier content registered, with its evidence; a document that
disappears is marked `missing`; a document that moves is the same content at a new path. Nothing is removed because a
source is absent.

## Synchronization

M5 synchronizes the *view of the configured local locations*, not data between computers: the report states what is
available, new, previously known, modified, duplicated, missing, pending and failed, and which evidence changed.
Code is synchronized through Git; private data (raw documents, databases, waveforms, governance records) is not in Git
and is moved only by you, outside the pipeline. There is no upload, cloud transfer or distributed synchronization, and
only one discovery root is configured at a time. Two computers hold independent development databases; compare them with
`verify` and `status`, and ingest the same documents on each to obtain equivalent content.

## Equivalence with a complete rebuild

Ingesting incrementally gives the same published content as a rebuild from scratch of the same available documents
(`abc_pipeline.equivalence.scientific_view`): all tables compared, exact values, order-insensitive; ignored are the run
ids, `first_seen_utc`, `first_file_name`, the operational `ingestion_failures` table and review flags the pipeline
auto-cleared. When documents were *modified or removed*, the history keeps rows a rebuild never saw (by design), so
only source-level tables are compared on the documents present now (`present_evidence_view`); event-level aggregates
such as `deployments` still combine the retained earlier content of the event.

## Limitations

* Every file is hashed on every run, and every stored waveform/asset is verified by content; there is no faster
  "metadata only" mode.
* A stored extraction made before M5 has no profile or digest and is reprocessed once.
* A full-header CSV entry written by M5 R1 records `components_observed` under the old convention. Its profile lacks
  `instantel_components_observed`, so it is reported as outdated and reprocessed when its source is available; no manual
  step is needed. Without the source it is retained and reported as outdated.
* Rule-set versions (cm3, id2, er1, fp4) are unchanged. cm3 stays conservative: a NOMIS report whose PPV row prints
  `N/A` makes the values of that report `undocumented` rather than assuming a mapping (the channel labels are correct and
  preserved).
* No production reprocessing or migration and no real governance initialisation. Historical registers are integrated in
  development databases only (M6).
* Governance must already be initialised; `ingest --dev-dir` refuses to run otherwise.
