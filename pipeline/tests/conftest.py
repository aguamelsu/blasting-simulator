"""Shared helpers. Unit tests use ONLY synthetic files generated in tmp_path."""

from __future__ import annotations

import io
import os
import zipfile
from pathlib import Path

import pytest

from abc_pipeline.config import Config


def make_pdf_bytes(text: str = "synthetic", pages: list[list[str]] | None = None) -> bytes:
    """A real, readable PDF (Helvetica text, one line per entry; one page per inner list)."""
    pages = pages or [[text]]

    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    objs: list[bytes] = [b"<< /Type /Catalog /Pages 2 0 R >>"]
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(len(pages)))
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode())
    font_id = 3 + 2 * len(pages)
    for i, lines in enumerate(pages):
        stream = "BT /F1 8 Tf 10 TL 20 760 Td " + " T* ".join(f"({esc(l)}) Tj" for l in lines) + " ET"
        objs.append((f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {4 + 2 * i} 0 R "
                     f"/Resources << /Font << /F1 {font_id} 0 R >> >> >>").encode())
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream".encode("latin-1"))
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for n, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def make_zip_bytes(name: str = "a.xml", content: str = "<x/>") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0)), content)
    return buf.getvalue()


def write_file(path: Path, data: bytes | str = b"data", age_seconds: float = 3600) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
    import time
    t = time.time() - age_seconds
    os.utime(path, (t, t))
    return path


def tree_state(root: Path) -> dict[str, tuple[int, int]]:
    """(size, mtime_ns) of every file + every directory: proves the raw tree is untouched."""
    state: dict[str, tuple[int, int]] = {}
    for p in sorted(root.rglob("*")):
        st = p.stat()
        state[p.relative_to(root).as_posix()] = (st.st_size if p.is_file() else -1, st.st_mtime_ns)
    return state


@pytest.fixture
def raw(tmp_path) -> Path:
    # Deliberately awkward: spaces and accented characters.
    root = tmp_path / "Eventos históricos (OneDrive) ñ" / "raw data"
    root.mkdir(parents=True)
    return root


@pytest.fixture
def cfg(tmp_path, raw) -> Config:
    return Config(raw_dir=raw, output_dir=tmp_path / "out", settle_seconds=0.0)
