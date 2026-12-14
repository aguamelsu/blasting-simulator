"""Hand-built minimal xlsx / docx packages with embedded images (synthetic; deterministic bytes).

Only what the extractors read is generated. Images are tiny valid PNGs whose bytes differ per ``tag``.
"""

from __future__ import annotations

import io
import struct
import zlib
import zipfile
from xml.sax.saxutils import escape

CT = ('<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
      '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
      '<Default Extension="xml" ContentType="application/xml"/><Default Extension="png" ContentType="image/png"/>'
      '{extra}</Types>')
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
CORE = ('<?xml version="1.0" encoding="UTF-8"?><cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><dc:creator>Creator A</dc:creator>'
        '<cp:lastModifiedBy>Editor B</cp:lastModifiedBy><cp:revision>7</cp:revision>'
        '<dcterms:created xsi:type="dcterms:W3CDTF">2020-01-01T00:00:00Z</dcterms:created>'
        '<dcterms:modified xsi:type="dcterms:W3CDTF">2026-02-02T00:00:00Z</dcterms:modified></cp:coreProperties>')


def png(tag: int, size: int = 4) -> bytes:
    """Valid PNG (size x size, grey) whose pixel data depend on ``tag``."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        c = struct.pack(">I", len(data)) + kind + data
        return c + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + bytes([(tag * 7 + x) % 256 for x in range(size)]) for _ in range(size))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 0, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def _zip(parts: dict[str, bytes | str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            z.writestr(zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0)), data if isinstance(data, bytes) else data.encode("utf-8"))
    return buf.getvalue()


def xlsx(sheets: list[dict], with_core: bool = True) -> bytes:
    """sheets: [{name, cells: {'B6': 'text'|number}, images: [{part: 'image1.png', data: bytes, frm: (col,row), to: (col,row), name, alt}]}].
    col/row are 0-based like the drawing XML."""
    parts: dict[str, bytes | str] = {}
    sheet_rels, wb_sheets, ct_extra = [], [], []
    for i, sh in enumerate(sheets, start=1):
        rows: dict[int, list[str]] = {}
        for ref, val in sh.get("cells", {}).items():
            col = "".join(c for c in ref if c.isalpha()); row = int("".join(c for c in ref if c.isdigit()))
            if isinstance(val, tuple):                       # (formula without '=', cached value or None)
                formula, cached = val
                cell = f'<c r="{ref}"><f>{escape(formula)}</f>' + ("" if cached is None else f"<v>{cached}</v>") + "</c>"
            else:
                cell = (f'<c r="{ref}"><v>{val}</v></c>' if isinstance(val, (int, float))
                        else f'<c r="{ref}" t="inlineStr"><is><t>{escape(val)}</t></is></c>')
            rows.setdefault(row, []).append((col, cell))
        body = "".join(f'<row r="{r}">' + "".join(c for _k, c in sorted(cs, key=lambda t: (len(t[0]), t[0]))) + "</row>"
                       for r, cs in sorted(rows.items()))
        has_img = bool(sh.get("images"))
        parts[f"xl/worksheets/sheet{i}.xml"] = (
            '<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            f'xmlns:r="{REL}"><sheetData>{body}</sheetData>' + ('<drawing r:id="rId1"/>' if has_img else "") + "</worksheet>")
        if has_img:
            parts[f"xl/worksheets/_rels/sheet{i}.xml.rels"] = (
                f'<?xml version="1.0"?><Relationships xmlns="{PKG}"><Relationship Id="rId1" Type="{REL}/drawing" '
                f'Target="../drawings/drawing{i}.xml"/></Relationships>')
            anchors, drels = [], []
            for k, im in enumerate(sh["images"], start=1):
                (c0, r0), (c1, r1) = im["frm"], im["to"]
                alt = f' descr="{escape(im["alt"])}"' if im.get("alt") else ""
                anchors.append(
                    f'<xdr:twoCellAnchor><xdr:from><xdr:col>{c0}</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>{r0}</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from>'
                    f'<xdr:to><xdr:col>{c1}</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>{r1}</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:to>'
                    f'<xdr:pic><xdr:nvPicPr><xdr:cNvPr id="{k + 1}" name="{escape(im.get("name", f"Imagen {k}"))}"{alt}/><xdr:cNvPicPr/></xdr:nvPicPr>'
                    f'<xdr:blipFill><a:blip r:embed="rId{k}"/></xdr:blipFill><xdr:spPr/></xdr:pic><xdr:clientData/></xdr:twoCellAnchor>')
                drels.append(f'<Relationship Id="rId{k}" Type="{REL}/image" Target="../media/{im["part"]}"/>')
                parts[f"xl/media/{im['part']}"] = im["data"]
            parts[f"xl/drawings/drawing{i}.xml"] = (
                '<?xml version="1.0"?><xdr:wsDr xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing" '
                f'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:r="{REL}">' + "".join(anchors) + "</xdr:wsDr>")
            parts[f"xl/drawings/_rels/drawing{i}.xml.rels"] = f'<?xml version="1.0"?><Relationships xmlns="{PKG}">' + "".join(drels) + "</Relationships>"
        wb_sheets.append(f'<sheet name="{escape(sh["name"])}" sheetId="{i}" r:id="rId{i}"/>')
        sheet_rels.append(f'<Relationship Id="rId{i}" Type="{REL}/worksheet" Target="worksheets/sheet{i}.xml"/>')
        ct_extra.append(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>')
    parts["xl/workbook.xml"] = ('<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                                f'xmlns:r="{REL}"><sheets>{"".join(wb_sheets)}</sheets></workbook>')
    parts["xl/_rels/workbook.xml.rels"] = f'<?xml version="1.0"?><Relationships xmlns="{PKG}">{"".join(sheet_rels)}</Relationships>'
    parts["_rels/.rels"] = (f'<?xml version="1.0"?><Relationships xmlns="{PKG}"><Relationship Id="rId1" Type="{REL}/officeDocument" Target="xl/workbook.xml"/>'
                            + (f'<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>' if with_core else "")
                            + "</Relationships>")
    if with_core:
        parts["docProps/core.xml"] = CORE
    parts["[Content_Types].xml"] = CT.format(extra='<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>' + "".join(ct_extra))
    return _zip(dict(sorted(parts.items())))


def docx(paragraphs: list, header_image: bytes | None = None) -> bytes:
    """paragraphs: ('p', text) | ('img', bytes, name) | ('cell', [text, ...]) rows are rendered as a one-row table."""
    W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body, rels, media, n = [], [], {}, 0

    def run(t: str) -> str:
        return f'<w:r><w:t xml:space="preserve">{escape(t)}</w:t></w:r>'

    def drawing(rid: str, name: str) -> str:
        return (f'<w:r><w:drawing><wp:inline xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing">'
                f'<wp:docPr id="1" name="{escape(name)}"/><a:graphic xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:graphicData>'
                f'<pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:blipFill><a:blip r:embed="{rid}"/></pic:blipFill></pic:pic>'
                '</a:graphicData></a:graphic></wp:inline></w:drawing></w:r>')

    for item in paragraphs:
        if item[0] == "p":
            body.append(f"<w:p>{run(item[1])}</w:p>")
        elif item[0] == "img":
            n += 1
            rels.append(f'<Relationship Id="rId{n}" Type="{REL}/image" Target="media/image{n}.png"/>')
            media[f"word/media/image{n}.png"] = item[1]
            body.append(f'<w:p>{drawing(f"rId{n}", item[2] if len(item) > 2 else f"Imagen {n}")}</w:p>')
        elif item[0] == "cell":
            body.append("<w:tbl><w:tr>" + "".join(f"<w:tc><w:p>{run(t)}</w:p></w:tc>" for t in item[1]) + "</w:tr></w:tbl>")
    parts: dict[str, bytes | str] = {
        "word/document.xml": f'<?xml version="1.0"?><w:document xmlns:w="{W}" xmlns:r="{REL}"><w:body>{"".join(body)}</w:body></w:document>',
        "docProps/core.xml": CORE, **media,
        "_rels/.rels": (f'<?xml version="1.0"?><Relationships xmlns="{PKG}"><Relationship Id="rId1" Type="{REL}/officeDocument" Target="word/document.xml"/>'
                        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/></Relationships>'),
    }
    if header_image is not None:
        n += 1
        rels.append(f'<Relationship Id="rId{n}" Type="{REL}/header" Target="header1.xml"/>')
        parts["word/header1.xml"] = (f'<?xml version="1.0"?><w:hdr xmlns:w="{W}" xmlns:r="{REL}"><w:p>{drawing("rId1", "Grupo 2")}</w:p></w:hdr>')
        parts["word/_rels/header1.xml.rels"] = f'<?xml version="1.0"?><Relationships xmlns="{PKG}"><Relationship Id="rId1" Type="{REL}/image" Target="media/hdr.png"/></Relationships>'
        parts["word/media/hdr.png"] = header_image
    parts["word/_rels/document.xml.rels"] = f'<?xml version="1.0"?><Relationships xmlns="{PKG}">{"".join(rels)}</Relationships>'
    parts["[Content_Types].xml"] = CT.format(extra='<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>')
    return _zip(dict(sorted(parts.items())))
