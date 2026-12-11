"""Content-addressed storage of engineering assets (embedded images, native project files).

Layout (relative to the output directory)::

    assets/<sha256[:2]>/<sha256>.<ext>        immutable, byte-for-byte copy of the original asset

The bytes are never re-encoded, resized or otherwise modified: the file name is the SHA-256 of the
stored bytes. Writing follows the same protocol as waveform storage: the file is written to a
temporary directory, hashed again, then moved with ``os.replace`` (complete file or nothing) before
the extraction cache entry and before any snapshot is published. An existing file with the right
content is reused (idempotent); a damaged one is replaced.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import struct
import uuid
from pathlib import Path

from . import fsretry

ASSET_DIR = "assets"
TMP_PREFIX = ".tmp-"

MEDIA_TYPES = [  # (magic prefix, media type, extension)
    (b"\x89PNG\r\n\x1a\n", "image/png", "png"), (b"\xff\xd8\xff", "image/jpeg", "jpg"),
    (b"GIF87a", "image/gif", "gif"), (b"GIF89a", "image/gif", "gif"), (b"BM", "image/bmp", "bmp"),
    (b"II*\x00", "image/tiff", "tif"), (b"MM\x00*", "image/tiff", "tif"),
    (b"\x01\x00\x00\x00", "image/emf", "emf"), (b"\xd7\xcd\xc6\x9a", "image/wmf", "wmf"),
]


def sniff(data: bytes) -> tuple[str, str]:
    """(media type, extension) from magic bytes; never from the file name."""
    for magic, media, ext in MEDIA_TYPES:
        if data.startswith(magic):
            if media == "image/emf" and b" EMF" not in data[:48]:
                continue
            return media, ext
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", "webp"
    head = data[:512].lstrip().lower()
    if head.startswith(b"<?xml") and b"<svg" in data[:2048].lower() or head.startswith(b"<svg"):
        return "image/svg+xml", "svg"
    return "application/octet-stream", "bin"


def dimensions(data: bytes, media_type: str) -> tuple[int | None, int | None]:
    """Pixel size from the image HEADER only (no decoding)."""
    try:
        if media_type == "image/png" and len(data) >= 24:
            return struct.unpack(">II", data[16:24])
        if media_type == "image/gif":
            return struct.unpack("<HH", data[6:10])
        if media_type == "image/bmp" and len(data) >= 26:
            w, h = struct.unpack("<ii", data[18:26])
            return abs(w), abs(h)
        if media_type == "image/jpeg":
            i = 2
            while i + 9 < len(data):
                if data[i] != 0xFF:
                    i += 1
                    continue
                marker = data[i + 1]
                if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    h, w = struct.unpack(">HH", data[i + 5:i + 9])
                    return w, h
                i += 2 + struct.unpack(">H", data[i + 2:i + 4])[0]
    except (struct.error, IndexError):
        pass
    return None, None


def relative_path(sha256: str, ext: str) -> str:
    return f"{ASSET_DIR}/{sha256[:2]}/{sha256}.{ext}"


def verify_file(output_dir: Path, rel: str, sha256: str, size: int, deep: bool = True) -> str | None:
    """None if the stored asset is complete and correct, else a short problem description."""
    path = Path(output_dir) / rel
    if not path.is_file():
        return "asset file missing"
    if path.stat().st_size != size:
        return f"size {path.stat().st_size} != expected {size}"
    if deep and hashlib.sha256(path.read_bytes()).hexdigest() != sha256:
        return "checksum mismatch"
    return None


def store_asset(output_dir: Path, data: bytes, ext: str) -> tuple[str, str]:
    """Store bytes exactly as given. Returns (sha256, relative path). Atomic and idempotent."""
    sha = hashlib.sha256(data).hexdigest()
    rel = relative_path(sha, ext)
    final = Path(output_dir) / rel
    if final.is_file() and verify_file(output_dir, rel, sha, len(data)) is None:
        return sha, rel
    tmp_dir = Path(output_dir) / ASSET_DIR / f"{TMP_PREFIX}{uuid.uuid4().hex[:8]}"
    tmp_dir.mkdir(parents=True)
    try:
        tmp = tmp_dir / "a.bin"
        with open(tmp, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if hashlib.sha256(tmp.read_bytes()).hexdigest() != sha:
            raise OSError("asset changed while being written")
        final.parent.mkdir(parents=True, exist_ok=True)
        try:
            fsretry.replace_with_retry(tmp, final, operation="asset publication",
                                       diagnostics_dir=Path(output_dir) / "logs")
        except fsretry.PublicationError:
            if final.is_file() and verify_file(output_dir, rel, sha, len(data)) is None:
                return sha, rel                      # identical content already published (verified)
            raise
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    return sha, rel


def cleanup_tmp(output_dir: Path) -> None:
    root = Path(output_dir) / ASSET_DIR
    if root.is_dir():
        for p in root.glob(f"{TMP_PREFIX}*"):
            shutil.rmtree(p, ignore_errors=True)
