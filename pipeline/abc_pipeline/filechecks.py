"""Full-content verification of the files a dataset refers to: waveform Parquet files and engineering assets.

A matching size, row count or readable Parquet footer is not proof of content, so every check here hashes the content
(waveforms: the registered numerical fingerprint; assets: the SHA-256 of the bytes). Two limits of the waveform
fingerprint: it covers the numbers only, not the column names or ``sample_index``."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

import pyarrow.parquet as pq

from . import assets as asset_store
from . import waveforms


class FileChecks:
    """Verdicts remembered for one run, so the same stored file is not hashed again and again.

    A verdict is reused only while the file keeps the size and modification time it was reached on; a file rewritten
    during the run (a repair) is verified again."""

    def __init__(self, output_dir: Path):
        self.output_dir = Path(output_dir)
        self._seen: dict[tuple, str | None] = {}

    def _once(self, key: tuple, rel: str, check: Callable[[], str | None]) -> str | None:
        try:
            st = (self.output_dir / rel).stat()
        except OSError:
            return check()
        key = (*key, rel, st.st_size, st.st_mtime_ns)
        if key not in self._seen:
            self._seen[key] = check()
        return self._seen[key]

    def waveform(self, rel: str, fingerprint: str, rows: int) -> str | None:
        return self._once(("waveform", fingerprint, rows), rel,
                          lambda: waveforms.verify_file(self.output_dir, rel, fingerprint, rows, deep=True))

    def asset(self, rel: str, sha256: str, size: int) -> str | None:
        return self._once(("asset", sha256, size), rel,
                          lambda: asset_store.verify_file(self.output_dir, rel, sha256, size, deep=True))


def snapshot_references(snapshot_dir: Path, checks: FileChecks) -> tuple[bool, str]:
    """Verify every waveform and asset file ONE stored snapshot refers to. Returns (ok, one report text).

    Verifying a snapshot's tables says nothing about these external files; callers report the two separately."""
    def rows(table: str, columns: list[str]) -> list[dict]:
        path = Path(snapshot_dir) / f"{table}.parquet"
        return pq.read_table(path, columns=columns).to_pylist() if path.is_file() else []   # older schema: no such table

    try:
        waves = rows("waveform_registry", ["waveform_id", "waveform_path", "content_fingerprint", "n_samples"])
        stored = rows("engineering_assets", ["asset_id", "storage_path", "size_bytes"])
    except Exception as exc:  # noqa: BLE001 - whatever prevents reading the references, nothing was verified
        return False, f"referenced files FAILED: the references cannot be read ({type(exc).__name__}: {exc})"
    problems = []
    for w in waves:
        problem = checks.waveform(w["waveform_path"], w["content_fingerprint"], w["n_samples"])
        if problem:
            problems.append(f"waveform {w['waveform_id']}: {problem}")
    for a in stored:
        problem = checks.asset(a["storage_path"], a["asset_id"], a["size_bytes"])
        if problem:
            problems.append(f"asset {a['asset_id'][:12]}: {problem}")
    if problems:
        return False, "referenced files FAILED\n" + "\n".join(f"  - {p}" for p in problems[:20])
    return True, f"referenced files: {len(waves)} waveform and {len(stored)} asset file(s) present and intact"
