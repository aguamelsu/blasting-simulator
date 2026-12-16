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

VERSION = "instantel_pdf-5"      # -5 (M7 D-1): the check/cross marks the genuine report prints before each Sensor Check status
#                                  are formatting (a closed list, directly before the word and consistent with it);
#                                  -4 (M7 R4 addendum): repeated headers/rows, extra values, Sensor Check slots, non-velocity units;
#                                  -3 (M7 R4): the printed geophone header is recorded as component evidence; a PPV row
#                                  without a documented unit is preserved as raw assertions instead of failing the report
GEOPHONE_HEADER_FIELD = "geophone_channel_header"
UNVERIFIED_PPV_FIELD = "reported_unverified.ppv."      # + channel name: a number printed without a documented unit
UNASSIGNED_PPV_FIELD = "unassigned_row.ppv"            # a PPV row whose values cannot be positioned on the channels
DECORATED_ROW_FIELD = "decorated_row.sensor_check"    # the verbatim Sensor Check row when status marks were read as formatting
CHECK_MARKS = "✔✓✅☑"               # heavy check mark, check mark, white heavy check mark, ballot box with check
CROSS_MARKS = "✘✗✕✖❌"         # heavy ballot X, ballot X, multiplication X, heavy multiplication X, cross mark
STATUS_SLOT = re.compile(rf"\s*(?:(?P<mark>[{CHECK_MARKS}{CROSS_MARKS}])\s*)?(?P<word>Passed|Failed|N/A)(?=\s|$)")
CHART_TEXT = re.compile(r"\s+Velocity versus Frequency.*$", re.I)    # chart title printed on the same text line
RAW_TOKEN = re.compile(rf"\s*({NUMBER})(?:\s+([A-Za-z][A-Za-z/]*))?")


def page_texts(path: Path) -> list[str]:
    with pdfplumber.open(path) as pdf:
        return [(page.extract_text() or "") for page in pdf.pages]


def _pairs(rest: str) -> list[tuple[float, str, int]]:
    return value_units(rest)


def _status_slots(text: str) -> list[tuple[str | None, str]] | None:
    """``[(marker or None, status word)]`` of a Sensor Check row, or None when anything else is in the row.

    Only the markers listed in ``CHECK_MARKS`` / ``CROSS_MARKS`` are formatting, and only directly before a status word
    (attached or separated by white space). Any other symbol, a marker without a word, a trailing marker or two markers
    before one word make the row unreadable, so it stays discoverable as a verbatim row."""
    slots, pos = [], 0
    while pos < len(text):
        m = STATUS_SLOT.match(text, pos)
        if not m:
            return None
        slots.append((m.group("mark"), m.group("word")))
        pos = m.end()
    return slots


def _marker_agrees(mark: str, word: str) -> bool:
    return (mark in CHECK_MARKS and word == "Passed") or (mark in CROSS_MARKS and word == "Failed")


def _search(text: str, pattern: str, flags=re.M):
    return re.search(pattern, text, flags)


def _is_velocity_unit(word: str) -> bool:
    from ..measurement import quantities as Q
    rule = Q.unit_rule(word)
    return rule is not None and rule[1] == "velocity"


