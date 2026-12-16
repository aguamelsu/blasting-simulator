"""Build the Milestone-2 tables from cached extractions (pure function of registry + cache + waveform files).

Tables rebuilt on every run (deterministic, stable identifiers): instruments,
deployments, deployment_measurements, measurement_reconciliation,
waveform_registry, field_assertions. Facts of sources that are currently
unavailable still contribute because extractions come from the cache.

Identity rules
* instrument_id   = '<vendor>:<serial>'
* deployment_id   = '<event_id>__<instrument_id>'       (one per event and instrument)
* waveform_id     = '<event_id>__<fingerprint[:16]>'     (numerical identity within an event)
Waveforms are never merged across events; two files with identical numbers in
one event are duplicate exports of one recording.

Nothing is assumed: a waveform is linked to a deployment only if its own header
names the instrument, or if its peaks independently corroborate exactly one
reported recording; otherwise it stays 'unresolved' (flagged). Units and
channel roles come from header evidence or from the corroborating report.
"""

from __future__ import annotations

import datetime as dt
import hashlib
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from . import curate, historical, reconcile, units, waveforms
from .extractors import prediction_transcription
from .extract import Entry
from .extractors.register_xlsx import DOC_TYPE as REGISTER
from .flags import Detection, _d
from .schemas import empty_dataset

PRECEDENCE = {"instantel_csv_full_header": 0, "instantel_event_report_pdf": 1}
ACQ_FIELDS = ("sample_rate_hz", "pretrigger_s", "record_time_s", "trigger_source", "trigger_level_geo_in_s",
              "trigger_level_mic_psi", "instrument_version_text", "calibration_date", "component_scheme")
SEQUENCE_CONVENTION = "pretrigger_plus_record_time"   # Instantel: n = rate * (pretrigger + record time)
DERIVED_TABLES = ("instruments", "deployments", "deployment_measurements", "measurement_reconciliation",
                  "waveform_registry", "field_assertions", "event_geometry", "engineering_assets",
                  "engineering_asset_occurrences", "historical_measurements")


@dataclass
class Derived:
    tables: dict[str, list[dict[str, Any]]]
    detections: list[Detection] = field(default_factory=list)
    event_updates: dict[str, dict[str, Any]] = field(default_factory=dict)          # curated events columns
    assoc_updates: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)


def _same(a: Any, b: Any) -> bool:
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) <= 1e-9
    return a == b


def _aid(entity_type: str, entity_id: str, field_name: str, source_id: str, locator: str) -> str:
    return hashlib.sha1(f"{entity_type}|{entity_id}|{field_name}|{source_id}|{locator}".encode("utf-8")).hexdigest()


def _fmt(value: float, original_text: str | None, factor_is_identity: bool) -> str:
    return original_text if (factor_is_identity and original_text is not None) else repr(value)


def _normalised(a: Any) -> tuple[str | None, str | None]:
    """(normalised value, standard unit) of an assertion: converted only when its unit is documented."""
    norm, ustd = a.value_normalized, a.unit_standard
    if a.unit_original and a.value_normalized is not None:
        try:
            v = float(a.value_normalized)
            std, ustd2, _note = units.standardize(v, a.unit_original)
            if ustd2 is not None:
                ident = abs((std or 0) - v) < 1e-15
                norm, ustd = _fmt(std, a.value_normalized, ident), ustd2
        except ValueError:
            pass
    return norm, ustd


def _name_compatible(column: str, reported: str) -> bool:
    c, r = column.lower(), reported.lower()
    return c == r or (c.startswith("mic") and r.startswith("mic"))

def _semantics(e: Entry) -> dict[str, Any]:
    """Semantic attributes of a waveform file that identify WHAT was recorded (not the numbers)."""
    ex = e.extraction
    wf = ex.waveform
    sem: dict[str, Any] = {"channels": tuple(wf.get("columns") or ())}
    if ex.instrument:
        sem["instrument"] = f"{ex.instrument['vendor']}:{ex.instrument['serial']}"
    for ch, role in (wf.get("channel_roles") or {}).items():
        sem[f"role.{ch}"] = (role.get("role"), role.get("unit"))
    for k in ("sample_rate_hz", "pretrigger_s", "record_time_s"):
        if k in ex.acquisition:
            sem[k] = ex.acquisition[k]
    return sem


