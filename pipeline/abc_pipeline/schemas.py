"""Dataset schemas: the single source of truth for table structure.

Each table declares its purpose, grain, primary key, foreign keys and typed
columns (with units, nullability and allowed values). The same definitions drive
Parquet writing, validation and the generated docs/SCHEMA.md.

Milestone status is recorded per table in ``TableSchema.milestone`` - the table
is *populated* from that milestone on; all tables exist (possibly empty) from the
first published snapshot so that DuckDB views and joins already work.

Units convention: column names carry the unit suffix of the project's standard
units (in/s, Hz, s, m, psi, decimal degrees). Original units are preserved in
``field_assertions`` and ``*_original`` columns; nothing is converted silently.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Any

import pyarrow as pa

DTYPES = {
    "string": pa.string(),
    "int32": pa.int32(),
    "int64": pa.int64(),
    "float64": pa.float64(),
    "bool": pa.bool_(),
    "date": pa.date32(),
    "timestamp": pa.timestamp("us", tz="UTC"),
}


@dataclass(frozen=True)
class Column:
    name: str
    dtype: str
    nullable: bool = True
    unit: str | None = None
    description: str = ""
    allowed: tuple[str, ...] | None = None
    pattern: str | None = None  # regex the (string) value must fully match
    min: float | None = None
    max: float | None = None


@dataclass(frozen=True)
class ForeignKey:
    columns: tuple[str, ...]
    ref_table: str
    ref_columns: tuple[str, ...]


@dataclass(frozen=True)
class TableSchema:
    name: str
    purpose: str
    grain: str
    primary_key: tuple[str, ...]
    columns: tuple[Column, ...]
    foreign_keys: tuple[ForeignKey, ...] = ()
    milestone: int = 1
    provenance: str = ""

    def column(self, name: str) -> Column:
        for col in self.columns:
            if col.name == name:
                return col
        raise KeyError(name)

    @property
    def column_names(self) -> tuple[str, ...]:
        return tuple(c.name for c in self.columns)

    def arrow_schema(self) -> pa.Schema:
        return pa.schema(
            [pa.field(c.name, DTYPES[c.dtype], nullable=c.nullable) for c in self.columns]
        )


def C(name, dtype, nullable=True, unit=None, desc="", allowed=None, pattern=None, min=None, max=None):
    return Column(name, dtype, nullable, unit, desc, allowed, pattern, min, max)


def NN(name, dtype, **kw):
    return C(name, dtype, nullable=False, **kw)


RUN = "run_id of the ingestion run that first created the row (stable afterwards)"
SEVERITY = ("info", "warning", "error")

_TABLES: list[TableSchema] = []


def _t(table: TableSchema) -> TableSchema:
    _TABLES.append(table)
    return table


# --------------------------------------------------------------------------- #
# Source provenance (populated in Milestone 1)
# --------------------------------------------------------------------------- #
EVENTS = _t(TableSchema(
    name="events",
    purpose="One row per physical blast event. event_id is the user-assigned folder name, verbatim "
            "(Unicode NFC). Descriptive attributes stay NULL until an extractor supplies them from a "
            "source document; conflicting source values are never merged here - see field_assertions. "
            "There is deliberately NO PPV column: the measured target belongs to deployments.",
    grain="1 row per event folder",
    primary_key=("event_id",),
    milestone=1,
    provenance="event_id/raw_folder_status/ready_marker_present: folder discovery. Other columns: "
               "curated from field_assertions by deterministic reconciliation rules (Milestone 3+).",
    columns=(
        NN("event_id", "string", desc="Authoritative user-assigned identifier = event folder name"),
        NN("event_id_origin", "string", allowed=("user_assigned_folder_name",),
           desc="How the identifier was obtained"),
        NN("raw_folder_status", "string", allowed=("present", "missing"),
           desc="Whether the folder was visible in the raw directory at the last scan"),
        NN("ready_marker_present", "bool", desc="READY.txt (or configured marker) found in the folder"),
        NN("review_status", "string", allowed=("unreviewed", "in_review", "reviewed"),
           desc="Manual review state"),
        NN("first_run_id", "string", desc=RUN),
        C("event_date", "date", desc="Blast date; NULL when no document states it or sources conflict"),
        C("detonation_time_local", "string", pattern=r"\d{2}:\d{2}(:\d{2})?",
          desc="Local detonation time (minute resolution); NULL unless detonation_time_status is corroborated_by_independent_instruments (all readings stay in field_assertions)"),
        C("zone", "string", desc="Operating zone as documented"),
        C("bank", "string", desc="Bank / lake label as documented (NOT unique across history)"),
        C("phase", "string", desc="Blast phase as documented"),
        C("blast_type", "string", desc="Blast type code as documented"),
        C("blast_purpose", "string", desc="e.g. production, as documented"),
        C("supervisor", "string"),
        C("executor", "string"),
        C("material_type", "string", desc="Material to extract as documented"),
        C("hole_count", "int32", min=0),
        C("hole_diameter_in", "float64", unit="in", min=0, desc="Documented in inches by the source"),
        C("burden_m", "float64", unit="m", min=0),
        C("spacing_m", "float64", unit="m", min=0),
        C("avg_depth_m", "float64", unit="m", min=0),
        C("stemming_m", "float64", unit="m", min=0),
        C("rock_density_t_m3", "float64", unit="t/m3", min=0),
        C("volume_m3", "float64", unit="m3", min=0),
        C("reported_powder_factor", "float64", min=0,
          desc="F/C exactly as reported; definition/units unresolved"),
        C("initiation_system", "string"),
        C("weather_temp_c", "float64", unit="degC"),
        C("weather_wind_speed_kmh", "float64", unit="km/h", min=0),
        C("weather_wind_direction", "string"),
        C("weather_humidity_pct", "float64", unit="%", min=0, max=100),
        C("weather_precipitation_pct", "float64", unit="%", min=0, max=100),
        C("weather_pressure_hpa", "float64", unit="hPa", min=0),
        C("weather_condition", "string"),
        C("event_date_basis", "string",
          desc="How event_date was established: the sources and document types that state the same calendar date"),
        C("detonation_time_basis", "string",
          desc="Evidence summary: instrument originals (per distinct instrument) vs transcribed times (not counted as "
               "independent), the candidate minute and any dissent; NULL when no clock time is documented"),
        C("detonation_time_status", "string",
          allowed=("corroborated_by_independent_instruments", "provisional_disputed", "provisional_uncorroborated"),
          desc="detonation_time_local is set ONLY for corroborated_by_independent_instruments (>= 2 distinct instrument "
               "clocks agree to the minute and none disagrees); provisional_* leave it NULL. Verifying the authoritative "
               "source is Milestone 4 work"),
        C("event_time_zone", "string",
          desc="Time zone ONLY when a source documents it; clock readings in field_assertions are naive local readings"),
        C("event_time_utc", "timestamp",
          desc="UTC instant; NULL unless a documented time zone allows converting a corroborated local time"),
    ),
))

SOURCE_REGISTRY = _t(TableSchema(
    name="source_registry",
    purpose="One row per distinct file content, identified by its SHA-256. Identity is independent of "
            "file name, path and event, so it is stable under renames and identical files shared by "
            "several events.",
    grain="1 row per unique file content",
    primary_key=("source_id",),
    milestone=1,
    provenance="File discovery and checksum (read-only).",
    columns=(
        NN("source_id", "string", pattern=r"[0-9a-f]{64}", desc="SHA-256 hex digest of the file bytes"),
        NN("size_bytes", "int64", unit="bytes", min=0),
        C("file_extension", "string", desc="Lower-case extension including the dot"),
        NN("first_file_name", "string", desc="File name when first seen (informational; may be renamed later)"),
        C("doc_type", "string", desc="Content-based document class (classify.py); NULL until first processed"),
        NN("parse_status", "string", allowed=("registered", "parsed", "parse_failed", "registered_only"),
           desc="registered = not processed yet; parsed = extractor ran; registered_only = recognised/unknown type without extractor; parse_failed = extractor error (retried every run)"),
        C("parser_version", "string", desc="Extractor name+version that processed the file (NULL if none)"),
        NN("first_run_id", "string", desc=RUN),
        NN("first_seen_utc", "timestamp", desc="Time of first registration (carried over, never rewritten)"),
    ),
))

SOURCE_PATHS = _t(TableSchema(
    name="source_paths",
    purpose="Every path (relative to the raw root, POSIX separators, NFC) at which a source was observed. "
            "Keeps history: a changed file keeps its old row as 'superseded'; a vanished file is marked "
            "'missing' and is never deleted.",
    grain="1 row per (relative path, file content)",
    primary_key=("relative_path", "source_id"),
    foreign_keys=(ForeignKey(("source_id",), "source_registry", ("source_id",)),
                  ForeignKey(("event_id",), "events", ("event_id",))),
    milestone=1,
    provenance="File discovery.",
    columns=(
        NN("relative_path", "string", desc="Path relative to the configured raw root"),
        NN("source_id", "string"),
        NN("event_id", "string", desc="Event folder the path lives in"),
        NN("file_name", "string"),
        NN("path_status", "string", allowed=("present", "missing", "superseded")),
        NN("first_run_id", "string", desc=RUN),
    ),
))

SOURCE_EVENT_ASSOCIATIONS = _t(TableSchema(
    name="source_event_associations",
    purpose="Links sources to events. A user-assigned association (file lives in the event folder) is "
            "distinguished from an independently corroborated one (a document's own content names the "
            "event / matches its date and instrument). The same source may be associated with several events.",
    grain="1 row per (event, source)",
    primary_key=("event_id", "source_id"),
    foreign_keys=(ForeignKey(("event_id",), "events", ("event_id",)),
                  ForeignKey(("source_id",), "source_registry", ("source_id",))),
    milestone=1,
    provenance="association_basis: folder discovery. corroboration_*: extractors/reconciliation (Milestone 2+).",
    columns=(
        NN("event_id", "string"),
        NN("source_id", "string"),
        NN("association_basis", "string", allowed=("user_assigned_folder",)),
        NN("corroboration_status", "string",
           allowed=("not_assessed", "corroborated", "uncorroborated", "conflicting")),
        C("corroboration_evidence", "string", desc="Which document content supports or contradicts the association"),
        NN("first_run_id", "string", desc=RUN),
    ),
))

REVIEW_FLAGS = _t(TableSchema(
    name="review_flags",
    purpose="Data-quality and manual-review flags. Flags never modify data. Auto-detected flags are "
            "cleared automatically when the condition disappears; manual resolutions are preserved.",
    grain="1 row per (event, code, subject)",
    primary_key=("flag_id",),
    foreign_keys=(ForeignKey(("event_id",), "events", ("event_id",)),),
    milestone=1,
    provenance="Deterministic detectors over the dataset (flags.py).",
    columns=(
        NN("flag_id", "string", desc="SHA-1 of event_id|code|subject (stable)"),
        C("event_id", "string"),
        NN("severity", "string", allowed=SEVERITY),
        NN("code", "string"),
        NN("subject", "string", desc="What the flag is about (source_id, path, ...)"),
        NN("message", "string"),
        NN("status", "string", allowed=("open", "auto_cleared", "resolved_manual")),
        NN("first_run_id", "string", desc=RUN),
        C("cleared_run_id", "string"),
        C("resolution_note", "string"),
    ),
))

INGESTION_FAILURES = _t(TableSchema(
    name="ingestion_failures",
    purpose="Files/folders that could not be ingested yet (partial sync, cloud placeholder, truncated "
            "file, read error, awaiting READY marker, parser failure). They are retried on every run and "
            "marked 'resolved' once they succeed. Repeated failures do not change the row (attempt "
            "counts live in logs/runs.jsonl).",
    grain="1 row per (event, path, stage)",
    primary_key=("event_id", "relative_path", "stage"),
    foreign_keys=(ForeignKey(("event_id",), "events", ("event_id",)),),
    milestone=1,
    provenance="Discovery / integrity probes (Milestone 1); parsers (Milestone 2+).",
    columns=(
        NN("event_id", "string"),
        NN("relative_path", "string", desc="File path, or the event folder name for folder-level deferrals"),
        NN("stage", "string", allowed=("discovery", "integrity", "read", "parse")),
        NN("code", "string", desc="Machine-readable reason, e.g. CLOUD_PLACEHOLDER"),
        NN("detail", "string"),
        NN("status", "string", allowed=("open", "resolved")),
        NN("first_run_id", "string", desc=RUN),
        C("resolved_run_id", "string"),
    ),
))

# --------------------------------------------------------------------------- #
# Event / deployment / waveform / measurement tables (schemas only in Milestone 1)
# --------------------------------------------------------------------------- #
EVENT_GEOMETRY = _t(TableSchema(
    name="event_geometry",
    purpose="Documented blast-area vertices (decimal degrees).",
    grain="1 row per polygon vertex",
    primary_key=("event_id", "vertex_seq"),
    foreign_keys=(ForeignKey(("event_id",), "events", ("event_id",)),
                  ForeignKey(("source_id",), "source_registry", ("source_id",))),
    milestone=3,
    provenance="Word/PDF/Excel document with locator in field_assertions.",
    columns=(
        NN("event_id", "string"),
        NN("vertex_seq", "int32", min=1),
        NN("latitude_deg", "float64", unit="deg", min=-90, max=90),
        NN("longitude_deg", "float64", unit="deg", min=-180, max=180),
        NN("source_id", "string"),
        C("locator", "string"),
    ),
))

INSTRUMENTS = _t(TableSchema(
    name="instruments",
    purpose="Physical instrument identity only. Calibration, firmware and settings are deployment-specific "
            "and live in deployments so history is never overwritten.",
    grain="1 row per physical instrument",
    primary_key=("instrument_id",),
    milestone=2,
    provenance="Instrument reports / CSV headers.",
    columns=(
        NN("instrument_id", "string", desc="'<vendor>:<serial>'"),
        NN("vendor", "string"),
        C("model", "string"),
        NN("serial_number", "string"),
    ),
))

DEPLOYMENTS = _t(TableSchema(
    name="deployments",
    purpose="One instrument at one event (event-receiver deployment). The primary measured target - "
            "maximum component PPV - belongs here, kept separately for the instrument-reported and the "
            "waveform-derived origin. It is filled only when the deployment has exactly one identified "
            "recording; otherwise per-recording values live in deployment_measurements. An event-level "
            "maximum is a derived descriptive statistic computed on demand, never stored as the target. "
            "Two recordings of the same instrument in one event are treated as ONE deployment and flagged "
            "(MULTIPLE_RECORDINGS_PER_DEPLOYMENT) so a user can check they are not distinct deployments.",
    grain="1 row per (event, instrument)",
    primary_key=("deployment_id",),
    foreign_keys=(ForeignKey(("event_id",), "events", ("event_id",)),
                  ForeignKey(("instrument_id",), "instruments", ("instrument_id",))),
    milestone=2,
    provenance="Instrument reports / CSV headers. Conflicting values between sources are kept in "
               "field_assertions and flagged; precedence: full-header CSV, then instrument PDF.",
    columns=(
        NN("deployment_id", "string", desc="'<event_id>__<instrument_id>'"),
        NN("event_id", "string"),
        NN("instrument_id", "string"),
        C("component_scheme", "string", desc="Native geophone channel names, e.g. Tran|Vert|Long; no cross-vendor mapping"),
        C("sensor_latitude_deg", "float64", unit="deg", min=-90, max=90, desc="From documents implemented in later milestones"),
        C("sensor_longitude_deg", "float64", unit="deg", min=-180, max=180),
        C("distance_to_blast_m", "float64", unit="m", min=0,
          desc="Only verified distances; instrument values such as '0.0 f' are NOT stored here"),
        C("distance_basis", "string", allowed=("manual_report", "computed_from_polygon", "instrument_gps")),
        C("instrument_version_text", "string",
          desc="Instrument model/version text exactly as documented (not split into model/firmware without evidence)"),
        C("calibration_date", "date", desc="Deployment-specific; never overwritten by later documents"),
        C("sample_rate_hz", "float64", unit="Hz", min=0),
        C("pretrigger_s", "float64", unit="s", min=0),
        C("record_time_s", "float64", unit="s", min=0),
        C("trigger_source", "string"),
        C("trigger_level_geo_in_s", "float64", unit="in/s", min=0),
        C("trigger_level_mic_psi", "float64", unit="psi", min=0),
        NN("recording_count", "int32", min=0, desc="Distinct recordings (instrument events) identified for this deployment"),
        C("max_component_ppv_reported_in_s", "float64", unit="in/s", min=0,
          desc="Maximum over the native geophone components of the instrument-reported PPV. NOT the vector sum."),
        C("max_component_ppv_reported_channel", "string"),
        C("max_component_ppv_waveform_in_s", "float64", unit="in/s", min=0,
          desc="Maximum over components of max |sample|, computed from the stored raw samples. NOT the vector sum."),
        C("max_component_ppv_waveform_channel", "string"),
        C("ppv_difference_in_s", "float64", unit="in/s", desc="reported minus waveform-derived"),
        C("ppv_precision_in_s", "float64", unit="in/s", min=0, desc="Applicable tolerance (see measurement_reconciliation)"),
        C("ppv_validation_status", "string",
          allowed=("match_within_precision", "mismatch", "reported_only", "waveform_only", "not_available")),
        NN("has_waveform", "bool"),
    ),
))

DEPLOYMENT_MEASUREMENTS = _t(TableSchema(
    name="deployment_measurements",
    purpose="Instrument-reported and independently waveform-derived measurements per recording and native "
            "channel. The two origins are stored separately. channel_native 'VectorSum' denotes the "
            "per-sample vector magnitude sqrt(sum of squared velocity components), which is NOT the "
            "maximum component PPV and whose peak need not coincide with any component peak.",
    grain="1 row per (deployment, recording, origin, native channel, metric, source)",
    primary_key=("deployment_id", "recording_ref", "origin", "channel_native", "metric", "source_id"),
    foreign_keys=(ForeignKey(("deployment_id",), "deployments", ("deployment_id",)),
                  ForeignKey(("source_id",), "source_registry", ("source_id",)),
                  ForeignKey(("waveform_id",), "waveform_registry", ("waveform_id",))),
    milestone=2,
    provenance="Instrument report/CSV header (origin=instrument_reported) or computed from the stored "
               "samples (origin=waveform_derived; source_id = the waveform file).",
    columns=(
        NN("deployment_id", "string"),
        NN("recording_ref", "string", desc="Instrument event-file stem; '-' when the recording is not identified"),
        NN("origin", "string", allowed=("instrument_reported", "waveform_derived")),
        NN("channel_native", "string", desc="Native name (Tran, Vert, Long, MicL, VectorSum); no cross-vendor mapping"),
        NN("metric", "string", allowed=("ppv", "zero_crossing_frequency", "time_of_peak", "peak_acceleration",
                                       "peak_displacement", "vector_sum", "peak_pressure",
                                       "dominant_frequency", "reported_frequency", "peak_sound_level")),
        NN("source_id", "string"),
        C("waveform_id", "string", desc="Set for waveform-derived rows"),
        NN("value", "float64", desc="As documented / computed, in the unit below"),
        NN("unit", "string", desc="Original unit: in/s, Hz, sec, g, in, psi"),
        C("value_standardized", "float64"),
        C("unit_standardized", "string", desc="Project standard: in/s, Hz, s, m, psi"),
        C("conversion_note", "string", desc="Documents every unit conversion; 'none (identity)' when no numeric change"),
        C("sample_index", "int64", min=0, desc="Waveform-derived peaks: 0-based index of the peak sample (first occurrence)"),
        C("locator", "string"),
    ),
))

MEASUREMENT_RECONCILIATION = _t(TableSchema(
    name="measurement_reconciliation",
    purpose="Comparison of each instrument-reported value with the independently waveform-derived value, "
            "with the applicable tolerance and its justification. Differences are reported, never forced "
            "to agree. Only metrics that can be computed from raw samples are reconciled.",
    grain="1 row per (deployment, recording, channel, metric, reported source)",
    primary_key=("deployment_id", "recording_ref", "channel_native", "metric", "reported_source_id"),
    foreign_keys=(ForeignKey(("deployment_id",), "deployments", ("deployment_id",)),
                  ForeignKey(("reported_source_id",), "source_registry", ("source_id",)),
                  ForeignKey(("waveform_id",), "waveform_registry", ("waveform_id",))),
    milestone=2,
    provenance="Computed by reconcile.py from deployment_measurements rows of both origins.",
    columns=(
        NN("deployment_id", "string"),
        NN("recording_ref", "string"),
        NN("channel_native", "string"),
        NN("metric", "string"),
        NN("reported_source_id", "string"),
        C("waveform_id", "string"),
        C("reported_value", "float64"),
        C("waveform_value", "float64"),
        C("difference", "float64", desc="reported - waveform"),
        C("tolerance", "float64", min=0, desc="Applicable measurement precision (same unit as the values)"),
        C("tolerance_basis", "string", desc="Justification: printed decimals of both renderings"),
        NN("unit", "string"),
        NN("status", "string", allowed=("match_within_precision", "mismatch", "reported_only", "waveform_only")),
    ),
))

WAVEFORM_REGISTRY = _t(TableSchema(
    name="waveform_registry",
    purpose="One row per recording per event, identified by numerical content within the event so that a "
            "full-header export and a stripped copy of the same recording are one waveform with several "
            "source files. Acquisition metadata is stored only when documented or independently "
            "corroborated; nothing is assumed. The content fingerprint never merges recordings across "
            "events (waveform_id starts with the event_id). Samples are stored raw in Parquet.",
    grain="1 row per (event, distinct recording content)",
    primary_key=("waveform_id",),
    foreign_keys=(ForeignKey(("deployment_id",), "deployments", ("deployment_id",)),
                  ForeignKey(("event_id",), "events", ("event_id",)),
                  ForeignKey(("source_id",), "source_registry", ("source_id",))),
    milestone=2,
    provenance="Waveform CSV; metadata from the CSV header or from a corroborating instrument report.",
    columns=(
        NN("waveform_id", "string", desc="'<event_id>__<first 16 hex of fingerprint>': stable under renames and added documents"),
        NN("event_id", "string"),
        C("deployment_id", "string", desc="NULL while the recording is not linked to a deployment"),
        NN("deployment_link_status", "string",
           allowed=("documented_in_file", "corroborated_by_report", "unresolved")),
        C("deployment_link_evidence", "string"),
        NN("source_id", "string", desc="Canonical file (full-header preferred)"),
        C("duplicate_source_ids", "string", desc="Other files with identical numerical content in this event (pipe-separated)"),
        NN("format_variant", "string", allowed=("instantel_full_header", "instantel_stripped")),
        C("recording_ref", "string", desc="Instrument event-file stem when documented"),
        NN("n_samples", "int64", min=0),
        C("sample_rate_hz", "float64", unit="Hz", min=0),
        C("pretrigger_s", "float64", unit="s", min=0),
        C("record_time_s", "float64", unit="s", min=0),
        C("sample_count_convention", "string", allowed=("pretrigger_plus_record_time",),
          desc="Vendor-specific rule relating n_samples to rate, pre-trigger and record time"),
        C("expected_n_samples", "int64", min=0),
        C("trigger_sample_index", "int64", min=0, desc="0-based index of t=0 (trigger); NULL when not established"),
        NN("time_reference_status", "string", allowed=("documented_convention", "not_established")),
        NN("channel_names", "string", desc="Pipe-separated native column names in file order"),
        C("channel_units", "string", desc="Pipe-separated unit per channel; empty entries where not established"),
        C("units_original", "string", desc="Units text exactly as in the file header, if any"),
        C("acquisition_metadata_source", "string", allowed=("csv_header", "instrument_report")),
        NN("content_fingerprint", "string", desc="SHA-256 of the canonical numerical samples (see waveforms.py)"),
        NN("waveform_path", "string", desc="Raw-sample Parquet file relative to the output directory"),
    ),
))

FIELD_ASSERTIONS = _t(TableSchema(
    name="field_assertions",
    purpose="Auditable atomic facts asserted by a specific source location. Conflicting assertions are all "
            "kept; curated tables are derived from them by deterministic rules.",
    grain="1 row per (entity, field, source, locator)",
    primary_key=("assertion_id",),
    foreign_keys=(ForeignKey(("source_id",), "source_registry", ("source_id",)),
                  ForeignKey(("event_id",), "events", ("event_id",))),
    milestone=2,
    provenance="Extractors.",
    columns=(
        NN("assertion_id", "string", desc="SHA-1 of entity|field|source_id|locator"),
        NN("event_id", "string"),
        NN("entity_type", "string", allowed=("event", "deployment", "waveform", "source")),
        NN("entity_id", "string"),
        NN("field_name", "string"),
        C("value_original", "string", desc="Exactly as written in the source"),
        C("value_normalized", "string"),
        C("unit_original", "string"),
        C("unit_standard", "string"),
        NN("source_id", "string"),
        NN("locator", "string", desc="e.g. xlsx:'reporte fotos'!H12, pdf:p1, csv:header:EventTime"),
        NN("parser_version", "string"),
        NN("extracted_run_id", "string"),
    ),
))

ASSET_CLASSES = ("engineering_template", "geographic_documentation", "photograph", "instrument_screenshot",
                 "company_logo", "other", "unclassified")

ENGINEERING_ASSETS = _t(TableSchema(
    name="engineering_assets",
    purpose="Physical engineering asset identity: one row per distinct file content (an image embedded in a "
            "workbook/document, or a native engineering project file), identified by the SHA-256 of its exact "
            "bytes. The original bytes are stored unmodified in content-addressed storage (assets/). Identical "
            "content is stored once; every event / source / worksheet / occurrence that uses it is a row in "
            "engineering_asset_occurrences, so identical content never merges events.",
    grain="1 row per distinct asset content",
    primary_key=("asset_id",),
    milestone=3,
    provenance="Bytes extracted unchanged from the original document package (checksum verified against the "
               "package entry); storage path relative to the output directory.",
    columns=(
        NN("asset_id", "string", pattern=r"[0-9a-f]{64}", desc="SHA-256 hex digest of the asset bytes"),
        NN("asset_kind", "string", allowed=("embedded_image", "native_engineering_file")),
        NN("media_type", "string", desc="From magic bytes, e.g. image/png; application/octet-stream if unknown"),
        NN("size_bytes", "int64", unit="bytes", min=1),
        C("width_px", "int32", min=1, desc="Image header only; no decoding or resampling"),
        C("height_px", "int32", min=1),
        NN("storage_path", "string", desc="Asset file relative to the output directory (assets/<aa>/<sha256>.<ext>)"),
        NN("first_run_id", "string", desc=RUN),
    ),
))

ENGINEERING_ASSET_OCCURRENCES = _t(TableSchema(
    name="engineering_asset_occurrences",
    purpose="Every place an asset occurs: event, source document, worksheet/part and position. Several "
            "occurrences may share one physical asset (e.g. a logo repeated on two worksheets, or the same "
            "image in two events). Classification is evidence-based: 'unclassified' unless an explicit label, "
            "object name or alt text supports a category; the evidence is stored. Workbook/document "
            "modification metadata is NOT stored here and is never treated as engineering revision "
            "information (see field_assertions office.* fields); template_revision_label is filled only "
            "from an explicit revision label in the source; documentation_stage only when the source "
            "explicitly says planned or as-performed.",
    grain="1 row per (event, source, package part, occurrence position)",
    primary_key=("occurrence_id",),
    foreign_keys=(ForeignKey(("asset_id",), "engineering_assets", ("asset_id",)),
                  ForeignKey(("event_id",), "events", ("event_id",)),
                  ForeignKey(("source_id",), "source_registry", ("source_id",))),
    milestone=3,
    provenance="Extractors for xlsx / docx / native engineering files; occurrences rebuilt each run from the extraction cache.",
    columns=(
        NN("occurrence_id", "string", desc="SHA-1 of event_id|source_id|container|package_part|position (stable)"),
        NN("asset_id", "string"),
        NN("event_id", "string"),
        NN("source_id", "string"),
        NN("container_kind", "string", allowed=("xlsx_worksheet", "docx_body", "docx_header", "docx_footer", "source_file")),
        C("container_name", "string", desc="Worksheet name, or document part"),
        C("worksheet_index", "int32", min=1, desc="1-based worksheet order in the workbook"),
        C("package_part", "string", desc="Entry path inside the document package, e.g. xl/media/image6.png"),
        C("anchor", "string", desc="Cell range (A1 notation) for worksheet images; paragraph/table position for documents"),
        C("object_name", "string", desc="Drawing object name as stored in the document (often generic, e.g. 'Imagen 4')"),
        C("alt_text", "string"),
        C("context_labels", "string", desc="Nearby heading/label texts used as classification evidence (pipe-separated)"),
        NN("classification", "string", allowed=ASSET_CLASSES),
        NN("classification_basis", "string", desc="Evidence for the category, or why it is unclassified"),
        C("documentation_stage", "string", allowed=("planned", "as_performed"),
          desc="Only when the source explicitly identifies it; NULL = not identified"),
        C("template_revision_label", "string", desc="Explicit engineering revision label in the source; NULL = none documented"),
        NN("first_run_id", "string", desc=RUN),
    ),
))

HISTORICAL_MEASUREMENTS = _t(TableSchema(
    name="historical_measurements",
    purpose="Rows of the historical vibration workbook, kept apart from events. They are NOT verified "
            "events: bank labels are not unique and units are mostly unconfirmed. Association with an "
            "event_id must be verified explicitly.",
    grain="1 row per workbook row",
    primary_key=("source_id", "sheet_name", "source_row"),
    foreign_keys=(ForeignKey(("source_id",), "source_registry", ("source_id",)),
                  ForeignKey(("verified_event_id",), "events", ("event_id",))),
    milestone=5,
    provenance="Historical workbook (workbook identity, sheet, row preserved).",
    columns=(
        NN("source_id", "string"),
        NN("sheet_name", "string"),
        NN("source_row", "int32", min=1),
        C("date_original", "string"),
        C("measurement_date", "date"),
        C("detonation_time_original", "string"),
        C("bank_label", "string", desc="Not unique"),
        C("blast_type", "string"),
        C("hole_count", "int32", min=0),
        C("burden_m", "float64", unit="m"),
        C("spacing_m", "float64", unit="m"),
        C("displacement_direction", "string"),
        C("volume_m3", "float64", unit="m3"),
        C("vibration_reported_value", "float64", desc="Original number, unscaled"),
        C("vibration_unit_original", "string", desc="NULL when the workbook does not document a unit"),
        NN("vibration_unit_status", "string", allowed=("documented", "unconfirmed"),
           desc="'unconfirmed' rows are excluded from analyses needing standardised velocity"),
        C("ppv_standardized_in_s", "float64", unit="in/s",
          desc="Set only when the unit is documented; otherwise NULL"),
        C("frequency_hz", "float64", unit="Hz"),
        C("frequency_qualifier", "string", allowed=("=", ">", "<")),
        C("axis_native", "string"),
        C("sound_level_db", "float64", unit="dB"),
        C("reported_powder_factor", "float64"),
        C("dyno_prediction_reported", "float64"),
        C("source_sd_reported", "float64"),
        C("weather_json", "string"),
        C("original_values_json", "string", desc="Complete original row as read"),
        C("quality_flags", "string"),
        NN("association_status", "string", allowed=("unverified", "verified")),
        C("verified_event_id", "string", desc="Set only after explicit verification"),
    ),
))

TABLES: dict[str, TableSchema] = {t.name: t for t in _TABLES}


# --------------------------------------------------------------------------- #
# Row <-> Arrow helpers
# --------------------------------------------------------------------------- #
def sort_key(schema: TableSchema, row: dict[str, Any]) -> tuple:
    return tuple("" if row.get(c) is None else str(row.get(c)) for c in schema.primary_key)


def to_arrow(schema: TableSchema, rows: list[dict[str, Any]]) -> pa.Table:
    ordered = sorted(rows, key=lambda r: sort_key(schema, r))
    arrays = {c.name: [r.get(c.name) for r in ordered] for c in schema.columns}
    return pa.table(arrays, schema=schema.arrow_schema())


_PY_TYPES: dict[str, tuple[type, ...]] = {
    "string": (str,),
    "int32": (int,),
    "int64": (int,),
    "float64": (int, float),
    "bool": (bool,),
    "date": (dt.date,),
    "timestamp": (dt.datetime,),
}


def validate_rows(schema: TableSchema, rows: list[dict[str, Any]]) -> list[str]:
    """Return a list of human-readable schema violations (empty list = valid)."""
    errors: list[str] = []
    known = set(schema.column_names)
    seen: set[tuple] = set()
    for i, row in enumerate(rows):
        where = f"{schema.name}[{i}]"
        extra = set(row) - known
        if extra:
            errors.append(f"{where}: unknown columns {sorted(extra)}")
        key = tuple(row.get(c) for c in schema.primary_key)
        if key in seen:
            errors.append(f"{where}: duplicate primary key {key}")
        seen.add(key)
        for col in schema.columns:
            value = row.get(col.name)
            if value is None:
                if not col.nullable:
                    errors.append(f"{where}.{col.name}: NULL in non-nullable column")
                continue
            ok_types = _PY_TYPES[col.dtype]
            if not isinstance(value, ok_types) or (col.dtype != "bool" and isinstance(value, bool)) or (
                col.dtype == "date" and isinstance(value, dt.datetime)
            ):
                errors.append(f"{where}.{col.name}: {type(value).__name__} is not {col.dtype}")
                continue
            if col.dtype == "timestamp" and value.tzinfo is None:
                errors.append(f"{where}.{col.name}: timestamp must be timezone-aware (UTC)")
            if col.allowed is not None and value not in col.allowed:
                errors.append(f"{where}.{col.name}: {value!r} not in {col.allowed}")
            if col.pattern is not None and not re.fullmatch(col.pattern, str(value)):
                errors.append(f"{where}.{col.name}: {value!r} does not match {col.pattern}")
            if col.min is not None and isinstance(value, (int, float)) and value < col.min:
                errors.append(f"{where}.{col.name}: {value} < {col.min}")
            if col.max is not None and isinstance(value, (int, float)) and value > col.max:
                errors.append(f"{where}.{col.name}: {value} > {col.max}")
    return errors


def validate_dataset(tables: dict[str, list[dict[str, Any]]]) -> list[str]:
    """Validate every table and all foreign keys. Returns violations."""
    errors: list[str] = []
    for name, schema in TABLES.items():
        errors += validate_rows(schema, tables.get(name, []))
    for name, schema in TABLES.items():
        for fk in schema.foreign_keys:
            targets = {tuple(r.get(c) for c in fk.ref_columns) for r in tables.get(fk.ref_table, [])}
            for i, row in enumerate(tables.get(name, [])):
                value = tuple(row.get(c) for c in fk.columns)
                if any(v is None for v in value):
                    continue
                if value not in targets:
                    errors.append(f"{name}[{i}]: foreign key {fk.columns}={value} not found in {fk.ref_table}")
    return errors


def empty_dataset() -> dict[str, list[dict[str, Any]]]:
    return {name: [] for name in TABLES}


def schema_markdown() -> str:
    """Render the schema reference (docs/SCHEMA.md)."""
    lines = ["# Dataset schema reference", "",
             "Generated from `abc_pipeline/schemas.py` (`python -m abc_pipeline schema`). Do not edit by hand.", ""]
    lines += ["| Table | Populated from milestone | Grain | Primary key |", "|---|---|---|---|"]
    for t in TABLES.values():
        lines.append(f"| `{t.name}` | {t.milestone} | {t.grain} | `{', '.join(t.primary_key)}` |")
    for t in TABLES.values():
        lines += ["", f"## `{t.name}`", "", t.purpose, "",
                  f"- **Grain:** {t.grain}", f"- **Primary key:** `{', '.join(t.primary_key)}`",
                  f"- **Populated from milestone:** {t.milestone}", f"- **Source provenance:** {t.provenance}"]
        for fk in t.foreign_keys:
            lines.append(f"- **Foreign key:** `{', '.join(fk.columns)}` -> `{fk.ref_table}({', '.join(fk.ref_columns)})`")
        lines += ["", "| Column | Type | Null | Unit | Constraints | Description |", "|---|---|---|---|---|---|"]
        for c in t.columns:
            cons = []
            if c.allowed:
                cons.append("one of " + ", ".join(c.allowed))
            if c.pattern:
                cons.append(f"regex `{c.pattern}`")
            if c.min is not None:
                cons.append(f">= {c.min}")
            if c.max is not None:
                cons.append(f"<= {c.max}")
            lines.append(f"| `{c.name}` | {c.dtype} | {'yes' if c.nullable else 'NO'} | {c.unit or ''} "
                         f"| {'; '.join(cons)} | {c.description} |".replace("\n", " "))
    return "\n".join(lines) + "\n"
