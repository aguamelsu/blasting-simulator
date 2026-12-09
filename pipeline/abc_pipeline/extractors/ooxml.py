"""Helpers shared by the Office Open XML extractors (xlsx workbooks, docx documents).

* Package access is read-only (``zipfile``; nothing is extracted to disk by the parser).
* Embedded images are described here (metadata + SHA-256 of the exact package bytes); their bytes
  are copied unmodified into asset storage by ``store_assets`` after the extraction succeeded.
* Classification is evidence-based (explicit labels, object names, alt text). Anything without
  evidence stays ``unclassified``; nothing is inferred from image content.
* Workbook/document properties (creator, last modified by, modification dates, save counters) are
  reported as ``office.*`` modification metadata. They are NOT engineering revision information.
"""

from __future__ import annotations

import hashlib
import posixpath
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

from .. import assets as asset_store
from ..errors import ExtractionError
from .common import Assertion, Extraction, collapse, fold

NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "xdr": "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
    "pic": "http://schemas.openxmlformats.org/drawingml/2006/picture",
    "cp": "http://schemas.openxmlformats.org/package/2006/metadata/core-properties",
    "dc": "http://purl.org/dc/elements/1.1/",
    "dcterms": "http://purl.org/dc/terms/",
    "ep": "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties",
}
R_EMBED = "{%s}embed" % NS["r"]
R_ID = "{%s}id" % NS["r"]

# ---------------------------------------------------------------------------- classification rules
RULES: list[tuple[str, str]] = [
    ("engineering_template",
     r"dise.{0,2}o de voladura|planta de dise|carga de columna|plantilla|malla de barren|patron de barren|template|drill(ing)? (pattern|plan)"),
    ("geographic_documentation", r"topograf|geograf|\bmapa\b|croquis|plano de ubicaci|satelit|imagen aerea|vista aerea"),
    ("instrument_screenshot", r"captura|screenshot|pantalla|lectura del sism|grafica del sism|instantel|nomis|minimate"),
    ("company_logo", r"\blogo|logotipo|membrete|escudo|sello de la empresa"),
    ("photograph", r"\bfoto\b|\bfotos\b|fotograf|\bphoto"),
    ("other", r"\bfirma\b|signature|\bqr\b|codigo de barras"),
]
GENERIC_NAME = re.compile(r"^(imagen|picture|image|figura|rect[aá]ngulo|rectangle|grafico|gr[aá]fico)\s*\d*$", re.IGNORECASE)
PLANNED = re.compile(r"\b(planeado|planeada|planificado|planificada|programado|programada|proyectado|proyectada)\b")
PERFORMED = re.compile(r"\b(ejecutado|ejecutada|as[- ]built|as[- ]performed|tal como se ejecut\w+)\b")
REVISION = re.compile(r"\b(revisi[oó]n|rev\.|versi[oó]n)\s*[:.]?\s*([A-Za-z0-9][A-Za-z0-9.\-]{0,15})", re.IGNORECASE)


def classify_asset(labels: list[str], object_name: str | None, alt_text: str | None) -> tuple[str, str]:
    """Evidence-based category. Returns (category, basis)."""
    evidence: list[tuple[str, str]] = []
    if alt_text and collapse(alt_text):
        evidence.append(("alt text", alt_text))
    if object_name and not GENERIC_NAME.match(collapse(object_name)):
        evidence.append(("object name", object_name))
    evidence += [("nearby label", l) for l in labels]
    for category, rx in RULES:
        for kind, text in evidence:
            m = re.search(rx, fold(text))
            if m:
                return category, f"explicit {kind} {collapse(text)!r} matches keyword {m.group(0)!r}"
    if evidence:
        return "unclassified", ("no category keyword in available evidence: " +
                                "; ".join(f"{k} {collapse(t)[:60]!r}" for k, t in evidence[:3]))
    return "unclassified", "no label, object name or alt text identifies the content (nothing inferred from the image)"


def documentation_stage(labels: list[str]) -> str | None:
    text = fold(" ".join(labels))
    if PLANNED.search(text) and not PERFORMED.search(text):
        return "planned"
    if PERFORMED.search(text) and not PLANNED.search(text):
        return "as_performed"
    return None


