# Dataset schema reference

Generated from `abc_pipeline/schemas.py` (`python -m abc_pipeline schema`). Do not edit by hand.

| Table | Populated from milestone | Grain | Primary key |
|---|---|---|---|
| `events` | 1 | 1 row per event folder | `event_id` |
| `source_registry` | 1 | 1 row per unique file content | `source_id` |
| `source_paths` | 1 | 1 row per (relative path, file content) | `relative_path, source_id` |
| `source_event_associations` | 1 | 1 row per (event, source) | `event_id, source_id` |
| `review_flags` | 1 | 1 row per (event, code, subject) | `flag_id` |
| `ingestion_failures` | 1 | 1 row per (event, path, stage) | `event_id, relative_path, stage` |
| `event_geometry` | 3 | 1 row per polygon vertex | `event_id, vertex_seq` |
| `instruments` | 2 | 1 row per physical instrument | `instrument_id` |
| `deployments` | 2 | 1 row per (event, instrument) | `deployment_id` |
| `deployment_measurements` | 2 | 1 row per (deployment, recording, origin, native channel, metric, source) | `deployment_id, recording_ref, origin, channel_native, metric, source_id` |
| `measurement_reconciliation` | 2 | 1 row per (deployment, recording, channel, metric, reported source) | `deployment_id, recording_ref, channel_native, metric, reported_source_id` |
| `waveform_registry` | 2 | 1 row per (event, distinct recording content) | `waveform_id` |
| `field_assertions` | 2 | 1 row per (entity, field, source, locator) | `assertion_id` |
| `engineering_assets` | 3 | 1 row per distinct asset content | `asset_id` |
| `engineering_asset_occurrences` | 3 | 1 row per (event, source, package part, occurrence position) | `occurrence_id` |
| `historical_measurements` | 5 | 1 row per workbook row | `source_id, sheet_name, source_row` |

## `events`

One row per physical blast event. event_id is the user-assigned folder name, verbatim (Unicode NFC). Descriptive attributes stay NULL until an extractor supplies them from a source document; conflicting source values are never merged here - see field_assertions. There is deliberately NO PPV column: the measured target belongs to deployments.

- **Grain:** 1 row per event folder
- **Primary key:** `event_id`
- **Populated from milestone:** 1
- **Source provenance:** event_id/raw_folder_status/ready_marker_present: folder discovery. Other columns: curated from field_assertions by deterministic reconciliation rules (Milestone 3+).

