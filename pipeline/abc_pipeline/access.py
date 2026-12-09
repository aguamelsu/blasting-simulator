"""Convenience access to the published dataset for notebooks (pandas + DuckDB).

    from abc_pipeline import access
    con = access.connect()                                  # default: pipeline/data
    access.list_events(con)
    access.event_measurements(con, "VX9-01-11")
    access.event_waveforms(con, "VX9-01-11")
    df = access.load_waveform("VX9-01-11__0123456789abcdef")  # samples (+ time_s when documented)
    access.compare_reported_vs_waveform(con, "VX9-01-11")
    access.provenance(con, "VX9-01-11")

All functions are read-only. ``con`` is an in-memory DuckDB connection whose views
point at the *currently published* snapshot, so raw SQL works too:
``con.sql("SELECT * FROM waveform_registry").df()``.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq

from .config import DEFAULT_OUTPUT_DIR
from .query import connect as _connect

_OUTPUT: dict[int, Path] = {}


def connect(output_dir: str | Path | None = None, verify: str = "structure"):
    """DuckDB connection with one view per table over the current snapshot.

    The snapshot is checked first (``verify``: "structure" cheap default, "full" also recomputes content hashes);
    a missing/corrupted/unsupported snapshot raises ``SnapshotIntegrityError`` instead of returning partial data."""
    out = Path(output_dir) if output_dir else DEFAULT_OUTPUT_DIR
    con = _connect(out, verify)
    _OUTPUT[id(con)] = out
    return con


def _out(con) -> Path:
    return _OUTPUT.get(id(con), DEFAULT_OUTPUT_DIR)


def list_events(con) -> pd.DataFrame:
    """Registered events with counts of documents, deployments, waveforms and open flags."""
    return con.execute("""
        SELECT e.event_id, e.raw_folder_status, e.event_date,
               (SELECT count(*) FROM source_event_associations a WHERE a.event_id = e.event_id) AS n_sources,
               (SELECT count(*) FROM deployments d WHERE d.event_id = e.event_id) AS n_deployments,
               (SELECT count(*) FROM waveform_registry w WHERE w.event_id = e.event_id) AS n_waveforms,
               (SELECT count(*) FROM review_flags f WHERE f.event_id = e.event_id AND f.status = 'open') AS n_open_flags
        FROM events e ORDER BY e.event_id""").df()


def event_measurements(con, event_id: str, origin: str | None = None) -> pd.DataFrame:
    """All reported and waveform-derived measurements of an event, one row each."""
    sql = """
        SELECT m.deployment_id, d.instrument_id, m.recording_ref, m.origin, m.channel_native, m.metric,
               m.value, m.unit, m.value_standardized, m.unit_standardized, m.sample_index, m.source_id, m.locator
        FROM deployment_measurements m JOIN deployments d USING (deployment_id)
        WHERE d.event_id = ?""" + (" AND m.origin = ?" if origin else "") + """
        ORDER BY m.origin, m.metric, m.channel_native"""
    return con.execute(sql, [event_id] + ([origin] if origin else [])).df()


def event_waveforms(con, event_id: str) -> pd.DataFrame:
    """All waveform recordings registered for an event (metadata only; samples via load_waveform)."""
    return con.execute("SELECT * FROM waveform_registry WHERE event_id = ? ORDER BY waveform_id", [event_id]).df()


def load_waveform(waveform_id: str, output_dir: str | Path | None = None, con=None) -> pd.DataFrame:
    """Raw samples of one recording as a DataFrame (``sample_index``, native channels, ``time_s``).

    ``time_s`` (seconds relative to the trigger) is added only when the registry documents the sample
    rate and trigger sample index; otherwise it is absent - nothing is assumed. Samples are exactly as
    ingested (no filtering, resampling or baseline correction).
    """
    out = Path(output_dir) if output_dir else (_out(con) if con is not None else DEFAULT_OUTPUT_DIR)
    own = con is None
    con = con or _connect(out)
    try:
        row = con.execute("SELECT * FROM waveform_registry WHERE waveform_id = ?", [waveform_id]).df()
    finally:
        if own:
            con.close()
    if row.empty:
        raise KeyError(f"Unknown waveform_id {waveform_id!r}")
    meta = row.iloc[0]
    df = pq.read_table(out / meta["waveform_path"]).to_pandas()
    # shared sample files keep the first writer's column names; use this recording's own native names
    own = str(meta["channel_names"]).split("|")
    if len(own) == df.shape[1] - 1:
        df.columns = ["sample_index"] + own
    rate, trig = meta["sample_rate_hz"], meta["trigger_sample_index"]
    if pd.notna(rate) and pd.notna(trig):
        df.insert(1, "time_s", (df["sample_index"] - int(trig)) / float(rate))
    units = dict(zip(str(meta["channel_names"]).split("|"), str(meta["channel_units"] or "").split("|")))
    df.attrs.update(waveform_id=waveform_id, event_id=meta["event_id"], deployment_id=meta["deployment_id"],
                    channel_units={k: v for k, v in units.items() if v}, sample_rate_hz=rate,
                    trigger_sample_index=trig, time_reference_status=meta["time_reference_status"])
    return df


def compare_reported_vs_waveform(con, event_id: str) -> pd.DataFrame:
    """Instrument-reported vs waveform-derived values with tolerance and status."""
    return con.execute("""
        SELECT r.deployment_id, r.recording_ref, r.channel_native, r.metric, r.reported_value, r.waveform_value,
               r.difference, r.tolerance, r.status, r.unit, r.tolerance_basis, r.reported_source_id
        FROM measurement_reconciliation r JOIN deployments d USING (deployment_id)
        WHERE d.event_id = ? ORDER BY r.metric, r.channel_native""", [event_id]).df()


def provenance(con, event_id: str) -> dict[str, pd.DataFrame]:
    """Sources (with paths and parse status), field assertions and quality flags of an event."""
    sources = con.execute("""
        SELECT s.source_id, p.relative_path, p.path_status, s.doc_type, s.parse_status, s.parser_version,
               a.association_basis, a.corroboration_status
        FROM source_event_associations a JOIN source_registry s USING (source_id)
        LEFT JOIN source_paths p ON p.source_id = s.source_id AND p.event_id = a.event_id
        WHERE a.event_id = ? ORDER BY p.relative_path""", [event_id]).df()
    assertions = con.execute("""
        SELECT entity_type, entity_id, field_name, value_original, value_normalized, unit_original, unit_standard,
               source_id, locator FROM field_assertions WHERE event_id = ? ORDER BY entity_id, field_name""",
                             [event_id]).df()
    flags = con.execute("""
        SELECT severity, code, status, subject, message FROM review_flags WHERE event_id = ?
        ORDER BY CASE severity WHEN 'error' THEN 0 WHEN 'warning' THEN 1 ELSE 2 END, code""", [event_id]).df()
    failures = con.execute("SELECT * FROM ingestion_failures WHERE event_id = ?", [event_id]).df()
    return {"sources": sources, "assertions": assertions, "flags": flags, "failures": failures}
