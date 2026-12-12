# M5 implementation report - incremental ingestion, controlled reprocessing and synchronization

Starting checkpoint: `5259dbd384c27e54a9e435951a8220307c9df51d` (M4E). This report describes **M5 R1**, commit
`433958c3e8108de61638a5e6c1f888406b1cd367` on `m5-review`, which was not approved as it stood. The R2 corrections
(`M5_R2_CORRECTIONS.md`) supersede sections 4, 9, 15, 16 and 17 below where they differ, and R3
(`M5_R3_CORRECTIONS.md`) completes them. **M5 was approved at R3 on 2026-12-12** (`M5_STATUS.md`). M6 is not begun.

## 1. Existing infrastructure reused
No parallel ingestion, registry, identity or snapshot framework. Reused: discovery/hashing (`discovery`, `registry`), the extractor
registry and extraction cache (`extract`), `ingest.build_dataset` (the one pipeline, now shared by production and development),
`store` / `devstore` (validated atomic snapshots, `CURRENT` pointer), `RunLock`, the M4B governance store and ledger (`am1`, `lc1`,
fingerprints `fp1-fp4`, `engine.evaluate`), M4C `cm3`, M4D `id2`, M4E `er1`. New modules are thin: `devingest`, `syncplan`,
`equivalence`, `fsretry`.

## 2. Incremental behaviour
Discovery hashes every file; the plan classifies occurrences and decides per source content whether a stored extraction may be
reused; only new/stale/invalid/selected/failed contents are extracted; waveform and asset files are content-addressed and reused after
verification; reconciliation, M4C, M4D, M4E and governance effects are rebuilt in full from the complete evidence and the snapshot is
validated and published atomically (nothing is published when the result is identical). Detail: `INGESTION.md`.

## 3. Identity and change-detection rules
Identity is the SHA-256 of the bytes (never mtime). Occurrence = path + content. Classes: unchanged, new, modified (earlier content kept),
renamed, relocated, duplicate-content (all occurrences kept), restored, missing (marked, evidence kept), deferred/ignored/awaiting READY.
Reuse requires: same content, same extractor id+version, same classifier, same relevant settings (`numeric_date_order`,
`instantel_sample_count`, `nomis_positional_channels`), same parser-dependency versions, intact stored result (SHA-256 of the interpretation),
existing waveform/asset files. Anything else is `stale` or `invalid` and is reprocessed.

## 4. Controlled reingestion
`ingest --dev-dir DIR --reprocess source:<prefix>|doc-type:<type>|all`, dry-run preview, isolated development database, history preserved.
Reprocessing that reproduces the same interpretation publishes nothing and stales nothing; a changed interpretation updates the evidence
and decisions go stale only through the existing fingerprint comparison. A failed reprocessing keeps the previous intact entry; a stale
extraction of an unavailable source is retained and reported.

## 5. NOMIS positional channel-assignment fix (`nomis_pdf-2`)
Values are assigned by position among the geophone slots of the printed header; a printed `N/A` (first, middle, final, several or all) keeps
its position, is preserved as `not_available.<metric>.<channel>`, an unreadable value as `unreadable.<metric>.<channel>`, and no later
value shifts. A row that does not fill the positions with no marker is not assigned (`unassigned_row.*`), with a warning; microphone values
are identified by their own units. Labels, original text and provenance are kept. Tested on the real extractor with missing first/middle/final,
two and all missing, unreadable, unresolved structure, complete (unchanged) reports, and end to end through M4C and M4E.

## 6. Component-scheme fixes
NOMIS (`nomis_pdf-2`) and Instantel full-header CSV (`instantel_csv_full_header-2`): `acquisition.component_scheme` is the expected scheme from
the documented header/layout; `acquisition.components_observed` is what carries a value; missing/unreadable/not-reported components are
explicit assertions. Instantel PDF already derived the scheme from the printed header and is unchanged. cm3/id2/er1 unchanged: an incomplete
component set yields no maximum and eligibility `component_set_incomplete_or_ambiguous`; M4C completeness protections and M4D identity
safeguards hold. Controlled reingestion of synthetic documents with the earlier behaviour demonstrates the correction
(`test_reprocessing_with_a_changed_interpretation_stales_only_the_affected_decision`, `test_equivalence_after_extractor_correction...`).

## 7. D08 - transient Windows publication failures
`fsretry.replace_with_retry` retries only WinError 32/33 (and EBUSY/ETXTBSY): 6 attempts, 0.05 s doubling to 1 s, 5 s budget. Exhaustion raises
`PublicationError` (an `OSError`) chained to the original error with every attempt listed and written to `logs/publication_failures.jsonl`.
Used for the snapshot directory move, the `CURRENT` pointer, waveforms and assets. Waveform/asset destinations are reused after exhaustion only
if deep verification passes. A failed publication leaves `CURRENT` untouched, no partial snapshot and no temporary file. The cause of the
original failure was not established and is not claimed; antivirus settings are not touched.

## 8. Synchronization
The report states per run what is available, new, previously known, modified, duplicate, missing, pending and failed, and which evidence tables
changed. Code travels by Git; private data is not in Git and is not transferred by the pipeline (no upload, no cloud transfer, no distributed sync).
No usernames or absolute paths are hardcoded (`dev_dir` / `ABC_PIPELINE_DEV_DIR`).

