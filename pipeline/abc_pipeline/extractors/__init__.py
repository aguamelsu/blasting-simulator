"""Extractor registry: doc_type -> extraction function.

Document types without an entry here are recognised (classify.py) but only
registered; their extractors arrive in later milestones.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from ..classify import Classified
from ..waveforms import ParsedCsv
from . import (blast_report_pdf, docx_report, instantel_csv, instantel_pdf, native_asset, nomis_pdf, ooxml,
               prediction_transcription, register_xlsx, xlsx_report)
from .common import Extraction

Result = tuple[Extraction, "ParsedCsv | None"]


def _pdf(path: Path, c: Classified) -> Result:
    return instantel_pdf.extract(path, c.pages), None


def _native(path: Path, c: Classified) -> Result:
    return native_asset.extract(path, c.vendor), None


EXTRACTORS: dict[str, tuple[str, Callable[[Path, Classified], Result]]] = {
    "instantel_event_report_pdf": (instantel_pdf.VERSION, _pdf),
    "instantel_csv_full_header": (instantel_csv.FULL_VERSION, lambda p, c: instantel_csv.extract_full(p)),
    "instantel_csv_stripped": (instantel_csv.STRIPPED_VERSION, lambda p, c: instantel_csv.extract_stripped(p)),
    "nomis_event_report_pdf": (nomis_pdf.VERSION, lambda p, c: (nomis_pdf.extract(p, c.pages), None)),
    "blast_report_pdf": (blast_report_pdf.VERSION, lambda p, c: (blast_report_pdf.extract(p, c.pages), None)),
    "spreadsheet_xlsx": (xlsx_report.VERSION, lambda p, c: (xlsx_report.extract(p), None)),
    register_xlsx.DOC_TYPE: (register_xlsx.VERSION, lambda p, c: (register_xlsx.extract(p), None)),
    "word_docx": (docx_report.VERSION, lambda p, c: (docx_report.extract(p), None)),
    prediction_transcription.DOC_TYPE: (prediction_transcription.VERSION,
                                        lambda p, c: (prediction_transcription.extract(p), None)),
    "native_engineering_file": (native_asset.VERSION, _native),
}
