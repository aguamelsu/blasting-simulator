"""Synthetic PDF fixture for graphical status marks (M7 D-1).

The genuine Instantel report prints a check-mark glyph before each Sensor Check status. The glyph is drawn with a symbol
font and reaches the text layer through a ``ToUnicode`` map. This builder reproduces exactly that mechanism with a
standard symbol font (ZapfDingbats) and a hand-written ``ToUnicode`` CMap, so the text layer pdfplumber reads contains the
Unicode mark. No content of any real report is used: the rows, names and values are fictional.
"""

from __future__ import annotations

# Unicode mark -> ZapfDingbats character code that is drawn
GLYPHS = {"✔": "4", "✓": "3", "✘": "8", "✗": "7", "✖": "6", "✕": "5", "★": "H"}


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _line(text: str) -> str:
    """One text line: ordinary characters in Helvetica (F1), marks in the symbol font (F2)."""
    parts, buf = [], ""
    for ch in text:
        if ch in GLYPHS:
            if buf:
                parts.append(f"/F1 8 Tf ({_esc(buf)}) Tj")
                buf = ""
            parts.append(f"/F2 8 Tf ({GLYPHS[ch]}) Tj")
        else:
            buf += ch
    if buf:
        parts.append(f"/F1 8 Tf ({_esc(buf)}) Tj")
    return " ".join(parts)


def make_marked_pdf_bytes(pages: list[list[str]]) -> bytes:
    cmap = ("/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapName /Adobe-Identity-UCS def "
            "/CMapType 2 def 1 begincodespacerange <00> <FF> endcodespacerange "
            f"{len(GLYPHS)} beginbfchar "
            + " ".join(f"<{ord(code):02X}> <{ord(mark):04X}>" for mark, code in GLYPHS.items())
            + " endbfchar endcmap CMapName currentdict /CMap defineresource pop end end")
    objs: list[bytes] = [b"<< /Type /Catalog /Pages 2 0 R >>"]
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(len(pages)))
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode())
    f1, f2, tu = 3 + 2 * len(pages), 4 + 2 * len(pages), 5 + 2 * len(pages)
    for i, lines in enumerate(pages):
        stream = "BT 10 TL 20 760 Td " + " T* ".join(_line(line) for line in lines) + " ET"
        objs.append((f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {4 + 2 * i} 0 R "
                     f"/Resources << /Font << /F1 {f1} 0 R /F2 {f2} 0 R >> >> >>").encode())
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream".encode("latin-1"))
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    objs.append(f"<< /Type /Font /Subtype /Type1 /BaseFont /ZapfDingbats /ToUnicode {tu} 0 R >>".encode())
    objs.append(f"<< /Length {len(cmap)} >>\nstream\n{cmap}\nendstream".encode("latin-1"))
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
