# M5 status - incremental ingestion, controlled reprocessing and synchronization

**State: implemented, awaiting independent review. M6 is not begun.** Operational guide: `INGESTION.md`.

## 1. Versions
| Item | Value |
|---|---|
| Starting point | `5259dbd` (M4E), development schema `4.dev-m4e.1` (37 tables) |
| Schema | **unchanged** (`4.dev-m4e.1`; the nine frozen definitions untouched; no table needed) |
| Rule sets / fingerprint | `cm3`, `id2`, `er1`, `am1`, `lc1`, `fp4` unchanged |
| Extractors | `nomis_pdf-1` -> `nomis_pdf-2`; `instantel_csv_full_header-1` -> `-2`; all others unchanged |
| Extraction cache entries | now record a profile (extractor, classifier, relevant settings, parser dependencies) and a SHA-256 of the interpretation; older entries are reprocessed once |
| Production | schema 3, snapshot `52afa2fb49728ad2`, 87 files; not reingested, not migrated |

## 2. What was added
* `devingest.py` - the operational development ingestion (`run`, `status`, `verify`, `plan_preview`) and its report.
* `syncplan.py` - occurrence classification, per-content dispositions, `--reprocess` selection.
* `equivalence.py` - documented incremental-versus-rebuild comparison and row-level change summaries.
* `fsretry.py` - D08 bounded retry (WinError 32/33 only), diagnostics, counters.
* `extract.py` - verified reuse of stored extractions (profile + integrity digest), controlled reprocessing, retained outdated
  extractions of unavailable sources. `ingest.build_dataset` is the single pipeline shared by production and development.
* `runlog.RunLock` - JSON holder, takeover of a crashed local holder's lock, refusal of live/foreign/unreadable holders.
* `waveforms`, `assets`, `store`, `devstore` - publication moves through `fsretry`; waveform/asset destination reuse only after deep verification.
* CLI: `ingest --dry-run`, `ingest --reprocess`, `status`, `verify --dev-dir`, `--dev-dir`/`dev_dir`/`ABC_PIPELINE_DEV_DIR`.
* NOMIS positional assignment and NOMIS / Instantel component schemes: `DOCUMENT_EXTRACTORS.md`.

## 3. Decisions worth reviewing
1. Failed sources are retried on every run (failures are never cached); there is no separate retry switch.
2. Reuse is conservative: any difference in extractor, classifier, relevant setting or parser dependency version, or any integrity problem, reprocesses.
   An unchanged interpretation after reprocessing publishes nothing and stales nothing (fingerprints cover evidence, not versions).
3. Deployment assertions for component completeness are emitted only when a component is missing/unreadable, so complete reports'
   fingerprints (and decisions on them) are not disturbed.
4. cm3 is deliberately unchanged: an explicit `N/A` in a NOMIS PPV row leaves the values of that report `undocumented`
   (conservative); channel labels are correct and preserved.
5. Reconciliation, comparison, identity, eligibility and governance effects are rebuilt in full on every publication (deterministic and cheap relative to extraction); the snapshot is not patched.
6. Equivalence ignores `first_file_name`, run ids, `first_seen_utc`, operational failures and pipeline-auto-cleared review flags; it is weaker (source-level tables only) after documents are modified or removed, because evidence is never deleted.

## 4. Measured performance (this computer, one run each; no targets assumed)
Synthetic population, 31 events x 4 sources (124 documents; 1,426 measurements, 6,665 eligibility results):

| Stage | Wall | Extracted | Avoided | Reprocessed | Waveform files written / reused |
|---|---|---|---|---|---|
| Dry run (nothing written) | 0.5 s | - | - | - | - |
| Initial ingestion (120 sources) | 7.3 s | 120 | 0 | 0 | 30 / 30 |
| Unchanged re-run | 5.4 s | 0 | 120 | 0 | 0 / 0 |
| One new event (4 sources) | 7.1 s | 4 | 120 | 0 | 1 / 1 |
| Reprocess everything (124) | 7.8 s | 0 | 0 | 124 | 0 / 62 (verified reuse) |

Stage seconds, unchanged re-run: discovery 0.21, planning 0.60 (validity checks), extraction 0.58, derivation 0.10, validation 0.05,
publication 2.39. Within publication (profiled separately): validation of the stored snapshot 2.66 s (full integrity check, kept
on purpose), M4E build 1.47 s, table hashing 0.79 s, M4C 0.21 s, M4D 0.08 s. Extraction dominates only when sources are
extracted; reuse removes it. Hashing and the integrity check scale with the whole population on every run.

Real local documents (6 files, about 8.8 MB, one event): initial (5 files) 3.9 s, unchanged 0.6 s, +1 source 0.9 s, reprocess
all 3.3 s (6 reprocessed, 0 changed interpretation, nothing published).

## 5. Verification
See the implementation report delivered with the review archive for test counts and results of the schema-hash, historical-snapshot,
production-snapshot and byte-baseline checks.

## 6. Limitations
* Every file is hashed every run; the integrity check of the current snapshot runs every run.
* Single discovery root; no distributed synchronization, no upload, no cloud transfer.
* Real governance remains uninitialised; development ingestion needs an initialised (synthetic or development) governance store.
* Components that print explicit `N/A` stay `undocumented` in cm3 (decision 4). The real cause of the earlier WinError 32 was not established;
  D08 tolerates transient occurrences and reports persistent ones.
* Only the NOMIS and Instantel CSV extractors changed; reprocessing every other extractor's earlier interpretation is the same mechanism.
