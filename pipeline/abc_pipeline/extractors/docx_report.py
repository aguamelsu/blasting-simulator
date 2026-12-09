"""Individual-event Word document extractor (engineering 'Formato' forms).

Reads body text in document order (paragraphs and table cells), the page header/footer parts and
every embedded image with its context. Labelled fields are matched accent-/case-insensitively
('Label: value'); polygon vertices listed after 'Coordenadas' are recorded one per assertion
(``blast_area_vertex_<n>``). Blank labelled fields are reported as placeholders, never filled in.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

from ..errors import ExtractionError
from . import ooxml
from .common import Assertion, Extraction, collapse, fold, parse_es_datetime, iso

VERSION = "docx_report-1"
W = "{%s}" % ooxml.NS["w"]

LABELS = {  # folded label -> (field, kind)
    "fecha": ("event_date", "date"), "tipo de material a extraer": ("material_type", "text"),
    "metros cubicos del area de voladura": ("volume_m3", "num"),
    "metros cuadrados del area a estabilizar": ("stabilised_area_m2", "num"),
    "coordenadas": ("blast_area_coordinates", "coords"),
    "coordenada de barreno para muestra": ("sample_hole_coordinate", "coords"),
}
GEO_FIELDS = {"blast_area_coordinates", "sample_hole_coordinate"}
COORD = re.compile(r"(-?\d{1,3}\.\d+)\s*°?\s*,\s*(-?\d{1,3}\.\d+)\s*°?")


def _block_text(el: ET.Element) -> list[str]:
    """Text lines of a paragraph-like element (line breaks preserved as separate lines)."""
    out, cur = [], []
    for node in el.iter():
        if node.tag == W + "t" and node.text:
            cur.append(node.text)
        elif node.tag in (W + "br", W + "p") and cur:
            out.append("".join(cur))
            cur = []
    if cur:
        out.append("".join(cur))
    return [collapse(l) for l in out if collapse(l)]


def _images_in(el: ET.Element, rels: dict[str, str]):
    for blip in el.iter("{%s}blip" % ooxml.NS["a"]):
        target = rels.get(blip.get(ooxml.R_EMBED, ""))
        if target:
            docpr = None
            for anc in el.iter("{%s}docPr" % ooxml.NS["wp"]):
                docpr = anc  # nearest docPr within the same block (names are per drawing)
            yield target, docpr


def extract(path: Path) -> Extraction:
    z = ooxml.open_package(path)
    ex = Extraction("word_docx", None, VERSION)
    A = ex.assertions
    A += ooxml.document_properties(z)
    root = ooxml.read_xml(z, "word/document.xml")
    if root is None:
        raise ExtractionError("DOCX_NO_BODY", "word/document.xml missing")
    rels = ooxml.relationships(z, "word/document.xml")
    body = root.find(W + "body")

    def put(scope, name, original, locator, normalized=None, unit=None):
        A.append(Assertion(scope, name, original, locator, None if normalized is None else str(normalized), unit))

    # ---- body in document order: every paragraph / table cell is a 'block' --------------------------------------
    blocks: list[tuple[str, ET.Element]] = []
    for child in body:
        if child.tag == W + "p":
            blocks.append(("body paragraph", child))
        elif child.tag == W + "tbl":
            for ri, tr in enumerate(child.iter(W + "tr"), start=1):
                seen: set[int] = set()
                for ci, tc in enumerate(tr.findall(W + "tc"), start=1):
                    if id(tc) not in seen:
                        seen.add(id(tc))
                        blocks.append((f"table row {ri} cell {ci}", tc))
    texts: list[tuple[str, list[str]]] = [(loc, _block_text(el)) for loc, el in blocks]
    all_text = [l for _loc, lines in texts for l in lines]
    title = next((l for l in all_text if len(l) > 8), None)
    if title:
        put("source", "document_title", title, "docx:first text", title)
    form = next((l for l in all_text if re.match(r"^formato\s+\w+$", fold(l))), None)
    if form:
        put("source", "document_form_code", form, "docx:form code", form)

    seen_fields: set[str] = set()
    for loc, lines in texts:
        for i, line in enumerate(lines):
            m = re.match(r"^([^:]{2,60}?)\s*:\s*(.*)$", line)
            if not m or fold(m.group(1)) not in LABELS or fold(m.group(1)) in seen_fields:
                continue
            field, kind = LABELS[fold(m.group(1))]
            seen_fields.add(fold(m.group(1)))
            value = collapse(m.group(2))
            locator = f"docx:{loc}"
            if kind == "coords":
                coords = COORD.findall(" ".join([value] + lines[i + 1:]))
                if not coords:
                    ex.placeholders.append({"field": field, "value": None, "reason": "blank", "locator": locator})
                    continue
                for n, (lat, lon) in enumerate(coords, start=1):
                    put("event", f"blast_area_vertex_{n}" if field == "blast_area_coordinates" else f"{field}_{n}",
                        f"{lat}°, {lon}°", locator, f"{lat},{lon}", "deg")
                continue
            if not value:
                ex.placeholders.append({"field": field, "value": None, "reason": "blank", "locator": locator})
                continue
            if kind == "date":
                d = parse_es_datetime(value)
                put("event", field, value, locator, iso(d.date()) if d else None)
            elif kind == "num":
                mm = re.match(r"([-+]?\d+(?:[.,]\d+)?)\s*(\S*)", value)
                put("event", field, value, locator, mm.group(1).replace(",", ".") if mm else None, (mm.group(2) or None) if mm else None)
            else:
                put("event", field, value, locator, value)

    # ---- images: body (with the nearest preceding text as context) and header/footer parts ---------------------
    prev_text: str | None = None
    for (loc, el), (_l, lines) in zip(blocks, texts):
        for target, docpr in _images_in(el, rels):
            labels = [lines[-1]] if lines else ([prev_text] if prev_text else [])
            _add_image(ex, z, target, "docx_body", "word/document.xml", loc, docpr, labels, all_text)
        if lines:
            prev_text = lines[-1]
    for part in sorted(n for n in z.namelist() if re.match(r"word/(header|footer)\d*\.xml$", n)):
        proot = ooxml.read_xml(z, part)
        prels = ooxml.relationships(z, part)
        kind = "docx_header" if "header" in part else "docx_footer"
        ptexts = [l for p in proot.iter(W + "p") for l in _block_text(p)]
        for target, docpr in _images_in(proot, prels):
            _add_image(ex, z, target, kind, part, "page " + ("header" if kind == "docx_header" else "footer"),
                       docpr, ptexts[:1], all_text)
    z.close()
    if not [a for a in A if a.scope == "event"] and not ex.assets:
        raise ExtractionError("DOCX_NO_RECOGNISED_CONTENT", "no recognised labelled fields and no embedded images")
    return ex


def _add_image(ex, z, target, kind, container, anchor, docpr, labels, all_text) -> None:
    info = ooxml.describe_image(z, target)
    name = docpr.get("name") if docpr is not None else None
    alt = (docpr.get("descr") or docpr.get("title")) if docpr is not None else None
    labels = [l[:100] for l in labels if l]
    cls, basis = ooxml.classify_asset(labels, name, alt)
    info.update({"container_kind": kind, "container_name": container, "worksheet_index": None, "anchor": anchor,
                 "object_name": name, "alt_text": alt, "context_labels": "|".join(labels) or None,
                 "classification": cls, "classification_basis": basis, "documentation_stage": ooxml.documentation_stage(labels),
                 "template_revision_label": ooxml.revision_label(all_text), "drawing_part": None})
    ex.assets.append(info)