| Column | Type | Null | Unit | Constraints | Description |
|---|---|---|---|---|---|
| `event_id` | string | NO |  |  | Authoritative user-assigned identifier = event folder name |
| `event_id_origin` | string | NO |  | one of user_assigned_folder_name | How the identifier was obtained |
| `raw_folder_status` | string | NO |  | one of present, missing | Whether the folder was visible in the raw directory at the last scan |
| `ready_marker_present` | bool | NO |  |  | READY.txt (or configured marker) found in the folder |
| `review_status` | string | NO |  | one of unreviewed, in_review, reviewed | Manual review state |
| `first_run_id` | string | NO |  |  | run_id of the ingestion run that first created the row (stable afterwards) |
| `event_date` | date | yes |  |  | Blast date; NULL when no document states it or sources conflict |
| `detonation_time_local` | string | yes |  | regex `\d{2}:\d{2}(:\d{2})?` | Local detonation time (minute resolution); NULL unless detonation_time_status is corroborated_by_independent_instruments (all readings stay in field_assertions) |
| `zone` | string | yes |  |  | Operating zone as documented |
| `bank` | string | yes |  |  | Bank / lake label as documented (NOT unique across history) |
| `phase` | string | yes |  |  | Blast phase as documented |
| `blast_type` | string | yes |  |  | Blast type code as documented |
| `blast_purpose` | string | yes |  |  | e.g. production, as documented |
| `supervisor` | string | yes |  |  |  |
| `executor` | string | yes |  |  |  |
| `material_type` | string | yes |  |  | Material to extract as documented |
| `hole_count` | int32 | yes |  | >= 0 |  |
| `hole_diameter_in` | float64 | yes | in | >= 0 | Documented in inches by the source |
| `burden_m` | float64 | yes | m | >= 0 |  |
| `spacing_m` | float64 | yes | m | >= 0 |  |
| `avg_depth_m` | float64 | yes | m | >= 0 |  |
| `stemming_m` | float64 | yes | m | >= 0 |  |
| `rock_density_t_m3` | float64 | yes | t/m3 | >= 0 |  |
| `volume_m3` | float64 | yes | m3 | >= 0 |  |
| `reported_powder_factor` | float64 | yes |  | >= 0 | F/C exactly as reported; definition/units unresolved |
| `initiation_system` | string | yes |  |  |  |
| `weather_temp_c` | float64 | yes | degC |  |  |
| `weather_wind_speed_kmh` | float64 | yes | km/h | >= 0 |  |
| `weather_wind_direction` | string | yes |  |  |  |
| `weather_humidity_pct` | float64 | yes | % | >= 0; <= 100 |  |
| `weather_precipitation_pct` | float64 | yes | % | >= 0; <= 100 |  |
| `weather_pressure_hpa` | float64 | yes | hPa | >= 0 |  |
| `weather_condition` | string | yes |  |  |  |
| `event_date_basis` | string | yes |  |  | How event_date was established: the sources and document types that state the same calendar date |
| `detonation_time_basis` | string | yes |  |  | Evidence summary: instrument originals (per distinct instrument) vs transcribed times (not counted as independent), the candidate minute and any dissent; NULL when no clock time is documented |
| `detonation_time_status` | string | yes |  | one of corroborated_by_independent_instruments, provisional_disputed, provisional_uncorroborated | detonation_time_local is set ONLY for corroborated_by_independent_instruments (>= 2 distinct instrument clocks agree to the minute and none disagrees); provisional_* leave it NULL. Verifying the authoritative source is Milestone 4 work |
| `event_time_zone` | string | yes |  |  | Time zone ONLY when a source documents it; clock readings in field_assertions are naive local readings |
| `event_time_utc` | timestamp | yes |  |  | UTC instant; NULL unless a documented time zone allows converting a corroborated local time |

## `source_registry`

One row per distinct file content, identified by its SHA-256. Identity is independent of file name, path and event, so it is stable under renames and identical files shared by several events.

- **Grain:** 1 row per unique file content
- **Primary key:** `source_id`
- **Populated from milestone:** 1
- **Source provenance:** File discovery and checksum (read-only).

| Column | Type | Null | Unit | Constraints | Description |
|---|---|---|---|---|---|
| `source_id` | string | NO |  | regex `[0-9a-f]{64}` | SHA-256 hex digest of the file bytes |
| `size_bytes` | int64 | NO | bytes | >= 0 |  |
| `file_extension` | string | yes |  |  | Lower-case extension including the dot |
| `first_file_name` | string | NO |  |  | File name when first seen (informational; may be renamed later) |
| `doc_type` | string | yes |  |  | Content-based document class (classify.py); NULL until first processed |
| `parse_status` | string | NO |  | one of registered, parsed, parse_failed, registered_only | registered = not processed yet; parsed = extractor ran; registered_only = recognised/unknown type without extractor; parse_failed = extractor error (retried every run) |
| `parser_version` | string | yes |  |  | Extractor name+version that processed the file (NULL if none) |
| `first_run_id` | string | NO |  |  | run_id of the ingestion run that first created the row (stable afterwards) |
| `first_seen_utc` | timestamp | NO |  |  | Time of first registration (carried over, never rewritten) |

## `source_paths`

Every path (relative to the raw root, POSIX separators, NFC) at which a source was observed. Keeps history: a changed file keeps its old row as 'superseded'; a vanished file is marked 'missing' and is never deleted.

- **Grain:** 1 row per (relative path, file content)
- **Primary key:** `relative_path, source_id`
- **Populated from milestone:** 1
- **Source provenance:** File discovery.
- **Foreign key:** `source_id` -> `source_registry(source_id)`
- **Foreign key:** `event_id` -> `events(event_id)`

