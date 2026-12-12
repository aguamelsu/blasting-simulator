"""Raw waveform handling: parsing, content fingerprint, Parquet storage, verification.

Raw samples are stored exactly as parsed: no filtering, interpolation,
resampling, baseline correction or unit scaling. Parquet columns are
``sample_index`` (0-based, int32) plus one float64 column per native channel
name. Time is NOT stored in the sample files because the time reference
(trigger sample, sample rate) may only become known when additional
documentation arrives; it is computed from waveform_registry metadata by
``access.load_waveform``. Any future signal processing must write separate
derived datasets and never touch these files.

Files are content-addressed: ``waveforms/<fp[:2]>/<fingerprint>.parquet``.
They are immutable, written to a temporary directory and moved into place with
``os.replace``, and always exist *before* a snapshot that references them is
published.
"""

from __future__ import annotations

import csv
import hashlib
import math
import os
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from . import fsretry
from .errors import ExtractionError

COUNTERS = {"written": 0, "reused": 0}    # operational tallies of store_waveform (reported by ingestion runs)
FINGERPRINT_VERSION = b"abc-waveform-fp-v1\n"
WAVEFORM_DIR = "waveforms"
TMP_PREFIX = ".tmp-"


@dataclass
class ParsedCsv:
    header: list[tuple[str, str]]      # key/value pairs of a metadata header (empty for stripped files)
    columns: list[str]
    samples: np.ndarray                # shape (n_samples, n_columns), float64, exactly as parsed
    decimals: list[int]                # max printed decimal places per column (measurement resolution)


def _is_number(token: str) -> bool:
    try:
        float(token)
        return True
    except ValueError:
        return False


def read_waveform_csv(path: Path) -> ParsedCsv:
    """Parse an Instantel-style waveform CSV (with or without a metadata header)."""
    try:
        text = Path(path).read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ExtractionError("CSV_ENCODING", f"not valid UTF-8: {exc}") from exc
    rows = list(csv.reader(text.splitlines()))
    while rows and not any(cell.strip() for cell in rows[-1]):
        rows.pop()  # trailing blank lines are harmless

    header: list[tuple[str, str]] = []
    i = 0
    # A key/value metadata header exists only if the second row is not a purely numeric row
    # (a two-column stripped file has [names] then [numbers]).
    has_header = (rows and len(rows[0]) <= 2 and len(rows) > 1
                  and not all(_is_number(c) for c in rows[1]))
    while has_header and i < len(rows) and len(rows[i]) <= 2:
        row = rows[i]
        if len(row) == 2:
            header.append((row[0], row[1]))
        elif len(row) == 1 and row[0].strip():
            header.append((row[0], ""))
        i += 1
    if i >= len(rows) or len(rows[i]) < 2 or any(_is_number(c) for c in rows[i]):
        raise ExtractionError("WAVEFORM_NO_COLUMNS", "no column-name row found")
    columns = [c.strip() for c in rows[i]]
    i += 1
    data_rows = rows[i:]
    if not data_rows:
        raise ExtractionError("WAVEFORM_NO_SAMPLES", "no sample rows")

    n_cols = len(columns)
    samples = np.empty((len(data_rows), n_cols), dtype=np.float64)
    dec = [0] * n_cols
    for r, row in enumerate(data_rows):
        if len(row) != n_cols:
            raise ExtractionError(
                "WAVEFORM_INVALID_ROW",
                f"sample row {r} has {len(row)} fields, expected {n_cols} (truncated or corrupt file)")
        for c, token in enumerate(row):
            try:
                value = float(token)
            except ValueError as exc:
                raise ExtractionError("WAVEFORM_INVALID_ROW", f"sample row {r}, column {columns[c]!r}: {token!r}") from exc
            if not math.isfinite(value):
                raise ExtractionError("WAVEFORM_INVALID_ROW", f"sample row {r}, column {columns[c]!r}: non-finite")
            samples[r, c] = value
            dot = token.find(".")
            if dot >= 0:
                dec[c] = max(dec[c], len(token.strip().strip('"')) - dot - 1)
    return ParsedCsv(header, columns, samples, dec)


def fingerprint(samples: np.ndarray) -> str:
    """SHA-256 of the canonical numerical content (independent of file format / header).

    Canonical form: fixed prefix, n_samples and n_columns as little-endian int64,
    then the float64 samples in row-major (sample-major) order with -0.0 mapped to +0.0.
    Channel names are deliberately excluded: the fingerprint is a numerical identity.
    """
    arr = np.ascontiguousarray(samples, dtype="<f8") + 0.0  # +0.0 turns -0.0 into 0.0
    digest = hashlib.sha256(FINGERPRINT_VERSION)
    digest.update(np.array([arr.shape[0], arr.shape[1]], dtype="<i8").tobytes())
    digest.update(arr.tobytes())
    return digest.hexdigest()


