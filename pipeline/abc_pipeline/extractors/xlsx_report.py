"""Individual-event engineering workbook (xlsx) extractor.

Reads EVERY worksheet (visible or not): labelled cell values and all embedded images/shapes with
their worksheet and cell anchor. The explosive material table (quantities of explosives and
accessories) is deliberately not extracted: operational explosive design is out of scope; the
original workbook is preserved unchanged in the raw directory.

Labels are matched accent-/case-insensitively against a small Spanish vocabulary (``LABELS``) in
two layouts: 'Label: value' in one cell, or a label cell followed by the value to its right (or
below, for time labels). Nothing is guessed for unlabelled cells except that they are recorded as
such (``report_date_unlabeled``).
"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.utils import get_column_letter

from ..errors import ExtractionError
from . import ooxml
from .common import Assertion, Extraction, collapse, fold

VERSION = "xlsx_report-1"

# folded label -> (assertion field, kind, unit-from-next-cell?, direction)
LABELS: dict[str, tuple[str, str, str]] = {
    "banco": ("bank", "text", "right"), "fase": ("phase", "text", "right"),
    "supervisor": ("supervisor", "text", "right"), "zona": ("zone", "text", "right"),
    "diametro efectivo": ("hole_diameter_in", "num", "right"), "diam. barrenado": ("hole_diameter_in", "num", "right"),
    "diametro barrenado": ("hole_diameter_in", "num", "right"),
    "bordo": ("burden_m", "num", "right"), "espaciamiento": ("spacing_m", "num", "right"),
    "prof. promedio": ("avg_depth_m", "num", "right"), "profundidad promedio": ("avg_depth_m", "num", "right"),
    "barrenos": ("hole_count", "count", "right"), "barr. dsiparados": ("hole_count", "count", "right"),
    "barr. disparados": ("hole_count", "count", "right"),
    "taco": ("stemming_m", "num", "right"), "densidad de la roca": ("rock_density_t_m3", "num", "right"),
    "densidad de roca": ("rock_density_t_m3", "num", "right"),
    "lectura sismografo": ("report.seismograph_reading", "text", "right"),
    "ubicacion sismografo": ("report.seismograph_location", "text", "right"),
    "produccion (m3)": ("volume_m3", "num", "right"), "f/c": ("reported_powder_factor", "num", "right"),
    "diseno de barrenacion": ("drilling_design", "text", "right"), "db": ("report.sound_level_db", "num", "right"),
    "sistema de iniciacion": ("initiation_system", "text", "right"),
    "hora programada de detonacion": ("planned_detonation_time", "time", "below"),
    "hora detonacion": ("detonation_time", "time", "below"),
    "tipo de voladura": ("blast_type", "text", "right"), "fecha": ("event_date", "date", "right"),
}
UNIT_WORDS = {"pulg", "metros", "mts", "m", "kg", "ton/m3", "m3", "cantidad", "pz", "%"}
EVENT_SCOPE_EXCLUDED = {"drilling_design", "blast_type"}   # kept as assertions, never curated into events
GEO_FIELDS = {"report.seismograph_location"}


def _text(v: Any) -> str:
    return collapse(str(v)) if v is not None else ""


def _fmt_time(t: dt.time) -> str:
    return f"{t.hour:02d}:{t.minute:02d}" + (f":{t.second:02d}" if t.second else "")


def _extent(ws, cell) -> tuple[int, int, int, int]:
    for rng in ws.merged_cells.ranges:
        if cell.coordinate in rng:
            return rng.min_row, rng.min_col, rng.max_row, rng.max_col
    return cell.row, cell.column, cell.row, cell.column


def extract(path: Path) -> Extraction:
    z = ooxml.open_package(path)
    try:
        wb = openpyxl.load_workbook(path, data_only=True)
    except Exception as exc:  # noqa: BLE001
        raise ExtractionError("XLSX_UNREADABLE", f"{type(exc).__name__}: {exc}") from exc
    ex = Extraction("spreadsheet_xlsx", None, VERSION)
    A, P = ex.assertions, ex.placeholders
    ex.assertions += ooxml.document_properties(z)
    all_texts: list[tuple[str, str]] = []

    def put(scope, name, original, locator, normalized=None, unit=None):
        A.append(Assertion(scope, name, original, locator, None if normalized is None else str(normalized), unit))

    # sheet order / part mapping from the package
    wbxml = ooxml.read_xml(z, "xl/workbook.xml")
    rels = ooxml.relationships(z, "xl/workbook.xml")
    sheet_parts: dict[str, str] = {}
    for sh in wbxml.findall("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}sheets/"
                            "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}sheet"):
        sheet_parts[sh.get("name")] = rels.get(sh.get(ooxml.R_ID), "")

    for idx, ws in enumerate(wb.worksheets, start=1):
        cells = {(c.row, c.column): c for row in ws.iter_rows() for c in row if c.value is not None and _text(c.value) != ""}
        n_images = 0
        # ---- labelled values -------------------------------------------------------------------------------------
        first_date_done = False
        for (r, c), cell in sorted(cells.items()):
            v = cell.value
            loc = f"xlsx:'{ws.title}'!{cell.coordinate}"
            if isinstance(v, str):
                all_texts.append((ws.title, v))
            label, inline = None, None
            if isinstance(v, str):
                m = re.match(r"^\s*([^:]{2,40}?)\s*:\s*(.*)$", v, re.DOTALL)
                if m and fold(m.group(1)) in LABELS:
                    label, inline = fold(m.group(1)), collapse(m.group(2))
                elif fold(v).rstrip(":") in LABELS:
                    label = fold(v).rstrip(":")
            if label is None:
                if isinstance(v, (dt.datetime, dt.date)) and not isinstance(v, dt.time) and r <= 10 and not first_date_done:
                    first_date_done = True
                    d = v.date() if isinstance(v, dt.datetime) else v
                    put("event", "report_date_unlabeled", str(v), loc, d.isoformat())
                continue
            field, kind, direction = LABELS[label]
            value, unit_text, vloc = inline, None, loc
            if inline is None or inline == "":
                if direction == "below":
                    nb = cells.get((r + 1, c))
                    value, vloc = (nb.value if nb else None), (f"xlsx:'{ws.title}'!{nb.coordinate}" if nb else loc)
                else:
                    ext = _extent(ws, cell)
                    nxt = [(cc, cells[(r, cc)]) for cc in range(ext[3] + 1, ws.max_column + 1) if (r, cc) in cells]
                    if nxt:
                        value, vloc = nxt[0][1].value, f"xlsx:'{ws.title}'!{nxt[0][1].coordinate}"
                        if len(nxt) > 1 and kind in ("num", "count") and fold(_text(nxt[1][1].value)) in UNIT_WORDS:
                            unit_text = _text(nxt[1][1].value)
                    else:
                        value = None
            if value is None or _text(value) == "":
                P.append({"field": field, "value": None, "reason": "blank", "locator": loc})
                continue
            if kind in ("num", "count"):
                if isinstance(value, (int, float)):
                    num = value
                    orig = f"{value}" + (f" {unit_text}" if unit_text else "")
                else:
                    m = re.match(r"\s*([-+]?\d+(?:[.,]\d+)?)\s*(\S*)", _text(value))
                    if not m:
                        put("event", field, _text(value), vloc)
                        continue
                    num, unit_text = float(m.group(1).replace(",", ".")), unit_text or (m.group(2) or None)
                    orig = _text(value)
                put("event", field, orig, vloc, int(num) if kind == "count" and float(num).is_integer() else num, unit_text)
                if field == "report.sound_level_db":
                    A[-1].unit_original = "dB"
                if field == "volume_m3" and not A[-1].unit_original:
                    A[-1].unit_original = "m3"          # the label itself states the unit: "Produccion (m3)"
            elif kind == "time":
                tv = value if isinstance(value, (dt.time, dt.datetime)) else None
                if isinstance(tv, dt.datetime):
                    tv = tv.time()
                if tv is None:
                    m = re.match(r"(\d{1,2}):(\d{2})", _text(value))
                    tv = dt.time(int(m.group(1)), int(m.group(2))) if m else None
                put("event", field, _text(value), vloc, _fmt_time(tv) if tv else None)
            elif kind == "date":
                d = value.date() if isinstance(value, dt.datetime) else (value if isinstance(value, dt.date) else None)
                put("event", field, _text(value), vloc, d.isoformat() if d else None)
            else:
                text_value = _text(value)
                put("event", field, text_value if field != "zone" else _text(value), vloc, text_value)
                if field == "report.seismograph_reading":
                    m = re.search(r"([-+]?\d+(?:\.\d+)?)\s*(in/s)\s*([-+]?\d+(?:\.\d+)?)?\s*(Hz)?\s*(?:\(([^)]+)\))?", text_value,
                                  re.IGNORECASE)
                    if m:
                        A[-1].field_name = "report.vibration_reading"
                        A[-1].value_normalized, A[-1].unit_original = m.group(1), "in/s"
                        if m.group(3):
                            put("event", "report.vibration_frequency", m.group(3) + " Hz", vloc, m.group(3), "Hz")
                        if m.group(5):
                            put("event", "report.vibration_axis_label", m.group(5), vloc, collapse(m.group(5)))
                elif field == "report.seismograph_location":
                    m = re.search(r"(-?\d+\.\d+)\s*°?\s*,\s*(-?\d+\.\d+)", text_value)
                    A[-1].value_normalized = f"{m.group(1)},{m.group(2)}" if m else None
                    A[-1].unit_original = "deg" if m else None
        # ---- images ----------------------------------------------------------------------------------------------
        part = sheet_parts.get(ws.title, "")
        text_cells = [(cell, _extent(ws, cell)) for cell in cells.values() if isinstance(cell.value, str)]
        sheet_rev = ooxml.revision_label([v for s, v in all_texts if s == ws.title])
        for drawing in [p for p in ooxml.relationships(z, part).values() if "/drawings/" in p] if part else []:
            droot = ooxml.read_xml(z, drawing)
            drels = ooxml.relationships(z, drawing)
            if droot is None:
                continue
            for anchor in list(droot):
                frm, to = anchor.find("xdr:from", NS_X), anchor.find("xdr:to", NS_X)
                if frm is None:
                    continue
                c0, r0 = int(frm.find("xdr:col", NS_X).text) + 1, int(frm.find("xdr:row", NS_X).text) + 1
                c1, r1 = (int(to.find("xdr:col", NS_X).text) + 1, int(to.find("xdr:row", NS_X).text) + 1) if to is not None else (c0, r0)
                cnv = next(anchor.iter("{%s}cNvPr" % ooxml.NS["xdr"]), None)
                name = cnv.get("name") if cnv is not None else None
                alt = (cnv.get("descr") or cnv.get("title")) if cnv is not None else None
                labels: list[str] = []
                above = [(ext[2], _text(cell.value)) for cell, ext in text_cells
                         if ext[2] < r0 and ext[1] <= c1 and ext[3] >= c0]
                if above:
                    nearest = max(r for r, _ in above)
                    labels += [t for r, t in above if r == nearest]
                labels += [_text(cell.value) for cell, ext in text_cells
                           if r0 <= ext[0] <= r1 and ext[1] <= c1 and ext[3] >= c0]
                labels = [l[:100] for l in dict.fromkeys(labels)][:3]
                for blip in anchor.iter("{%s}blip" % ooxml.NS["a"]):
                    target = drels.get(blip.get(ooxml.R_EMBED, ""))
                    if not target:
                        continue
                    info = ooxml.describe_image(z, target)
                    cls, basis = ooxml.classify_asset(labels, name, alt)
                    info.update({
                        "container_kind": "xlsx_worksheet", "container_name": ws.title, "worksheet_index": idx,
                        "anchor": f"{get_column_letter(c0)}{r0}:{get_column_letter(c1)}{r1}", "object_name": name,
                        "alt_text": alt, "context_labels": "|".join(labels) or None, "classification": cls,
                        "classification_basis": basis, "documentation_stage": ooxml.documentation_stage(labels),
                        "template_revision_label": sheet_rev, "drawing_part": drawing})
                    ex.assets.append(info)
                    n_images += 1
        put("source", f"workbook.sheet.{idx}", f"{ws.title} ({ws.sheet_state}); {len(cells)} non-empty cells; "
            f"{n_images} embedded image occurrence(s)", f"xlsx:'{ws.title}'", ws.title)
    z.close()
    rev = ooxml.revision_label([v for _s, v in all_texts])
    if rev:
        put("source", "engineering_revision_label", rev, "xlsx:text", rev)
    if not [a for a in A if a.scope == "event"] and not ex.assets:
        raise ExtractionError("XLSX_NO_RECOGNISED_CONTENT", "no recognised labelled fields and no embedded images")
    return ex


NS_X = ooxml.NS
