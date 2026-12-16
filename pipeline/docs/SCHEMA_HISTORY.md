# Schema history (Milestone 4B.1)

Each schema version has one frozen, machine-readable definition in `abc_pipeline/schema_history/`, sealed by
`HASHES.json`. Validation, hashing and migration dispatch on the snapshot's declared version.

| Id | Status | Tables | Provenance | Constraints |
|---|---|---|---|---|
| `1` | released (frozen) | 14 | reconstructed from the Parquet footers of production snapshot `12ab26313d9774e7` | tables, columns, types, nullability and hash-sort columns known; primary/foreign keys and value constraints **unknown, not enforced** |
| `2` | released (frozen) | 14 | reconstructed from snapshots `573b75b238528859`, `d083179d74e33b60` | as v1 |
| `3` | released (frozen) | 16 | generated from `abc_pipeline/schemas.py` at commit `3408572`; reproduces snapshot `52afa2fb49728ad2` | all known and enforced |
| `4.dev-m4b.1` | **development** | 23 | v3 tables unchanged + 7 governance tables (`governance/tables.py`) | all known and enforced |
| `4.dev-m4c.1` | development, **superseded** | 26 | first M4C review candidate (rule set cm1): `4.dev-m4b.1` + `measurement_characteristics`, `comparison_methods`, `comparisons`. Frozen and unchanged; never published to a persistent database; not read or written by `devstore` | all known and enforced |
| `4.dev-m4c.2` | development | 26 | `4.dev-m4b.1` unchanged + the three M4C tables with the corrected vocabulary (provisional associations, `derived_precision_bound`; introduced with rule set cm2, now computed with cm3 - table definitions unchanged; `measurement/tables.py`, see `MEASUREMENT_COMPARISON.md`) | all known and enforced |
| `4.dev-m4d.1` | development, **superseded** | 31 | first M4D review candidate (rule set id1): `4.dev-m4c.2` + 5 identity tables. Frozen and unchanged; refused by the development store (a shared reference was presented as an established recording) | all known and enforced |
| `4.dev-m4d.2` | development | 32 | `4.dev-m4c.2` unchanged + 6 identity tables (`recordings` = candidate groups, `recording_evidence_links`, `recording_deployment_associations`, `recording_deployment_effective`, `receiver_deployments`, `comparison_identity_applicability`; rule set id2) | all known and enforced |
| `4.dev-m4e.1` | development | 37 | `4.dev-m4d.2` unchanged + 2 evidence input tables (`predictions`, `prediction_pairings`, empty in production) + 3 derived tables (`eligibility_rule_sets`, `eligibility_results`, `eligibility_reasons`; rule set er1, fingerprint fp4; `eligibility/tables.py`, see `ELIGIBILITY.md`) | all known and enforced |
| `4.dev-m6.1` | development | 37 | `4.dev-m4e.1` with additive relaxations only: `event_id` nullable in `source_paths`, `ingestion_failures`, `field_assertions`, `measurement_characteristics`, `recording_evidence_links`, `predictions`; `evidence_role` adds `historical_register_transcription`; `deployment_measurements.metric` adds `max_component_ppv`. No table, column, type or key changes; comparison method set cm4 (`historical.py`) | all known and enforced |
| `4.dev-m6.2` | **development** (current) | 37 | `4.dev-m6.1` with: `eligibility_results` gains `evidence_currency` and `current_research_status` and ids `er2_` (rule set er2); `predictions.prediction_origin` adds `unidentified` | all known and enforced |

Reconstruction was verified: recomputing every table hash (th1) and snapshot id (sid1) from the reconstructed
definitions reproduces the stored values exactly. Differences recorded in the definitions: v1 `deployments.firmware_version`,
v1 `measurement_reconciliation.precision`; v1 `waveform_registry.deployment_id` NOT NULL; v1
`deployment_measurements.source_id` nullable; v2 `events` lacks the five time columns added in v3.

## Rules
* A frozen id can never be redefined (`freeze.write_definition` refuses; `HASHES.json` checked on load).
* Development ids match `\d+\.dev-[a-z0-9]+\.\d+`; production validation refuses them and refuses a directory carrying
  `DEVELOPMENT_DATABASE.json`.
* Old snapshots are never rewritten; `migrate()` (pure, on copies) upgrades data in memory for reading, reporting
  retired columns, added columns/tables and required columns left empty.

## Algorithms
* **th1** table hash: rows sorted by the string form of the hash-sort columns, each row `json.dumps(sort_keys=True,
  ensure_ascii=False, default=isoformat)`, SHA-256 over the lines.
* **sid1** snapshot id: `sha256("<version>|name:hash|...")[:16]`.
* **sid-dev1** (development): sid1 extended with `|governance:<cj1 manifest governance block>`.

## Development snapshot (`abc_pipeline/devstore.py`)
Governance manifest block: both log heads (log id, seq, byte length, record hash), state hash, policy hash, definition
hashes (am1, lc1, fp1). Tables: `governance_log_lines` (exact lines), `governance_state` (HEAD text, policy text,
definitions, disclosures), `review_decisions`, `decision_evidence`, `authority_events`, `decision_effects`,
`decision_dimension_states`. Deep validation re-verifies both chains from the stored lines and recomputes every parsed
and materialised table from those lines plus the snapshot's own evidence. Modes: historical inspection (`inspect`),
current rebuild (`rebuild`, locked consistent read), rollback (`rollback`, pinned; `unpin=True` to publish), governance
lag (`governance_lag`), last-resort governance export (`export_governance_bundle`).

## M7 R4 (`4.dev-m7.3`, proposed `6`)

`4.dev-m7.3` (frozen `schema_history/dev/4.dev-m7.3.json`, hash `eed070fd...b9e5eb`) and proposed schema `6`
(`v6.json`, hash `e82136cb...eb16d`) have the tables and columns of `4.dev-m7.2` / `5`; the only change is the
`eligibility_results.result_id` pattern `er5_[0-9a-f]{32}`. Rule set `er5`, comparison method set `cm5`. `4.dev-m7.2` and `5`
remain frozen and readable (rule set `er4`). Governed databases write only `6`; `4`/`5` are superseded candidates.
Parser versions raised: `instantel_pdf-5` (M7 D-1: check/cross marks before Sensor Check statuses are formatting; `M7_D1_CORRECTION.md`; `-4` addendum, `-3` first R4 delivery), `register_xlsx-3`, `blast_report_pdf-2`. The addendum
changed the text of method set `cm5` (hash `d60017ceb9daf162...`): finite, non-negative components on every derivation path,
repeated headers and unavailable Sensor Check slots. `cm5` was approved by the independent reviewer on 2026-12-15 (definition and hash unchanged by D-1); see `M7_R4_ADDENDUM_REPORT.md`.

## Commands
```
python -m abc_pipeline.schema_history.freeze check        # list frozen definitions and verify their hashes
python -m abc_pipeline verify --all-snapshots             # production: per-version validation (read-only)
python -m abc_pipeline governance status                  # read-only governance diagnosis
```
