"""Manifest-verified backup and restore of everything the pipeline cannot rebuild from Git: databases, original sources,
the governance ledger and registry, and configuration.

A backup is one directory: ``<label>/...`` per part plus ``BACKUP_MANIFEST.json`` (SHA-256 of every file, the frozen
schema definitions and rule hashes of the code that made it). It is written under a temporary name and renamed, so a
directory without a manifest is never a backup. Restore copies into a new directory only and re-verifies the copy.
Backups hold confidential evidence: keep them outside Git and outside review archives."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import shutil
import uuid
from pathlib import Path

import pyarrow.parquet as pq

from . import __version__, schema_history as sh
from .eligibility import rules as R
from .store import CURRENT_FILE, SNAPSHOT_DIR, TMP_PREFIX

MANIFEST = "BACKUP_MANIFEST.json"
SKIPPED = (".lock",)
PART_TYPES = ("file", "directory")


class BackupError(RuntimeError):
    pass


def _sha(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _files(root: Path) -> list[Path]:
    """Files of a part: interrupted-write leftovers and lock files are not data."""
    if root.is_file():
        return [root]
    return sorted(p for p in root.rglob("*") if p.is_file() and not p.name.endswith(SKIPPED)
                  and not any(x.startswith(TMP_PREFIX) for x in p.relative_to(root).parts))


def _new_directory(target: Path) -> Path:
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise BackupError(f"{target} exists and is not empty: nothing is overwritten")
    target.parent.mkdir(parents=True, exist_ok=True)
    return target.parent / f"{TMP_PREFIX}{uuid.uuid4().hex}"


def _commit(tmp: Path, target: Path) -> Path:
    if target.exists():
        target.rmdir()
    os.replace(tmp, target)
    return target


def create(parts: dict[str, Path], target: Path) -> Path:
    """Back up ``{label: file or directory}`` into the new directory ``target``."""
    target = Path(os.path.realpath(target))
    sources = {label: Path(os.path.realpath(path)) for label, path in parts.items()}
    for label, path in sources.items():
        if not label.isidentifier():
            raise BackupError(f"part label {label!r} must be a plain word")
        if not path.exists():
            raise BackupError(f"part {label!r} does not exist")
        if target == path or path in target.parents or target in path.parents:
            raise BackupError(f"the backup must be separate from part {label!r}")
    pointers = {label: (p / CURRENT_FILE).read_bytes() for label, p in sources.items() if (p / CURRENT_FILE).is_file()}
    tmp = _new_directory(target)
    try:
        hashes, kinds = {}, {}
        for label, path in sorted(sources.items()):
            kinds[label] = "file" if path.is_file() else "directory"
            (tmp / label).mkdir(parents=True)
            for f in _files(path):
                rel = Path(f.name) if path.is_file() else f.relative_to(path)
                out = tmp / label / rel
                out.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, out)
                hashes[f"{label}/{rel.as_posix()}"] = _sha(out)
                if _sha(f) != hashes[f"{label}/{rel.as_posix()}"]:
                    raise BackupError(f"{label}: {rel} changed while it was copied")
        for label, before in pointers.items():
            if (sources[label] / CURRENT_FILE).read_bytes() != before:
                raise BackupError(f"{label}: a new snapshot was published during the backup; run it again")
        (tmp / MANIFEST).write_text(json.dumps({
            "format": 1, "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            "pipeline_version": __version__, "parts": kinds, "files": hashes,
            "schema_definitions": sh.recorded_hashes(),
            "rule_sets": {r: R.rules_sha256(r) for r in R.RULE_SETS}},
            indent=1, sort_keys=True), encoding="utf-8")
        return _commit(tmp, target)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _manifest_problems(manifest: object) -> list[str]:
    """Structure of ``BACKUP_MANIFEST.json`` itself."""
    if not isinstance(manifest, dict) or manifest.get("format") != 1:
        return [f"{MANIFEST}: unknown format"]
    problems = []
    parts = manifest.get("parts")
    if not isinstance(parts, dict) or not parts:
        problems.append(f"{MANIFEST}: 'parts' must name at least one part")
        parts = {}
    for label, kind in parts.items():
        if not label.isidentifier():
            problems.append(f"{MANIFEST}: part label {label!r} is not a plain word")
        if kind not in PART_TYPES:
            problems.append(f"{MANIFEST}: part {label!r} has type {kind!r}, not one of {list(PART_TYPES)}")
    files = manifest.get("files")
    if not isinstance(files, dict) or not all(isinstance(v, str) for v in files.values()):
        problems.append(f"{MANIFEST}: 'files' must map paths to hashes")
        files = {}
    for name in files:
        pieces = name.split("/")
        if len(pieces) < 2 or pieces[0] not in parts or any(p in ("", ".", "..") or "\\" in p or ":" in p
                                                            for p in pieces):
            problems.append(f"{MANIFEST}: {name!r} is not a path inside a declared part")
    for field in ("schema_definitions", "rule_sets"):
        value = manifest.get(field)
        if not isinstance(value, dict):
            problems.append(f"{MANIFEST}: '{field}' must map identifiers to hashes")
    return problems


def _part_problems(backup: Path, manifest: dict) -> list[str]:
    """Every recorded part exists and has its declared type, and there is nothing besides the parts."""
    parts = manifest["parts"]
    problems = [f"content outside the declared parts: {p.name}" for p in sorted(backup.iterdir())
                if p.name != MANIFEST and not (p.name in parts and p.is_dir())]
    for label, kind in sorted(parts.items()):
        root = backup / label
        if not root.is_dir() or root.is_symlink():
            problems.append(f"part {label!r}: its directory is missing")
        elif kind == "file":
            recorded = [n for n in manifest["files"] if n.split("/")[0] == label]
            entries = list(root.iterdir())
            if len(recorded) != 1 or recorded[0].count("/") != 1 or len(entries) != 1 or not entries[0].is_file():
                problems.append(f"part {label!r}: declared as one file, but it is not exactly one file")
    return problems


def _definition_problems(manifest: dict) -> list[str]:
    """Every definition the backup records must be held, unaltered, by the running code. A definition added after the
    backup was made is simply not recorded, and is not required."""
    problems = []
    for schema_id, digest in sorted(manifest["schema_definitions"].items()):
        try:
            held = sh.definition(schema_id).sha256
        except sh.SchemaDefinitionError:
            held = None
        if held != digest:
            problems.append(f"schema {schema_id}: this code holds a different or no definition of it")
    for rule_set, digest in sorted(manifest["rule_sets"].items()):
        if rule_set not in R.RULE_SETS or R.rules_sha256(rule_set) != digest:
            problems.append(f"rule set {rule_set}: this code holds a different or no definition of it")
    return problems


def _snapshot_problems(backup: Path, manifest: dict) -> list[str]:
    """The definitions that the stored snapshots themselves were written with must be recorded and available."""
    problems = []
    for name in sorted(manifest["files"]):
        pieces = name.split("/")
        if len(pieces) < 4 or pieces[-3] != SNAPSHOT_DIR or pieces[-1] != "manifest.json":
            continue
        snapshot, folder = pieces[-2], (backup / name).parent
        try:
            written = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
            schema_id = written["schema_version"]
            recorded = manifest["schema_definitions"].get(schema_id)
            if recorded is None:
                problems.append(f"snapshot {snapshot}: the backup records no definition of its schema {schema_id}")
            elif written.get("schema_definition_sha256", recorded) != recorded:
                problems.append(f"snapshot {snapshot}: written with another definition of schema {schema_id}")
            rule_file = folder / "eligibility_rule_sets.parquet"
            if not rule_file.is_file():
                continue
            for row in pq.read_table(rule_file, columns=["rule_set", "rule_kind", "definition_sha256"]).to_pylist():
                if row["rule_kind"] != "rule_set":
                    continue
                rule_set = row["rule_set"]
                if rule_set not in manifest["rule_sets"]:
                    problems.append(f"snapshot {snapshot}: the backup records no definition of its rule set {rule_set}")
                elif rule_set not in R.RULE_SETS or R.rules_sha256(rule_set) != row["definition_sha256"]:
                    problems.append(f"snapshot {snapshot}: evaluated with a definition of rule set {rule_set} that "
                                    "this code does not hold")
        except Exception as exc:  # noqa: BLE001
            problems.append(f"snapshot {snapshot}: its definitions cannot be read ({type(exc).__name__})")
    return problems


def verify(backup: Path) -> list[str]:
    """Problems of a backup (empty: every part and file is present and unaltered, nothing else is there, and the
    running code holds every scientific definition the backup depends on). The manifest is not signed: these checks
    detect damage and partial edits, not a consistent rewrite."""
    backup = Path(backup)
    try:
        manifest = json.loads((backup / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"no readable {MANIFEST}: {exc}"]
    problems = _manifest_problems(manifest)
    if problems:
        return problems
    hashes = manifest["files"]
    problems = _part_problems(backup, manifest)
    found = {p.relative_to(backup).as_posix() for label in manifest["parts"]
             for p in (backup / label).rglob("*") if p.is_file()}
    problems += [f"missing file: {n}" for n in sorted(set(hashes) - found)]
    problems += [f"file not in the manifest: {n}" for n in sorted(found - set(hashes))]
    altered = [n for n in sorted(set(hashes) & found) if _sha(backup / n) != hashes[n]]
    problems += [f"altered file: {n}" for n in altered]
    problems += _definition_problems(manifest)
    if not altered:
        problems += _snapshot_problems(backup, {**manifest, "files": {n: h for n, h in hashes.items() if n in found}})
    return problems

def restore(backup: Path, destination: Path) -> dict[str, Path]:
    """Copy a verified backup into the new directory ``destination``; returns ``{label: restored path}``."""
    backup, destination = Path(os.path.realpath(backup)), Path(os.path.realpath(destination))
    if destination == backup or backup in destination.parents or destination in backup.parents:
        raise BackupError("a restore destination must be separate from the backup")
    problems = verify(backup)
    if problems:
        raise BackupError("the backup does not verify (restore it with the pipeline version that made it if a "
                          "definition is not held by this one):\n  " + "\n  ".join(problems[:20]))
    manifest = json.loads((backup / MANIFEST).read_text(encoding="utf-8"))
    tmp = _new_directory(destination)
    try:
        for name, digest in manifest["files"].items():
            out = tmp / name
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(backup / name, out)
            if _sha(out) != digest:
                raise BackupError(f"the restored copy of {name} differs")
        for label in manifest["parts"]:
            (tmp / label).mkdir(parents=True, exist_ok=True)
        _commit(tmp, destination)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {label: (destination / label if kind == "directory" else next((destination / label).iterdir()))
            for label, kind in manifest["parts"].items()}
