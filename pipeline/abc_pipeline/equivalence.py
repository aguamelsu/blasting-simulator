"""Scientific equivalence of two datasets (M5) and row-level change summaries.

Two ingestion histories that end in the same available documents must give the same CURRENT scientific content. The
comparison therefore removes only what is legitimately history-dependent and keeps everything else.

Equivalence criteria (``scientific_view``)
* Compared: every table of the dataset (source identities and provenance, measurement assertions, canonical values,
  waveform registry and content fingerprints, deployments, reconciliation, M4C comparison tables, M4D recording and
  deployment identity tables, M4E eligibility tables, and the governance tables built from the same ledger).
* Ignored (administrative, differ by design): columns that record WHICH run first saw a row (``*_run_id``), when
  (``first_seen_utc``) and under which name (``first_file_name``, documented as "file name when first seen"); the operational table ``ingestion_failures`` (transient discovery diagnostics, not evidence).
* Review flags that were raised while documents arrived one at a time and later cleared by the pipeline itself
  (``status == "auto_cleared"``, e.g. "deployment without waveform" before the waveform arrived) are history of a
  condition that no longer exists; a rebuild never raised them. Open flags are compared.
* Row order is irrelevant. Values are compared exactly (no tolerance): the derivation is deterministic.
* Not forced to be identical: run identifiers, snapshot identifiers (they hash the administrative columns), run logs,
  extraction cache entries and the history rows (superseded / missing paths, resolved failures) that only an incremental
  history has.

``present_evidence_view`` is the weaker comparison used when an incremental history MODIFIED or REMOVED a document:
evidence of earlier content is preserved there by design (nothing is deleted), which a rebuild from the final documents
never saw. The view keeps only rows whose source content is currently present, and is meant for SOURCE-LEVEL tables
(registry, paths, assertions, measurements; the waveform registry attributes a content to the first source carrying it, so
it is compared by content fingerprint instead). Event-level aggregates (``deployments`` and everything derived
from them) still combine the retained earlier content of the same event, so after a modification they legitimately differ
from a rebuild; they are not claimed to be equivalent in that case.
"""

from __future__ import annotations

import json
from collections import Counter
from typing import Any, Iterable

from .schemas import TABLES

OPERATIONAL_TABLES = frozenset({"ingestion_failures"})
ADMIN_COLUMNS = frozenset({"first_seen_utc", "first_file_name"})
SOURCE_COLUMNS = ("source_id", "reported_source_id")


def _is_admin(column: str) -> bool:
    return column.endswith("_run_id") or column in ADMIN_COLUMNS


def _history_only(table: str, row: dict[str, Any]) -> bool:
    return table == "review_flags" and row.get("status") == "auto_cleared"


def _canon(row: dict[str, Any]) -> str:
    return json.dumps({k: v for k, v in sorted(row.items()) if not _is_admin(k)}, sort_keys=True, default=str,
                      ensure_ascii=False)


def scientific_view(tables: dict[str, list[dict[str, Any]]], names: Iterable[str] | None = None
                    ) -> dict[str, list[str]]:
    """{table: sorted canonical row strings without administrative columns}."""
    return {n: sorted(_canon(r) for r in rows if not _history_only(n, r)) for n, rows in tables.items()
            if n not in OPERATIONAL_TABLES and (names is None or n in set(names))}


def present_sources(tables: dict[str, list[dict[str, Any]]]) -> set[str]:
    return {p["source_id"] for p in tables.get("source_paths", []) if p["path_status"] == "present"}


def present_evidence_view(tables: dict[str, list[dict[str, Any]]], names: Iterable[str]) -> dict[str, list[str]]:
    keep = present_sources(tables)
    out: dict[str, list[str]] = {}
    for n in names:
        rows = tables.get(n, [])
        if n == "source_paths":
            rows = [r for r in rows if r["path_status"] == "present"]
        else:
            col = next((c for c in SOURCE_COLUMNS if rows and c in rows[0]), None)
            if col:
                rows = [r for r in rows if r[col] in keep]
        out[n] = sorted(_canon(r) for r in rows)
    return out


def differences(a: dict[str, list[str]], b: dict[str, list[str]]) -> dict[str, tuple[int, int]]:
    """{table: (rows only in a, rows only in b)} for every table that differs (empty = equivalent)."""
    out: dict[str, tuple[int, int]] = {}
    for n in sorted(set(a) | set(b)):
        ca, cb = Counter(a.get(n, [])), Counter(b.get(n, []))
        if ca != cb:
            out[n] = (sum((ca - cb).values()), sum((cb - ca).values()))
    return out


def table_changes(old: dict[str, list[dict[str, Any]]] | None, new: dict[str, list[dict[str, Any]]],
                  names: Iterable[str]) -> dict[str, dict[str, int]]:
    """Row-level change summary per table (by primary key; administrative columns ignored)."""
    out: dict[str, dict[str, int]] = {}
    for n in names:
        pk = TABLES[n].primary_key if n in TABLES else None
        new_rows = new.get(n, [])
        old_rows = (old or {}).get(n, [])
        if pk:
            key = lambda r, pk=pk: tuple(str(r.get(c)) for c in pk)       # noqa: E731
            o = {key(r): _canon(r) for r in old_rows}
            m = {key(r): _canon(r) for r in new_rows}
            added, removed = len(m.keys() - o.keys()), len(o.keys() - m.keys())
            changed = sum(1 for k in m.keys() & o.keys() if m[k] != o[k])
        else:
            o_s, m_s = {_canon(r) for r in old_rows}, {_canon(r) for r in new_rows}
            added, removed, changed = len(m_s - o_s), len(o_s - m_s), 0
        if added or removed or changed:
            out[n] = {"added": added, "removed": removed, "changed": changed}
    return out
