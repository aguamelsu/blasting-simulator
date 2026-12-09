"""Query the published dataset with pandas helpers.  Run:  python pipeline/examples/example_python.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # not needed once `pip install -e pipeline`
import pandas as pd
from abc_pipeline import access

pd.set_option("display.width", 220); pd.set_option("display.max_columns", 30); pd.set_option("display.max_colwidth", 60)
con = access.connect()                       # default: pipeline/data (current snapshot)

print("== 1. events"); events = access.list_events(con); print(events)
ev = events.event_id.iloc[0]

print("\n== 2. measurements (waveform-derived)")
print(access.event_measurements(con, ev, origin="waveform_derived")[
    ["channel_native", "metric", "value", "unit", "sample_index"]])
print("\n   measurements (instrument-reported, first rows)")
print(access.event_measurements(con, ev, origin="instrument_reported").head(8)[
    ["channel_native", "metric", "value", "unit", "locator"]])

print("\n== 3. waveforms of the event")
wf = access.event_waveforms(con, ev)
print(wf[["waveform_id", "format_variant", "deployment_link_status", "n_samples", "sample_rate_hz",
          "trigger_sample_index", "time_reference_status", "channel_units"]].T)

print("\n== 4. load a waveform into a DataFrame")
df = access.load_waveform(wf.waveform_id.iloc[0], con=con)
print(df.shape, df.attrs["channel_units"]); print(df.head(3)); print(df.iloc[[1096, 1097, 1098]])
print("max |Tran| =", df["Tran"].abs().max(), "at t =", df.loc[df["Tran"].abs().idxmax(), "time_s"], "s")

print("\n== 5. reported vs waveform-derived")
print(access.compare_reported_vs_waveform(con, ev)[
    ["channel_native", "metric", "reported_value", "waveform_value", "difference", "tolerance", "status"]])

print("\n== 6. provenance and quality flags")
prov = access.provenance(con, ev)
print(prov["sources"][["relative_path", "doc_type", "parse_status", "parser_version"]])
print(prov["flags"][["severity", "code", "status", "message"]])
print(prov["assertions"].head(8)[["entity_type", "field_name", "value_original", "locator"]])

# --- Milestone 3 ------------------------------------------------------------------------------------------------
import hashlib  # noqa: E402

out_dir = access._out(con)                    # the data directory of the current snapshot

print("\n== 7. engineering assets (physical identity = SHA-256 of the original bytes)")
assets = con.execute("SELECT asset_id, asset_kind, media_type, size_bytes, width_px, height_px, storage_path "
                     "FROM engineering_assets ORDER BY asset_id").df()
print(assets.assign(asset_id=assets.asset_id.str[:12]))

print("\n== 8. engineering template occurrences (view engineering_templates)")
print(con.execute("SELECT event_id, worksheet_or_part, worksheet_index, package_part, anchor, context_labels, "
                  "asset_id[:12] AS asset FROM engineering_templates ORDER BY worksheet_index, anchor").df())

print("\n== 9. source assertions (source-specific, never merged): times and report readings")
print(con.execute("SELECT s.doc_type, a.field_name, a.value_original, a.locator FROM field_assertions a "
                  "JOIN source_registry s USING (source_id) WHERE a.field_name IN ('instrument_event_datetime',"
                  "'event_file_name_datetime','detonation_time','planned_detonation_time','report.vibration_reading') "
                  "ORDER BY a.field_name, s.doc_type").df())

print("\n== 10. open review flags")
print(con.execute("SELECT severity, code, subject[:14] AS subject FROM review_flags WHERE status='open' "
                  "ORDER BY severity, code").df())

print("\n== 11. quality dimensions and default research eligibility")
print(con.execute("SELECT * FROM event_research_eligibility").df().T)

print("\n== 12. every stored asset and waveform path resolves to a valid file")
bad = []
for r in assets.itertuples():
    p = out_dir / r.storage_path
    if not p.is_file() or p.stat().st_size != r.size_bytes or hashlib.sha256(p.read_bytes()).hexdigest() != r.asset_id:
        bad.append(str(p))
for (path,) in con.execute("SELECT waveform_path FROM waveform_registry").fetchall():
    if not (out_dir / path).is_file():
        bad.append(path)
print("assets checked:", len(assets), "| waveform files checked:", con.execute("SELECT count(*) FROM waveform_registry").fetchone()[0],
      "| invalid:", bad or "none")
assert not bad