def relative_path(fp: str) -> str:
    return f"{WAVEFORM_DIR}/{fp[:2]}/{fp}.parquet"


def _to_table(columns: list[str], samples: np.ndarray) -> pa.Table:
    arrays = {"sample_index": pa.array(np.arange(samples.shape[0], dtype=np.int32))}
    for c, name in enumerate(columns):
        arrays[name] = pa.array(samples[:, c])
    return pa.table(arrays)


def read_samples(output_dir: Path, rel: str) -> tuple[list[str], np.ndarray]:
    return _samples(pq.read_table(Path(output_dir) / rel))


def _samples(table: pa.Table) -> tuple[list[str], np.ndarray]:
    columns = [n for n in table.column_names if n != "sample_index"]
    arr = np.column_stack([table[c].to_numpy() for c in columns]) if columns else np.empty((0, 0))
    return columns, arr


def _structure_problem(table: pa.Table) -> str | None:
    """What the fingerprint cannot see (M5-06): the layout of the stored table and its ``sample_index``, from which
    ``access.load_waveform`` computes time. Channel names are not checked: files with the same numbers are shared."""
    names, types = table.column_names, table.schema.types
    if not names or names[0] != "sample_index" or names.count("sample_index") != 1:
        return "sample_index is not the first column of the stored table"
    if types[0] != pa.int32():
        return f"sample_index is stored as {types[0]}, not int32"
    if len(types) < 2 or any(t != pa.float64() for t in types[1:]):
        return "the channel columns are not all float64"
    index = table.column(0)
    if index.null_count or not np.array_equal(index.to_numpy(), np.arange(table.num_rows)):
        return "sample_index is not the contiguous sequence 0 .. n_samples - 1"
    return None


def verify_file(output_dir: Path, rel: str, expected_fp: str | None = None, expected_rows: int | None = None,
                deep: bool = True) -> str | None:
    """Return None if the waveform file is present and valid, otherwise a reason string."""
    path = Path(output_dir) / rel
    if not path.is_file():
        return "file missing"
    try:
        meta = pq.read_metadata(path)
        if expected_rows is not None and meta.num_rows != expected_rows:
            return f"row count {meta.num_rows} != {expected_rows}"
        if deep:
            table = pq.read_table(path)
            problem = _structure_problem(table)
            if problem:
                return problem
            if expected_fp is not None and fingerprint(_samples(table)[1]) != expected_fp:
                return "content fingerprint mismatch"         # covers the number of channels as well
    except Exception as exc:  # noqa: BLE001 - any read failure means invalid
        return f"unreadable: {exc}"
    return None


def store_waveform(output_dir: Path, columns: list[str], samples: np.ndarray, fp: str) -> str:
    """Write raw samples (if not already stored) and return the relative path. Atomic and idempotent."""
    rel = relative_path(fp)
    final = Path(output_dir) / rel
    if final.is_file() and verify_file(output_dir, rel, fp, samples.shape[0]) is None:
        COUNTERS["reused"] += 1                 # identical content already stored and fully verified
        return rel
    final.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = Path(output_dir) / WAVEFORM_DIR / f"{TMP_PREFIX}{uuid.uuid4().hex[:8]}"
    tmp_dir.mkdir(parents=True)
    try:
        tmp = tmp_dir / "w.parquet"
        pq.write_table(_to_table(columns, samples), tmp, compression="zstd")
        problem = verify_file(output_dir, os.path.relpath(tmp, output_dir), fp, samples.shape[0])
        if problem:
            raise RuntimeError(f"waveform verification failed before commit: {problem}")
        try:
            # atomic: complete file or nothing. Transient WinError 32/33 are retried a bounded number of times (D08).
            fsretry.replace_with_retry(tmp, final, operation="waveform publication",
                                       diagnostics_dir=Path(output_dir) / "logs")
        except fsretry.PublicationError:
            # Retries exhausted. Another writer may have published identical content meanwhile: reuse it only after
            # verifying it completely; otherwise report the persistent failure (nothing is advanced or half-written).
            if final.is_file() and verify_file(output_dir, rel, fp, samples.shape[0]) is None:
                COUNTERS["reused"] += 1
                return rel
            raise
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    COUNTERS["written"] += 1
    return rel


def cleanup_tmp(output_dir: Path) -> None:
    base = Path(output_dir) / WAVEFORM_DIR
    if base.is_dir():
        for child in base.iterdir():
            if child.name.startswith(TMP_PREFIX):
                shutil.rmtree(child, ignore_errors=True)
