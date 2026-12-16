"""Shared types and helpers for document extractors.

An extractor turns ONE file into an ``Extraction``: plain, JSON-serialisable
facts with locators. Extractors know nothing about events, databases or other
documents; linking facts into events/deployments/waveforms is done in derive.py.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import asdict, dataclass, field
from typing import Any

MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"], start=1)}

NUMBER = r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?"
UNIT = r"(?:in/s|mm/s|Hz|sec|sps|psi|mv|volts|g|in|f|ft|m)\b(?!/)"
VALUE_UNIT = re.compile(rf"({NUMBER})\s*({UNIT})")


from ..errors import ExtractionError  # noqa: E402,F401  (re-exported for extractors)


@dataclass
class Assertion:
    scope: str                      # event | deployment | waveform | source
    field_name: str
    value_original: str | None
    locator: str
    value_normalized: str | None = None
    unit_original: str | None = None
    unit_standard: str | None = None


@dataclass
class Measurement:
    """Instrument-reported value (origin = instrument_reported)."""
    channel_native: str
    metric: str
    value: float
    unit: str
    locator: str
    recording_ref: str = "-"
    decimals: int = 0               # decimal places as printed in the source (measurement resolution)


@dataclass
class Extraction:
    doc_type: str
    vendor: str | None
    extractor: str                  # name-version, e.g. instantel_pdf-1
    instrument: dict[str, Any] | None = None     # {vendor, serial, version_text}
    recording_ref: str | None = None             # instrument event-file stem
    acquisition: dict[str, Any] = field(default_factory=dict)
    assertions: list[Assertion] = field(default_factory=list)
    measurements: list[Measurement] = field(default_factory=list)
    waveform: dict[str, Any] | None = None       # summary of a waveform file (no samples)
    warnings: list[str] = field(default_factory=list)
    # Milestone 3
    instrument_mention: dict[str, Any] | None = None   # an engineering report naming an instrument (serial text, model text)
    placeholders: list[dict[str, Any]] = field(default_factory=list)   # missing / placeholder geographic info
    assets: list[dict[str, Any]] = field(default_factory=list)         # embedded images / native files (metadata only)
    # Milestone 6: the rows of a historical register (one dict per record row; empty for every other document type)
    records: list[dict[str, Any]] = field(default_factory=list)
    # M7 R4: structured diagnostics of a PARTIAL extraction (a recognizable document whose measurement evidence is
    # incomplete): one dict per problem with ``code``, ``message``, ``locator``. Empty for a complete extraction.
    diagnostics: list[dict[str, Any]] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_json(data: dict[str, Any]) -> "Extraction":
        data = dict(data)
        data["assertions"] = [Assertion(**a) for a in data.get("assertions", [])]
        data["measurements"] = [Measurement(**m) for m in data.get("measurements", [])]
        return Extraction(**data)


def decimals(text: str) -> int:
    """Number of decimal places in the printed numeric text (0 for integers)."""
    mantissa = re.split(r"[eE]", text.strip())[0]
    return len(mantissa.split(".")[1]) if "." in mantissa else 0


def value_units(text: str) -> list[tuple[float, str, int]]:
    """All 'number unit' pairs in a text as (value, unit, printed decimals)."""
    return [(float(n), u, decimals(n)) for n, u in VALUE_UNIT.findall(text or "")]


def parse_english_datetime(text: str) -> dt.datetime | None:
    """'March 5, 2027 14:41:03' -> naive datetime (explicit English month map: locale independent)."""
    m = re.match(r"\s*([A-Za-z]+)\s+(\d{1,2}),\s*(\d{4})(?:\s+(\d{1,2}):(\d{2}):(\d{2}))?", text)
    if not m or m.group(1).lower() not in MONTHS:
        return None
    h, mi, s = (int(m.group(i) or 0) for i in (4, 5, 6))
    try:
        return dt.datetime(int(m.group(3)), MONTHS[m.group(1).lower()], int(m.group(2)), h, mi, s)
    except ValueError:
        return None


def iso(value: dt.datetime | dt.date | None) -> str | None:
    return value.isoformat() if value is not None else None


def stem_timestamp(stem: str) -> dt.datetime | None:
    """Timestamp embedded as 14 digits (YYYYMMDDHHMMSS) at the end of an instrument file stem."""
    m = re.search(r"(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})$", stem)
    if not m:
        return None
    try:
        return dt.datetime(*(int(g) for g in m.groups()))
    except ValueError:
        return None


# ----------------------------------------------------------------------------- text helpers (Milestone 3)
import unicodedata  # noqa: E402

ES_MONTHS = {"ene": 1, "feb": 2, "mar": 3, "abr": 4, "may": 5, "jun": 6, "jul": 7, "ago": 8, "sep": 9,
             "sept": 9, "set": 9, "oct": 10, "nov": 11, "dic": 12}


def fold(text: str | None) -> str:
    """Accent-, case- and whitespace-insensitive comparison key."""
    if text is None:
        return ""
    nfd = unicodedata.normalize("NFD", text)
    return re.sub(r"\s+", " ", "".join(c for c in nfd if unicodedata.category(c) != "Mn")).strip().lower()


def collapse(text: str | None) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def parse_es_datetime(text: str) -> dt.datetime | None:
    """'05-mar.-2027 02:41:25 p. m.' / '05/03/2027' -> naive datetime (explicit Spanish month map)."""
    s = fold(text)
    m = re.match(r"(\d{1,2})[-/ ]\s*([a-z]{3,4})\.?[-/ ]\s*(\d{4})(?:\s+(\d{1,2}):(\d{2}):(\d{2})\s*(a|p)?\.?\s*m?\.?)?", s)
    if m and m.group(2) in ES_MONTHS:
        day, mon, year = int(m.group(1)), ES_MONTHS[m.group(2)], int(m.group(3))
        h, mi, sec = (int(m.group(i) or 0) for i in (4, 5, 6))
        if m.group(7) == "p" and h < 12:
            h += 12
        elif m.group(7) == "a" and h == 12:
            h = 0
        try:
            return dt.datetime(year, mon, day, h, mi, sec)
        except ValueError:
            return None
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})\b", s)
    if m:
        try:
            return dt.datetime(int(m.group(3)), int(m.group(2)), int(m.group(1)))   # dd/mm/yyyy (day first)
        except ValueError:
            return None
    return None


def split_segments(line: str, vocab: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Split a text line holding several 'Label value' pairs into [(field, value_text)].

    ``vocab`` is a list of (regex, field). Matches are taken left to right, longest label first at each
    position; the value of a label is the text up to the next label. Pure layout logic: no semantics.
    """
    found: list[tuple[int, int, str]] = []
    for rx, name in sorted(vocab, key=lambda v: -len(v[0])):
        for m in re.finditer(rx, line, flags=re.IGNORECASE):
            if not any(s < m.end() and m.start() < e for s, e, _ in found):
                found.append((m.start(), m.end(), name))
    found.sort()
    return [(name, line[end:(found[i + 1][0] if i + 1 < len(found) else len(line))].strip(" :\t"))
            for i, (_s, end, name) in enumerate(found)]