| Column | Type | Null | Unit | Constraints | Description |
|---|---|---|---|---|---|
| `relative_path` | string | NO |  |  | Path relative to the configured raw root |
| `source_id` | string | NO |  |  |  |
| `event_id` | string | NO |  |  | Event folder the path lives in |
| `file_name` | string | NO |  |  |  |
| `path_status` | string | NO |  | one of present, missing, superseded |  |
| `first_run_id` | string | NO |  |  | run_id of the ingestion run that first created the row (stable afterwards) |

## `source_event_associations`

Links sources to events. A user-assigned association (file lives in the event folder) is distinguished from an independently corroborated one (a document's own content names the event / matches its date and instrument). The same source may be associated with several events.

- **Grain:** 1 row per (event, source)
- **Primary key:** `event_id, source_id`
- **Populated from milestone:** 1
- **Source provenance:** association_basis: folder discovery. corroboration_*: extractors/reconciliation (Milestone 2+).
- **Foreign key:** `event_id` -> `events(event_id)`
- **Foreign key:** `source_id` -> `source_registry(source_id)`

| Column | Type | Null | Unit | Constraints | Description |
|---|---|---|---|---|---|
| `event_id` | string | NO |  |  |  |
| `source_id` | string | NO |  |  |  |
| `association_basis` | string | NO |  | one of user_assigned_folder |  |
| `corroboration_status` | string | NO |  | one of not_assessed, corroborated, uncorroborated, conflicting |  |
| `corroboration_evidence` | string | yes |  |  | Which document content supports or contradicts the association |
| `first_run_id` | string | NO |  |  | run_id of the ingestion run that first created the row (stable afterwards) |

## `review_flags`

Data-quality and manual-review flags. Flags never modify data. Auto-detected flags are cleared automatically when the condition disappears; manual resolutions are preserved.

- **Grain:** 1 row per (event, code, subject)
- **Primary key:** `flag_id`
- **Populated from milestone:** 1
- **Source provenance:** Deterministic detectors over the dataset (flags.py).
- **Foreign key:** `event_id` -> `events(event_id)`

| Column | Type | Null | Unit | Constraints | Description |
|---|---|---|---|---|---|
| `flag_id` | string | NO |  |  | SHA-1 of event_id|code|subject (stable) |
| `event_id` | string | yes |  |  |  |
| `severity` | string | NO |  | one of info, warning, error |  |
| `code` | string | NO |  |  |  |
| `subject` | string | NO |  |  | What the flag is about (source_id, path, ...) |
| `message` | string | NO |  |  |  |
| `status` | string | NO |  | one of open, auto_cleared, resolved_manual |  |
| `first_run_id` | string | NO |  |  | run_id of the ingestion run that first created the row (stable afterwards) |
| `cleared_run_id` | string | yes |  |  |  |
| `resolution_note` | string | yes |  |  |  |

## `ingestion_failures`

Files/folders that could not be ingested yet (partial sync, cloud placeholder, truncated file, read error, awaiting READY marker, parser failure). They are retried on every run and marked 'resolved' once they succeed. Repeated failures do not change the row (attempt counts live in logs/runs.jsonl).

- **Grain:** 1 row per (event, path, stage)
- **Primary key:** `event_id, relative_path, stage`
- **Populated from milestone:** 1
- **Source provenance:** Discovery / integrity probes (Milestone 1); parsers (Milestone 2+).
- **Foreign key:** `event_id` -> `events(event_id)`

| Column | Type | Null | Unit | Constraints | Description |
|---|---|---|---|---|---|
| `event_id` | string | NO |  |  |  |
| `relative_path` | string | NO |  |  | File path, or the event folder name for folder-level deferrals |
| `stage` | string | NO |  | one of discovery, integrity, read, parse |  |
| `code` | string | NO |  |  | Machine-readable reason, e.g. CLOUD_PLACEHOLDER |
| `detail` | string | NO |  |  |  |
| `status` | string | NO |  | one of open, resolved |  |
| `first_run_id` | string | NO |  |  | run_id of the ingestion run that first created the row (stable afterwards) |
| `resolved_run_id` | string | yes |  |  |  |

## `event_geometry`

Documented blast-area vertices (decimal degrees).

- **Grain:** 1 row per polygon vertex
- **Primary key:** `event_id, vertex_seq`
- **Populated from milestone:** 3
- **Source provenance:** Word/PDF/Excel document with locator in field_assertions.
- **Foreign key:** `event_id` -> `events(event_id)`
- **Foreign key:** `source_id` -> `source_registry(source_id)`

| Column | Type | Null | Unit | Constraints | Description |
|---|---|---|---|---|---|
| `event_id` | string | NO |  |  |  |
| `vertex_seq` | int32 | NO |  | >= 1 |  |
| `latitude_deg` | float64 | NO | deg | >= -90; <= 90 |  |
| `longitude_deg` | float64 | NO | deg | >= -180; <= 180 |  |
| `source_id` | string | NO |  |  |  |
| `locator` | string | yes |  |  |  |

## `instruments`

Physical instrument identity only. Calibration, firmware and settings are deployment-specific and live in deployments so history is never overwritten.

- **Grain:** 1 row per physical instrument
- **Primary key:** `instrument_id`
- **Populated from milestone:** 2
- **Source provenance:** Instrument reports / CSV headers.

| Column | Type | Null | Unit | Constraints | Description |
|---|---|---|---|---|---|
| `instrument_id` | string | NO |  |  | '<vendor>:<serial>' |
| `vendor` | string | NO |  |  |  |
| `model` | string | yes |  |  |  |
| `serial_number` | string | NO |  |  |  |

## `deployments`

One instrument at one event (event-receiver deployment). The primary measured target - maximum component PPV - belongs here, kept separately for the instrument-reported and the waveform-derived origin. It is filled only when the deployment has exactly one identified recording; otherwise per-recording values live in deployment_measurements. An event-level maximum is a derived descriptive statistic computed on demand, never stored as the target. Two recordings of the same instrument in one event are treated as ONE deployment and flagged (MULTIPLE_RECORDINGS_PER_DEPLOYMENT) so a user can check they are not distinct deployments.

- **Grain:** 1 row per (event, instrument)
- **Primary key:** `deployment_id`
- **Populated from milestone:** 2
- **Source provenance:** Instrument reports / CSV headers. Conflicting values between sources are kept in field_assertions and flagged; precedence: full-header CSV, then instrument PDF.
- **Foreign key:** `event_id` -> `events(event_id)`
- **Foreign key:** `instrument_id` -> `instruments(instrument_id)`

| Column | Type | Null | Unit | Constraints | Description |
|---|---|---|---|---|---|
| `deployment_id` | string | NO |  |  | '<event_id>__<instrument_id>' |
| `event_id` | string | NO |  |  |  |
| `instrument_id` | string | NO |  |  |  |
| `component_scheme` | string | yes |  |  | Native geophone channel names, e.g. Tran|Vert|Long; no cross-vendor mapping |
| `sensor_latitude_deg` | float64 | yes | deg | >= -90; <= 90 | From documents implemented in later milestones |
| `sensor_longitude_deg` | float64 | yes | deg | >= -180; <= 180 |  |
| `distance_to_blast_m` | float64 | yes | m | >= 0 | Only verified distances; instrument values such as '0.0 f' are NOT stored here |
| `distance_basis` | string | yes |  | one of manual_report, computed_from_polygon, instrument_gps |  |
| `instrument_version_text` | string | yes |  |  | Instrument model/version text exactly as documented (not split into model/firmware without evidence) |
| `calibration_date` | date | yes |  |  | Deployment-specific; never overwritten by later documents |
| `sample_rate_hz` | float64 | yes | Hz | >= 0 |  |
| `pretrigger_s` | float64 | yes | s | >= 0 |  |
| `record_time_s` | float64 | yes | s | >= 0 |  |
| `trigger_source` | string | yes |  |  |  |
| `trigger_level_geo_in_s` | float64 | yes | in/s | >= 0 |  |
| `trigger_level_mic_psi` | float64 | yes | psi | >= 0 |  |
| `recording_count` | int32 | NO |  | >= 0 | Distinct recordings (instrument events) identified for this deployment |
| `max_component_ppv_reported_in_s` | float64 | yes | in/s | >= 0 | Maximum over the native geophone components of the instrument-reported PPV. NOT the vector sum. |
| `max_component_ppv_reported_channel` | string | yes |  |  |  |
| `max_component_ppv_waveform_in_s` | float64 | yes | in/s | >= 0 | Maximum over components of max |sample|, computed from the stored raw samples. NOT the vector sum. |
| `max_component_ppv_waveform_channel` | string | yes |  |  |  |
| `ppv_difference_in_s` | float64 | yes | in/s |  | reported minus waveform-derived |
| `ppv_precision_in_s` | float64 | yes | in/s | >= 0 | Applicable tolerance (see measurement_reconciliation) |
| `ppv_validation_status` | string | yes |  | one of match_within_precision, mismatch, reported_only, waveform_only, not_available |  |
| `has_waveform` | bool | NO |  |  |  |

## `deployment_measurements`

Instrument-reported and independently waveform-derived measurements per recording and native channel. The two origins are stored separately. channel_native 'VectorSum' denotes the per-sample vector magnitude sqrt(sum of squared velocity components), which is NOT the maximum component PPV and whose peak need not coincide with any component peak.

- **Grain:** 1 row per (deployment, recording, origin, native channel, metric, source)
- **Primary key:** `deployment_id, recording_ref, origin, channel_native, metric, source_id`
- **Populated from milestone:** 2
- **Source provenance:** Instrument report/CSV header (origin=instrument_reported) or computed from the stored samples (origin=waveform_derived; source_id = the waveform file).
- **Foreign key:** `deployment_id` -> `deployments(deployment_id)`
- **Foreign key:** `source_id` -> `source_registry(source_id)`
- **Foreign key:** `waveform_id` -> `waveform_registry(waveform_id)`

| Column | Type | Null | Unit | Constraints | Description |
|---|---|---|---|---|---|
| `deployment_id` | string | NO |  |  |  |
| `recording_ref` | string | NO |  |  | Instrument event-file stem; '-' when the recording is not identified |
| `origin` | string | NO |  | one of instrument_reported, waveform_derived |  |
| `channel_native` | string | NO |  |  | Native name (Tran, Vert, Long, MicL, VectorSum); no cross-vendor mapping |
| `metric` | string | NO |  | one of ppv, zero_crossing_frequency, time_of_peak, peak_acceleration, peak_displacement, vector_sum, peak_pressure, dominant_frequency, reported_frequency, peak_sound_level |  |
| `source_id` | string | NO |  |  |  |
| `waveform_id` | string | yes |  |  | Set for waveform-derived rows |
| `value` | float64 | NO |  |  | As documented / computed, in the unit below |
| `unit` | string | NO |  |  | Original unit: in/s, Hz, sec, g, in, psi |
| `value_standardized` | float64 | yes |  |  |  |
| `unit_standardized` | string | yes |  |  | Project standard: in/s, Hz, s, m, psi |
| `conversion_note` | string | yes |  |  | Documents every unit conversion; 'none (identity)' when no numeric change |
| `sample_index` | int64 | yes |  | >= 0 | Waveform-derived peaks: 0-based index of the peak sample (first occurrence) |
| `locator` | string | yes |  |  |  |

## `measurement_reconciliation`

Comparison of each instrument-reported value with the independently waveform-derived value, with the applicable tolerance and its justification. Differences are reported, never forced to agree. Only metrics that can be computed from raw samples are reconciled.

- **Grain:** 1 row per (deployment, recording, channel, metric, reported source)
- **Primary key:** `deployment_id, recording_ref, channel_native, metric, reported_source_id`
- **Populated from milestone:** 2
- **Source provenance:** Computed by reconcile.py from deployment_measurements rows of both origins.
- **Foreign key:** `deployment_id` -> `deployments(deployment_id)`
- **Foreign key:** `reported_source_id` -> `source_registry(source_id)`
- **Foreign key:** `waveform_id` -> `waveform_registry(waveform_id)`

| Column | Type | Null | Unit | Constraints | Description |
|---|---|---|---|---|---|
| `deployment_id` | string | NO |  |  |  |
| `recording_ref` | string | NO |  |  |  |
| `channel_native` | string | NO |  |  |  |
| `metric` | string | NO |  |  |  |
| `reported_source_id` | string | NO |  |  |  |
| `waveform_id` | string | yes |  |  |  |
| `reported_value` | float64 | yes |  |  |  |
| `waveform_value` | float64 | yes |  |  |  |
| `difference` | float64 | yes |  |  | reported - waveform |
| `tolerance` | float64 | yes |  | >= 0 | Applicable measurement precision (same unit as the values) |
| `tolerance_basis` | string | yes |  |  | Justification: printed decimals of both renderings |
| `unit` | string | NO |  |  |  |
| `status` | string | NO |  | one of match_within_precision, mismatch, reported_only, waveform_only |  |

## `waveform_registry`

One row per recording per event, identified by numerical content within the event so that a full-header export and a stripped copy of the same recording are one waveform with several source files. Acquisition metadata is stored only when documented or independently corroborated; nothing is assumed. The content fingerprint never merges recordings across events (waveform_id starts with the event_id). Samples are stored raw in Parquet.

- **Grain:** 1 row per (event, distinct recording content)
- **Primary key:** `waveform_id`
- **Populated from milestone:** 2
- **Source provenance:** Waveform CSV; metadata from the CSV header or from a corroborating instrument report.
- **Foreign key:** `deployment_id` -> `deployments(deployment_id)`
- **Foreign key:** `event_id` -> `events(event_id)`
- **Foreign key:** `source_id` -> `source_registry(source_id)`

| Column | Type | Null | Unit | Constraints | Description |
|---|---|---|---|---|---|
| `waveform_id` | string | NO |  |  | '<event_id>__<first 16 hex of fingerprint>': stable under renames and added documents |
| `event_id` | string | NO |  |  |  |
| `deployment_id` | string | yes |  |  | NULL while the recording is not linked to a deployment |
| `deployment_link_status` | string | NO |  | one of documented_in_file, corroborated_by_report, unresolved |  |
| `deployment_link_evidence` | string | yes |  |  |  |
| `source_id` | string | NO |  |  | Canonical file (full-header preferred) |
| `duplicate_source_ids` | string | yes |  |  | Other files with identical numerical content in this event (pipe-separated) |
| `format_variant` | string | NO |  | one of instantel_full_header, instantel_stripped |  |
| `recording_ref` | string | yes |  |  | Instrument event-file stem when documented |
| `n_samples` | int64 | NO |  | >= 0 |  |
| `sample_rate_hz` | float64 | yes | Hz | >= 0 |  |
| `pretrigger_s` | float64 | yes | s | >= 0 |  |
| `record_time_s` | float64 | yes | s | >= 0 |  |
| `sample_count_convention` | string | yes |  | one of pretrigger_plus_record_time | Vendor-specific rule relating n_samples to rate, pre-trigger and record time |
| `expected_n_samples` | int64 | yes |  | >= 0 |  |
| `trigger_sample_index` | int64 | yes |  | >= 0 | 0-based index of t=0 (trigger); NULL when not established |
| `time_reference_status` | string | NO |  | one of documented_convention, not_established |  |
| `channel_names` | string | NO |  |  | Pipe-separated native column names in file order |
| `channel_units` | string | yes |  |  | Pipe-separated unit per channel; empty entries where not established |
| `units_original` | string | yes |  |  | Units text exactly as in the file header, if any |
| `acquisition_metadata_source` | string | yes |  | one of csv_header, instrument_report |  |
| `content_fingerprint` | string | NO |  |  | SHA-256 of the canonical numerical samples (see waveforms.py) |
| `waveform_path` | string | NO |  |  | Raw-sample Parquet file relative to the output directory |

## `field_assertions`

Auditable atomic facts asserted by a specific source location. Conflicting assertions are all kept; curated tables are derived from them by deterministic rules.

- **Grain:** 1 row per (entity, field, source, locator)
- **Primary key:** `assertion_id`
- **Populated from milestone:** 2
- **Source provenance:** Extractors.
- **Foreign key:** `source_id` -> `source_registry(source_id)`
- **Foreign key:** `event_id` -> `events(event_id)`

| Column | Type | Null | Unit | Constraints | Description |
|---|---|---|---|---|---|
| `assertion_id` | string | NO |  |  | SHA-1 of entity|field|source_id|locator |
| `event_id` | string | NO |  |  |  |
| `entity_type` | string | NO |  | one of event, deployment, waveform, source |  |
| `entity_id` | string | NO |  |  |  |
| `field_name` | string | NO |  |  |  |
| `value_original` | string | yes |  |  | Exactly as written in the source |
| `value_normalized` | string | yes |  |  |  |
| `unit_original` | string | yes |  |  |  |
| `unit_standard` | string | yes |  |  |  |
| `source_id` | string | NO |  |  |  |
| `locator` | string | NO |  |  | e.g. xlsx:'reporte fotos'!H12, pdf:p1, csv:header:EventTime |
| `parser_version` | string | NO |  |  |  |
| `extracted_run_id` | string | NO |  |  |  |

## `engineering_assets`

Physical engineering asset identity: one row per distinct file content (an image embedded in a workbook/document, or a native engineering project file), identified by the SHA-256 of its exact bytes. The original bytes are stored unmodified in content-addressed storage (assets/). Identical content is stored once; every event / source / worksheet / occurrence that uses it is a row in engineering_asset_occurrences, so identical content never merges events.

- **Grain:** 1 row per distinct asset content
- **Primary key:** `asset_id`
- **Populated from milestone:** 3
- **Source provenance:** Bytes extracted unchanged from the original document package (checksum verified against the package entry); storage path relative to the output directory.

| Column | Type | Null | Unit | Constraints | Description |
|---|---|---|---|---|---|
| `asset_id` | string | NO |  | regex `[0-9a-f]{64}` | SHA-256 hex digest of the asset bytes |
| `asset_kind` | string | NO |  | one of embedded_image, native_engineering_file |  |
| `media_type` | string | NO |  |  | From magic bytes, e.g. image/png; application/octet-stream if unknown |
| `size_bytes` | int64 | NO | bytes | >= 1 |  |
| `width_px` | int32 | yes |  | >= 1 | Image header only; no decoding or resampling |
| `height_px` | int32 | yes |  | >= 1 |  |
| `storage_path` | string | NO |  |  | Asset file relative to the output directory (assets/<aa>/<sha256>.<ext>) |
| `first_run_id` | string | NO |  |  | run_id of the ingestion run that first created the row (stable afterwards) |

## `engineering_asset_occurrences`

Every place an asset occurs: event, source document, worksheet/part and position. Several occurrences may share one physical asset (e.g. a logo repeated on two worksheets, or the same image in two events). Classification is evidence-based: 'unclassified' unless an explicit label, object name or alt text supports a category; the evidence is stored. Workbook/document modification metadata is NOT stored here and is never treated as engineering revision information (see field_assertions office.* fields); template_revision_label is filled only from an explicit revision label in the source; documentation_stage only when the source explicitly says planned or as-performed.

- **Grain:** 1 row per (event, source, package part, occurrence position)
- **Primary key:** `occurrence_id`
- **Populated from milestone:** 3
- **Source provenance:** Extractors for xlsx / docx / native engineering files; occurrences rebuilt each run from the extraction cache.
- **Foreign key:** `asset_id` -> `engineering_assets(asset_id)`
- **Foreign key:** `event_id` -> `events(event_id)`
- **Foreign key:** `source_id` -> `source_registry(source_id)`

| Column | Type | Null | Unit | Constraints | Description |
|---|---|---|---|---|---|
| `occurrence_id` | string | NO |  |  | SHA-1 of event_id|source_id|container|package_part|position (stable) |
| `asset_id` | string | NO |  |  |  |
| `event_id` | string | NO |  |  |  |
| `source_id` | string | NO |  |  |  |
| `container_kind` | string | NO |  | one of xlsx_worksheet, docx_body, docx_header, docx_footer, source_file |  |
| `container_name` | string | yes |  |  | Worksheet name, or document part |
| `worksheet_index` | int32 | yes |  | >= 1 | 1-based worksheet order in the workbook |
| `package_part` | string | yes |  |  | Entry path inside the document package, e.g. xl/media/image6.png |
| `anchor` | string | yes |  |  | Cell range (A1 notation) for worksheet images; paragraph/table position for documents |
| `object_name` | string | yes |  |  | Drawing object name as stored in the document (often generic, e.g. 'Imagen 4') |
| `alt_text` | string | yes |  |  |  |
| `context_labels` | string | yes |  |  | Nearby heading/label texts used as classification evidence (pipe-separated) |
| `classification` | string | NO |  | one of engineering_template, geographic_documentation, photograph, instrument_screenshot, company_logo, other, unclassified |  |
| `classification_basis` | string | NO |  |  | Evidence for the category, or why it is unclassified |
| `documentation_stage` | string | yes |  | one of planned, as_performed | Only when the source explicitly identifies it; NULL = not identified |
| `template_revision_label` | string | yes |  |  | Explicit engineering revision label in the source; NULL = none documented |
| `first_run_id` | string | NO |  |  | run_id of the ingestion run that first created the row (stable afterwards) |

## `historical_measurements`

Rows of the historical vibration workbook, kept apart from events. They are NOT verified events: bank labels are not unique and units are mostly unconfirmed. Association with an event_id must be verified explicitly.

- **Grain:** 1 row per workbook row
- **Primary key:** `source_id, sheet_name, source_row`
- **Populated from milestone:** 5
- **Source provenance:** Historical workbook (workbook identity, sheet, row preserved).
- **Foreign key:** `source_id` -> `source_registry(source_id)`
- **Foreign key:** `verified_event_id` -> `events(event_id)`

| Column | Type | Null | Unit | Constraints | Description |
|---|---|---|---|---|---|
| `source_id` | string | NO |  |  |  |
| `sheet_name` | string | NO |  |  |  |
| `source_row` | int32 | NO |  | >= 1 |  |
| `date_original` | string | yes |  |  |  |
| `measurement_date` | date | yes |  |  |  |
| `detonation_time_original` | string | yes |  |  |  |
| `bank_label` | string | yes |  |  | Not unique |
| `blast_type` | string | yes |  |  |  |
| `hole_count` | int32 | yes |  | >= 0 |  |
| `burden_m` | float64 | yes | m |  |  |
| `spacing_m` | float64 | yes | m |  |  |
| `displacement_direction` | string | yes |  |  |  |
| `volume_m3` | float64 | yes | m3 |  |  |
| `vibration_reported_value` | float64 | yes |  |  | Original number, unscaled |
| `vibration_unit_original` | string | yes |  |  | NULL when the workbook does not document a unit |
| `vibration_unit_status` | string | NO |  | one of documented, unconfirmed | 'unconfirmed' rows are excluded from analyses needing standardised velocity |
| `ppv_standardized_in_s` | float64 | yes | in/s |  | Set only when the unit is documented; otherwise NULL |
| `frequency_hz` | float64 | yes | Hz |  |  |
| `frequency_qualifier` | string | yes |  | one of =, >, < |  |
| `axis_native` | string | yes |  |  |  |
| `sound_level_db` | float64 | yes | dB |  |  |
| `reported_powder_factor` | float64 | yes |  |  |  |
| `dyno_prediction_reported` | float64 | yes |  |  |  |
| `source_sd_reported` | float64 | yes |  |  |  |
| `weather_json` | string | yes |  |  |  |
| `original_values_json` | string | yes |  |  | Complete original row as read |
| `quality_flags` | string | yes |  |  |  |
| `association_status` | string | NO |  | one of unverified, verified |  |
| `verified_event_id` | string | yes |  |  | Set only after explicit verification |
