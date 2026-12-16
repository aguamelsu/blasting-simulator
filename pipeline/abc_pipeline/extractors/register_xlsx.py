"""Historical vibration register (xlsx) extractor (M6).

A register is a multi-event table: one worksheet per period, one row per blast. It is read cell by cell; nothing is
recalculated, repaired, converted or inferred:

* the unit of a value is the one stated in ITS OWN column header. Another sheet, another year, the magnitude of the
  numbers or the usual practice never supply a unit;
* the physical quantity is never made more specific than the header text (an unqualified "VIBRACION" or "PPV" is a
  vibration velocity of undocumented definition, whatever an axis column may suggest);
* a formula is preserved together with the value the file cached for it; a formula without a cached value has no value;
* placeholders (zero, dash), qualified values (">100"), negative and non-numeric entries are preserved as written and
  are never numerical measurements;
* summary rows, formula residue and sheets that are not record tables are recorded with the reason they yield no
  record;
* a sheet that pastes other sheets together yields no record. A row of it is redundant only when a period-sheet row
  carries every recognised value, formula and definition it states; any other row is kept as unresolved evidence,
  and no unit or definition of the compilation's header is applied to anything;
* a column type that appears more than once is never resolved by position: every header and cell is kept, the
  repeated values are unresolved evidence and the row holds none of them as its own;
* a prediction column is read as a prediction, never as a measurement, whether or not it names who made it.

A record row is a documentary transcription. It is not an event, a deployment or a recording.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import re
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.utils import get_column_letter

from ..errors import ExtractionError
from . import ooxml
from .common import Assertion, Extraction, collapse, fold

VERSION = "register_xlsx-3"
DOC_TYPE = "historical_register_xlsx"
HEADER_SEARCH_ROWS = 20
ERROR_VALUES = ("#REF!", "#VALUE!", "#DIV/0!", "#N/A", "#NAME?", "#NUM!", "#NULL!")
SUMMARY_WORDS = ("promedio", "total", "subtotal")
NUMBER = re.compile(r"[-+]?\d+(?:[.,]\d+)?")
QUALIFIED = re.compile(r"\s*([<>=]=?|≤|≥)\s*([-+]?\d+(?:[.,]\d+)?)\s*")
HEADER_UNIT = re.compile(r"\(\s*([^()]+?)\s*\)\s*$")
# a trailing parenthesis states a unit only when it reads as one ("(PRED)" is not a unit)
UNIT_TEXT = re.compile(r"[^\s/]{1,6}/[^\s/]{1,4}|hz|m|m3|mm|in|ft|db|db\(l\)|dbl|psi|pa|ips|%|°c", re.IGNORECASE)
# M7 R4: a formula that is exactly one reference to one cell of a worksheet of the same workbook (nothing else: no
# operator, no function, no range). It is read, never evaluated.
DIRECT_REFERENCE = re.compile(r"=\+?(?:'(?P<quoted>[^']+)'|(?P<plain>[A-Za-z0-9_.]+))!\$?(?P<col>[A-Z]{1,3})\$?(?P<row>\d+)")
MAX_SHEET_CELLS = 20000
# a formula that only repeats another cell adds nothing to the value it shows
CELL_REFERENCE = re.compile(r"=\+?('[^']+'|[^'!=+*/()-]+)!\$?[A-Z]{1,3}\$?\d+")

# folded header prefix -> column key, for the descriptive (non-measurement) columns
DESCRIPTIVE = (
    ("tipo", "blast_type"), ("banco", "bank_label"), ("fecha", "date"), ("horario", "time"),
    ("barrenos", "hole_count"), ("bordo", "burden"), ("espaciamiento", "spacing"),
    ("desplazamiento", "displacement_direction"), ("m3", "volume"), ("sd", "source_sd"), ("eje", "axis"),
    ("f/c", "powder_factor"), ("temp", "temperature"), ("viento", "wind"), ("humedad", "humidity"),
    ("precipitacion", "precipitation"), ("condicion", "condition"),
)
WEATHER = ("temperature", "wind", "humidity", "precipitation", "condition")


def column_of(header: str) -> tuple[str, str | None] | None:
    """(column key, documented unit) of one header cell; None when the header is not recognised."""
    text = fold(header)
    m = HEADER_UNIT.search(collapse(header))
    unit = m.group(1) if m and UNIT_TEXT.fullmatch(m.group(1)) else None
    if "dyno" in text or "pred" in text:
        return "prediction", unit
    if text.startswith("vibracion") or re.search(r"\b(ppv|pvs)\b", text):
        return "vibration", unit
    if text.startswith("frecuencia"):
        return "frequency", unit
    if text == "db":
        return "sound_level", "dB"
    for prefix, key in DESCRIPTIVE:
        if text == prefix or (text.startswith(prefix) and not text[len(prefix):len(prefix) + 1].isalnum()):
            return key, unit
    return None


def quantity_of(header: str) -> str:
    """The vibration quantity a header DEFINES. Anything short of an explicit definition is unspecified."""
    text = fold(header)
    if re.search(r"\bpvs\b|vector", text):
        return "peak_vector_sum"
    if re.search(r"\bmax", text) and re.search(r"\bcomponente\b|\bcomponent\b", text):
        return "max_component_ppv"
    return "vibration_velocity"


def _raw(value: Any) -> str | None:
    """A cell value as text, without any interpretation."""
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return value.date().isoformat() if value.time() == dt.time(0) else value.isoformat(sep=" ")
    if isinstance(value, (dt.date, dt.time)):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def numeric_status(value: Any, formula: str | None) -> tuple[str, float | None, str | None]:
    """(status, number, qualifier) of one measurement cell."""
    if value is None:
        return ("formula_without_cached_value" if formula else "missing"), None, None
    if isinstance(value, bool):
        return "malformed", None, None
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        text = str(value).strip()
        if text in ("", "-", "--", "—", "N/A", "n/a"):
            return ("marker" if text else "missing"), None, None
        if text in ERROR_VALUES:
            return "formula_error", None, None
        q = QUALIFIED.fullmatch(text)
        if q:
            return "qualified", float(q.group(2).replace(",", ".")), q.group(1)
        if not NUMBER.fullmatch(text):
            return "malformed", None, None
        number = float(text.replace(",", "."))
    if not math.isfinite(number):
        return "malformed", None, None
    if number < 0:
        return "negative", number, None
    if number == 0:
        return "zero_placeholder", number, None
    return "numeric", number, None


def _date(value: Any) -> dt.date | None:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    m = re.fullmatch(r"\s*(\d{1,2})/(\d{1,2})/(\d{4})\s*", str(value or ""))
    if not m:
        return None
    try:
        return dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1)))     # day first (SETTINGS)
    except ValueError:
        return None


Cell = tuple[str, int, Any, "str | None"]                       # (column key, column, value, formula)


class _Sheet:
    def __init__(self, ws, ws_formulas):
        self.ws, self.wf = ws, ws_formulas
        self.title = ws.title
        self.header_row: int | None = None
        self.columns: list[tuple[str, int, str, str | None]] = []      # (key, column, header text, unit), all of them
        self.unrecognised: list[tuple[int, str]] = []
        for r in range(1, min(ws.max_row, HEADER_SEARCH_ROWS) + 1):
            found, unknown = [], []
            for c in range(1, ws.max_column + 1):
                v = ws.cell(r, c).value
                if isinstance(v, str) and v.strip():
                    if hit := column_of(v):
                        found.append((hit[0], c, collapse(v), hit[1]))
                    else:
                        unknown.append((c, collapse(v)))
            if {"bank_label", "date", "vibration"} <= {x[0] for x in found}:
                self.header_row, self.columns, self.unrecognised = r, found, unknown
                break

    def of(self, key: str) -> list[tuple[str, int, str, str | None]]:
        return [x for x in self.columns if x[0] == key]

    def header(self, column: int) -> tuple[str, str | None]:
        return next((h, u) for _k, c, h, u in self.columns if c == column)

    def repeated(self) -> dict[str, list[str]]:
        """Column keys carried by more than one column, with their column letters."""
        return {k: [get_column_letter(c) for _k, c, _h, _u in self.of(k)]
                for k in dict.fromkeys(x[0] for x in self.columns) if len(self.of(k)) > 1}

    def cell(self, row: int, column: int) -> tuple[Any, str | None]:
        """(cached value, formula) of one cell."""
        f = self.wf.cell(row, column).value
        formula = (f if isinstance(f, str) and f.startswith("=") else
                   str(getattr(f, "text", "")) or None if f is not None and type(f).__name__ == "ArrayFormula" else None)
        v = self.ws.cell(row, column).value
        if isinstance(v, str) and v.strip() == "":
            v = None
        return v, formula

    def rows(self) -> list[tuple[int, list[Cell]]]:
        """(row number, every recognised cell) of every row below the header that holds anything."""
        out = []
        for r in range(self.header_row + 1, self.ws.max_row + 1):
            got = [(k, c, *self.cell(r, c)) for k, c, _h, _u in self.columns]
            if any(v is not None or f for _k, _c, v, f in got):
                out.append((r, got))
        return out


def exclusion_reason(got: list[Cell]) -> str | None:
    """Why a row below the header is not a record; None for a record."""
    texts = [fold(str(v)) for _k, _c, v, _f in got if isinstance(v, str)]
    formulas = [f.upper() for _k, _c, _v, f in got if f]
    if any(t in SUMMARY_WORDS for t in texts) or any(f.startswith(("=SUBTOTAL(", "=AVERAGE(")) for f in formulas):
        return "summary_row"
    present = {k for k, _c, v, _f in got if v is not None and str(v) not in ERROR_VALUES}
    if any(k == "bank_label" and f for k, _c, _v, f in got) and "date" not in present:
        return "formula_residue"
    if not present & {"bank_label", "vibration", "hole_count"}:
        return "no_observation_content"
    return None


def _norm(value: Any) -> str:
    return fold(collapse(_raw(value))) if value is not None else ""


def _identity(got: list[Cell]) -> tuple[str, ...]:
    """Date, time and bank as written: which rows MAY be copies of one another (never an identity of a blast)."""
    return tuple(" ".join(_norm(v) for k, _c, v, _f in got if k == name and v is not None)
                 for name in ("date", "time", "bank_label"))


def compilation_sheets(sheets: list[_Sheet], records: dict[str, list]) -> set[str]:
    """Sheets that mainly paste other sheets together: more than half of their rows reproduce date, time and bank of
    rows of other sheets, drawn from at least two sheets that do not share those rows with each other (so that copies of
    one original never make the original look like a compilation)."""
    keys = {s.title: {k for _r, got in records[s.title] if any(k := _identity(got))} for s in sheets}
    out = set()
    for title, mine_keys in keys.items():
        mine = [_identity(got) for _r, got in records[title]]
        shared = [mine_keys & other for t, other in keys.items() if t != title and mine_keys & other]
        copied = sum(any(k in s for s in shared) for k in mine)
        if mine and 2 * copied > len(mine) and \
                any(a.isdisjoint(b) for i, a in enumerate(shared) for b in shared[i + 1:]):
            out.add(title)
    return out


def _covers(compiled: _Sheet, row: list[Cell], source: _Sheet, other: list[Cell]) -> bool:
    """True when ``other`` carries everything the compilation row states."""
    def stated(key: str, column: int, value: Any, formula: str | None) -> bool:
        header, unit = compiled.header(column)
        for k, c, v, f in other:
            if k != key:
                continue
            their_header, their_unit = source.header(c)
            if unit and their_unit and unit.lower() != their_unit.lower():
                continue
            if key == "vibration" and quantity_of(header) not in ("vibration_velocity", quantity_of(their_header)):
                continue
            if formula and formula != f and not CELL_REFERENCE.fullmatch(formula):
                continue
            if value is None or (v is not None and _norm(v) == _norm(value)):
                return True
        return False

    return all(stated(k, c, v, f) for k, c, v, f in row if v is not None or f)


def _fields(sheet: _Sheet, got: list[Cell], flags: set[str]) -> dict[str, Any]:
    """The typed columns of ``historical_measurements``; NULL wherever the register does not establish the value."""
    def values(k: str) -> list[Any]:
        return [v for key, _c, v, _f in got if key == k and v is not None]

    def value(k: str) -> Any:
        """The one value of a column type: none when repeated columns disagree, or hold measurements."""
        if k in MEASURED and len(sheet.of(k)) > 1:
            return None
        found = values(k)
        return found[0] if len({_norm(v) for v in found}) == 1 else None

    def written(k: str) -> str | None:
        """Every distinct text of the column type, as written (nothing is chosen between repeated columns)."""
        return " / ".join(dict.fromkeys(filter(None, (collapse(_raw(v)) for v in values(k))))) or None

    def unit(k: str) -> str:
        found = {(u or "").lower() for _k, _c, _h, u in sheet.of(k)}
        return found.pop() if len(found) == 1 else ""

    def number(k: str, documented: tuple[str, ...] = ()) -> float | None:
        v = value(k)
        status, n, _q = numeric_status(v, None)
        if status not in ("numeric", "zero_placeholder"):
            return None
        if documented and unit(k) not in documented:
            flags.add(f"{k}_unit_unconfirmed")
            return None
        return n

    flags.update(f"{k}_column_repeated" for k in sheet.repeated())
    date_raw = value("date")
    date = _date(date_raw)
    if date_raw is not None and date is None:
        flags.add("date_malformed")
    year = re.search(r"(20\d{2})", sheet.title)
    if date is not None and year and int(year.group(1)) != date.year:
        flags.add("date_year_differs_from_sheet_name")

    time_raw = value("time")
    time_original = written("time")
    if isinstance(time_raw, dt.datetime):
        time_raw = time_raw.time()
    time_text = time_raw.strftime("%H:%M") if isinstance(time_raw, dt.time) else (_raw(time_raw) or "")
    time_ok = re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d(:[0-5]\d)?", time_text)
    if value("time") is not None and not time_ok:
        flags.add("detonation_time_not_a_clock_time")

    holes = number("hole_count")
    status, freq, qualifier = numeric_status(value("frequency"), None)
    hz = unit("frequency") == "hz"
    if status in ("numeric", "qualified") and not hz:
        flags.add("frequency_unit_unconfirmed")
    supplier = [v for k, c, v, _f in got if k == "prediction" and "dyno" in fold(sheet.header(c)[0])]
    pred_status, pred, _q = numeric_status(supplier[0] if len(supplier) == 1 else None, None)
    volume_headers = {fold(h) for _k, _c, h, _u in sheet.of("volume")}
    weather = {k: written(k) for k in WEATHER if values(k)}
    source_sd = value("source_sd")
    return {
        "date_original": " / ".join(dict.fromkeys(_raw(v) for v in values("date"))) or None,
        "measurement_date": date.isoformat() if date else None,
        "detonation_time_original": time_original,
        "bank_label": written("bank_label"), "blast_type": written("blast_type"),
        "hole_count": int(holes) if holes is not None and holes.is_integer() else None,
        "burden_m": number("burden", ("m",)), "spacing_m": number("spacing", ("m",)),
        "displacement_direction": written("displacement_direction"),
        "volume_m3": number("volume") if volume_headers == {"m3"} else None,
        "frequency_hz": freq if status in ("numeric", "qualified") and hz else None,
        "frequency_qualifier": (qualifier[0] if qualifier and qualifier[0] in "=><" else
                                "=" if status == "numeric" else None) if hz else None,
        "axis_native": written("axis") if written("axis") != "-" else None,
        "sound_level_db": number("sound_level"), "reported_powder_factor": number("powder_factor"),
        "dyno_prediction_reported": pred if pred_status == "numeric" else None,
        "source_sd_reported": _signed(source_sd),
        "weather": weather or None,
    }


def _signed(value: Any) -> float | None:
    status, n, _q = numeric_status(value, None)
    return n if status in ("numeric", "negative", "zero_placeholder") else None


MEASURED = ("vibration", "frequency", "sound_level")


def is_register(path: Path) -> bool:
    """A workbook with at least one worksheet table headed by bank, date and vibration columns (content, never name).
    A workbook that cannot be read is not decided here: it stays a plain spreadsheet and its extractor reports why."""
    try:
        wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    except Exception:  # noqa: BLE001
        return False
    try:
        for ws in wb.worksheets:
            for row in ws.iter_rows(max_row=HEADER_SEARCH_ROWS, values_only=True):
                if {"bank_label", "date", "vibration"} <= {hit[0] for v in row
                                                           if isinstance(v, str) and (hit := column_of(v))}:
                    return True
        return False
    finally:
        wb.close()


def extract(path: Path) -> Extraction:
    z = ooxml.open_package(path)
    try:
        wb = openpyxl.load_workbook(path, data_only=True)
        wf = openpyxl.load_workbook(path, data_only=False)
    except Exception as exc:  # noqa: BLE001
        raise ExtractionError("XLSX_UNREADABLE", f"{type(exc).__name__}: {exc}") from exc
    ex = Extraction(DOC_TYPE, None, VERSION)
    ex.assertions += ooxml.document_properties(z)
    z.close()

    def put(name: str, original: str | None, locator: str, normalized: str | None = None, unit: str | None = None):
        if normalized is not None and unit is not None:
            normalized = normalized.strip().replace(",", ".")        # decimal comma; the original is kept as written
        ex.assertions.append(Assertion("source", name, original, locator, normalized, unit))

    sheets = [_Sheet(ws, wf[ws.title]) for ws in wb.worksheets]
    tables = [s for s in sheets if s.header_row is not None]
    if not tables:
        raise ExtractionError("REGISTER_NO_RECORD_SHEET", "no worksheet has a bank, date and vibration header")
    records: dict[str, list] = {}
    excluded: dict[str, list[tuple[int, str]]] = {}
    for s in tables:
        rows = [(r, got, exclusion_reason(got)) for r, got in s.rows()]
        records[s.title] = [(r, got) for r, got, why in rows if why is None]
        excluded[s.title] = [(r, why) for r, got, why in rows if why is not None]
    compiled = compilation_sheets(tables, records)
    periods = [s for s in tables if s.title not in compiled]

    titles = {s.title for s in sheets}
    for index, s in enumerate(sheets, start=1):
        kind = ("not_a_record_sheet" if s.header_row is None else
                "derived_compilation" if s.title in compiled else "record_sheet")
        hidden_columns = sorted(k for k, d in s.ws.column_dimensions.items() if d.hidden)
        hidden_rows = sorted(k for k, d in s.ws.row_dimensions.items() if d.hidden)
        note = (f"{s.title} ({s.ws.sheet_state}); sheet {index}; header row {s.header_row}; "
                f"hidden columns {','.join(hidden_columns) or 'none'}; hidden rows {len(hidden_rows)}; "
                f"record rows {len(records.get(s.title, []))}")
        put("register.sheet_classification", note, f"xlsx:'{s.title}'", kind)
        if kind == "derived_compilation":
            _compilation(s, records[s.title], periods, records, put)
        if kind == "not_a_record_sheet":
            _sheet_cells(s, titles, put, ex)
        if kind != "record_sheet":
            continue
        at = f"xlsx:'{s.title}'!{s.header_row}:{s.header_row}"
        for key, letters in s.repeated().items():
            put("register.repeated_column", f"{key}: {', '.join(letters)}", at, key)
            if key in MEASURED:
                ex.diagnostics.append({
                    "code": "REGISTER_AMBIGUOUS_MEASUREMENT_COLUMNS", "locator": at,
                    "message": f"sheet {s.title!r} has several {key} columns ({', '.join(letters)}); every header and "
                               "cell is kept as unresolved evidence and no value is chosen or promoted"})
        for column, header in s.unrecognised:
            put("register.unrecognised_column", header, f"xlsx:'{s.title}'!{get_column_letter(column)}{s.header_row}")
        for row, why in excluded[s.title]:
            put("register.excluded_row", why, f"xlsx:'{s.title}'!{row}:{row}", why)
        for row, got in records[s.title]:
            ex.records.append(_record(s, row, got, put))
    return ex


def _unit_of(header: str) -> str | None:
    m = HEADER_UNIT.search(collapse(header))
    return m.group(1) if m and UNIT_TEXT.fullmatch(m.group(1)) else None


def _sheet_cells(s: _Sheet, titles: set[str], put, ex: Extraction) -> None:
    """M7 R4: a worksheet that is not a record table (a formula view, a compilation without date, time or bank) keeps
    every numeric or formula cell as documentary evidence, with where it is, what it says, the formula text and whether
    the file cached a value for it, the header and unit context above it, and the status of its association.

    The only association established is a formula that is exactly one direct reference to one cell of another worksheet
    of the same workbook (a documentary relationship to that cell). A formula is never evaluated, position and
    numerical agreement are never evidence, and no cell becomes a measurement, an event or a recording."""
    scanned = 0
    cells: list[dict[str, Any]] = []
    for row in range(1, s.ws.max_row + 1):
        for column in range(1, s.ws.max_column + 1):
            value, formula = s.cell(row, column)
            if value is None and not formula:
                continue
            if not formula and not isinstance(value, (int, float)) or isinstance(value, bool):
                if not (isinstance(value, str) and NUMBER.fullmatch(value.strip())):
                    continue
            scanned += 1
            if scanned > MAX_SHEET_CELLS:
                ex.diagnostics.append({"code": "REGISTER_SHEET_CELLS_TRUNCATED", "locator": f"xlsx:'{s.title}'",
                                       "message": f"more than {MAX_SHEET_CELLS} numeric or formula cells; the rest "
                                                  "were not recorded"})
                break
            cells.append({"row": row, "column": column, "value": value, "formula": formula})
        else:
            continue
        break
    formulas_in = {}
    for c in cells:
        formulas_in.setdefault(c["column"], [0, 0])[0 if c["formula"] else 1] += 1
    constants_among_formulas: dict[int, list[str]] = {}
    for c in cells:
        letter = get_column_letter(c["column"])
        header, context = "", None
        for r in range(c["row"] - 1, 0, -1):
            above = s.ws.cell(r, c["column"]).value
            if isinstance(above, str) and above.strip() and not NUMBER.fullmatch(above.strip()):
                header = collapse(above)
                context = _unit_of(above)
                break
        association: dict[str, Any]
        m = DIRECT_REFERENCE.fullmatch(c["formula"] or "")
        if m:
            target = m.group("quoted") or m.group("plain")
            association = {"status": "formula_reference_unambiguous",
                           "basis": "the formula is exactly one direct reference to one cell",
                           "target_sheet": target, "target_cell": f"{m.group('col')}{m.group('row')}",
                           "target_sheet_present": target in titles}
        elif c["formula"]:
            association = {"status": "formula_not_a_direct_reference",
                           "basis": "the formula is not exactly one single-cell reference; it was not evaluated"}
        else:
            ones = formulas_in[c["column"]]
            if ones[0] >= 2 and ones[0] >= ones[1]:
                association = {"status": "constant_in_formula_column",
                               "basis": "a constant in a column whose other numeric cells are formulas; the "
                                        "documentary relationship of the formula cells does not extend to it"}
                constants_among_formulas.setdefault(c["column"], []).append(f"{letter}{c['row']}")
            else:
                association = {"status": "none_stated", "basis": "a constant with no formula"}
        payload = {"sheet": s.title, "cell": f"{letter}{c['row']}", "original": _raw(c["value"]),
                   "formula": c["formula"], "cached_value_available": c["value"] is not None,
                   "header_context": header or None, "unit_context": context, "association": association}
        put("register.sheet_cell", json.dumps(payload, ensure_ascii=False, sort_keys=True),
            f"xlsx:'{s.title}'!{letter}{c['row']}", association["status"])
    for column, where in sorted(constants_among_formulas.items()):
        ex.diagnostics.append({
            "code": "REGISTER_FORMULA_COLUMN_HAS_CONSTANT", "locator": f"xlsx:'{s.title}'!{',' .join(where)}",
            "message": f"column {get_column_letter(column)} of {s.title!r} is made of formulas except {', '.join(where)}, "
                       "which hold constants: the formula reference of those cells was replaced by a typed number; the "
                       "number is kept as written, associated with nothing and not a measurement"})
        ex.warnings.append(f"REGISTER_FORMULA_COLUMN_HAS_CONSTANT: {s.title}!{', '.join(where)}")


def _compilation(s: _Sheet, rows: list, periods: list[_Sheet], records: dict[str, list], put) -> None:
    """Account for every row of a compilation: redundant ones are counted, the others are kept as written."""
    known = [(p, _identity(got), got) for p in periods for _r, got in records[p.title]]
    redundant = 0
    for row, got in rows:
        same = [(p, other) for p, key, other in known if key == _identity(got)]
        if any(_covers(s, got, p, other) for p, other in same):
            redundant += 1
            continue
        cells = {get_column_letter(c): {"header": s.header(c)[0], "value": _raw(v), "formula": f}
                 for _k, c, v, f in got if v is not None or f}
        put("register.unresolved_compilation_row", json.dumps(cells, ensure_ascii=False, sort_keys=True),
            f"xlsx:'{s.title}'!{row}:{row}",
            "differs_from_period_sheet_rows" if same else "no_matching_period_sheet_row")
    put("register.compilation_redundant_rows", str(redundant), f"xlsx:'{s.title}'", str(redundant))


def _record(s: _Sheet, row: int, got: list[Cell], put) -> dict[str, Any]:
    flags: set[str] = set()
    cells: dict[str, dict[str, Any]] = {}
    repeated = s.repeated()
    out: dict[str, Any] = {"sheet": s.title, "row": row, "predictions": [], "vibration": None,
                           "headers": {get_column_letter(c): h for _k, c, h, _u in s.columns}}
    for key, column, value, formula in sorted(got, key=lambda x: x[1]):
        if value is None and not formula:
            continue
        letter = get_column_letter(column)
        cell = {"cell": f"{letter}{row}", "value": value if isinstance(value, (int, float, str)) else _raw(value),
                "formula": formula}
        header, unit = s.header(column)
        if key in MEASURED or key == "prediction":
            status, number, _q = numeric_status(value, formula)
            cell["status"] = status
            locator = f"xlsx:'{s.title}'!{cell['cell']}"
            original = _raw(value)
            if key in MEASURED and key in repeated:
                if status != "missing":
                    put(f"register.unresolved_{key}_column", original, locator, None, unit)
            elif key == "vibration":
                quantity = quantity_of(header)
                out["vibration"] = {"cell": cell["cell"], "value_original": original, "status": status,
                                    "unit_original": unit, "header": header, "quantity": quantity,
                                    "number": number}
                if status not in ("missing", "numeric"):
                    flags.add(f"vibration_{status}")
                if formula:
                    flags.add("vibration_value_is_a_formula_result")
                if status == "numeric":
                    put(f"register.{quantity}", original, locator, original, unit)
            elif key == "prediction":
                if status == "numeric":
                    provider = "DYNO" if "dyno" in fold(header) else None
                    out["predictions"].append({"cell": cell["cell"], "value_original": original, "number": number,
                                               "unit_original": unit, "header": header, "provider_label": provider})
                    if provider is None:
                        flags.add("prediction_provider_not_identified")
                elif status != "missing":
                    flags.add(f"prediction_{status}")
            elif status == "numeric":
                put("register.frequency" if key == "frequency" else "register.sound_level_db",
                    original, locator, original, unit)
        cells[letter] = cell
    out["cells"] = cells
    out["fields"] = _fields(s, got, flags)
    out["flags"] = sorted(flags)
    return out
