# Milestone completion reports (Milestone 3 and closeout)

Earlier milestone reports (M1, M2) were delivered as conversation text only; they are not available as files.

## Milestone 3 completion report (summary of what was delivered)

* **Extractors:** NOMIS PDF, engineering blast-report PDF, event workbook (all worksheets), Word document,
  native engineering files (DWG/DXF/KML/KMZ/SHP preserved, not interpreted). See `DOCUMENT_EXTRACTORS.md`.
* **Engineering asset preservation:** original bytes stored once, content-addressed
  (`assets/<sha256[:2]>/<sha256>.<ext>`); physical identity (`engineering_assets`) separate from
  occurrences (`engineering_asset_occurrences`); view `engineering_templates`. See `ENGINEERING_ASSETS.md`.
* **Event curation:** an `events` column is filled only when all sources agree; conflicts stay NULL and are
  flagged. Report values never overwrite instrument measurements.
* **Flags:** component-label mismatch, microphone-frequency discrepancy (sensor-check hypothesis
  unverified), unverified reported distance, placeholder geography, field/date/time conflicts, asset flags,
  `DEPLOYMENT_SETUP_CONFLICT`.
* **Milestone 2 corrections:** specific peak-tie tests; waveform identity vs recording identity; deployment
  identity safeguard; timestamp provenance; OneDrive profiles; test-count correction.
* **Validation:** all six documents of the validation event parsed; second-worksheet images stored
  byte-for-byte; repeat runs publish nothing; originals unchanged.

## Closeout report (after independent review)

1. **Database migration.** The project database was at snapshot `573b75b238528859`, schema 2 (three
   snapshots). Migration was tested twice on isolated copies (earlier code and final code). All previous
   source identities, source paths, instruments, deployments, 34 reported/derived measurements, the waveform
   association (same waveform id, same Parquet path, same link status), reconciliation rows, 66 field
   assertions and all `first_run_id` / `extracted_run_id` values were preserved; the 7 prior flags were kept
   (the 5 about not-yet-implemented extractors / a resolved mismatch were auto-cleared with history, not
   deleted). Legitimate changes: parse status/parser version of the newly extractable documents, curated
   `events` columns, association corroboration, three tie-aware tolerance descriptions.
2. **Final project database snapshot:** `52afa2fb49728ad2`, schema version 3, previous snapshot
   `573b75b238528859`, published by the normal atomic mechanism; the old snapshots are byte-identical;
   repeat ingestion publishes nothing. Scratch-test snapshots are separate and not part of the project database.
3. **Access examples** were executed (not only compiled) against that database: events, deployments,
   reported and waveform-derived measurements, waveform metadata and samples, engineering assets, template
   occurrences, source assertions, open flags, quality dimensions; all 9 asset files (size and SHA-256) and the
   waveform file were verified. Executing the Python example exposed and fixed a `NameError` the earlier syntax
   check had missed.
4. **Timestamp methodology.** Original instrument timestamps and transcribed times are distinguished; only
   distinct instruments count as independent; a disputed time stays provisional
   (`events.detonation_time_status`); the calendar date is kept; no time zone is assigned; minute-grouping
   limits are documented and tested. See `TIME.md`.
5. **Tests:** at closeout 154 collected/passed (147 synthetic + 7 real-data); after the integrity corrections
   186 collected/passed (179 synthetic + 7 real-data; real-data tests skip automatically when raw data are absent).
6. **Post-review integrity corrections:** `store.load_current` no longer turns a missing table into an empty
   one; `store.publish` validates the current and any reused snapshot before reporting "unchanged"/reusing it and
   validates new snapshots before updating `CURRENT.json`; `query.connect` uses the same validator; new `verify`
   command; 32 synthetic corruption/migration tests; all existing snapshots verified (see `SNAPSHOT_INTEGRITY.md`).
7. **Limitations:** see `MILESTONE4_PROPOSAL.md`, `TIME.md`, `ENGINEERING_ASSETS.md`,
   `RESEARCH_ELIGIBILITY.md`.
