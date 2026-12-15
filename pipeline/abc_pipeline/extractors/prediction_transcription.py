"""A person's transcription of supplier prediction values that exist only as images in a document.

The file is JSON (format 1) and lies next to the historical sources. It names the document by SHA-256 and every value
by page and image. It cannot state that it is verified, and it cannot state a vocabulary quantity or a pairing: what a
printed label means, and which measurement a prediction belongs to, stay unresolved. There is no image reading here."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

from ..errors import ExtractionError
from .common import Extraction

DOC_TYPE = "prediction_transcription"
VERSION = "prediction_transcription-1"
FORMAT_KEY = "abc_prediction_transcription"
PREDICTION_PREFIX = "txn1_"
HEADER = (FORMAT_KEY, "document_sha256", "provider_label", "transcribed_by", "transcribed_on", "values")
REQUIRED = ("page", "image", "value")
OPTIONAL = ("unit", "quantity_label", "component_label", "location_label", "note")
NUMBER = re.compile(r"[-+]?\d+(?:[.,]\d+)?(?:[eE][-+]?\d+)?")
MAX_BYTES = 1_000_000


def _refuse(why: str) -> ExtractionError:
    return ExtractionError("TRANSCRIPTION_INVALID", why)


def _text(obj: dict, key: str, where: str) -> str:
    value = obj.get(key)
    if not isinstance(value, str) or not value.strip():
        raise _refuse(f"{where}: {key!r} must be a non-empty text")
    return value


def number(text: str) -> float | None:
    """The finite number a transcribed value states, or None (the text is kept either way)."""
    if not NUMBER.fullmatch(text.strip()):
        return None
    value = float(text.strip().replace(",", "."))
    return value if math.isfinite(value) else None


def extract(path: Path) -> Extraction:
    try:
        if path.stat().st_size > MAX_BYTES:
            raise _refuse("file is too large for a manual transcription")
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise _refuse(f"not readable JSON ({exc})") from exc
    if not isinstance(data, dict) or set(data) != set(HEADER) or data[FORMAT_KEY] != 1:
        raise _refuse(f"format 1 needs exactly the keys {list(HEADER)}")
    sha = _text(data, "document_sha256", "header").lower()
    if not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise _refuse("document_sha256 must be the 64-character SHA-256 of the document")
    if data["provider_label"] is not None:
        _text(data, "provider_label", "header")
    _text(data, "transcribed_by", "header"), _text(data, "transcribed_on", "header")
    if not isinstance(data["values"], list) or not data["values"]:
        raise _refuse("values must be a non-empty list")
    ex = Extraction(DOC_TYPE, None, VERSION)
    for n, value in enumerate(data["values"]):
        where = f"values[{n}]"
        if not isinstance(value, dict) or not set(REQUIRED) <= set(value) <= set(REQUIRED + OPTIONAL):
            raise _refuse(f"{where}: needs {list(REQUIRED)} and allows {list(OPTIONAL)}")
        if not isinstance(value["page"], int) or isinstance(value["page"], bool) or value["page"] < 1:
            raise _refuse(f"{where}: page must be a whole number from 1")
        _text(value, "image", where), _text(value, "value", where)
        for key in OPTIONAL:
            if value.get(key) is not None:
                _text(value, key, where)
        ex.records.append({"index": n, "document_sha256": sha, "provider_label": data["provider_label"],
                           "transcribed_by": data["transcribed_by"], "transcribed_on": data["transcribed_on"],
                           **{k: value.get(k) for k in REQUIRED + OPTIONAL}})
    return ex