## 9. Consistency and recovery
Commit point = pointer swap after validation. Interruption (including `KeyboardInterrupt`) leaves the previous snapshot current and the lock
released; a crashed local holder's lock is taken over (old lock kept as `.ingest.lock.stale-*`); a live or foreign holder is refused; leftover
temporary snapshot/pointer/waveform files are removed under the lock; rerunning reuses finished extractions and duplicates no evidence.

## 10. Incremental versus complete rebuild
Criteria are documented in `equivalence.py` and `INGESTION.md`. Verified on synthetic sequences (additive: all tables equal; extractor correction
by reprocessing: all tables equal; rename/modify/remove: source-level tables on present documents equal) and on the real local documents
(one-by-one incremental = complete rebuild; reprocess-all = no change; relocation = no change). While doing this, two history-dependent items
were identified and are documented as not part of equivalence: `first_file_name` and review flags the pipeline auto-cleared.

## 11. CLI and example workflow
```
python -m abc_pipeline ingest --dev-dir dev_data --dry-run
python -m abc_pipeline ingest --dev-dir dev_data
python -m abc_pipeline ingest --dev-dir dev_data --reprocess doc-type:nomis_event_report_pdf
python -m abc_pipeline status --dev-dir dev_data
python -m abc_pipeline verify --dev-dir dev_data --all-snapshots
```
Report grains: occurrences (new/unchanged/modified/renamed/relocated/duplicate/restored/missing/deferred/ignored), distinct contents, extraction plan,
extracted / reused / reprocessed (identical, changed) / retained / failed, waveform files written/reused, registry status, failures, warnings,
evidence changes per table, publication outcome, decisions that became stale, eligibility changes, transient retries, seconds per stage and total.

## 12. Measured performance (this computer; no targets assumed)
See `M5_STATUS.md` section 4: synthetic 124-document population (initial 7.3 s; unchanged 5.4 s with 120 extractions avoided; +1 event 7.1 s with
4 extracted and 120 avoided; reprocess-all 7.8 s) and the 6 real local documents (initial 3.9 s; unchanged 0.6 s; +1 source 0.9 s; reprocess-all
3.3 s). The unchanged run is dominated by the full integrity validation of the current snapshot (2.7 s of 5.4 s) and the M4E build (1.5 s), not
by extraction. `examples/measure_ingestion.py` reproduces the synthetic measurement.

## 13. New and modified files
New: `abc_pipeline/{devingest,syncplan,equivalence,fsretry}.py`; `docs/{INGESTION,M5_STATUS,M5_IMPLEMENTATION_REPORT}.md`;
`examples/measure_ingestion.py`; `tests/{m5_fixtures,test_m5_components,test_m5_publication,test_m5_ingest,test_m5_equivalence_cli,test_m5_real_data}.py`.
Modified: `abc_pipeline/{extract,ingest,runlog,waveforms,assets,store,devstore,config,cli}.py`, `abc_pipeline/extractors/{nomis_pdf,instantel_csv}.py`,
`tests/test_ingest.py` (lock test uses a live holder), `tests/test_m4c_r3_components.py` (four tests that encoded the NOMIS shifting defect now
assert the corrected behaviour), `pipeline.example.toml`, `README.md`, `docs/DOCUMENT_EXTRACTORS.md`.

## 14. Version changes
`nomis_pdf-1 -> -2`, `instantel_csv_full_header-1 -> -2`, extraction-cache entries gain a profile and digest. Unchanged: schema `4.dev-m4e.1`,
`cm3`, `id2`, `er1`, `am1`, `lc1`, `fp4`, production schema 3, all nine frozen schema definitions (`schema_history/` has no diff; `.gitattributes` untouched).

## 15. Test results
* Synthetic suite (`-m "not integration"`): **742 passed**, 17 deselected, 1 accepted third-party `openpyxl` warning (baseline before M5: 675 passed).
* Private integration suite (`-m integration`, run with `--tb=no`): **17 passed** (15 earlier + 2 new M5 tests).
* Frozen schema definitions: `test_schema_history.py` 36 passed (hashes and `.gitattributes` protection).
* Historical development snapshot compatibility: tested (`4.dev-m4d.2` snapshot built upon and verified together with the current one).

## 16. Production integrity
`abc_pipeline verify --all-snapshots`: CURRENT `52afa2fb49728ad2` OK (schema 3, 16 tables, content hashes verified) and the three older snapshots OK.
Byte-level comparison against the baseline recorded before M5 (path, SHA-256, size, last-write time): **87 files, 0 differences** (81 in `data`,
6 in `raw_data`). Real governance remains uninitialised. The previously tracked confidential CSVs are untouched; no Git history was rewritten.

## 17. Limitations
Every file is hashed every run and the current snapshot is fully validated every run; one discovery root; production is not reingested or migrated;
cm3 keeps NOMIS values `undocumented` for an explicit-`N/A` report (conservative; a possible later refinement); after a modification/removal the
event-level aggregates retain earlier content by design; the real-data tests cover one local event (six documents); the NOMIS missing-value paths and the full-header Instantel
CSV changes were validated on synthetic documents only (their behaviour on real documents with those features is unverified); governance must be initialised before development ingestion.

## 18. Git status
M5 R1: commit `433958c` on `m5-review`. The R2/R3 corrections and the approval record form the corrective commit that
follows it; see `M5_STATUS.md`.
