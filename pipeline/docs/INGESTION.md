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

## Commands

```
python -m abc_pipeline ingest  --dev-dir DIR --dry-run             # plan only; writes nothing
python -m abc_pipeline ingest  --dev-dir DIR                       # incremental ingestion + validated snapshot
python -m abc_pipeline ingest  --dev-dir DIR --reprocess SELECTOR  # controlled reprocessing (repeatable)
python -m abc_pipeline status  --dev-dir DIR                       # state of the database (no raw scan)
python -m abc_pipeline verify  --dev-dir DIR [--all-snapshots] [--structure-only]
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
   | reuse | a stored extraction is valid: extractor id/version, relevant settings, parser dependencies and the integrity digest all match, and its waveform/asset files exist |
   | extract | new content |
   | reprocess | stored extraction is stale (extractor, classifier, setting or dependency changed; entry predates M5) or invalid (unreadable, digest mismatch, missing file), or the content was selected with `--reprocess` |
   | retry (failed before) | the previous attempt failed |
   | retained | the file is absent: the stored interpretation and its evidence stay as they are |
3. **Extraction** only for extract/reprocess/retry. A reprocessing that fails keeps the previous intact entry.
   A stale extraction of a source that is currently unavailable is retained and reported as outdated.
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

## Failure and recovery

* **Any failure before the pointer swap** leaves the previous snapshot current. Running the command again is always safe:
  finished extractions are reused, no evidence is duplicated.
* **Interrupted run (Ctrl-C, crash)**: the lock is released, or is detected as stale on the next run (the holder's process
  on this computer no longer exists) and moved aside as `.ingest.lock.stale-*`. A lock held by a live process, or by
  another computer, is refused with a message; delete the file only when you know no run is active. Temporary snapshot
  and waveform files left behind are removed under the lock at the next run.
* **Transient Windows file-sharing violations (WinError 32/33)** while publishing a snapshot, pointer, waveform or asset
  are retried a bounded number of times (6 attempts, 0.05 s doubling to 1 s, 5 s budget). Other errors are never retried.
  If the retries are exhausted, the original error is chained, every attempt is listed in the message and in
  `logs/publication_failures.jsonl`, nothing is published, `CURRENT.json` does not move and temporary files are removed.
  An identical already-published waveform/asset is reused only after it passes full verification. The cause of the
  earlier failures was not established; the pipeline does not assume one and does not touch antivirus settings.
* **Damaged stored files**: `verify` reports them (non-zero exit); the next `ingest` re-extracts from the source when it is
  available.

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

* Every file is hashed on every run; there is no faster "metadata only" mode.
* A stored extraction made before M5 has no profile or digest and is reprocessed once.
* Rule-set versions (cm3, id2, er1, fp4) are unchanged. cm3 stays conservative: a NOMIS report whose PPV row prints
  `N/A` makes the values of that report `undocumented` rather than assuming a mapping (the channel labels are correct and
  preserved).
* No production reprocessing or migration, no historical-workbook integration (M6/M7), no real governance initialisation.
* Governance must already be initialised; `ingest --dev-dir` refuses to run otherwise.
