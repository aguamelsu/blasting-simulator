"""Individual-event engineering blast report (PDF, Spanish 'REPORTE DE VOLADURA') extractor.

Values are engineering-report TRANSCRIPTIONS of instrument readings and operational fields. They
are stored as field_assertions with their source locator; they never overwrite or enter the
instrument-reported measurements. The report may name an instrument (serial, model text): that is
kept as an instrument *mention* and is linked to a deployment only if exactly one deployment of the
event has the same serial (derive.py).
"""

from __future__ import annotations

import re
from pathlib import Path

from ..errors import ExtractionError
from .common import Assertion, Extraction, collapse, fold, iso, parse_es_datetime, split_segments

VERSION = "blast_report_pdf-2"

VOCAB = [
    (r"\bEjecutor\s*:?", "executor"), (r"\bZona\s*:?", "zone"), (r"\bModelo\b", "model"),
    (r"Ubicaci[oó]n del sism[oó]grafo", "seismograph_location"), (r"Numero de Serie|N[uú]mero de Serie", "serial"),
    (r"Vibraci[oó]n del sism[oó]grafo", "vibration_reading"), (r"\bSample Rate\b", "sample_rate"),
    (r"Frecuencia de sism[oó]grafo", "vibration_frequency"), (r"\bOperador\b", "operator"),
    (r"Distancia del sism[oó]grafo", "distance"), (r"Calibraci[oó]n", "calibration"),
    (r"Sobrepresi[oó]n del aire", "air_overpressure"), (r"Frecuencia de sobrepresi[oó]n", "air_overpressure_frequency"),
    (r"\bBarrenos\b", "hole_count"), (r"Hora Detonaci[oó]n", "detonation_time"), (r"\bFase\b", "phase"),
    (r"Sistema Iniciaci[oó]n", "initiation_system"), (r"Temperatura ambiental", "weather_temp"),
    (r"Velocidad del viento", "weather_wind"), (r"Condici[oó]n de clima", "weather_condition"),
    (r"Precipitaci[oó]n", "weather_precipitation"), (r"\bHumedad\b", "weather_humidity"),
    (r"Presi[oó]n barom[eé]trica", "weather_pressure"), (r"Observaciones\s*:", "observations"),
    (r"Elabor[oó]\s*:", "prepared_by"),
]
NUM_UNIT = re.compile(r"([-+]?\d+(?:[.,]\d+)?)\s*(in/s|Hz|psi|m\b|SPS|°\s*C|km/h|%|hPa)?", re.IGNORECASE)


def _num(value: str):
    m = NUM_UNIT.search(value or "")
    if not m:
        return None, None, None
    raw = m.group(1).replace(",", ".")
    dec = len(raw.split(".")[1]) if "." in raw else 0
    return float(raw), re.sub(r"\s+", "", m.group(2) or "") or None, dec