def revision_label(texts: list[str]) -> str | None:
    for t in texts:
        m = REVISION.search(t or "")
        if m:
            return collapse(m.group(0))
    return None


# ---------------------------------------------------------------------------- package access
def open_package(path: Path) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        raise ExtractionError("OOXML_BAD_ZIP", f"not a readable Office package: {exc}") from exc


def read_xml(z: zipfile.ZipFile, part: str) -> ET.Element | None:
    try:
        return ET.fromstring(z.read(part))
    except KeyError:
        return None
    except ET.ParseError as exc:
        raise ExtractionError("OOXML_BAD_XML", f"{part}: {exc}") from exc


def relationships(z: zipfile.ZipFile, part: str) -> dict[str, str]:
    """{rId: absolute part path} for the relationships of ``part``."""
    rels_part = posixpath.join(posixpath.dirname(part), "_rels", posixpath.basename(part) + ".rels")
    root = read_xml(z, rels_part)
    out: dict[str, str] = {}
    if root is None:
        return out
    for rel in root.findall("rel:Relationship", NS):
        if rel.get("TargetMode") == "External":
            continue
        target = rel.get("Target", "")
        out[rel.get("Id", "")] = (target.lstrip("/") if target.startswith("/")
                                  else posixpath.normpath(posixpath.join(posixpath.dirname(part), target)))
    return out


def document_properties(z: zipfile.ZipFile) -> list[Assertion]:
    """Modification metadata as office.* assertions (source scope). NOT engineering revision data."""
    out: list[Assertion] = []
    core = read_xml(z, "docProps/core.xml")
    if core is not None:
        for tag, name in (("dc:creator", "office.core.creator"), ("cp:lastModifiedBy", "office.core.last_modified_by"),
                          ("dcterms:created", "office.core.created"), ("dcterms:modified", "office.core.modified"),
                          ("cp:lastPrinted", "office.core.last_printed"), ("cp:revision", "office.core.save_counter")):
            el = core.find(tag, NS)
            if el is not None and (el.text or "").strip():
                out.append(Assertion("source", name, el.text.strip(), f"{'docProps/core.xml'}:{tag}", el.text.strip()))
    app = read_xml(z, "docProps/app.xml")
    if app is not None:
        for tag, name in (("ep:Application", "office.app.application"), ("ep:AppVersion", "office.app.version")):
            el = app.find(tag, NS)
            if el is not None and (el.text or "").strip():
                out.append(Assertion("source", name, el.text.strip(), f"docProps/app.xml:{tag}", el.text.strip()))
    return out


def describe_image(z: zipfile.ZipFile, part: str) -> dict[str, Any]:
    try:
        data = z.read(part)
    except KeyError as exc:
        raise ExtractionError("OOXML_MISSING_PART", f"image part {part} referenced but absent") from exc
    if not data:
        raise ExtractionError("OOXML_EMPTY_IMAGE", f"image part {part} is empty")
    media, ext = asset_store.sniff(data)
    w, h = asset_store.dimensions(data, media)
    return {"sha256": hashlib.sha256(data).hexdigest(), "size_bytes": len(data), "media_type": media, "ext": ext,
            "width_px": w, "height_px": h, "package_part": part, "asset_kind": "embedded_image"}


# ---------------------------------------------------------------------------- storing
def store_assets(output_dir: Path, path: Path, ex: Extraction) -> None:
    """Copy every described asset's original bytes into asset storage (verified against the declared hash)."""
    if not ex.assets:
        return
    asset_store.cleanup_tmp(output_dir)
    cache: dict[str, tuple[str, str]] = {}
    z = zipfile.ZipFile(path) if zipfile.is_zipfile(path) else None
    try:
        for a in ex.assets:
            key = a["sha256"]
            if key not in cache:
                data = z.read(a["package_part"]) if a.get("package_part") and z is not None else Path(path).read_bytes()
                if hashlib.sha256(data).hexdigest() != a["sha256"]:
                    raise ExtractionError("ASSET_CHANGED", f"{a.get('package_part') or path.name} changed while being read")
                cache[key] = asset_store.store_asset(output_dir, data, a["ext"])
            a["path"] = cache[key][1]
    finally:
        if z is not None:
            z.close()
