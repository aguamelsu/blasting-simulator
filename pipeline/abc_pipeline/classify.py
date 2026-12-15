"""Content-based document classification (never by file name).

A document is recognised by its container format and by signatures inside the
content. Types without an extractor in the current milestone are still
classified where a signature is known, and are registered as ``registered_only``
so nothing is silently lost.
"""

from __future__ import annotations

import csv
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

INSTANTEL_CHANNELS = {"tran", "vert", "long", "mic", "micl"}


@dataclass
class Classified:
    doc_type: str
    vendor: str | None = None
    pages: list[str] | None = None          # PDF page texts, reused by the extractor
    notes: list[str] = field(default_factory=list)


def _head_text(path: Path, n: int = 8192) -> str:
    with open(path, "rb") as handle:
        return handle.read(n).decode("utf-8-sig", errors="replace")


def _looks_numeric(token: str) -> bool:
    try:
        float(token)
        return True
    except ValueError:
        return False


def _classify_text(path: Path) -> Classified:
    head = _head_text(path)
    stripped = head.lstrip()
    if re.match(r"0\s*\r?\nSECTION\s*\r?\n", stripped):
        return Classified("native_engineering_file", "dxf")
    if stripped.startswith("<") and re.search(r"<kml[\s>]", head[:2048]):
        return Classified("native_engineering_file", "kml")
    if stripped.startswith("{") and '"abc_prediction_transcription"' in head:
        return Classified("prediction_transcription")
    rows = list(csv.reader(head.splitlines()[:6]))
    if len(rows) >= 2 and rows[0][:1] == ["EventType"] and "Full Waveform" in rows[0][1:2]:
        return Classified("instantel_csv_full_header", "instantel")
    if len(rows) >= 2 and len(rows[0]) >= 2:
        names = [c.strip().lower() for c in rows[0]]
        if all(not _looks_numeric(c) for c in rows[0]) and set(names) <= INSTANTEL_CHANNELS \
                and len(rows[1]) == len(rows[0]) and all(_looks_numeric(c) for c in rows[1]):
            return Classified("instantel_csv_stripped", "instantel")
        if all(not _looks_numeric(c) for c in rows[0]) and len(rows[1]) == len(rows[0]):
            return Classified("csv_other")
    return Classified("text_other")


def _classify_pdf(path: Path) -> Classified:
    from .extractors.instantel_pdf import page_texts
    pages = page_texts(path)
    first = pages[0] if pages else ""
    if "Waveform Trigger Source" in first and "Minimate" in first and "Serial Number" in first:
        return Classified("instantel_event_report_pdf", "instantel", pages)
    if "Nomis Seismographs" in first:
        return Classified("nomis_event_report_pdf", "nomis", pages)
    if "REPORTE DE VOLADURA" in first:
        return Classified("blast_report_pdf", None, pages)
    return Classified("pdf_other", None, pages)


def _classify_zip(path: Path) -> Classified:
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
    if any(n.lower().endswith(".kml") for n in names) and "xl/workbook.xml" not in names and "word/document.xml" not in names:
        return Classified("native_engineering_file", "kmz")
    if "xl/workbook.xml" in names:
        from .extractors.register_xlsx import DOC_TYPE, is_register
        return Classified(DOC_TYPE if is_register(path) else "spreadsheet_xlsx")
    if "word/document.xml" in names:
        return Classified("word_docx")
    return Classified("zip_other")


def classify(path: Path) -> Classified:
    """Raises on unreadable content (the caller records a parse failure)."""
    with open(path, "rb") as handle:
        magic = handle.read(8)
    if magic.startswith(b"%PDF-"):
        return _classify_pdf(path)
    if magic[:4] == b"AC10" and magic[4:6].isdigit():
        return Classified("native_engineering_file", "dwg")
    if magic[:4] == b"\x00\x00\x27\x0a":
        return Classified("native_engineering_file", "shp")
    if magic.startswith(b"PK"):
        return _classify_zip(path)
    return _classify_text(path)
