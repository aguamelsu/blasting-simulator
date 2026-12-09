"""Instantel waveform CSV extractors (full-header export and stripped copy).

Full-header files carry a ``"key","value"`` metadata block before the column
row; stripped files contain only the column row and samples. Everything is
read by key/column name, never by position or file name. Nothing is inferred:
a stripped file yields no instrument identity, no acquisition metadata and no
units - those can only come from an independently corroborated report
(see derive.py).
"""

from __future__ import annotations

import re
from pathlib import Path

from ..waveforms import ParsedCsv, fingerprint, read_waveform_csv
from .common import (Assertion, Extraction, ExtractionError, Measurement, iso, parse_english_datetime,
                     stem_timestamp, value_units)

FULL_VERSION = "instantel_csv_full_header-1"
STRIPPED_VERSION = "instantel_csv_stripped-1"
CONVENTION_NOTE = "Instantel convention: n_samples = sample_rate * (pre-trigger + record time)"


def _value_unit(text: str) -> tuple[float, str, int] | None:
    found = value_units(text)
    return found[0] if found else None


def _stem(file_name: str) -> str:
    return re.sub(r"\.[^.]*$", "", file_name.strip())


def _summary(parsed: ParsedCsv, variant: str, units_original: str | None, roles: dict) -> dict:
    return {
        "format_variant": variant,
        "n_samples": int(parsed.samples.shape[0]),
        "columns": parsed.columns,
        "decimals": parsed.decimals,
        "fingerprint": fingerprint(parsed.samples),
        "units_original": units_original,
        "channel_roles": roles,
    }


def extract_stripped(path: Path) -> tuple[Extraction, ParsedCsv]:
    parsed = read_waveform_csv(path)
    summary = _summary(parsed, "instantel_stripped", None, {})
    ex = Extraction("instantel_csv_stripped", "instantel", STRIPPED_VERSION, waveform=summary)
    ex.assertions += [
        Assertion("waveform", "sample_count", str(summary["n_samples"]), "csv:rows", str(summary["n_samples"])),
        Assertion("waveform", "channel_names", "|".join(parsed.columns), "csv:column_row", "|".join(parsed.columns)),
    ]
    return ex, parsed