def raw_tokens(rest: str) -> list[tuple[str, str | None]]:
    """The leading ``number [unit word]`` tokens of a measurement row exactly as printed (nothing is interpreted).
    The unit word, when present, is whatever letters follow the number; it is only *a printed word* until the unit
    vocabulary recognises it. Chart text that shares the line is cut off first."""
    text = CHART_TEXT.sub("", rest or "").strip()
    out: list[tuple[str, str | None]] = []
    position = 0
    while True:
        m = RAW_TOKEN.match(text, position)
        if not m:
            break
        out.append((m.group(1), m.group(2)))
        position = m.end()
    return out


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
    geo_idx = [i for i, ln in enumerate(lines) if ln.startswith("ISEE Triaxial Geophone")]
    mic_i = next((i for i, ln in enumerate(lines) if ln.startswith("ISEE Linear Microphone")), None)
    channels: list[str] = []
    header_conflict = False
    if geo_idx:
        # Every printed geophone header is preserved (the first at the historical locator, later ones numbered). Identical
        # repetitions are harmless; a header that names different components makes the component set ambiguous (M7 R4).
        named = [lines[i].replace("ISEE Triaxial Geophone", "").split()[:3] for i in geo_idx]
        named = [n if len(n) == 3 else [] for n in named]
        if all(n for n in named):
            for k, (i, n) in enumerate(zip(geo_idx, named), start=1):
                add(GEOPHONE_HEADER_FIELD, lines[i], "pdf:p1:ISEE Triaxial Geophone" + (f"#{k}" if k > 1 else ""),
                    "|".join(n))
            if len({tuple(x.casefold() for x in n) for n in named}) > 1:
                header_conflict = True
                ex.diagnostics.append({"code": "GEOPHONE_HEADER_CONFLICTING", "locator": "pdf:p1:ISEE Triaxial Geophone",
                                       "message": "the report prints geophone headers that name different components; "
                                                  "no component set is documented, no value was assigned to a channel "
                                                  "and no measurement was created"})
                ex.warnings.append("GEOPHONE_HEADER_CONFLICTING: the report prints contradictory geophone headers")
            else:
                channels = named[0]
        else:
            ex.warnings.append("geophone channel names not found")
    else:
        ex.warnings.append("geophone section not found")
    if channels or header_conflict:
        if channels:
            acq["component_scheme"] = "|".join(channels)
        # the lines of every geophone block (up to the next geophone header or the microphone section)
        stops = sorted({*geo_idx, *([mic_i] if mic_i is not None else []), len(lines)})
        section: list[str] = []
        for i in geo_idx:
            section.extend(lines[i + 1:min(s for s in stops if s > i)])

        def rows(label):
            return [ln[len(label):].strip() for ln in section if ln.startswith(label)]

        def conflict(label, found, code="GEOPHONE_ROW_CONFLICTING") -> None:
            ex.diagnostics.append({"code": code, "locator": f"pdf:p1:{label}",
                                   "message": f"the report prints {len(found)} different {label!r} rows; none was used"})
            ex.warnings.append(f"{code}: {label!r} printed with different values; none was used")

        def row(label):
            """The one row of that label; identical repetitions count once, different ones are preserved by the caller
            (``conflict``) and never selected."""
            found = rows(label)
            distinct = {" ".join(CHART_TEXT.sub("", r).split()).casefold() for r in found}
            if len(distinct) > 1:
                conflict(label, sorted(distinct))
                return None
            return found[0] if found else None

        def per_channel(label, metric, scale_note=None):
            rest = row(label)
            if rest is None:
                if not rows(label):
                    ex.warnings.append(f"geophone row not found: {label}")
                return
            vals = _pairs(rest)[: len(channels)]
            if len(vals) != len(channels):
                ex.warnings.append(f"geophone row {label!r}: expected {len(channels)} values, found {len(vals)}")
                return
            for ch, (v, u, d) in zip(channels, vals):
                ex.measurements.append(Measurement(ch, metric, v, u, f"pdf:p1:{label}", ref, d))

        def diagnose(code: str, message: str, locator: str) -> None:
            ex.diagnostics.append({"code": code, "message": message, "locator": locator})
            ex.warnings.append(f"{code}: {message}")

        ppv_row_present = False

        def ppv_row() -> None:
            """The PPV row. Complete (one documented VELOCITY unit per printed channel, nothing else that could be a
            further value): measurements, as always. Anything else is PARTIAL evidence: every readable number is kept
            as a raw assertion with its locator, the missing / unknown / non-velocity unit is stated, no measurement is
            created and nothing is assigned or assumed."""
            nonlocal ppv_row_present
            label, locator = "Peak Particle Velocity", "pdf:p1:Peak Particle Velocity"
            found = rows(label)
            if not found:
                ex.warnings.append("geophone row not found: Peak Particle Velocity")
                return
            ppv_row_present = True
            distinct = {" ".join(CHART_TEXT.sub("", r).split()).casefold() for r in found}
            if header_conflict or len(distinct) > 1:
                # contradictory repetition (or no documented component set): every row is kept verbatim, none is used
                for k, r in enumerate(found, start=1):
                    A.append(Assertion("deployment", UNASSIGNED_PPV_FIELD, r, locator + (f"#{k}" if k > 1 else "")))
                if not header_conflict:
                    diagnose("PPV_ROW_CONFLICTING", f"the report prints {len(distinct)} different Peak Particle Velocity "
                             "rows; every row is kept verbatim, no value was assigned to a channel and no measurement "
                             "was created", locator)
                return
            rest = found[0]
            for k, r in enumerate(found[1:], start=2):
                A.append(Assertion("deployment", "repeated_identical_row.ppv", r, f"{locator}#{k}"))
            n = len(channels)
            pairs = _pairs(CHART_TEXT.sub("", rest))[:n]
            tokens = raw_tokens(rest)
            if len(tokens) < n:
                A.append(Assertion("deployment", UNASSIGNED_PPV_FIELD, rest, locator))
                diagnose("PPV_ROW_UNREADABLE" if not tokens else "PPV_ROW_INCOMPLETE",
                         f"the PPV row holds {len(tokens)} readable value(s) for {n} printed channels; the row is "
                         "kept verbatim, no value was assigned to a channel and no measurement was created", locator)
                return
            extras = tokens[n:]
            if any(w is not None and _is_velocity_unit(w) for _num, w in extras):
                # a further velocity value: the positional correspondence of the row to the printed channels is ambiguous
                A.append(Assertion("deployment", UNASSIGNED_PPV_FIELD, rest, locator))
                diagnose("PPV_ROW_EXTRA_VALUES", f"the PPV row holds {len(tokens)} values with a velocity unit for {n} "
                         "printed channels; the positional correspondence is ambiguous, the row is kept verbatim, no "
                         "value was assigned to a channel and no measurement was created", locator)
                return
            if extras:
                text = " ".join(f"{num} {w}" if w else num for num, w in extras)
                A.append(Assertion("deployment", "unexplained_row_tokens.ppv", text, locator))
                diagnose("PPV_ROW_EXTRA_TOKENS", f"the PPV row holds the additional text {text!r} after the {n} "
                         "channel values; it is not a velocity value and was preserved, not interpreted", locator)
            head = tokens[:n]
            if len(pairs) == n and all(w is not None and _is_velocity_unit(w) and w.lower() == p[1].lower()
                                       for (_num, w), p in zip(head, pairs)):
                for ch, (v, u, d) in zip(channels, pairs):
                    ex.measurements.append(Measurement(ch, "ppv", v, u, locator, ref, d))
                return
            from ..measurement import quantities as Q
            for ch, (number, word) in zip(channels, head):
                A.append(Assertion("deployment", UNVERIFIED_PPV_FIELD + ch, f"{number} {word}" if word else number,
                                   locator, number, word))
                if word is not None and _is_velocity_unit(word):
                    continue                                  # a documented unit for this value; the row is incomplete elsewhere
                if word is None:
                    diagnose("PPV_UNIT_MISSING", f"{ch}: the value {number} is printed without a unit; no unit "
                                                 "was assumed and no measurement was created", locator)
                elif Q.unit_rule(word) is not None:
                    diagnose("PPV_UNIT_DIMENSION_MISMATCH", f"{ch}: the value {number} has the unit {word!r}, which is a "
                             f"{Q.unit_rule(word)[1]} unit, not a velocity; the original text was preserved and no "
                             "velocity measurement was created", locator)
                else:
                    diagnose("PPV_UNIT_UNRECOGNISED", f"{ch}: the value {number} has the printed unit text "
                                                      f"{word!r}, which is not a documented velocity unit; no "
                                                      "measurement was created", locator)

        def slot_row(label, kind):
            """Positional slots of a Sensor Check row: one entry per printed channel, ``None`` for ``N/A``. A row that
            cannot be read as exactly that many slots is preserved verbatim and maps nothing."""
            rest = row(label)
            if rest is None:
                return None
            locator = f"pdf:p1:{label}"
            text = CHART_TEXT.sub("", rest).strip()
            if kind == "result":
                parsed = _status_slots(text)
                if parsed is not None and any(mark and not _marker_agrees(mark, word) for mark, word in parsed):
                    A.append(Assertion("deployment", "unassigned_row." + label.lower().replace(" ", "_"), rest, locator))
                    diagnose("SENSOR_CHECK_MARKER_CONTRADICTORY",
                             f"the {label!r} row prints a status marker that contradicts its status word; the row is kept "
                             "verbatim and no value was assigned to a channel", locator)
                    return None
                slots = [None if word == "N/A" else word for _m, word in parsed or []]
                ok = parsed is not None and len(parsed) == len(channels)
                if ok and any(mark for mark, _w in parsed):         # decoration was read as formatting: keep the printed row
                    A.append(Assertion("deployment", DECORATED_ROW_FIELD, text, locator))
            else:
                pattern = re.compile(rf"\s*(N/A|{NUMBER}(?:\s*Hz)?)(?=\s|$)")
                slots, pos = [], 0
                while (m := pattern.match(text, pos)):
                    slots.append(None if m.group(1) == "N/A" else m.group(1))
                    pos = m.end()
                ok = len(slots) >= len(channels)
                slots = slots[:len(channels)]
            if not ok:
                A.append(Assertion("deployment", "unassigned_row." + label.lower().replace(" ", "_"), rest, locator))
                diagnose("SENSOR_CHECK_ROW_MALFORMED", f"the {label!r} row cannot be read as one value per printed "
                         f"channel ({len(channels)}); it is kept verbatim and no value was assigned to a channel", locator)
                return None
            return slots

        ppv_row()
        if header_conflict:                    # no documented component set: no row can be positioned on a channel
            per_channel = slot_row = lambda *_a, **_k: None   # noqa: E731
        per_channel("Zero Crossing Frequency", "zero_crossing_frequency")
        per_channel("Time (Relative to Trigger)", "time_of_peak")
        per_channel("Peak Acceleration", "peak_acceleration")
        per_channel("Peak Displacement", "peak_displacement")
        if (slots := slot_row("Sensor Check", "result")) is not None:
            for ch, res in zip(channels, slots):
                if res is None:
                    add(f"sensor_check_not_available.{ch}", "N/A", "pdf:p1:Sensor Check")
                else:
                    add(f"sensor_check_result.{ch}", res, "pdf:p1:Sensor Check")
        if (slots := slot_row("Frequency", "number")) is not None:
            for ch, s in zip(channels, slots):
                if s is None:
                    add(f"sensor_check_frequency_not_available.{ch}", "N/A", "pdf:p1:Frequency (sensor check)")
                else:
                    v, u, _d = _pairs(s if "Hz" in s else s + " Hz")[0]
                    add(f"sensor_check_frequency.{ch}", f"{v} {u}", "pdf:p1:Frequency (sensor check)", repr(v), u, "Hz")
        if (slots := slot_row("Overswing Ratio", "number")) is not None:
            for ch, s in zip(channels, slots):
                if s is None:
                    add(f"sensor_check_overswing_ratio_not_available.{ch}", "N/A", "pdf:p1:Overswing Ratio")
                else:
                    add(f"sensor_check_overswing_ratio.{ch}", s, "pdf:p1:Overswing Ratio", s)
        if (rest := row("Peak Vector Sum")) is not None:
            m = re.match(rf"({NUMBER})\s*(in/s)\s+at\s+({NUMBER})\s*(sec)", rest)
            if m:
                ex.measurements.append(Measurement("VectorSum", "vector_sum", float(m.group(1)), m.group(2),
                                                   "pdf:p1:Peak Vector Sum", ref, decimals(m.group(1))))
                ex.measurements.append(Measurement("VectorSum", "time_of_peak", float(m.group(3)), m.group(4),
                                                   "pdf:p1:Peak Vector Sum", ref, decimals(m.group(3))))
            else:
                ex.warnings.append("peak vector sum row could not be parsed")
        elif not rows("Peak Vector Sum"):
            ex.warnings.append("geophone row not found: Peak Vector Sum")
        if not any(m.metric == "ppv" for m in ex.measurements) and not ppv_row_present:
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