def _conflicts(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Two attribute sets conflict only where BOTH state a value and the values differ (absence is not conflict)."""
    return any(not _same(a[k], b[k]) for k in a.keys() & b.keys())


def _partition(members: list[tuple[str, Entry]]) -> list[dict[str, Any]]:
    """Split files with identical numerical content into physical-recording classes.

    Files stating metadata are grouped when compatible. Metadata-free files (stripped exports) join the
    single compatible class if there is exactly one; with several classes they are NOT assigned to any
    (that would be an automatic resolution of an ambiguous association) and form their own class.
    """
    rich = [m for m in members if len(_semantics(m[1])) > 1]
    bare = [m for m in members if m not in rich]
    classes: list[dict[str, Any]] = []
    for m in rich:
        s = _semantics(m[1])
        for cl in classes:
            if not _conflicts(cl["sem"], s):
                cl["members"].append(m)
                cl["sem"].update(s)
                break
        else:
            classes.append({"members": [m], "sem": dict(s)})
    for m in bare:
        s = _semantics(m[1])
        if not classes:
            classes.append({"members": [m], "sem": dict(s)})
        elif len(classes) == 1 and not _conflicts(classes[0]["sem"], s):
            classes[0]["members"].append(m)
        else:
            tgt = next((c for c in classes if c.get("bare")), None)
            if tgt is None:
                classes.append({"members": [m], "sem": dict(s), "bare": True})
            else:
                tgt["members"].append(m)
    return classes

def build(tables: dict[str, list[dict[str, Any]]], entries: dict[str, Entry], output_dir: Path,
          run_id: str, with_history: bool = False) -> Derived:
    """``with_history``: also derive the sources that belong to no event (development schema 4.dev-m6.1 only)."""
    out = empty_dataset()
    det: list[Detection] = []
    prior_run = {a["assertion_id"]: a["extracted_run_id"] for a in tables.get("field_assertions", [])}

    assoc: dict[str, list[str]] = defaultdict(list)
    for a in tables["source_event_associations"]:
        assoc[a["event_id"]].append(a["source_id"])

    instruments: dict[str, dict] = {}
    deployments: dict[str, dict] = {}
    measurements: dict[tuple, dict] = {}
    reconciliation: list[dict] = []
    waveform_rows: dict[str, dict] = {}
    assertions: dict[str, dict] = {}
    fp_events: dict[str, set[str]] = defaultdict(set)
    sid_wid: dict[tuple[str, str], str] = {}
    event_updates: dict[str, dict[str, Any]] = {}
    assoc_updates: dict[tuple[str, str], dict[str, Any]] = {}
    geometry: list[dict] = []
    occurrences: dict[str, dict] = {}
    asset_info: dict[str, dict] = {}
    prior_assets = {a["asset_id"]: a["first_run_id"] for a in tables.get("engineering_assets", [])}
    prior_occ = {a["occurrence_id"]: a["first_run_id"] for a in tables.get("engineering_asset_occurrences", [])}

    for event_id in sorted(assoc):
        items = sorted(((sid, entries[sid]) for sid in set(assoc[event_id]) if sid in entries),
                       key=lambda it: (PRECEDENCE.get(it[1].doc_type, 9), it[0]))
        for sid, e in items:
            if e.doc_type == REGISTER:
                det.append(_d(event_id, "warning", "HISTORICAL_REGISTER_IN_EVENT_FOLDER", sid,
                              "A multi-event register was found in an event folder. None of its values is attributed "
                              "to this event; place it in the historical register directory."))
        items = [(sid, e) for sid, e in items if e.doc_type != REGISTER]
        # ---- document-level flags ------------------------------------------------
        for sid, e in items:
            if e.extraction is None:
                known = e.doc_type not in ("unknown", "pdf_other", "csv_other", "text_other", "zip_other")
                det.append(_d(event_id, "info", "DOCUMENT_NOT_EXTRACTED", sid,
                              f"Document type '{e.doc_type}' is " + ("recognised but its extractor is not implemented yet"
                                                                    if known else "not recognised") + "; registered only."))
            elif e.extraction.warnings:
                det.append(_d(event_id, "info", "EXTRACTION_INCOMPLETE", sid,
                              f"{e.doc_type}: " + "; ".join(e.extraction.warnings)))
            if e.extraction is not None and e.extraction.diagnostics:
                # M7 R4: a recognizable document whose measurement evidence is incomplete. Everything readable was
                # kept; what was not is named here. Never a failure and never a qualified measurement.
                det.append(_d(event_id, "warning", "PARTIAL_EXTRACTION", sid,
                              f"{e.doc_type} was extracted PARTIALLY (readable fields and raw values kept, no "
                              "measurement created from the incomplete evidence): " +
                              "; ".join(f"{d['code']} at {d['locator']}: {d['message']}"
                                        for d in e.extraction.diagnostics)))

        # ---- instruments and deployments -------------------------------------------
        dep_sources: dict[str, list[tuple[str, Entry]]] = defaultdict(list)
        for sid, e in items:
            ex = e.extraction
            if ex and ex.instrument:
                iid = f"{ex.instrument['vendor']}:{ex.instrument['serial']}"
                instruments.setdefault(iid, {"instrument_id": iid, "vendor": ex.instrument["vendor"],
                                             "model": None, "serial_number": ex.instrument["serial"]})
                dep_sources[f"{event_id}__{iid}"].append((sid, e))
        for dep_id, srcs in sorted(dep_sources.items()):
            iid = dep_id.split("__", 1)[1]
            merged: dict[str, Any] = {}
            for fld in ACQ_FIELDS:
                vals = [(sid, e.extraction.acquisition[fld]) for sid, e in srcs if fld in e.extraction.acquisition]
                if vals:
                    merged[fld] = vals[0][1]
                    for sid, v in vals[1:]:
                        if not _same(vals[0][1], v):
                            det.append(_d(event_id, "warning", "ACQUISITION_METADATA_CONFLICT", f"{dep_id}|{fld}",
                                          f"{fld}: {vals[0][1]!r} (source {vals[0][0][:12]}) vs {v!r} "
                                          f"(source {sid[:12]}); first by precedence kept, both in field_assertions."))
            deployments[dep_id] = {
                "deployment_id": dep_id, "event_id": event_id, "instrument_id": iid,
                "component_scheme": merged.get("component_scheme"),
                "sensor_latitude_deg": None, "sensor_longitude_deg": None,
                "distance_to_blast_m": None, "distance_basis": None,
                "instrument_version_text": merged.get("instrument_version_text"),
                "calibration_date": dt.date.fromisoformat(merged["calibration_date"]) if "calibration_date" in merged else None,
                "sample_rate_hz": merged.get("sample_rate_hz"), "pretrigger_s": merged.get("pretrigger_s"),
                "record_time_s": merged.get("record_time_s"), "trigger_source": merged.get("trigger_source"),
                "trigger_level_geo_in_s": merged.get("trigger_level_geo_in_s"),
                "trigger_level_mic_psi": merged.get("trigger_level_mic_psi"),
                "recording_count": 0, "max_component_ppv_reported_in_s": None,
                "max_component_ppv_reported_channel": None, "max_component_ppv_waveform_in_s": None,
                "max_component_ppv_waveform_channel": None, "ppv_difference_in_s": None,
                "ppv_precision_in_s": None, "ppv_validation_status": "not_available", "has_waveform": False,
            }

        # ---- recordings of one deployment whose acquisition setups disagree: possible distinct deployments ----------
        for dep_id, srcs in sorted(dep_sources.items()):
            by_ref: dict[str, dict[str, Any]] = defaultdict(dict)
            for sid, e in srcs:
                for fld in ACQ_FIELDS:
                    if fld in e.extraction.acquisition:
                        by_ref[e.extraction.recording_ref or "-"].setdefault(fld, e.extraction.acquisition[fld])
            diffs = sorted(f for f in ACQ_FIELDS if len({repr(v[f]) for v in by_ref.values() if f in v}) > 1)
            if len(by_ref) > 1 and diffs:
                det.append(_d(event_id, "warning", "DEPLOYMENT_SETUP_CONFLICT", dep_id,
                              f"Recordings {sorted(by_ref)} of {dep_id} state different setup values ({", ".join(diffs)}): "
                              "they may be DISTINCT deployments of the same instrument. Kept as one deployment (not merged "
                              "silently, not split without evidence); per-recording values are in deployment_measurements and "
                              "field_assertions."))

        # ---- reported measurements -------------------------------------------------
        reported: dict[tuple[str, str], dict[tuple[str, str], list[dict]]] = defaultdict(lambda: defaultdict(list))
        for dep_id, srcs in sorted(dep_sources.items()):
            for sid, e in srcs:
                for m in e.extraction.measurements:
                    std, ustd, note = units.standardize(m.value, m.unit)
                    row = {"deployment_id": dep_id, "recording_ref": m.recording_ref, "origin": "instrument_reported",
                           "channel_native": m.channel_native, "metric": m.metric, "source_id": sid,
                           "waveform_id": None, "value": m.value, "unit": m.unit, "value_standardized": std,
                           "unit_standardized": ustd, "conversion_note": note, "sample_index": None,
                           "locator": m.locator}
                    key = (dep_id, m.recording_ref, "instrument_reported", m.channel_native, m.metric, sid)
                    if key not in measurements:
                        measurements[key] = row
                        reported[(dep_id, m.recording_ref)][(m.channel_native, m.metric)].append(
                            {"row": row, "decimals": m.decimals})

        # reported values disagreeing between sources
        for (dep_id, ref), by_key in reported.items():
            for (ch, metric), lst in by_key.items():
                if len(lst) > 1:
                    base = lst[0]
                    for other in lst[1:]:
                        tol = 10.0 ** -base["decimals"] + 10.0 ** -other["decimals"]
                        a, b = base["row"]["value_standardized"], other["row"]["value_standardized"]
                        if a is not None and b is not None and abs(a - b) > tol + reconcile.EPS:
                            det.append(_d(event_id, "warning", "REPORTED_VALUE_CONFLICT",
                                          f"{dep_id}|{ref}|{ch}|{metric}",
                                          f"Reported {metric} for {ch}: {a} vs {b} from different sources."))

        # ---- timestamp conflicts / distance placeholder ------------------------------
        stamps: dict[tuple[str, str], list[tuple[str, str, str]]] = defaultdict(list)
        for dep_id, srcs in sorted(dep_sources.items()):
            for sid, e in srcs:
                ref = e.extraction.recording_ref or "-"
                for a in e.extraction.assertions:
                    if a.field_name in ("instrument_event_datetime", "event_file_name_datetime") and a.value_normalized:
                        stamps[(dep_id, ref)].append((a.value_normalized, a.field_name, sid))
                    if a.field_name == "gps_distance" and a.value_normalized is not None:
                        try:
                            zero = float(a.value_normalized) == 0.0
                        except ValueError:
                            zero = False
                        if zero:
                            det.append(_d(event_id, "info", "INSTRUMENT_DISTANCE_UNVERIFIED", f"{dep_id}|{sid}",
                                          f"Instrument document states distance {a.value_original!r}; not stored as a "
                                          "distance (value looks like an unset field). Verify against an independent source."))
        for (dep_id, ref), vals in stamps.items():
            if len({v[0] for v in vals}) > 1:
                det.append(_d(event_id, "warning", "INSTRUMENT_TIMESTAMP_CONFLICT", f"{dep_id}|{ref}",
                              "Instrument-documented timestamps differ and were NOT resolved: " +
                              "; ".join(f"{f}={v} (source {s[:12]})" for v, f, s in sorted(set(vals))) + "."))

        # ---- waveforms -----------------------------------------------------------------
        groups: dict[str, list[tuple[str, Entry]]] = defaultdict(list)
        for sid, e in items:
            if e.extraction and e.extraction.waveform:
                groups[e.extraction.waveform["fingerprint"]].append((sid, e))
        recordings: list[tuple[str, str, list[tuple[str, Entry]]]] = []
        for fp, members in sorted(groups.items()):
            members.sort(key=lambda m: (0 if m[1].doc_type == "instantel_csv_full_header" else 1, m[0]))
            classes = _partition(members)
            if len(classes) == 1:
                recordings.append((f"{event_id}__{fp[:16]}", fp, classes[0]["members"]))
                continue
            # Identical numbers but conflicting semantics: NOT one physical recording. The numerical file is
            # shared (content-addressed); each semantic class is a separate recording with its own id.
            detail = "; ".join(f"[{i + 1}] " + ", ".join(f"{k}={v}" for k, v in sorted(c["sem"].items(), key=str))
                               + " (" + ", ".join(m[0][:12] for m in c["members"]) + ")" for i, c in enumerate(classes))
            det.append(_d(event_id, "warning", "WAVEFORM_METADATA_CONFLICT", f"{event_id}__{fp[:16]}",
                          "Files with identical numerical samples carry conflicting channel/instrument/acquisition "
                          "metadata, so they are registered as SEPARATE recordings sharing one stored sample file; "
                          "no association was assumed: " + detail))
            for c in classes:
                tag = hashlib.sha1(repr(sorted(c["sem"].items(), key=str)).encode("utf-8")).hexdigest()[:6]
                recordings.append((f"{event_id}__{fp[:16]}__{tag}", fp, c["members"]))
        for wid, fp, members in recordings:
            canon_sid, canon = members[0]
            wf = canon.extraction.waveform
            try:
                columns, arr = waveforms.read_samples(output_dir, wf["path"])
                problem = None if waveforms.fingerprint(arr) == fp else "content fingerprint mismatch"
            except Exception as exc:  # noqa: BLE001
                columns, arr, problem = [], np.empty((0, 0)), f"unreadable: {exc}"
            if problem:
                det.append(_d(event_id, "error", "WAVEFORM_FILE_INVALID", wid,
                              f"Stored waveform file {wf['path']} is invalid ({problem}); recording not registered."))
                continue
            # The shared Parquet keeps the column names of whichever file wrote it first; the recording's own
            # native names (semantics) come from its canonical source file.
            own = list(wf.get("columns") or [])
            if len(own) == len(columns):
                columns = own
            fp_events[fp].add(event_id)
            for m_sid, _m in members:
                sid_wid[(event_id, m_sid)] = wid
            dec = dict(zip(columns, wf["decimals"]))
            full = [m for m in members if m[1].doc_type == "instantel_csv_full_header"]

            link, dep_id, evidence, ref, roles, acq, acq_src = "unresolved", None, None, None, {}, {}, None
            serials = {f"{m[1].extraction.instrument['vendor']}:{m[1].extraction.instrument['serial']}"
                       for m in members if m[1].extraction.instrument}
            if len(serials) == 1:
                iid = next(iter(serials))
                dep_id = f"{event_id}__{iid}"
                link, evidence = "documented_in_file", f"instrument named in the file header ({iid})"
                ref = full[0][1].extraction.recording_ref if full else None
                roles = dict(full[0][1].extraction.waveform["channel_roles"]) if full else {}
                acq, acq_src = (dict(full[0][1].extraction.acquisition), "csv_header")
            elif len(serials) > 1:
                evidence = "conflicting instrument serials in duplicate files: " + ", ".join(sorted(serials))
            else:
                # corroborate against reported recordings of this event (peaks must match independently)
                absmax = {c: float(np.abs(arr[:, i]).max()) for i, c in enumerate(columns)}
                matches = []
                for (cand_dep, cand_ref), by_key in sorted(reported.items()):
                    ppv_req = [(ch, lst[0]) for (ch, metric), lst in by_key.items() if metric == "ppv"]
                    pr_req = [(ch, lst[0]) for (ch, metric), lst in by_key.items() if metric == "peak_pressure"]
                    if not ppv_req:
                        continue
                    cand_roles, ok, notes = {}, True, []
                    for ch, item in ppv_req + pr_req:
                        row = item["row"]
                        is_press = row["metric"] == "peak_pressure"
                        col = next((c for c in columns if (_name_compatible(c, ch) if is_press else c.lower() == ch.lower())), None)
                        if col is None:
                            ok = False
                            break
                        tol, _ = reconcile.tolerance("peak_pressure" if is_press else "ppv", item["decimals"], dec[col], None)
                        if abs(absmax[col] - row["value"]) > tol + reconcile.EPS:
                            ok = False
                            break
                        cand_roles[col] = {"role": "pressure" if is_press else "velocity", "unit": row["unit"],
                                           "alias": ch if ch != col else None,
                                           "basis": f"max |sample| {absmax[col]:g} matches reported {ch} {row['value']:g} {row['unit']}"}
                        notes.append(f"{col}: {absmax[col]:g} vs reported {row['value']:g} {row['unit']}")
                    if ok:
                        matches.append((cand_dep, cand_ref, cand_roles, notes))
                if len(matches) == 1:
                    dep_id, ref, roles, notes = matches[0]
                    link = "corroborated_by_report"
                    evidence = "peaks independently match the instrument report: " + "; ".join(notes)
                    acq = {k: deployments[dep_id][k] for k in
                           ("sample_rate_hz", "pretrigger_s", "record_time_s", "trigger_source")
                           if deployments[dep_id][k] is not None}
                    acq_src = "instrument_report"
                    ref = None if ref == "-" else ref
                elif len(matches) > 1:
                    evidence = f"ambiguous: peaks match {len(matches)} reported recordings; not resolved"
                else:
                    evidence = ("no instrument report in this event matches the peaks of the waveform"
                                if reported else "no instrument report available in this event to corroborate")

            rate, pre, rec = acq.get("sample_rate_hz"), acq.get("pretrigger_s"), acq.get("record_time_s")
            n = int(arr.shape[0])
            expected = round(rate * (pre + rec)) if None not in (rate, pre, rec) else None
            convention = SEQUENCE_CONVENTION if expected is not None else None
            trigger_idx, tstatus = None, "not_established"
            if expected is not None and n == expected:
                trigger_idx, tstatus = round(pre * rate), "documented_convention"
            elif expected is not None:
                det.append(_d(event_id, "warning", "WAVEFORM_SAMPLE_COUNT_MISMATCH", wid,
                              f"{n} samples but documented rate x (pre-trigger + record time) = {expected}; "
                              "time reference not established."))
            if rate is None or link == "unresolved":
                det.append(_d(event_id, "info" if link != "unresolved" else "warning",
                              "WAVEFORM_DEPLOYMENT_UNRESOLVED" if link == "unresolved" else "WAVEFORM_METADATA_MISSING", wid,
                              (f"Recording not linked to a deployment: {evidence}. Acquisition metadata, units and time "
                               "reference are not established; nothing was assumed.") if link == "unresolved"
                              else "Sample rate not documented; time reference not established."))
            if len(members) > 1:
                det.append(_d(event_id, "info", "DUPLICATE_WAVEFORM_EXPORT", wid,
                              "Identical numerical content in several files of this event (full-header/stripped copies "
                              "or duplicate exports): " + ", ".join(m[1].extraction.waveform["format_variant"] + ":" + m[0][:12]
                                                                    for m in members)))
            channel_units = "|".join((roles.get(c) or {}).get("unit") or "" for c in columns)
            waveform_rows[wid] = {
                "waveform_id": wid, "event_id": event_id, "deployment_id": dep_id, "deployment_link_status": link,
                "deployment_link_evidence": evidence, "source_id": canon_sid,
                "duplicate_source_ids": "|".join(sorted(m[0] for m in members[1:])) or None,
                "format_variant": wf["format_variant"], "recording_ref": ref, "n_samples": n,
                "sample_rate_hz": rate, "pretrigger_s": pre, "record_time_s": rec,
                "sample_count_convention": convention, "expected_n_samples": expected,
                "trigger_sample_index": trigger_idx, "time_reference_status": tstatus,
                "channel_names": "|".join(columns), "channel_units": channel_units if any(channel_units.split("|")) else None,
                "units_original": next((m[1].extraction.waveform["units_original"] for m in members
                                        if m[1].extraction.waveform.get("units_original")), None),
                "acquisition_metadata_source": acq_src if rate is not None else None,
                "content_fingerprint": fp, "waveform_path": wf["path"],
            }

            # ---- waveform-derived measurements (raw samples, no filtering/resampling/baseline) ----
            if dep_id is None:
                continue
            deployments[dep_id]["has_waveform"] = True
            rref = ref or "-"

            def add_derived(ch, metric, value, unit, idx):
                std, ustd, note = units.standardize(value, unit)
                key = (dep_id, rref, "waveform_derived", ch, metric, canon_sid)
                measurements[key] = {
                    "deployment_id": dep_id, "recording_ref": rref, "origin": "waveform_derived", "channel_native": ch,
                    "metric": metric, "source_id": canon_sid, "waveform_id": wid, "value": value, "unit": unit,
                    "value_standardized": std, "unit_standardized": ustd, "conversion_note": note,
                    "sample_index": idx, "locator": f"waveform:{wid}"}

            def t_rel(idx):
                return (idx - trigger_idx) / rate if trigger_idx is not None else None

            # Component peaks are computed independently per channel; they need not occur at the same
            # sample. The vector sum is a per-sample magnitude and is a different quantity.
            chan_dec: dict[str, int] = {}
            cands: dict[str, list[float]] = {}

            def peak_times(series, d):
                """Times of every sample within one printed-resolution unit of the maximum: the peak
                position is ambiguous at that level (e.g. two near-tied local maxima)."""
                if trigger_idx is None:
                    return []
                return [t_rel(j) for j in reconcile.candidate_indices(series, d)]

            vel = [(i, c) for i, c in enumerate(columns) if (roles.get(c) or {}).get("role") == "velocity"]
            for i, c in vel:
                series = np.abs(arr[:, i])
                idx = int(series.argmax())
                name = roles[c].get("alias") or c
                chan_dec[name] = dec[c]
                cands[name] = peak_times(series, dec[c])
                add_derived(name, "ppv", float(series[idx]), roles[c]["unit"], idx)
                if (t := t_rel(idx)) is not None:
                    add_derived(name, "time_of_peak", t, "s", idx)
            if len(vel) >= 2 and len({roles[c]["unit"] for _, c in vel}) == 1:
                mag = np.sqrt(np.sum(arr[:, [i for i, _ in vel]] ** 2, axis=1))
                idx = int(mag.argmax())
                chan_dec["VectorSum"] = min(dec[c] for _, c in vel)
                cands["VectorSum"] = peak_times(mag, chan_dec["VectorSum"])
                add_derived("VectorSum", "vector_sum", float(mag[idx]), roles[vel[0][1]]["unit"], idx)
                if (t := t_rel(idx)) is not None:
                    add_derived("VectorSum", "time_of_peak", t, "s", idx)
            for i, c in enumerate(columns):
                if (roles.get(c) or {}).get("role") == "pressure":
                    series = np.abs(arr[:, i])
                    idx = int(series.argmax())
                    name = roles[c].get("alias") or c
                    chan_dec[name] = dec[c]
                    cands[name] = peak_times(series, dec[c])
                    add_derived(name, "peak_pressure", float(series[idx]), roles[c]["unit"], idx)
                    if (t := t_rel(idx)) is not None:
                        add_derived(name, "time_of_peak", t, "s", idx)
            waveform_rows[wid]["_chan_dec"] = chan_dec
            waveform_rows[wid]["_cands"] = cands

        # ---- reconciliation ------------------------------------------------------------
        ev_deps = {d for d, dep in deployments.items() if dep["event_id"] == event_id}
        derived_idx = {(k[0], k[1], k[3], k[4]): row for k, row in measurements.items()
                       if k[2] == "waveform_derived" and k[0] in ev_deps}
        for (dep_id, ref), by_key in sorted(reported.items()):
            for (ch, metric), lst in sorted(by_key.items()):
                if metric not in reconcile.RECONCILABLE:
                    continue
                for item in lst:
                    r = item["row"]
                    derived = derived_idx.get((dep_id, ref, ch, metric))
                    rec = {"deployment_id": dep_id, "recording_ref": ref, "channel_native": ch, "metric": metric,
                           "reported_source_id": r["source_id"], "waveform_id": None, "reported_value": r["value_standardized"],
                           "waveform_value": None, "difference": None, "tolerance": None, "tolerance_basis": None,
                           "unit": r["unit_standardized"] or r["unit"], "status": "reported_only"}
                    if derived is not None and r["value_standardized"] is not None and derived["value_standardized"] is not None:
                        w = waveform_rows[derived["waveform_id"]]
                        d_wf = w["_chan_dec"].get(ch, 4)
                        wf_value = derived["value_standardized"]
                        if metric == "time_of_peak":
                            res = reconcile.compare_peak_time(
                                r["value_standardized"], item["decimals"], w["_cands"].get(ch, []), wf_value,
                                w["sample_rate_hz"], d_wf)
                            tol, basis, wf_value = res["tolerance"], res["basis"], res["waveform_value"]
                        else:
                            tol, basis = reconcile.tolerance(metric, item["decimals"], d_wf, w["sample_rate_hz"])
                        if tol is not None:
                            diff, status = reconcile.compare(r["value_standardized"], wf_value, tol)
                            rec.update(waveform_id=derived["waveform_id"], waveform_value=wf_value,
                                       difference=diff, tolerance=tol, tolerance_basis=basis, status=status)
                            if status == "mismatch":
                                det.append(_d(event_id, "warning", "MEASUREMENT_MISMATCH",
                                              f"{dep_id}|{ref}|{ch}|{metric}|{r['source_id'][:12]}",
                                              f"{metric} {ch}: reported {r['value_standardized']:g} vs waveform-derived "
                                              f"{derived['value_standardized']:g} (difference {diff:+.6g} > tolerance {tol:.6g})."))
                    reconciliation.append(rec)

        # ---- event-level curation (Milestone 3) ---------------------------------------------------------
        ev_dep_ids = {d for d, dep in deployments.items() if dep["event_id"] == event_id}
        rep_ppv, rep_other = [], []
        for (dep_id, ref), by_key in reported.items():
            for (ch, metric), lst in by_key.items():
                for it in lst:
                    r = it["row"]
                    label = f"{entries[r['source_id']].doc_type} {r['source_id'][:12]}"
                    item = {"deployment_id": dep_id, "channel_native": ch, "metric": metric, "decimals": it["decimals"],
                            "value_standardized": r["value_standardized"], "source_label": label}
                    if metric == "ppv" and ch != "VectorSum":
                        rep_ppv.append(item)
                    elif metric in ("zero_crossing_frequency", "dominant_frequency", "reported_frequency"):
                        rep_other.append(item)
        upd, aup, cdet, geom = curate.curate_event(event_id, items, rep_ppv, rep_other)
        event_updates[event_id] = upd
        assoc_updates.update(aup)
        geometry += geom
        note = (f" Event-level assessment (events.detonation_time_status={upd.get('detonation_time_status')}): {upd['detonation_time_basis']}" if "detonation_time_basis" in upd else
                " No other clock time is documented.")
        for dd in det:
            if dd["event_id"] == event_id and dd["code"] == "INSTRUMENT_TIMESTAMP_CONFLICT":
                dd["message"] += note + " The instrument-document conflict itself remains unresolved."
        det += cdet

        # ---- engineering assets: physical identity (content hash) vs occurrences -------------------------------
        ev_assets: dict[str, list[dict]] = defaultdict(list)
        for sid, e in items:
            if not e.extraction:
                continue
            for a in e.extraction.assets:
                if not a.get("path"):
                    continue
                oid = hashlib.sha1("|".join(str(x) for x in (
                    event_id, sid, a["container_kind"], a.get("container_name"), a.get("package_part"), a.get("anchor"),
                    a.get("object_name"))).encode("utf-8")).hexdigest()
                asset_info.setdefault(a["sha256"], a)
                occurrences[oid] = {
                    "occurrence_id": oid, "asset_id": a["sha256"], "event_id": event_id, "source_id": sid,
                    "container_kind": a["container_kind"], "container_name": a.get("container_name"),
                    "worksheet_index": a.get("worksheet_index"), "package_part": a.get("package_part"),
                    "anchor": a.get("anchor"), "object_name": a.get("object_name"), "alt_text": a.get("alt_text"),
                    "context_labels": a.get("context_labels"), "classification": a["classification"],
                    "classification_basis": a["classification_basis"], "documentation_stage": a.get("documentation_stage"),
                    "template_revision_label": a.get("template_revision_label"),
                    "first_run_id": prior_occ.get(oid, run_id)}
                ev_assets[a["sha256"]].append({"sid": sid, "cls": a["classification"]})
        for sid in sorted({o["source_id"] for o in occurrences.values() if o["event_id"] == event_id}):
            unc = [o for o in occurrences.values() if o["event_id"] == event_id and o["source_id"] == sid
                   and o["classification"] == "unclassified"]
            if unc:
                det.append(_d(event_id, "info", "ASSET_UNCLASSIFIED", sid[:12],
                              f"{len(unc)} asset occurrence(s) in {entries[sid].doc_type} {sid[:12]} have no explicit label/name/"
                              "alt text identifying their content and stay 'unclassified' (preserved unchanged): " +
                              "; ".join(sorted({f"{o['container_name']} {o['anchor']}" for o in unc})[:8])))
        for sha, occs in ev_assets.items():
            srcs_ = {o["sid"] for o in occs}
            if len(srcs_) > 1:
                det.append(_d(event_id, "info", "ASSET_DUPLICATE_WITHIN_EVENT", sha[:16],
                              f"Identical asset content {sha[:16]} occurs in {len(srcs_)} different source documents of this event "
                              "(stored once; each occurrence kept)."))

    # ---- assets shared across events (never merged: occurrences stay per event) --------------------------------
    for sha in sorted({o["asset_id"] for o in occurrences.values()}):
        evs = sorted({o["event_id"] for o in occurrences.values() if o["asset_id"] == sha})
        if len(evs) > 1 and not all(o["classification"] == "company_logo" for o in occurrences.values() if o["asset_id"] == sha):
            for ev in evs:
                det.append(_d(ev, "info", "ASSET_SHARED_ACROSS_EVENTS", sha[:16],
                              f"Asset {sha[:16]} occurs in several events ({', '.join(evs)}); one stored copy, "
                              "separate occurrences, events NOT merged."))

    # ---- deployment-level summary ---------------------------------------------------------
    by_dep_rows: dict[str, list[dict]] = defaultdict(list)
    for row in measurements.values():
        by_dep_rows[row["deployment_id"]].append(row)
    for dep_id, dep in deployments.items():
        rows = by_dep_rows.get(dep_id, [])
        refs = {r["recording_ref"] for r in rows}
        dep["recording_count"] = len(refs)
        if len(refs) > 1:
            det.append(_d(dep["event_id"], "info", "MULTIPLE_RECORDINGS_PER_DEPLOYMENT", dep_id,
                          f"{len(refs)} recordings ({', '.join(sorted(refs))}) are treated as ONE deployment; "
                          "verify they are not distinct deployments. Per-recording values are in deployment_measurements."))
        if not dep["has_waveform"] and rows:
            det.append(_d(dep["event_id"], "info", "DEPLOYMENT_WITHOUT_WAVEFORM", dep_id,
                          "Reported measurements exist but no raw waveform is linked to this deployment."))
        n_wf = len({r["waveform_id"] for r in rows if r["origin"] == "waveform_derived"})
        if len(refs) > 1 or n_wf > 1:
            continue
        rep = [r for r in rows if r["origin"] == "instrument_reported" and r["metric"] == "ppv" and r["channel_native"] != "VectorSum"]
        wfd = [r for r in rows if r["origin"] == "waveform_derived" and r["metric"] == "ppv"]
        if rep:
            first_src = sorted({r["source_id"] for r in rep},
                               key=lambda s: (PRECEDENCE.get(entries[s].doc_type, 9) if s in entries else 9, s))[0]
            rep = [r for r in rep if r["source_id"] == first_src and r["value_standardized"] is not None]
        if rep:
            best = max(rep, key=lambda r: r["value_standardized"])
            dep["max_component_ppv_reported_in_s"], dep["max_component_ppv_reported_channel"] = (
                best["value_standardized"], best["channel_native"])
        wfd = [r for r in wfd if r["value_standardized"] is not None]
        if wfd:
            best_w = max(wfd, key=lambda r: r["value_standardized"])
            dep["max_component_ppv_waveform_in_s"], dep["max_component_ppv_waveform_channel"] = (
                best_w["value_standardized"], best_w["channel_native"])
        if rep and wfd:
            rec = next((x for x in reconciliation if x["deployment_id"] == dep_id and x["metric"] == "ppv"
                        and x["channel_native"] == dep["max_component_ppv_reported_channel"] and x["tolerance"] is not None), None)
            tol = rec["tolerance"] if rec else 2e-4
            diff, status = reconcile.compare(dep["max_component_ppv_reported_in_s"], dep["max_component_ppv_waveform_in_s"], tol)
            # A disagreement from ANY reported source (e.g. a PDF contradicting the waveform) is never
            # hidden behind the preferred source's agreement.
            if any(x["deployment_id"] == dep_id and x["metric"] == "ppv" and x["status"] == "mismatch"
                   for x in reconciliation):
                status = "mismatch"
            dep.update(ppv_difference_in_s=diff, ppv_precision_in_s=tol, ppv_validation_status=status)
        elif rep:
            dep["ppv_validation_status"] = "reported_only"
        elif wfd:
            dep["ppv_validation_status"] = "waveform_only"

    # ---- waveform content shared across events -------------------------------------------------
    for fp, evs in fp_events.items():
        if len(evs) > 1:
            for ev in sorted(evs):
                det.append(_d(ev, "warning", "WAVEFORM_CONTENT_SHARED_ACROSS_EVENTS", f"{ev}__{fp[:16]}",
                              "Identical numerical waveform content is registered under several events ("
                              + ", ".join(sorted(evs)) + "); recordings were NOT merged - verify the association."))

    # ---- assertions ------------------------------------------------------------------------------
    for event_id in sorted(assoc):
        for sid in sorted(set(assoc[event_id])):
            e = entries.get(sid)
            if not e or not e.extraction or e.doc_type == REGISTER:
                continue
            ex = e.extraction
            iid = f"{ex.instrument['vendor']}:{ex.instrument['serial']}" if ex.instrument else None
            dep_id = f"{event_id}__{iid}" if iid else None
            wid = sid_wid.get((event_id, sid))
            if dep_id is None and ex.instrument_mention:
                # a document that only MENTIONS an instrument: link only if exactly one deployment of this event has that serial
                cands = [d for d, row in deployments.items() if row["event_id"] == event_id
                         and instruments[row["instrument_id"]]["serial_number"] == ex.instrument_mention["serial"]]
                dep_id = cands[0] if len(cands) == 1 else None

            def put(scope, field_name, orig, norm, uo, us, locator):
                if scope == "event":
                    et, eid = "event", event_id
                elif scope == "deployment" and dep_id:
                    et, eid = "deployment", dep_id
                elif scope == "waveform" and wid:
                    et, eid = "waveform", wid
                else:
                    et, eid = "source", sid
                aid = _aid(et, eid, field_name, sid, locator)
                if aid in assertions:
                    return
                assertions[aid] = {
                    "assertion_id": aid, "event_id": event_id, "entity_type": et, "entity_id": eid,
                    "field_name": field_name, "value_original": orig, "value_normalized": norm, "unit_original": uo,
                    "unit_standard": us, "source_id": sid, "locator": locator, "parser_version": ex.extractor,
                    "extracted_run_id": prior_run.get(aid, run_id)}

            for a in ex.assertions:
                norm, ustd = _normalised(a)
                put(a.scope, a.field_name, a.value_original, norm, a.unit_original, ustd, a.locator)
            for m in ex.measurements:
                std, ustd, note = units.standardize(m.value, m.unit)
                put("deployment", f"reported.{m.metric}.{m.channel_native}", f"{m.value:.{m.decimals}f} {m.unit}",
                    None if std is None else (f"{m.value:.{m.decimals}f}" if abs(std - m.value) < 1e-15 else repr(std)),
                    m.unit, ustd, m.locator)

    # ---- historical sources: registers and documents that belong to no event (M6) --------------------------------
    register_rows: list[dict] = []
    predictions: list[dict] = []
    transcriptions: list[dict] = []
    if with_history:
        associated = {a["source_id"] for a in tables["source_event_associations"]}
        eventless = {p["source_id"] for p in tables["source_paths"] if p["event_id"] is None} - associated
        eventless |= {sid for sid, e in entries.items() if e.doc_type == REGISTER}
        for sid in sorted(eventless & set(entries)):
            e = entries[sid]
            ex = e.extraction
            if ex is None:
                det.append(_d(None, "info", "DOCUMENT_NOT_EXTRACTED", sid,
                              f"Historical source of type '{e.doc_type}' is registered only: no extractor reads it."))
                continue
            if ex.warnings:
                det.append(_d(None, "info", "EXTRACTION_INCOMPLETE", sid, f"{e.doc_type}: " + "; ".join(ex.warnings)))
            for diag in ex.diagnostics:                      # M7 R4: structured review diagnostics, one flag per code
                det.append(_d(None, "warning", diag["code"], sid, f"{e.doc_type} at {diag['locator']}: {diag['message']}"))
            if ex.measurements or ex.waveform:
                det.append(_d(None, "warning", "HISTORICAL_SOURCE_MEASUREMENTS_NOT_DERIVED", sid,
                              f"{e.doc_type}: instrument values of a source that belongs to no event are not derived; "
                              "place the document in its event folder."))
            for a in ex.assertions:
                norm, ustd = _normalised(a)
                aid = _aid("source", sid, a.field_name, sid, a.locator)
                assertions.setdefault(aid, {
                    "assertion_id": aid, "event_id": None, "entity_type": "source", "entity_id": sid,
                    "field_name": a.field_name, "value_original": a.value_original, "value_normalized": norm,
                    "unit_original": a.unit_original, "unit_standard": ustd, "source_id": sid, "locator": a.locator,
                    "parser_version": ex.extractor, "extracted_run_id": prior_run.get(aid, run_id)})
            if e.doc_type == REGISTER:
                rows, preds = historical.register_rows(sid, ex)
                register_rows += rows
                predictions += preds
        registered = {r["source_id"] for r in tables["source_registry"]}
        for sid, e in sorted(entries.items()):
            if e.doc_type != prediction_transcription.DOC_TYPE or e.extraction is None:
                continue
            document = e.extraction.records[0]["document_sha256"]
            if document not in registered:
                det.append(_d(None, "warning", "TRANSCRIPTION_DOCUMENT_NOT_REGISTERED", sid,
                              f"The transcribed document {document[:12]} is not a registered source: no value of the "
                              "transcription is used."))
                continue
            rows, preds = historical.transcription_rows(sid, e.extraction)
            transcriptions += rows
            predictions += preds

    out["instruments"] = sorted(instruments.values(), key=lambda r: r["instrument_id"])
    out["deployments"] = list(deployments.values())
    out["deployment_measurements"] = list(measurements.values())
    out["measurement_reconciliation"] = reconciliation
    out["waveform_registry"] = [{k: v for k, v in w.items() if not k.startswith("_")} for w in waveform_rows.values()]
    out["field_assertions"] = list(assertions.values())
    out["event_geometry"] = geometry
    out["historical_measurements"] = register_rows
    out["predictions"] = predictions
    out["prediction_transcriptions"] = transcriptions
    out["engineering_asset_occurrences"] = list(occurrences.values())
    out["engineering_assets"] = [
        {"asset_id": sha, "asset_kind": a["asset_kind"], "media_type": a["media_type"], "size_bytes": a["size_bytes"],
         "width_px": a.get("width_px"), "height_px": a.get("height_px"), "storage_path": a["path"],
         "first_run_id": prior_assets.get(sha, run_id)} for sha, a in sorted(asset_info.items())]
    return Derived(out, det, event_updates, assoc_updates)
