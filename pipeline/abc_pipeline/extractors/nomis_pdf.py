"""NOMIS seismograph event report (PDF) extractor.

Native channel names are preserved exactly as printed (Radial / Transverse / Vertical /
Air Overpressure). No equivalence with Instantel channel definitions (Tran / Vert / Long) is
assumed. The report contains graphs but no sample data: no waveform is created.

The 'Frequency' row is stored as ``reported_frequency`` because the report does not state
which frequency definition it uses (it is NOT assumed to be a zero-crossing frequency).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..errors import ExtractionError
from .common import (Assertion, Extraction, Measurement, collapse, decimals, iso, parse_es_datetime, split_segments)

VERSION = "nomis_pdf-1"

HEADER_VOCAB = [
    (r"Event Date And Time\s*:?", "datetime"), (r"Model Number\s*:?", "model"),
    (r"Distance to Source\s*:?", "distance"), (r"\bCompany\s*:?", "company"),
    (r"Serial Number\s*:?", "serial"), (r"Weight Per Delay\s*:?", "weight_per_delay"),
    (r"\bLocation\s*:", "location"), (r"Calibration Date\s*:?", "calibration"),
    (r"Calculated Scale\s*:?", "calculated_scale"), (r"\bOperator\s*:?", "operator"),
    (r"GPS Coordinates\s*:?", "gps"), (r"Seismic Trigger Level\s*:?", "seismic_trigger"),
    (r"Samples Per Second\s*:?", "sps"), (r"Air Overpressure Trigger\s*:?", "aop_trigger"),
]
PLACEHOLDER_VALUES = {"", "n", "n/a", "na", "-", "none", "no gps data", "location"}
ROW_LABELS = {  # row label -> (metric, unit-bearing)
    "Peak Particle Velocity": "ppv", "Frequency": "reported_frequency", "Peak Time After Trigger": "time_of_peak",
    "Peak Acceleration": "peak_acceleration", "Peak Displacement": "peak_displacement",
}
TOKEN = re.compile(r"(N/A|[-+]?\d+(?:\.\d+)?)\s*(in/s|Hz|milliseconds|g\b|in\b|dB\(L\)|psi)?", re.IGNORECASE)


def _unit(u: str | None) -> str | None:
    if u is None:
        return None
    return {"milliseconds": "milliseconds", "db(l)": "dB(L)", "in/s": "in/s", "hz": "Hz", "g": "g", "in": "in",
            "psi": "psi"}.get(u.lower(), u)


def extract(path: Path, pages: list[str] | None = None) -> Extraction:
    if pages is None:
        from .instantel_pdf import page_texts
        pages = page_texts(path)
    text = pages[0] if pages else ""
    if not text.strip():
        raise ExtractionError("PDF_NO_TEXT", "no text layer in the NOMIS report")
    lines = [l.rstrip() for l in text.splitlines()]
    ex = Extraction("nomis_event_report_pdf", "nomis", VERSION)
    A = ex.assertions

    def assertion(scope: str, name: str, original: str, locator: str, normalized=None, unit=None) -> None:
        A.append(Assertion(scope, name, original, locator, None if normalized is None else str(normalized), unit))

    # ------------------------------------------------------------------ header block
    event_no = None
    fields: dict[str, tuple[str, str]] = {}
    for ln in lines:
        m = re.match(r"\s*Evento\s*#\s*(\d+)", ln, re.IGNORECASE)
        if m:
            event_no = m.group(1)
        for name, value in split_segments(ln, HEADER_VOCAB):
            fields.setdefault(name, (value, ln))
    # 'Calculated Scale N' has no colon: the value is whatever follows the label
    serial = fields.get("serial", ("", ""))[0].split()[0] if fields.get("serial", ("",))[0] else ""
    if not serial:
        raise ExtractionError("PDF_NO_SERIAL", "NOMIS report without a serial number")
    model = collapse(fields.get("model", ("", ""))[0]) or None
    ex.instrument = {"vendor": "nomis", "serial": serial, "version_text": model}
    if event_no:
        ex.recording_ref = f"nomis-event-{event_no}"
        assertion("deployment", "event_number", f"Evento #{event_no}", "pdf:p1:Evento #", event_no)

    if "datetime" in fields:
        raw = fields["datetime"][0]
        dtv = parse_es_datetime(raw)
        assertion("deployment", "instrument_event_datetime", raw, "pdf:p1:Event Date And Time", iso(dtv))
        m = re.search(r"\((\d+)\s*seconds?\)", raw, re.IGNORECASE)
        if m:
            assertion("deployment", "record_duration_s", m.group(0), "pdf:p1:Event Date And Time", m.group(1), "s")
        if dtv is None:
            ex.warnings.append(f"event date/time not understood: {raw!r}")
    else:
        ex.warnings.append("event date/time not found")
    if "calibration" in fields:
        raw = fields["calibration"][0]
        d = parse_es_datetime(raw)
        if d:
            ex.acquisition["calibration_date"] = d.date().isoformat()
        assertion("deployment", "calibration_date", raw, "pdf:p1:Calibration Date", iso(d.date()) if d else None)
    if "sps" in fields:
        m = re.match(r"(\d+(?:\.\d+)?)", fields["sps"][0])
        if m:
            ex.acquisition["sample_rate_hz"] = float(m.group(1))
            assertion("deployment", "sample_rate", m.group(1), "pdf:p1:Samples Per Second", m.group(1), "sps")
    if model:
        ex.acquisition["instrument_version_text"] = model
    for key, name, unit in (("seismic_trigger", "trigger_level_geo", "in/s"), ("aop_trigger", "trigger_level_mic", None)):
        if key in fields:
            raw = fields[key][0]
            m = re.match(r"(\d+(?:\.\d+)?)\s*(in/s|dBL|dB\(L\)|psi)?", raw)
            if m:
                assertion("deployment", name, raw, f"pdf:p1:{key}", m.group(1), m.group(2) or unit)
                if key == "seismic_trigger" and (m.group(2) or unit) == "in/s":
                    ex.acquisition["trigger_level_geo_in_s"] = float(m.group(1))
    for key, name in (("company", "company"), ("operator", "operator"), ("weight_per_delay", "weight_per_delay"),
                      ("calculated_scale", "calculated_scale")):
        if key in fields:
            assertion("deployment" if key == "operator" else "source", name, fields[key][0], f"pdf:p1:{key}",
                      collapse(fields[key][0]) or None)
    # ---- geographic information: record what is printed, flag placeholders / missing ----------------
    for key, name in (("location", "location"), ("gps", "gps_coordinates"), ("distance", "distance_to_source")):
        if key in fields:
            raw = fields[key][0]
            assertion("deployment", name, raw, f"pdf:p1:{key}", collapse(raw))
            if collapse(raw).lower() in PLACEHOLDER_VALUES or collapse(raw).lower() == key:
                ex.placeholders.append({"field": name, "value": collapse(raw), "reason": "placeholder or no data",
                                        "locator": f"pdf:p1:{key}"})
        else:
            ex.placeholders.append({"field": name, "value": None, "reason": "not present", "locator": "pdf:p1"})

    # ------------------------------------------------------------------ measurement block
    rows: dict[str, str] = {}
    chan_line = None
    for i, ln in enumerate(lines):
        for label in list(ROW_LABELS) + ["Peak Vector Sum"]:
            m = re.match(rf"\s*{label}\s*:\s*(.*)$", ln)
            if m:
                rows[label] = m.group(1)
                if label == "Peak Particle Velocity" and i > 0:
                    chan_line = lines[i - 1]
    if "Peak Particle Velocity" not in rows:
        raise ExtractionError("PDF_NO_PPV", "NOMIS report without a Peak Particle Velocity row")

    def tokens(s: str) -> list[tuple[str, str | None, int]]:
        return [(v, _unit(u), decimals(v) if v.upper() != "N/A" else 0) for v, u in TOKEN.findall(s)]

    ppv_tokens = tokens(rows["Peak Particle Velocity"])
    n_geo = sum(1 for _v, u, _d in ppv_tokens if u == "in/s")
    names = (chan_line or "").split()
    if len(names) < n_geo:
        raise ExtractionError("PDF_NO_CHANNELS", "NOMIS channel header line not found")
    geo = names[:n_geo]
    mic = " ".join(names[n_geo:]) or None
    ex.acquisition["component_scheme"] = "|".join(geo)
    assertion("deployment", "channel_names", " ".join(names), "pdf:p1:channel header", "|".join(geo + ([mic] if mic else [])))

    def add(channel: str, metric: str, value: str, unit: str | None, dec: int, label: str) -> None:
        if value.upper() == "N/A" or unit is None:
            return
        ex.measurements.append(Measurement(channel, metric, float(value), unit, f"pdf:p1:{label}",
                                           ex.recording_ref or "-", dec))

    for label, metric in ROW_LABELS.items():
        if label not in rows:
            continue
        toks = tokens(rows[label])
        if metric == "ppv":
            for ch, (v, u, d) in zip(geo, [t for t in toks if t[1] == "in/s"]):
                add(ch, metric, v, u, d, label)
            if mic:
                for v, u, d in toks:
                    if u == "psi":
                        add(mic, "peak_pressure", v, u, d, label)
                    elif u == "dB(L)":
                        add(mic, "peak_sound_level", v, u, d, label)
            continue
        for ch, (v, u, d) in zip(geo + ([mic] if mic else []), toks):
            add(ch, metric, v, u, d, label)
        if metric == "peak_displacement":
            for ch, (v, u, d) in zip(geo, toks):
                if v.upper() == "N/A":
                    assertion("deployment", f"not_available.{metric}.{ch}", "N/A", "pdf:p1:Peak Displacement", None)
    if "Peak Vector Sum" in rows:
        for v, u, d in tokens(rows["Peak Vector Sum"])[:1]:
            add("Peak Vector Sum", "vector_sum", v, u, d, "Peak Vector Sum")
    for ln in lines:
        m = re.search(r"Version\s+([\d.]+\s+\d{2}[A-Za-z]{3}\d{4}\S*)", ln)
        if m:
            assertion("source", "report_software_version", m.group(0), "pdf:p1:footer", m.group(1))
    if not ex.measurements:
        raise ExtractionError("PDF_NO_PPV", "no NOMIS measurements could be read")
    return ex
