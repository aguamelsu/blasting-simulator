"""Native engineering project files (CAD / GIS): preserved as original assets, never interpreted.

Recognised by signature (DWG, DXF, KML/KMZ, Shapefile). The whole file is the asset: its bytes are
copied unmodified into asset storage and registered with an occurrence of kind 'source_file'.
No parameter is read from the file.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from .. import assets as asset_store
from .common import Extraction

VERSION = "native_asset-1"
FORMATS = {  # format -> (media type, extension)
    "dwg": ("image/vnd.dwg", "dwg"), "dxf": ("image/vnd.dxf", "dxf"),
    "kml": ("application/vnd.google-earth.kml+xml", "kml"), "kmz": ("application/vnd.google-earth.kmz", "kmz"),
    "shp": ("application/vnd.shp", "shp"),
}


def extract(path: Path, fmt: str) -> Extraction:
    media, ext = FORMATS[fmt]
    data = Path(path).read_bytes()
    ex = Extraction("native_engineering_file", fmt, VERSION)
    ex.assets.append({
        "sha256": hashlib.sha256(data).hexdigest(), "size_bytes": len(data), "media_type": media, "ext": ext,
        "width_px": None, "height_px": None, "package_part": None, "asset_kind": "native_engineering_file",
        "container_kind": "source_file", "container_name": None, "worksheet_index": None, "anchor": None,
        "object_name": None, "alt_text": None, "context_labels": None, "classification": "unclassified",
        "classification_basis": f"native {fmt.upper()} engineering project file preserved as an original; "
                                "its contents are not interpreted",
        "documentation_stage": None, "template_revision_label": None, "drawing_part": None})
    return ex
