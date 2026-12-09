"""Deterministic curation of event-level facts from source assertions (Milestone 3).

Rules (full text in docs/TIME.md and docs/EVENT_CURATION.md):

* An ``events`` column is set ONLY when every source that states the field agrees (accent- and
  case-insensitive for text, within 1e-9 for numbers). The text comes from the highest-precedence
  source. When sources disagree the column stays NULL and an EVENT_FIELD_CONFLICT flag lists every
  source-specific value; nothing is chosen silently. ``blast_type`` and ``blast_purpose`` are never
  curated here (codes are not comparable across documents).
* DATE: calendar dates stated by any source (document date, report date, an unlabelled report date,
  the date part of an instrument clock reading) must all agree. A disputed HOUR never invalidates a
  corroborated date.
* TIME: clock readings are naive local readings (no time zone is documented anywhere). ORIGINAL instrument
  timestamps (an instrument's own clock reading or generated file name) are kept apart from TRANSCRIBED times
  (blast report, workbook), which may be copied from an instrument report and therefore never count as
  independent corroboration. ``detonation_time_local`` is set (minute resolution) only when >= 2 DISTINCT
  instruments state the same minute and no instrument original states another minute
  (status ``corroborated_by_independent_instruments``). Otherwise it stays NULL and ``detonation_time_status``
  is ``provisional_disputed`` / ``provisional_uncorroborated``; every reading stays in ``detonation_time_basis``
  and ``field_assertions``. Planned times are never used. ``event_time_zone`` / ``event_time_utc`` stay NULL.* ASSOCIATION corroboration is computed per (event, source) from agreement with the curated values.
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from . import units
from .extract import Entry
from .extractors.common import fold
from .flags import Detection, _d

DOC_PRECEDENCE = {"blast_report_pdf": 0, "spreadsheet_xlsx": 1, "word_docx": 2}
# assertion field -> (events column, kind, standard unit expected or None)
FIELDS: dict[str, tuple[str, str, str | None]] = {
    "zone": ("zone", "text", None), "bank": ("bank", "text", None), "phase": ("phase", "text", None),
    "supervisor": ("supervisor", "text", None), "executor": ("executor", "text", None),
    "material_type": ("material_type", "text", None), "initiation_system": ("initiation_system", "text", None),
    "weather_condition": ("weather_condition", "text", None), "weather_wind_direction": ("weather_wind_direction", "text", None),
    "hole_count": ("hole_count", "int", None), "hole_diameter_in": ("hole_diameter_in", "num", "in"),
    "burden_m": ("burden_m", "num", "m"), "spacing_m": ("spacing_m", "num", "m"), "avg_depth_m": ("avg_depth_m", "num", "m"),
    "stemming_m": ("stemming_m", "num", "m"), "rock_density_t_m3": ("rock_density_t_m3", "num", "t/m3"),
    "volume_m3": ("volume_m3", "num", "m3"), "reported_powder_factor": ("reported_powder_factor", "num", None),
    "weather_temp_c": ("weather_temp_c", "num", None), "weather_wind_speed_kmh": ("weather_wind_speed_kmh", "num", None),
    "weather_humidity_pct": ("weather_humidity_pct", "num", None),
    "weather_precipitation_pct": ("weather_precipitation_pct", "num", None),
    "weather_pressure_hpa": ("weather_pressure_hpa", "num", None),
}
CURATED_COLUMNS = sorted({c for c, _k, _u in FIELDS.values()} |
                         {"event_date", "detonation_time_local", "event_date_basis", "detonation_time_basis", "detonation_time_status",
                          "event_time_zone", "event_time_utc"})
DATE_FIELDS = ("event_date", "report_date", "report_date_unlabeled")
CLOCK_FIELDS = ("instrument_event_datetime",)          # naive instrument clock readings
AS_PERFORMED_TIME_FIELDS = ("detonation_time",)
GEO_FIELDS = {"location", "gps_coordinates", "distance_to_source", "gps_location", "gps_source_location", "distance",
              "seismograph_location", "seismograph_distance", "blast_area_coordinates", "sample_hole_coordinate"}


def _short(sid: str) -> str:
    return sid[:12]


def _label(e: Entry, sid: str) -> str:
    return f"{e.doc_type} {_short(sid)}"


def _value(a) -> tuple[Any, str | None]:
    """(comparable value, standard unit) of an assertion; None when it cannot be compared."""
    if a.value_normalized is None:
        return None, None
    return a.value_normalized, a.unit_original


def _scalar(a, kind: str, std_unit: str | None):
    raw = a.value_normalized
    if raw is None:
        return None
    if kind == "text":
        return str(raw)
    try:
        v = float(raw)
    except ValueError:
        return None
    if a.unit_original:
        std, ustd, _note = units.standardize(v, a.unit_original)
        if ustd is not None and std is not None:
            if std_unit is not None and ustd != std_unit:
                return None            # unit does not match the column's unit: not curated
            v = std
    elif std_unit is not None and kind == "num" and a.field_name != "volume_m3":
        return None                    # a unit-less number cannot fill a unit-bearing column
    return int(v) if kind == "int" and float(v).is_integer() else v


def curate_event(event_id: str, items: list[tuple[str, Entry]], reported_ppv: list[dict], reported_other: list[dict]
                 ) -> tuple[dict[str, Any], dict[tuple[str, str], dict[str, Any]], list[Detection], list[dict]]:
    """Returns (events updates, association updates, detections, geometry rows)."""
    det: list[Detection] = []
    upd: dict[str, Any] = {}
    docs = [(sid, e) for sid, e in items if e.extraction is not None]
    by_field: dict[str, list[tuple[str, Entry, Any, Any]]] = defaultdict(list)
    for sid, e in docs:
        for a in e.extraction.assertions:
            by_field[a.field_name].append((sid, e, a, None))

    # ---- generic fields ------------------------------------------------------------------------------------
    for fname, (col, kind, std_unit) in FIELDS.items():
        vals: list[tuple[str, Entry, Any]] = []
        for sid, e, a, _ in by_field.get(fname, []):
            if a.scope == "deployment" and e.doc_type not in DOC_PRECEDENCE:
                continue
            v = _scalar(a, kind, std_unit)
            if v is not None:
                vals.append((sid, e, v))
        if not vals:
            continue
        key = (lambda v: fold(str(v)).strip()) if kind == "text" else (lambda v: round(float(v), 9))
        groups: dict[Any, list[tuple[str, Entry, Any]]] = defaultdict(list)
        for sid, e, v in vals:
            groups[key(v)].append((sid, e, v))
        if len(groups) == 1:
            best = sorted(vals, key=lambda t: (DOC_PRECEDENCE.get(t[1].doc_type, 9), t[0]))[0]
            upd[col] = best[2]
        else:
            det.append(_d(event_id, "info", "EVENT_FIELD_CONFLICT", fname,
                          f"Sources state different values for '{fname}'; events.{col} left NULL, all kept in "
                          "field_assertions: " + "; ".join(
                              f"{g[0][2]!r} ({', '.join(_label(e, s) for s, e, _v in g)})" for g in groups.values()) + "."))

    # ---- date ------------------------------------------------------------------------------------------------
    dates: dict[str, list[tuple[str, Entry, str]]] = defaultdict(list)
    for f in DATE_FIELDS:
        for sid, e, a, _ in by_field.get(f, []):
            if a.value_normalized:
                dates[a.value_normalized[:10]].append((sid, e, f))
    for sid, e, a, _ in by_field.get("instrument_event_datetime", []):
        if a.value_normalized:
            dates[a.value_normalized[:10]].append((sid, e, "instrument_clock_date"))
    if len(dates) == 1:
        d, who = next(iter(dates.items()))
        import datetime as _dt
        upd["event_date"] = _dt.date.fromisoformat(d)
        n_inst = len({f"{e.extraction.instrument['vendor']}:{e.extraction.instrument['serial']}" for s, e, f in who if f == "instrument_clock_date"})
        n_doc = len({s for s, e, f in who if f != "instrument_clock_date"})
        upd["event_date_basis"] = (f"all stated dates agree; {n_inst} instrument clock(s) and {n_doc} document date(s) "
                                   "(calendar date only; independent of the disputed hour): " + "; ".join(
            f"{_label(e, s)} ({f})" for s, e, f in sorted(who, key=lambda w: (w[1].doc_type, w[0]))))
    elif len(dates) > 1:
        det.append(_d(event_id, "warning", "EVENT_DATE_CONFLICT", event_id,
                      "Sources state different calendar dates; events.event_date left NULL: " + "; ".join(
                          f"{d} <- " + ", ".join(f"{_label(e, s)} ({f})" for s, e, f in w) for d, w in sorted(dates.items())) + "."))

    # ---- time ------------------------------------------------------------------------------------------------
    # Original instrument timestamps (the instrument's own clock reading or its generated file name) are kept
    # apart from TRANSCRIBED times (blast report, workbook: typed by a person, possibly copied from an instrument
    # report). Agreement among documents is not independent corroboration: only distinct instruments (each with
    # its own clock) count as independent origins. Transcriptions are listed but never counted.
    inst: dict[str, dict[str, list[tuple[str, Entry, str]]]] = defaultdict(lambda: defaultdict(list))  # HH:MM -> origin -> items
    trans: dict[str, list[tuple[str, Entry, str]]] = defaultdict(list)                                  # HH:MM -> items
    for f in CLOCK_FIELDS + ("event_file_name_datetime",) + AS_PERFORMED_TIME_FIELDS:
        for sid, e, a, _ in by_field.get(f, []):
            m = re.search(r"(\d{2}:\d{2})", a.value_normalized or "")
            if not m:
                continue
            if f in AS_PERFORMED_TIME_FIELDS or not e.extraction.instrument:
                trans[m.group(1)].append((sid, e, f))
            else:
                origin = f"{e.extraction.instrument['vendor']}:{e.extraction.instrument['serial']}"
                inst[m.group(1)][origin].append((sid, e, f))
    describe = lambda items: ", ".join(f"{_label(e, s)} ({f})" for s, e, f in sorted(items, key=lambda i: (i[1].doc_type, i[0], i[2])))  # noqa: E731
    candidates = {hm: o for hm, o in inst.items() if len(o) >= 2}
    cand_time = None
    all_hm = set(inst) | set(trans)
    parts = []
    if inst:
        parts.append("instrument originals: " + "; ".join(
            f"{hm} <- " + ", ".join(f"{o}: {describe(i)}" for o, i in sorted(origins.items())) for hm, origins in sorted(inst.items())))
    if trans:
        parts.append("transcribed (NOT counted as independent): " + "; ".join(f"{hm} <- {describe(i)}" for hm, i in sorted(trans.items())))
    status = None
    if len(candidates) == 1:
        cand_time = next(iter(candidates))
        dissent = {hm for hm in inst if hm != cand_time}
        if not dissent:
            upd["detonation_time_local"], status = cand_time, "corroborated_by_independent_instruments"
        else:
            status = "provisional_disputed"
    elif all_hm:
        status = "provisional_uncorroborated"
    if status:
        upd["detonation_time_status"] = status
        label = {"corroborated_by_independent_instruments": f"{cand_time} stated by >= 2 distinct instruments and contradicted by no instrument reading",
                 "provisional_disputed": f"PROVISIONAL candidate {cand_time} (>= 2 distinct instruments) but at least one instrument original "
                                         f"states another minute; authoritative source not verified",
                 "provisional_uncorroborated": "PROVISIONAL: no minute is stated by >= 2 distinct instruments"}[status]
        upd["detonation_time_basis"] = (label + " [minute resolution; naive local clock readings; no time zone documented]. "
                                        + ". ".join(parts))
    if status in ("provisional_disputed",) or (status == "provisional_uncorroborated" and len(all_hm) > 1):
        det.append(_d(event_id, "warning", "EVENT_TIME_UNRESOLVED", event_id,
                      "Event time left NULL (provisional): " + upd["detonation_time_basis"]))

    # annotate timestamp-conflict flags with the corroboration outcome (done by the caller on the Detection)
    corroborated_time = upd.get("detonation_time_local")
    # ---- targeted measurement/document consistency flags ----------------------------------------------------------
    for sid, e, a, _ in by_field.get("report.vibration_reading", []):
        label = next((b.value_normalized for s2, e2, b, _ in by_field.get("report.vibration_axis_label", []) if s2 == sid), None)
        if label is None or a.value_normalized is None:
            continue
        val = float(a.value_normalized)
        dec = len(a.value_normalized.split(".")[1]) if "." in a.value_normalized else 0
        same_name = [r for r in reported_ppv if r["channel_native"].lower() == label.lower() and r["value_standardized"] is not None]
        for r in same_name:
            tol = 10.0 ** -dec + 10.0 ** -r["decimals"]
            if abs(r["value_standardized"] - val) > tol:
                matches = [x for x in reported_ppv if x["value_standardized"] is not None
                           and abs(x["value_standardized"] - val) <= 10.0 ** -dec + 10.0 ** -x["decimals"]]
                det.append(_d(event_id, "warning", "REPORT_COMPONENT_LABEL_MISMATCH", f"{_short(sid)}|{r['deployment_id']}|{label}",
                              f"{_label(e, sid)} gives {val:g} in/s labelled '{label}', but the instrument reports "
                              f"{r['channel_native']} = {r['value_standardized']:g} in/s ({r['source_label']}). "
                              + ("The report value agrees with instrument channel(s): " + ", ".join(
                                  f"{x['channel_native']} = {x['value_standardized']:g}" for x in matches)
                                 + " - the component label is probably wrong; not corrected, instrument values kept."
                                 if matches else "No instrument channel matches it.")))
    for sid, e, a, _ in by_field.get("report.air_overpressure_frequency", []):
        if a.value_normalized is None:
            continue
        val = float(a.value_normalized)
        mic = [r for r in reported_other if r["metric"] in ("zero_crossing_frequency", "dominant_frequency", "reported_frequency")
               and (r["channel_native"].lower().startswith("mic") or r["channel_native"].lower().startswith("air"))]
        if mic and not any(abs(r["value_standardized"] - val) <= 0.15 for r in mic if r["value_standardized"] is not None):
            det.append(_d(event_id, "warning", "ENGINEERING_MIC_FREQUENCY_DISCREPANCY", f"{_short(sid)}",
                          f"{_label(e, sid)} states an air-overpressure frequency of {val:g} Hz; instrument-reported "
                          "acoustic frequencies are " + ", ".join(f"{r['channel_native']} {r['metric']} {r['value_standardized']:g} Hz"
                                                               for r in mic if r["value_standardized"] is not None)
                          + ". The stated value may be a microphone sensor-check frequency rather than a measured acoustic "
                            "frequency - UNVERIFIED (the sensor-check text was not parsed). Not reconciled."))
    for sid, e, a, _ in by_field.get("report.seismograph_distance", []):
        det.append(_d(event_id, "warning", "REPORTED_DISTANCE_UNVERIFIED", _short(sid),
                      f"{_label(e, sid)} states a seismograph distance of {a.value_original!r}; no independent measurement "
                      "(instrument GPS/distance fields are placeholders) supports it, so it is kept as an assertion only "
                      "and NOT stored as deployments.distance_to_blast_m."))
    geo: dict[str, list[str]] = defaultdict(list)
    blank: dict[str, list[str]] = defaultdict(list)
    for sid, e in docs:
        for p in e.extraction.placeholders:
            (geo if p["field"] in GEO_FIELDS else blank)[sid].append(
                f"{p['field']}" + (f"={p['value']!r}" if p.get("value") else "") + f" ({p['reason']})")
    for sid, fl in geo.items():
        det.append(_d(event_id, "info", "GEOGRAPHIC_INFO_MISSING_OR_PLACEHOLDER", _short(sid),
                      f"{_label(dict(docs)[sid], sid)}: " + "; ".join(sorted(fl)) + ". Not stored as geographic facts."))
    for sid, fl in blank.items():
        det.append(_d(event_id, "info", "DOCUMENT_FIELD_BLANK", _short(sid),
                      f"{_label(dict(docs)[sid], sid)}: " + "; ".join(sorted(fl)) + "."))

    # ---- geometry: only from an unambiguous single source ------------------------------------------------------------
    geometry: list[dict] = []
    vsrc: dict[str, list[tuple[int, Any]]] = defaultdict(list)
    for fname, lst in by_field.items():
        m = re.fullmatch(r"blast_area_vertex_(\d+)", fname)
        if m:
            for sid, e, a, _ in lst:
                vsrc[sid].append((int(m.group(1)), a))
    if len(vsrc) == 1:
        sid, verts = next(iter(vsrc.items()))
        for n, a in sorted(verts, key=lambda t: t[0]):
            lat, lon = (float(x) for x in a.value_normalized.split(","))
            geometry.append({"event_id": event_id, "vertex_seq": n, "latitude_deg": lat, "longitude_deg": lon,
                             "source_id": sid, "locator": a.locator})
    elif len(vsrc) > 1:
        det.append(_d(event_id, "warning", "EVENT_GEOMETRY_AMBIGUOUS", event_id,
                      "Several sources list blast-area vertices; event_geometry not populated: " + ", ".join(map(_short, vsrc))))

    # ---- association corroboration ---------------------------------------------------------------------------------------
    mention_serials = {a.value_normalized for sid, e, a, _ in by_field.get("mentioned_instrument_serial", []) if a.value_normalized}
    assoc: dict[tuple[str, str], dict[str, Any]] = {}
    cur_date, cur_time = upd.get("event_date"), cand_time
    for sid, e in docs:
        ex = e.extraction
        own = {a.field_name: a for a in ex.assertions}
        s_dates = {a.value_normalized[:10] for a in ex.assertions if a.field_name in DATE_FIELDS + CLOCK_FIELDS and a.value_normalized}
        s_times = {m.group(1) for a in ex.assertions if a.field_name in CLOCK_FIELDS + AS_PERFORMED_TIME_FIELDS and a.value_normalized
                   for m in [re.search(r"(\d{2}:\d{2})", a.value_normalized)] if m}
        title = own.get("document_title")
        status, evid = "not_assessed", "no date, time or event identifier stated in the document"
        if title and event_id.lower() in title.value_original.lower():
            status, evid = "corroborated", f"document title names the event id: {title.value_original!r}"
        elif cur_date is not None and s_dates and not (s_dates <= {cur_date.isoformat()}):
            status, evid = "conflicting", f"document date(s) {sorted(s_dates)} differ from the curated event date {cur_date}"
        elif s_dates or s_times:
            date_ok = cur_date is not None and s_dates == {cur_date.isoformat()}
            time_ok = cur_time is not None and cur_time in s_times
            if ex.instrument:
                serial = ex.instrument["serial"]
                named = serial in mention_serials
                if date_ok and time_ok and named:
                    status, evid = "corroborated", (f"date and time agree with the event date / candidate time (events.detonation_time_status says whether the time is corroborated) and the instrument "
                                                    f"serial {serial} is named by another document of the event")
                else:
                    status = "uncorroborated"
                    evid = ("provisional: " + ("date" if date_ok else "date not corroborated") + " / "
                            + ("time" if time_ok else "time not corroborated") + " agree with the event date / candidate time; instrument serial "
                            + (f"{serial} is named by another document" if named else f"{serial} is not named by any other document")
                            + "; no GPS/distance information links the instrument to the blast")
            elif date_ok and (time_ok or not s_times):
                status, evid = "corroborated", "stated date" + (" and time" if s_times else "") + " agree with the event date / candidate time (see events.detonation_time_status)"
            else:
                status = "uncorroborated"
                evid = "stated date/time do not (fully) agree with curated event values or the event values are not curated"
        assoc[(event_id, sid)] = {"corroboration_status": status, "corroboration_evidence": evid}
    return upd, assoc, det, geometry
