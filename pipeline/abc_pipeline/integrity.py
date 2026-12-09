"""Cheap structural probes that detect truncated / partially synchronised files.

These are NOT document parsers. They only answer "does this file look complete?"
so that a half-downloaded file is deferred and retried instead of being
registered under a checksum that will change once the sync finishes.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

ZIP_CONTAINERS = {".xlsx", ".xlsm", ".docx", ".dotx", ".pptx", ".zip"}
PDF_TAIL_BYTES = 2048


def probe_file(path: Path) -> str | None:
    """Return a reason code if the file looks incomplete/corrupt, else None."""
    suffix = path.suffix.lower()
    try:
        if suffix == ".pdf":
            size = path.stat().st_size
            with open(path, "rb") as handle:
                if handle.read(5) != b"%PDF-":
                    return "PDF_BAD_HEADER"
                handle.seek(max(0, size - PDF_TAIL_BYTES))
                if b"%%EOF" not in handle.read():
                    return "PDF_MISSING_EOF"
        elif suffix in ZIP_CONTAINERS:
            with zipfile.ZipFile(path) as archive:
                archive.namelist()  # forces reading the central directory
    except zipfile.BadZipFile:
        return "ZIP_CONTAINER_INVALID"
    return None
