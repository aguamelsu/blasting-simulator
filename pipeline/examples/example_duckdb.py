"""Same questions in plain DuckDB SQL.  Run:  python pipeline/examples/example_duckdb.py

Views over the current snapshot are created by abc_pipeline.query.connect(); the waveform
samples are ordinary Parquet files that DuckDB can read directly with read_parquet().
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from abc_pipeline.query import connect

con = connect(ROOT / "data")
show = lambda sql, *a: print(con.execute(sql, list(a)).df().to_string(), "\n")

print("== events");       show("SELECT event_id, raw_folder_status FROM events")
print("== deployments");  show("SELECT deployment_id, sample_rate_hz, max_component_ppv_reported_in_s r, "
                              "max_component_ppv_waveform_in_s w, ppv_validation_status FROM deployments")
print("== waveform-derived measurements")
show("SELECT channel_native, metric, value, unit, sample_index FROM deployment_measurements "
     "WHERE origin='waveform_derived' ORDER BY metric, channel_native")
print("== reported vs waveform")
show("SELECT channel_native, metric, reported_value, waveform_value, round(difference,6) diff, tolerance, status "
     "FROM measurement_reconciliation ORDER BY metric, channel_native")
print("== read waveform parquet directly (time computed from registry metadata)")
wid, path, trig, rate = con.execute(
    "SELECT waveform_id, waveform_path, trigger_sample_index, sample_rate_hz FROM waveform_registry LIMIT 1").fetchone()
# read_parquet only accepts literals, so look the path up first, then read the file
show(f"""
  SELECT sample_index, (sample_index - {trig}) / {rate} AS time_s, Tran, Vert, Long, MicL
  FROM read_parquet('{(ROOT / "data" / path).as_posix()}') WHERE sample_index BETWEEN 1095 AND 1099""")
print("== flags");        show("SELECT severity, code, status, subject FROM review_flags ORDER BY severity, code")
print("== provenance of the PDF-reported Tran PPV")
show("SELECT m.value, m.unit, m.locator, p.relative_path FROM deployment_measurements m "
     "JOIN source_paths p USING (source_id) WHERE m.origin='instrument_reported' AND m.channel_native='Tran' AND m.metric='ppv'")


print("== curated event attributes (NULL where sources conflict or are uncorroborated)")
show("SELECT event_id, event_date, event_date_basis, detonation_time_local, event_time_zone, zone, bank, phase, hole_count "
     "FROM events")
print("== engineering templates (occurrences with explicit evidence, joined to the physical asset)")
show("SELECT event_id, worksheet_or_part, anchor, context_labels, asset_id[:12] AS asset, width_px, height_px, storage_path "
     "FROM engineering_templates")
print("== every asset occurrence (identity = asset_id; one asset may occur several times)")
show("SELECT o.container_name, o.anchor, o.classification, a.asset_id[:12] AS asset, a.size_bytes "
     "FROM engineering_asset_occurrences o JOIN engineering_assets a USING (asset_id) ORDER BY o.worksheet_index, o.anchor")
print("== source-specific assertions are never merged (e.g. the report vs instrument component values)")
show("SELECT field_name, value_original, entity_type, locator FROM field_assertions "
     "WHERE field_name IN ('report.vibration_reading','report.vibration_frequency','detonation_time','planned_detonation_time') ")

print("== quality dimensions and research eligibility (provisional events are exploratory_only by default)")
show("SELECT * FROM event_research_eligibility")
print("== all asset/waveform paths exist")
import hashlib  # noqa: E402
paths = [r[0] for r in con.execute("SELECT storage_path FROM engineering_assets").fetchall()] + \
        [r[0] for r in con.execute("SELECT waveform_path FROM waveform_registry").fetchall()]
missing = [p for p in paths if not (ROOT / "data" / p).is_file()]
print(len(paths), "stored files referenced; missing:", missing or "none")
assert not missing