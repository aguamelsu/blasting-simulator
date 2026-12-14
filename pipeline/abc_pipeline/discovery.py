"""Read-only discovery of event folders and files under the raw data root.

Design rules
* The folder name is the event_id (Unicode NFC, otherwise verbatim).
* Nothing under the raw root is ever written, renamed or deleted.
* A file is *registered* only if it is verifiably complete: not a cloud
  placeholder, not zero-byte, not modified within ``settle_seconds``, passing a
  structural probe, and stable in size/mtime while it is being hashed.
  Anything else is *deferred* (reported, retried on the next run).
* Temporary/lock/system files and hidden entries are ignored.
"""

from __future__ import annotations

import fnmatch
import logging
import os
import time
import unicodedata
from dataclasses import dataclass, field, replace
from pathlib import Path

from .config import Config
from .hashing import sha256_file
from .integrity import probe_file

log = logging.getLogger("abc_pipeline.discovery")

# pseudo-folder of the historical sources (``register_dir``): they belong to no event (event_id None)
REGISTER_FOLDER = "@register"

IGNORED_PATTERNS = (
    "~$*", ".~lock.*", "*.tmp", "*.temp", "*.crdownload", "*.part", "*.partial",
    "thumbs.db", "desktop.ini", ".ds_store",
)
# Windows file attributes used by OneDrive "Files On-Demand" placeholders.
FILE_ATTRIBUTE_OFFLINE = 0x1000
FILE_ATTRIBUTE_RECALL_ON_OPEN = 0x40000
FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS = 0x400000
PLACEHOLDER_MASK = FILE_ATTRIBUTE_OFFLINE | FILE_ATTRIBUTE_RECALL_ON_OPEN | FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS


def nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def is_ignored_name(name: str) -> bool:
    lowered = name.lower()
    return any(fnmatch.fnmatch(lowered, pattern) for pattern in IGNORED_PATTERNS)


def is_cloud_placeholder(st: os.stat_result) -> bool:
    """True for files that exist only in the cloud (reading them would trigger a download)."""
    return bool(getattr(st, "st_file_attributes", 0) & PLACEHOLDER_MASK)


@dataclass(frozen=True)
class FileObservation:
    relative_path: str          # POSIX, NFC, relative to the raw root ("@register/..." for historical sources)
    event_id: str | None        # None: a historical source
    status: str                 # "ok" | "deferred" | "ignored"
    stage: str | None = None    # for deferred: discovery | integrity | read
    code: str | None = None     # reason code for deferred/ignored
    size_bytes: int | None = None
    sha256: str | None = None   # only for status == "ok"
    abs_path: str | None = None  # only for status == "ok" (runtime use; never stored in tables)


@dataclass
class EventScan:
    event_id: str | None
    folder_name: str
    ready_marker_present: bool
    status: str = "scanned"     # "scanned" | "awaiting_ready" | "id_collision"
    files: list[FileObservation] = field(default_factory=list)


@dataclass
class ScanResult:
    root: Path
    events: list[EventScan] = field(default_factory=list)

    @property
    def event_ids_on_disk(self) -> set[str]:
        return {e.event_id for e in self.events if e.event_id is not None}

    def scanned(self) -> list[EventScan]:
        return [e for e in self.events if e.status == "scanned"]


def _inspect_file(path: Path, rel: str, event_id: str, cfg: Config, now: float) -> FileObservation:
    def deferred(stage: str, code: str, size: int | None = None) -> FileObservation:
        return FileObservation(rel, event_id, "deferred", stage, code, size)

    try:
        st = os.stat(path)
    except OSError:
        return deferred("read", "STAT_ERROR")
    if is_cloud_placeholder(st):
        return deferred("discovery", "CLOUD_PLACEHOLDER", st.st_size)
    if st.st_size == 0:
        return deferred("discovery", "ZERO_BYTE_FILE", 0)
    if now - st.st_mtime < cfg.settle_seconds:
        return deferred("discovery", "RECENTLY_MODIFIED", st.st_size)
    try:
        reason = probe_file(path)
        if reason:
            return deferred("integrity", reason, st.st_size)
        digest = sha256_file(path)
        st_after = os.stat(path)
    except OSError:
        return deferred("read", "READ_ERROR", st.st_size)
    if (st_after.st_size, st_after.st_mtime_ns) != (st.st_size, st.st_mtime_ns):
        return deferred("read", "CHANGED_DURING_READ", st_after.st_size)
    return FileObservation(rel, event_id, "ok", None, None, st.st_size, digest, str(path))


def _scan_event_files(folder: Path, root: Path, event_id: str, cfg: Config, now: float) -> list[FileObservation]:
    observations: list[FileObservation] = []
    for dirpath, dirnames, filenames in os.walk(folder, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith(".") and not is_ignored_name(d))
        for name in sorted(filenames):
            path = Path(dirpath) / name
            rel = nfc(path.relative_to(root).as_posix())
            if name.casefold() == cfg.ready_marker_name.casefold() and Path(dirpath) == folder:
                observations.append(FileObservation(rel, event_id, "ignored", None, "READY_MARKER"))
            elif name.startswith(".") or is_ignored_name(name):
                observations.append(FileObservation(rel, event_id, "ignored", None, "IGNORED_NAME"))
            elif path.is_symlink():
                observations.append(FileObservation(rel, event_id, "ignored", None, "SYMLINK"))
            else:
                observations.append(_inspect_file(path, rel, event_id, cfg, now))
    return observations


def scan_register_dir(cfg: Config, now: float) -> EventScan:
    """The historical sources as one pseudo-folder of no event (read-only, same integrity probes)."""
    files = _scan_event_files(cfg.register_dir, cfg.register_dir, None, cfg, now)
    return EventScan(None, REGISTER_FOLDER, False, "scanned",
                     [replace(f, relative_path=f"{REGISTER_FOLDER}/{f.relative_path}") for f in files])


def scan_raw_root(cfg: Config, now: float | None = None, include_registers: bool = False) -> ScanResult:
    """Discover event folders and inspect their files (read-only). ``include_registers`` adds the historical
    sources of ``register_dir``; production ingestion never does."""
    root = cfg.raw_dir
    now = time.time() if now is None else now
    result = ScanResult(root=root)

    folders = sorted(
        (p for p in root.iterdir() if p.is_dir() and not p.is_symlink() and not p.name.startswith(".")),
        key=lambda p: p.name,
    )
    by_id: dict[str, list[Path]] = {}
    for folder in folders:
        by_id.setdefault(nfc(folder.name), []).append(folder)

    for event_id, same_id in by_id.items():
        if len(same_id) > 1 or (include_registers and event_id == REGISTER_FOLDER):
            # Two folders normalise to the same identifier: ambiguous, never merge.
            log.warning("Event id %r is ambiguous (%d folders); deferred", event_id, len(same_id))
            result.events.append(EventScan(event_id, same_id[0].name, False, "id_collision"))
            continue
        folder = same_id[0]
        marker = any(
            c.is_file() and c.name.casefold() == cfg.ready_marker_name.casefold() for c in folder.iterdir()
        )
        event = EventScan(event_id, folder.name, marker)
        if cfg.require_ready_marker and not marker:
            event.status = "awaiting_ready"
            log.info("Event %s: no %s marker yet; deferred", event_id, cfg.ready_marker_name)
        else:
            event.files = _scan_event_files(folder, root, event_id, cfg, now)
        result.events.append(event)
    if include_registers and cfg.register_dir is not None:
        result.events.append(scan_register_dir(cfg, now))
    return result