def extract_full(path: Path) -> tuple[Extraction, ParsedCsv]:
    parsed = read_waveform_csv(path)
    kv: dict[str, str] = {}
    channels: list[str] = []
    for key, value in parsed.header:
        if key == "Channel":
            channels.append(value)
        kv[key] = value  # later duplicates (TitleNote*, etc.) have distinct keys; scalars appear once

    serial = kv.get("SerialNumber", "").strip()
    if not serial:
        raise ExtractionError("CSV_NO_SERIAL", "full-header CSV without SerialNumber")

    ex = Extraction("instantel_csv_full_header", "instantel", FULL_VERSION)
    ex.instrument = {"vendor": "instantel", "serial": serial, "version_text": kv.get("Version") or None}
    file_name = kv.get("FileName", "").strip()
    ex.recording_ref = _stem(file_name) if file_name else None
    ref = ex.recording_ref or "-"

    def assert_(field, key, scope="deployment", unit_value=True):
        if key in kv:
            raw = kv[key]
            vu = _value_unit(raw) if unit_value else None
            ex.assertions.append(Assertion(scope, field, raw, f"csv:header:{key}",
                                           None if vu is None else repr(vu[0]), vu[1] if vu else None))

    # --- acquisition -------------------------------------------------------
    acq: dict = {}
    if (vu := _value_unit(kv.get("SampleRate", ""))):
        acq["sample_rate_hz"] = vu[0]
    if (vu := _value_unit(kv.get("Pre-triggerLength", ""))):
        acq["pretrigger_s"] = vu[0]
    if (vu := _value_unit(kv.get("RecordTime", ""))):
        acq["record_time_s"] = vu[0]
    if (vu := _value_unit(kv.get("GeoTriggerLevel", ""))):
        acq["trigger_level_geo_in_s"] = vu[0]
    if kv.get("Trigger"):
        acq["trigger_source"] = kv["Trigger"]
    if kv.get("Version"):
        acq["instrument_version_text"] = kv["Version"]
    cal = parse_english_datetime(kv.get("Calibration", ""))
    if cal:
        acq["calibration_date"] = cal.date().isoformat()

    geophone = [c for c in parsed.columns if f"{c}PPV" in kv]
    mic = [c for c in parsed.columns if c.lower().startswith("mic") and "MicPSPL" in kv]
    if geophone:
        acq["component_scheme"] = "|".join(geophone)
    ex.acquisition = acq

    # --- channel roles: only where a header key gives evidence --------------
    roles: dict[str, dict] = {}
    for c in geophone:
        vu = _value_unit(kv[f"{c}PPV"])
        if vu:
            roles[c] = {"role": "velocity", "unit": vu[1], "basis": f"header key {c}PPV"}
    for c in mic:
        vu = _value_unit(kv["MicPSPL"])
        if vu:
            roles[c] = {"role": "pressure", "unit": vu[1], "basis": "header key MicPSPL"}

    # --- reported measurements ----------------------------------------------
    def measure(channel, metric, key, locator_key=None):
        vu = _value_unit(kv.get(key, ""))
        if vu:
            ex.measurements.append(Measurement(channel, metric, vu[0], vu[1], f"csv:header:{locator_key or key}",
                                               ref, vu[2]))

    for c in geophone:
        measure(c, "ppv", f"{c}PPV")
        measure(c, "zero_crossing_frequency", f"{c}ZCFreq")
        measure(c, "time_of_peak", f"{c}TimeofPeak")
        measure(c, "peak_acceleration", f"{c}PeakAcceleration")
        measure(c, "peak_displacement", f"{c}PeakDisplacement")
    if geophone:
        measure("VectorSum", "vector_sum", "PeakVectorSum")
        measure("VectorSum", "time_of_peak", "PeakVectorSumTimeSum")
    for c in mic:
        measure(c, "peak_pressure", "MicPSPL")
        measure(c, "time_of_peak", "MicTimeofPeak")
        measure(c, "zero_crossing_frequency", "MicZCFreq")

    # --- assertions ---------------------------------------------------------
    for field, key in [
        ("sample_rate", "SampleRate"), ("pretrigger_length", "Pre-triggerLength"), ("record_time", "RecordTime"),
        ("record_stop_mode", "RecordStopMode"), ("trigger_source", "Trigger"),
        ("trigger_level_geo", "GeoTriggerLevel"), ("geo_range", "GeoRange"), ("units_text", "Units"),
        ("serial_number", "SerialNumber"), ("instrument_version_text", "Version"),
        ("event_file_name", "FileName"), ("battery_level", "BatteryLevel"), ("calibration", "Calibration"),
        ("geophone_calibration", "GeophoneCalibration"), ("microphone_calibration", "MicrophoneCalibration"),
        ("operator", "Operator"), ("setup_file", "Setup"), ("job_number", "JobNumber"),
        ("gps_source_latitude", "GpsSourceLocationLatitude"), ("gps_source_longitude", "GpsSourceLocationLongitude"),
        ("gps_sensor_latitude", "GpsSensorLocationLatitude"), ("gps_sensor_longitude", "GpsSensorLocationLongitude"),
        ("gps_distance", "GpsDistance"),
        ("peak_vector_sum_reported", "PeakVectorSum"),
    ]:
        assert_(field, key)
    for key in kv:
        if key.startswith(("TitleString", "ExtendedString", "PostEventNote")) or re.search(
                r"(PPVPonderated|PPVdB|TestFreq|TestRatio|TestResults|TestAmplitude)$", key):
            assert_(f"header.{key}", key)
    if "EventDate" in kv and "EventTime" in kv:
        try:
            import datetime as dt
            when = dt.datetime.fromisoformat(f"{kv['EventDate']}T{kv['EventTime']}")
            ex.assertions.append(Assertion("deployment", "instrument_event_datetime",
                                           f"{kv['EventDate']} {kv['EventTime']}", "csv:header:EventDate+EventTime",
                                           iso(when)))
        except ValueError:
            ex.warnings.append("EventDate/EventTime could not be parsed")
    if (stamp := stem_timestamp(ex.recording_ref or "")):
        ex.assertions.append(Assertion("deployment", "event_file_name_datetime", file_name,
                                       "csv:header:FileName", iso(stamp)))
    ex.assertions.append(Assertion("waveform", "sample_count", str(parsed.samples.shape[0]), "csv:rows",
                                   str(parsed.samples.shape[0])))

    # --- waveform summary and truncation check -------------------------------
    ex.waveform = _summary(parsed, "instantel_full_header", kv.get("Units"), roles)
    rate, pre, rec = acq.get("sample_rate_hz"), acq.get("pretrigger_s"), acq.get("record_time_s")
    if None not in (rate, pre, rec):
        expected = round(rate * (pre + rec))
        ex.waveform["expected_n_samples"] = expected
        if parsed.samples.shape[0] < expected:
            raise ExtractionError(
                "WAVEFORM_TRUNCATED",
                f"{parsed.samples.shape[0]} samples but its own header implies {expected} "
                "(possible partial synchronisation); will be retried")
    else:
        ex.warnings.append("sample rate / pre-trigger / record time not all documented in the header")
    return ex, parsed
