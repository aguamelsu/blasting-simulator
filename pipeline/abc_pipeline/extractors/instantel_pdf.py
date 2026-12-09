"""Instantel (Minimate) PDF event-report extractor.

Reads the text layer with pdfplumber. Header fields are located by their
printed labels, geophone rows by label within the 'ISEE Triaxial Geophone'
section and microphone rows within the 'ISEE Linear Microphone' section; the
channel names come from the printed section header. The chart text (garbled
axis labels) is ignored. Values missing from a layout variant are reported as
warnings, never guessed.
"""

from __future__ import annotations

import re
from pathlib import Path

import pdfplumber

from .common import (Assertion, Extraction, ExtractionError, Measurement, NUMBER, decimals, iso,
                     parse_english_datetime, stem_timestamp, value_units)

VERSION = "instantel_pdf-2"


def page_texts(path: Path) -> list[str]:
    with pdfplumber.open(path) as pdf:
        return [(page.extract_text() or "") for page in pdf.pages]


def _pairs(rest: str) -> list[tuple[float, str, int]]:
    return value_units(rest)


def _search(text: str, pattern: str, flags=re.M):
    return re.search(pattern, text, flags)


def extract(path: Path, pages: list[str] | None = None) -> Extraction:
    pages = pages if pages is not None else page_texts(path)
    if not pages or not pages[0].strip():
        raise ExtractionError("PDF_NO_TEXT", "no text layer on page 1")
    p1 = pages[0]
    lines = [ln.strip() for ln in p1.splitlines()]
    ex = Extraction("instantel_event_report_pdf", "instantel", VERSION)

    # ---- header ------------------------------------------------------------
    serial = _search(p1, r"Serial Number\s+(\S+)")
    if not serial:
        raise ExtractionError("PDF_NO_SERIAL", "Serial Number not found")
    version_text = (_search(p1, r"Model Number\s+(.+?)\s*$") or [None, None])[1]
    ex.instrument = {"vendor": "instantel", "serial": serial.group(1), "version_text": version_text}

    acq: dict = {}
    A = ex.assertions

    def add(field, raw, locator, normalized=None, unit=None, std=None, scope="deployment"):
        A.append(Assertion(scope, field, raw, locator, normalized, unit, std))

    add("serial_number", serial.group(1), "pdf:p1:Serial Number", serial.group(1))
    if version_text:
        acq["instrument_version_text"] = version_text
        add("instrument_version_text", version_text, "pdf:p1:Model Number", version_text)

    trig = _search(p1, r"Waveform Trigger Source\s+(\w+)\s+at\s+(.+?)\s+Serial Number")
    if trig:
        acq["trigger_source"] = trig.group(1)
        add("trigger_source", trig.group(1), "pdf:p1:Waveform Trigger Source", trig.group(1))
        when = parse_english_datetime(trig.group(2))
        add("instrument_event_datetime", trig.group(2), "pdf:p1:Waveform Trigger Source", iso(when))
        if when is None:
            ex.warnings.append("trigger date/time could not be parsed")
    else:
        ex.warnings.append("waveform trigger source/time not found")

    if (m := _search(p1, rf"Trigger Level\(s\)\s+Geo\s+({NUMBER})\s*(in/s)")):
        acq["trigger_level_geo_in_s"] = float(m.group(1))
        add("trigger_level_geo", f"{m.group(1)} {m.group(2)}", "pdf:p1:Trigger Level(s)", m.group(1), m.group(2), "in/s")
    if (m := _search(p1, rf"Trigger Level \(Mic\)\s+Mic\s+({NUMBER})\s*psi,\s*({NUMBER})\s*dB\(L\)")):
        acq["trigger_level_mic_psi"] = float(m.group(1))
        add("trigger_level_mic", f"{m.group(1)} psi, {m.group(2)} dB(L)", "pdf:p1:Trigger Level (Mic)",
            m.group(1), "psi", "psi")
    if (m := _search(p1, rf"Battery Level\s+({NUMBER})\s*volts")):
        add("battery_level", f"{m.group(1)} volts", "pdf:p1:Battery Level", m.group(1), "volts", "V")
    if (m := _search(p1, rf"Pre-Trigger/Record Time\s+({NUMBER})\s*sec/({NUMBER})\s*sec\s*\((\w+)\)")):
        acq["pretrigger_s"], acq["record_time_s"] = float(m.group(1)), float(m.group(2))
        add("pretrigger_length", f"{m.group(1)} sec", "pdf:p1:Pre-Trigger/Record Time", m.group(1), "sec", "s")
        add("record_time", f"{m.group(2)} sec", "pdf:p1:Pre-Trigger/Record Time", m.group(2), "sec", "s")
        add("record_stop_mode", m.group(3), "pdf:p1:Pre-Trigger/Record Time", m.group(3))
    else:
        ex.warnings.append("pre-trigger/record time not found")
    if (m := _search(p1, rf"Sample Rate\s+({NUMBER})\s*sps")):
        acq["sample_rate_hz"] = float(m.group(1))
        add("sample_rate", f"{m.group(1)} sps", "pdf:p1:Sample Rate", m.group(1), "sps", "Hz")
    else:
        ex.warnings.append("sample rate not found")
    if (m := _search(p1, r"Unit Calibration\s+(.+?)\s*$")):
        cal = parse_english_datetime(m.group(1))
        if cal:
            acq["calibration_date"] = cal.date().isoformat()
        add("calibration", m.group(1), "pdf:p1:Unit Calibration", iso(cal.date()) if cal else None)
    for field, label in (("geophone_calibration", "Geophone Calibration"),
                         ("microphone_calibration", "Microphone Calibration")):
        if (m := _search(p1, rf"{label}\s+(.+?)\s*$")):
            add(field, m.group(1), f"pdf:p1:{label}")
    if (m := _search(p1, r"Setup File Name\s+(\S+)")):
        add("setup_file", m.group(1), "pdf:p1:Setup File Name", m.group(1))
    if (m := _search(p1, r"Operator\s+(.+?)\s+Event File Name\s+(\S+)")):
        add("operator", m.group(1), "pdf:p1:Operator", m.group(1))
        file_name = m.group(2)
        ex.recording_ref = re.sub(r"\.[^.]*$", "", file_name)
        add("event_file_name", file_name, "pdf:p1:Event File Name", file_name)
        if (stamp := stem_timestamp(ex.recording_ref)):
            add("event_file_name_datetime", file_name, "pdf:p1:Event File Name", iso(stamp))
    else:
        ex.warnings.append("event file name not found: recording cannot be identified")
    if (m := _search(p1, r"Job Number\s+(\S+)")):
        add("job_number", m.group(1), "pdf:p1:Job Number", m.group(1))
    if (m := _search(p1, r"Source Location\s+(.+?)\s*$")):
        add("gps_source_location", m.group(1), "pdf:p1:Source Location")
    if (m := _search(p1, rf"\bDistance\s+({NUMBER})\s*(\w+)\b")):
        add("gps_distance", f"{m.group(1)} {m.group(2)}", "pdf:p1:Distance", m.group(1), m.group(2),
            "m" if m.group(2).lower() in ("f", "ft") else None)
    # missing / placeholder geographic information (reported as flags, never filled in)
    if re.search(r"^GPS Location\s+Latitude\s+Longitude\s*$", p1, re.MULTILINE):
        ex.placeholders.append({"field": "gps_location", "value": None, "reason": "latitude/longitude not filled in",
                                "locator": "pdf:p1:GPS Location"})
    if (m := _search(p1, r"Source Location\s+(.+?)\s*$")) and not re.search(r"[1-9]", m.group(1)):
        ex.placeholders.append({"field": "gps_source_location", "value": m.group(1), "reason": "all-zero coordinates",
                                "locator": "pdf:p1:Source Location"})
    if (m := _search(p1, rf"\bDistance\s+({NUMBER})\s*(\w+)\b")) and float(m.group(1)) == 0.0:
        ex.placeholders.append({"field": "distance", "value": f"{m.group(1)} {m.group(2)}", "reason": "zero distance (unset)",
                                "locator": "pdf:p1:Distance"})
    for field, pattern in (("title_location", r"Location:\s*(.+?)\s+Sensor Location"),
                           ("title_client", r"Client:\s*(.+?)(?:\s+Distance\b.*)?$"),
                           ("title_user_name", r"User Name:\s*(.+?)\s*$"),
                           ("title_general", r"General:\s*(.+?)\s*$"),
                           ("extended_notes", r"Extended Notes\s+(.+?)\s*$"),
                           ("post_event_notes", r"Post Event Notes\s+(.+?)\s*$")):
        if (m := _search(p1, pattern)):
            add(field, m.group(1), f"pdf:p1:{field}")
    ex.acquisition = acq

    # ---- geophone section ---------------------------------------------------
    ref = ex.recording_ref or "-"
    geo_i = next((i for i, ln in enumerate(lines) if ln.startswith("ISEE Triaxial Geophone")), None)
    mic_i = next((i for i, ln in enumerate(lines) if ln.startswith("ISEE Linear Microphone")), None)
    channels: list[str] = []
    if geo_i is not None:
        toks = lines[geo_i].replace("ISEE Triaxial Geophone", "").split()
        channels = toks[:3]
        if len(channels) < 3:
            ex.warnings.append("geophone channel names not found")
            channels = []
    else:
        ex.warnings.append("geophone section not found")
    if channels:
        acq["component_scheme"] = "|".join(channels)
        end = mic_i if (mic_i and mic_i > geo_i) else len(lines)
        section = lines[geo_i + 1:end]

        def row(label):
            for ln in section:
                if ln.startswith(label):
                    return ln[len(label):].strip()
            return None

        def per_channel(label, metric, scale_note=None):
            rest = row(label)
            if rest is None:
                ex.warnings.append(f"geophone row not found: {label}")
                return
            vals = _pairs(rest)[: len(channels)]
            if len(vals) != len(channels):
                ex.warnings.append(f"geophone row {label!r}: expected {len(channels)} values, found {len(vals)}")
                return
            for ch, (v, u, d) in zip(channels, vals):
                ex.measurements.append(Measurement(ch, metric, v, u, f"pdf:p1:{label}", ref, d))

        per_channel("Peak Particle Velocity", "ppv")
        per_channel("Zero Crossing Frequency", "zero_crossing_frequency")
        per_channel("Time (Relative to Trigger)", "time_of_peak")
        per_channel("Peak Acceleration", "peak_acceleration")
        per_channel("Peak Displacement", "peak_displacement")
        if (rest := row("Sensor Check")) is not None:
            for ch, res in zip(channels, re.findall(r"(Passed|Failed)", rest)):
                add(f"sensor_check_result.{ch}", res, "pdf:p1:Sensor Check")
        if (rest := row("Frequency")) is not None:
            for ch, (v, u, _d) in zip(channels, _pairs(rest)):
                add(f"sensor_check_frequency.{ch}", f"{v} {u}", "pdf:p1:Frequency (sensor check)", repr(v), u, "Hz")
        if (rest := row("Overswing Ratio")) is not None:
            for ch, n in zip(channels, re.findall(NUMBER, rest)):
                add(f"sensor_check_overswing_ratio.{ch}", n, "pdf:p1:Overswing Ratio", n)
        if (rest := row("Peak Vector Sum")) is not None:
            m = re.match(rf"({NUMBER})\s*(in/s)\s+at\s+({NUMBER})\s*(sec)", rest)
            if m:
                ex.measurements.append(Measurement("VectorSum", "vector_sum", float(m.group(1)), m.group(2),
                                                   "pdf:p1:Peak Vector Sum", ref, decimals(m.group(1))))
                ex.measurements.append(Measurement("VectorSum", "time_of_peak", float(m.group(3)), m.group(4),
                                                   "pdf:p1:Peak Vector Sum", ref, decimals(m.group(3))))
            else:
                ex.warnings.append("peak vector sum row could not be parsed")
        else:
            ex.warnings.append("geophone row not found: Peak Vector Sum")
        if not any(m.metric == "ppv" for m in ex.measurements):
            raise ExtractionError("PDF_NO_PPV", "no peak particle velocity values could be extracted")

    # ---- microphone ----------------------------------------------------------
    mic_name = None
    if len(pages) > 1:
        m = re.search(r"^(\w+) - Dominant Frequency [\d.]+ Hz, Amplitude [\d.eE+-]+ psi", pages[1], re.M)
        mic_name = m.group(1) if m else None
    if mic_i is not None:
        mic_name = mic_name or "Mic"
        section = lines[mic_i + 1: mic_i + 8]
        for ln in section:
            if ln.startswith("Peak Sound Pressure Level"):
                vu = _pairs(ln)
                if vu:
                    ex.measurements.append(Measurement(mic_name, "peak_pressure", vu[0][0], vu[0][1],
                                                       "pdf:p1:Peak Sound Pressure Level", ref, vu[0][2]))
            elif ln.startswith("Time (Relative to Trigger)"):
                vu = _pairs(ln)
                if vu:
                    ex.measurements.append(Measurement(mic_name, "time_of_peak", vu[0][0], vu[0][1],
                                                       "pdf:p1:Time (Relative to Trigger) [microphone]", ref, vu[0][2]))
            elif ln.startswith("Zero Crossing Frequency"):
                vu = _pairs(ln)
                if vu:
                    ex.measurements.append(Measurement(mic_name, "zero_crossing_frequency", vu[0][0], vu[0][1],
                                                       "pdf:p1:Zero Crossing Frequency [microphone]", ref, vu[0][2]))
            elif ln.startswith("Test Amplitude"):
                vu = _pairs(ln)
                if vu:
                    add(f"sensor_check_amplitude.{mic_name}", f"{vu[0][0]} {vu[0][1]}", "pdf:p1:Test Amplitude")
        if not any(m.channel_native == mic_name for m in ex.measurements):
            ex.warnings.append("microphone values not found")
    else:
        ex.warnings.append("microphone section not found")

    # ---- FFT page (dominant frequencies) -------------------------------------
    for page_no, text in enumerate(pages[1:], start=2):
        for m in re.finditer(
                rf"^(\w+) - Dominant Frequency ({NUMBER}) Hz, Amplitude ({NUMBER}) (in/s|psi)", text, re.M):
            ex.measurements.append(Measurement(m.group(1), "dominant_frequency", float(m.group(2)), "Hz",
                                               f"pdf:p{page_no}:Dominant Frequency", ref, decimals(m.group(2))))
            add(f"dominant_amplitude.{m.group(1)}", f"{m.group(3)} {m.group(4)}", f"pdf:p{page_no}:Amplitude",
                m.group(3), m.group(4), m.group(4))
    return ex
