"""DuckDB access to the published dataset (views over the current Parquet snapshot)."""

from __future__ import annotations

from pathlib import Path

import duckdb

from .schemas import TABLES
from . import SCHEMA_VERSION
from .store import SnapshotIntegrityError, snapshot_path, validate_current


def connect(output_dir: Path, verify: str = "structure") -> duckdb.DuckDBPyConnection:
    """In-memory DuckDB connection with one view per table over the current snapshot.

    ``verify`` (shared implementation: ``store.validate_current``):
    * ``"structure"`` (default, cheap - reads only Parquet footers): pointer, manifest, identifier, schema version,
      every required table present/readable with the expected schema and manifest row count;
    * ``"full"``: additionally recomputes every table's content hash (reads all tables; use before publishing results
      or after copying/restoring a database; also ``python -m abc_pipeline verify``);
    * ``"none"``: no check (not recommended for scientific use).
    A snapshot written by an older schema is refused: run ``ingest`` to migrate it (old snapshots stay on disk).
    """
    if verify not in ("structure", "full", "none"):
        raise ValueError("verify must be 'structure', 'full' or 'none'")
    output_dir = Path(output_dir)
    info = validate_current(output_dir, deep=(verify == "full")) if verify != "none" else None
    if verify == "none":
        from .store import current_pointer
        pointer = current_pointer(output_dir)
        info = {"snapshot_id": pointer["snapshot_id"], "schema_version": pointer["schema_version"]} if pointer else None
    if info is None:
        raise FileNotFoundError(f"No published dataset in {output_dir}; run 'ingest' first.")
    if info["schema_version"] != SCHEMA_VERSION:
        raise SnapshotIntegrityError(str(output_dir), [
            f"current snapshot {info['snapshot_id']} has schema version {info['schema_version']}, this code reads "
            f"{SCHEMA_VERSION}; run 'python -m abc_pipeline ingest' to migrate (the old snapshot is kept)"])
    base = snapshot_path(output_dir, info["snapshot_id"])
    con = duckdb.connect(":memory:")
    for name in TABLES:
        parquet = (base / f"{name}.parquet").as_posix().replace("'", "''")
        con.execute(f'CREATE VIEW "{name}" AS SELECT * FROM read_parquet(\'{parquet}\')')
    # Convenience view (not a stored table): occurrences with explicit evidence that the image is an engineering
    # template, joined to their physical asset. Asset identity and occurrences stay separate tables.
    con.execute("""
        CREATE VIEW engineering_templates AS
        SELECT o.event_id, o.occurrence_id, o.source_id, o.container_name AS worksheet_or_part, o.worksheet_index,
               o.package_part, o.anchor, o.context_labels, o.classification_basis, o.documentation_stage,
               o.template_revision_label, a.asset_id, a.media_type, a.size_bytes, a.width_px, a.height_px, a.storage_path
        FROM engineering_asset_occurrences o JOIN engineering_assets a USING (asset_id)
        WHERE o.classification = 'engineering_template'""")
    # Separate quality dimensions per event (derived, conservative; nothing here is a verification). Provisional
    # associations or unverified dimensions make an event 'exploratory_only': it stays ingestible and retrievable but
    # is excluded BY DEFAULT from validated training sets, supplier benchmarking and formal scientific conclusions.
    # The full review/resolution workflow that can upgrade a dimension is Milestone 4.
    con.execute("""
        CREATE VIEW event_quality AS
        SELECT e.event_id,
          (SELECT CASE WHEN count(*) = 0 THEN 'no_sources'
                       WHEN bool_or(corroboration_status = 'conflicting') THEN 'conflicting'
                       WHEN bool_and(corroboration_status = 'corroborated') THEN 'corroborated'
                       ELSE 'provisional' END
             FROM source_event_associations a WHERE a.event_id = e.event_id) AS event_association,
          (SELECT CASE WHEN count(*) = 0 THEN 'no_measurements'
                       WHEN bool_or(ppv_validation_status = 'mismatch') THEN 'mismatch'
                       WHEN bool_and(ppv_validation_status = 'match_within_precision') THEN 'verified_against_waveform'
                       WHEN bool_or(ppv_validation_status = 'match_within_precision') THEN 'partially_verified'
                       ELSE 'unverified' END
             FROM deployments d WHERE d.event_id = e.event_id) AS measurement_validity,
          'not_assessed' AS unit_verification,
          (SELECT CASE WHEN count(*) > 0 THEN 'unverified' ELSE 'not_assessed' END
             FROM review_flags f WHERE f.event_id = e.event_id AND f.status = 'open'
              AND f.code IN ('GEOGRAPHIC_INFO_MISSING_OR_PLACEHOLDER', 'REPORTED_DISTANCE_UNVERIFIED',
                             'INSTRUMENT_DISTANCE_UNVERIFIED')) AS geographic_verification,
          CASE WHEN e.detonation_time_status = 'corroborated_by_independent_instruments' THEN 'corroborated_not_authoritative'
               WHEN e.detonation_time_status IS NULL THEN 'not_documented'
               ELSE 'provisional' END AS timestamp_verification
        FROM events e""")
    # research eligibility: 'verified' values do not exist before Milestone 4, so every event is exploratory_only for now
    con.execute("""
        CREATE VIEW event_research_eligibility AS
        SELECT q.*,
          CASE WHEN event_association = 'corroborated' AND measurement_validity = 'verified_against_waveform'
                    AND unit_verification = 'verified' AND geographic_verification = 'verified'
                    AND timestamp_verification = 'verified' THEN 'eligible_for_validated_use'
               ELSE 'exploratory_only' END AS research_eligibility
        FROM event_quality q""")
    return con