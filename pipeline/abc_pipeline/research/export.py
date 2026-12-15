"""Export of a validated dataset bound to its evidence and configuration, and the later check of such an export.

``metadata.json`` carries the scientific identity of the export (snapshot, schema and rule identities, specification,
evidence fingerprint, governance state, approval, grain, units, counts) and, in ``integrity``, the hashes of the
exclusion report and of that identity. Everything but the generation time is covered by the hashes; the generation
time and the pipeline version are information and take no part in comparing one dataset with another.

The hashes detect an export that was damaged or partly edited. They are not signatures: someone who rewrites a whole
export consistently is only caught by reproducing it from the database."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from ..eligibility import rules as R
from ..governance import GovernanceStore
from .database import (ResearchError, ValidatedDataset, arrow, content_sha256, reproduce, validated)
from .specs import AnalysisSpec

DATA, EXCLUDED, META = "dataset.parquet", "excluded.json", "metadata.json"
INTEGRITY_FORMAT = 2
GENERATED = "generated_at_utc"                                        # not covered by any hash
INFORMATIONAL = (GENERATED, "pipeline_version", "integrity")          # not part of comparing two datasets
MODE_FIELDS = ("mode", "operational_status", "non_operational_reasons")   # differ between access modes by design


def _sha(value: Any) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def metadata_sha256(meta: dict[str, Any]) -> str:
    return _sha({k: v for k, v in meta.items() if k not in (GENERATED, "integrity")})


def differences(a: dict[str, Any], b: dict[str, Any], ignore: tuple[str, ...] = ()) -> list[str]:
    """Scientific identity fields in which two export metadata documents differ."""
    keys = (set(a) | set(b)) - set(INFORMATIONAL) - set(ignore)
    return sorted(k for k in keys if a.get(k) != b.get(k))


def write(ds: ValidatedDataset, directory: Path) -> Path:
    target, database = Path(os.path.realpath(directory)), Path(os.path.realpath(ds.database))
    if target == database or database in target.parents:
        raise ResearchError("an export is never written into the database directory")
    if target.exists() and any(target.iterdir()):
        raise ResearchError(f"{target} is not empty: an export never overwrites")
    meta = json.loads(json.dumps(ds.metadata))                     # exactly what will be read back
    excluded = json.loads(json.dumps(ds.excluded))
    meta["integrity"] = {"format": INTEGRITY_FORMAT, "excluded_sha256": _sha(excluded),
                         "metadata_sha256": metadata_sha256(meta)}
    tmp = target.parent / f".tmp-{uuid.uuid4().hex}"
    tmp.mkdir(parents=True)
    try:
        pq.write_table(arrow(ds.columns, ds.rows), tmp / DATA, compression="zstd")
        (tmp / EXCLUDED).write_text(json.dumps(excluded, indent=1, sort_keys=True), encoding="utf-8")
        (tmp / META).write_text(json.dumps(meta, indent=1, sort_keys=True), encoding="utf-8")
        if target.exists():
            target.rmdir()
        os.replace(tmp, target)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return target


def _spec_of(meta: dict[str, Any]) -> AnalysisSpec:
    return AnalysisSpec(**{k: tuple(v) if isinstance(v, list) else v for k, v in meta["spec"].items()})


def _data_problem(directory: Path, meta: dict[str, Any]) -> str | None:
    try:
        table = pq.read_table(directory / DATA)
        if table.column_names != meta["columns"]:
            return "its columns differ from the recorded ones"
        rows = table.to_pylist()
        if len(rows) != meta["n_included"] or content_sha256(meta["columns"], rows) != meta["dataset_sha256"]:
            return "its rows differ from the recorded content identity"
    except Exception as exc:  # noqa: BLE001
        return f"it cannot be read ({type(exc).__name__}: {exc})"
    return None


def _excluded_problem(directory: Path, meta: dict[str, Any]) -> tuple[list[Any], str | None]:
    try:
        excluded = json.loads((directory / EXCLUDED).read_text(encoding="utf-8"))
        if _sha(excluded) != meta["integrity"]["excluded_sha256"]:
            return excluded, "its observations or reasons differ from the recorded ones"
    except Exception as exc:  # noqa: BLE001
        return [], f"it cannot be verified ({type(exc).__name__}: {exc})"
    return excluded, None


def _metadata_problem(meta: dict[str, Any]) -> str | None:
    try:
        integrity = meta.get("integrity")
        if not isinstance(integrity, dict) or integrity.get("format") != INTEGRITY_FORMAT:
            return "it records no hash of the exclusions and metadata (an export made before this check existed)"
        if integrity.get("metadata_sha256") != metadata_sha256(meta):
            return "it differs from its recorded hash"
        if meta["spec_sha256"] != _spec_of(meta).sha256:
            return "the specification does not have the recorded specification hash"
        if meta["rules_sha256"] != R.rules_sha256(meta["rule_set"]):
            return f"the recorded rules hash is not that of rule set {meta['rule_set']} in this code"
    except Exception as exc:  # noqa: BLE001
        return f"it cannot be verified ({type(exc).__name__}: {exc})"
    return None


def check_export(directory: Path | str, database: Path | str, *,
                 governance: GovernanceStore | None = None) -> dict[str, Any]:
    """Five separate questions about an export.

    ``data_intact``, ``exclusions_intact``, ``metadata_intact`` (and their conjunction ``content_intact``);
    ``reproducible``: the database still produces the same rows, exclusions and scientific metadata for its snapshot;
    ``current_status``: ``current`` (validated access TODAY yields this export in every identity field),
    ``same_values_new_context`` (same rows and exclusions, different evidence or qualification context),
    ``superseded`` or ``not_established``."""
    directory = Path(directory)
    out = {"data_intact": False, "exclusions_intact": False, "metadata_intact": False, "content_intact": False,
           "reproducible": False, "current_status": "not_established", "reason": ""}
    try:
        meta = json.loads((directory / META).read_text(encoding="utf-8"))
        if not isinstance(meta, dict):
            raise ValueError("not an object")
    except Exception as exc:  # noqa: BLE001
        out["reason"] = f"metadata.json cannot be read ({type(exc).__name__}: {exc})"
        return out
    data = _data_problem(directory, meta)
    excluded, exclusions = _excluded_problem(directory, meta)
    metadata = _metadata_problem(meta)
    out.update(data_intact=data is None, exclusions_intact=exclusions is None, metadata_intact=metadata is None)
    out["content_intact"] = data is None and exclusions is None and metadata is None
    if not out["content_intact"]:
        out["reason"] = "; ".join(f"{name}: {problem}" for name, problem in
                                  ((DATA, data), (EXCLUDED, exclusions), (META, metadata)) if problem)
        return out

    spec = _spec_of(meta)
    try:
        again = reproduce(database, spec, meta["snapshot_id"])
    except ResearchError as exc:
        out["reason"] = f"{type(exc).__name__}: {exc}"
        return out
    changed = differences(meta, json.loads(json.dumps(again.metadata)), MODE_FIELDS)
    if _sha(json.loads(json.dumps(again.excluded))) != _sha(excluded):
        changed.append("excluded observations")
    out["reproducible"] = not changed
    notes = [f"historical reproduction differs in: {', '.join(changed)}"] if changed else []

    try:
        now = validated(database, replace(spec), governance=governance)
    except ResearchError as exc:
        out["reason"] = "; ".join(notes + [f"{type(exc).__name__}: {exc}"])
        return out
    current = json.loads(json.dumps(now.metadata))
    moved = differences(meta, current)
    same_values = current["dataset_sha256"] == meta["dataset_sha256"] and \
        _sha(json.loads(json.dumps(now.excluded))) == _sha(excluded)
    if not same_values:
        out["current_status"] = "superseded"
        notes.append("validated access now serves a different dataset")
    elif moved:
        out["current_status"] = "same_values_new_context"
        notes.append(f"the same included and excluded observations, but a different context: {', '.join(moved)}")
    else:
        out["current_status"] = "current"
    out["reason"] = "; ".join(notes)
    return out