def extract(path: Path, pages: list[str] | None = None) -> Extraction:
    if pages is None:
        from .instantel_pdf import page_texts
        pages = page_texts(path)
    text = pages[0] if pages else ""
    if "REPORTE DE VOLADURA" not in text:
        raise ExtractionError("PDF_NOT_BLAST_REPORT", "title 'REPORTE DE VOLADURA' not found")
    ex = Extraction("blast_report_pdf", None, VERSION)
    A = ex.assertions
    lines = [l.rstrip() for l in text.splitlines()]

    def put(scope: str, name: str, original: str | None, locator: str, normalized=None, unit=None) -> None:
        A.append(Assertion(scope, name, original, f"pdf:p1:{locator}", None if normalized is None else str(normalized), unit))

    fields: dict[str, str] = {}
    for ln in lines:
        for name, value in split_segments(ln, VOCAB):
            fields.setdefault(name, value)
        m = re.match(r"\s*(\d{1,2}/\d{1,2}/\d{4})\s*$", ln)
        if m and "report_date" not in fields:
            d = parse_es_datetime(m.group(1))
            fields["report_date"] = m.group(1)
            put("event", "report_date", m.group(1), "title date", iso(d.date()) if d else None)
        m = re.search(r"dB\s*=\s*([\d.]+)", ln)
        if m:
            put("deployment", "report.air_overpressure_db", m.group(0), "sound level calculation", m.group(1), "dB")
        m = re.search(r"\(([^)]*LAGO[^)]*)\)", ln)
        if m:
            put("event", "evidence_note", ln.strip(), "evidence text", collapse(m.group(1)))

    # ---- instrument mention (never creates a deployment by itself) -------------------------------------------
    if "serial" in fields:
        ex.instrument_mention = {"serial": collapse(fields["serial"]).split(" ")[0], "model_text": collapse(fields.get("model", "")) or None}
        put("source", "mentioned_instrument_serial", fields["serial"], "equipment", ex.instrument_mention["serial"])
        if fields.get("model"):
            put("source", "mentioned_instrument_model", fields["model"], "equipment", collapse(fields["model"]))

    # ---- event-level facts -------------------------------------------------------------------------------------
    def txt(name: str, field: str, scope="event"):
        if field in fields and collapse(fields[field]):
            put(scope, name, fields[field], field, collapse(fields[field]))

    txt("executor", "executor")
    txt("zone", "zone")
    txt("phase", "phase")
    txt("initiation_system", "initiation_system")
    if "hole_count" in fields:
        v, u, _d = _num(fields["hole_count"])
        if v is not None and v == int(v):
            put("event", "hole_count", fields["hole_count"], "hole_count", int(v), None)
    if "detonation_time" in fields:
        m = re.match(r"(\d{1,2}):(\d{2})(?::(\d{2}))?", fields["detonation_time"])
        if m:
            hh = f"{int(m.group(1)):02d}:{m.group(2)}" + (f":{m.group(3)}" if m.group(3) else "")
            put("event", "detonation_time", fields["detonation_time"], "detonation time", hh)
    for name, key in (("weather_temp_c", "weather_temp"), ("weather_humidity_pct", "weather_humidity"),
                      ("weather_precipitation_pct", "weather_precipitation"), ("weather_pressure_hpa", "weather_pressure")):
        if key in fields:
            v, u, _d = _num(fields[key])
            if v is not None:
                put("event", name, fields[key], key, v, {"°C": "°C"}.get(u, u))
    if "weather_wind" in fields:
        v, u, _d = _num(fields["weather_wind"])
        if v is not None:
            put("event", "weather_wind_speed_kmh", fields["weather_wind"], "weather_wind", v, "km/h")
            m = re.search(r"km/h\s*([A-Za-zÑñ]+)", fields["weather_wind"])
            if m:
                put("event", "weather_wind_direction", fields["weather_wind"], "weather_wind", m.group(1))
    if "weather_condition" in fields:
        m = re.search(r"Otro\s+especifique\s*:\s*(.+)$", fields["weather_condition"], re.IGNORECASE)
        put("event", "weather_condition", fields["weather_condition"], "weather_condition", collapse(m.group(1)) if m else None)
        ex.warnings.append("weather condition lists options without visible selection markers; only the free text "
                           "after 'Otro especifique' is extracted")
    if "prepared_by" in fields:
        put("source", "prepared_by", fields["prepared_by"], "prepared by", collapse(fields["prepared_by"]))
    if "observations" in fields:
        put("source", "observations", fields["observations"], "observations", collapse(fields["observations"]))

    # ---- instrument-related transcriptions (deployment scope when the serial links, else event scope) -------------
    for key, name in (("sample_rate", "report.sample_rate"), ("vibration_reading", "report.vibration_reading"),
                      ("vibration_frequency", "report.vibration_frequency"), ("distance", "report.seismograph_distance"),
                      ("air_overpressure", "report.air_overpressure"),
                      ("air_overpressure_frequency", "report.air_overpressure_frequency")):
        if key in fields:
            v, u, d = _num(fields[key])
            put("deployment", name, fields[key], key, v, "sps" if (u or "").upper() == "SPS" else u)
    if "operator" in fields:
        put("deployment", "report.operator", fields["operator"], "operator", collapse(fields["operator"]))
    if "calibration" in fields:
        d = parse_es_datetime(fields["calibration"])
        put("deployment", "report.calibration_date", fields["calibration"], "calibration", iso(d.date()) if d else None)
    if "seismograph_location" in fields:
        m = re.search(r"(-?\d+\.\d+)\s*°?\s*,\s*(-?\d+\.\d+)", fields["seismograph_location"])
        put("deployment", "report.seismograph_location", fields["seismograph_location"], "seismograph_location",
            f"{m.group(1)},{m.group(2)}" if m else None, "deg" if m else None)   # M7 R4 (F-12): a text label has no unit
    else:
        ex.placeholders.append({"field": "seismograph_location", "value": None, "reason": "not present", "locator": "pdf:p1"})
    if "distance" not in fields:
        ex.placeholders.append({"field": "seismograph_distance", "value": None, "reason": "not present", "locator": "pdf:p1"})
    if not A:
        raise ExtractionError("PDF_NO_FIELDS", "no recognisable fields in the engineering blast report")
    return ex
