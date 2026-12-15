"""Command line interface.

    python -m abc_pipeline ingest  [--raw-dir DIR] [--output-dir DIR] [options]
    python -m abc_pipeline ingest  --dev-dir DIR [--dry-run] [--reprocess SELECTOR ...]   (M5 development ingestion)
    python -m abc_pipeline status  --dev-dir DIR
    python -m abc_pipeline inspect [--table NAME] [--limit N]
    python -m abc_pipeline schema  [--markdown]
    python -m abc_pipeline migrate --database DIR --kind rehearsal|production [--confirm TEXT]        (M7)
    python -m abc_pipeline backup  create|verify|restore ...                                          (M7)
    python -m abc_pipeline accept  --database DIR --manifest FILE                                      (M7)

``ingest``, ``status``, ``verify`` and ``assess`` work on a development database (``--dev-dir``) or on the governed
database (``--database`` / ``database_dir``); without either, ``ingest`` and ``verify`` use the schema-3 database.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path
from typing import Sequence

from . import devstore
from .config import ConfigError, load_config
from .fsretry import PublicationError
from .ingest import IngestError, run_ingest
from .schemas import TABLES, schema_markdown
from .syncplan import Selection, SelectionError


def _add_common(p: argparse.ArgumentParser) -> None:
    p.add_argument("--config", help="TOML config file (default: pipeline/pipeline.toml if present)")
    p.add_argument("--raw-dir", help="Raw data directory (env ABC_PIPELINE_RAW_DIR)")
    p.add_argument("--output-dir", help="Output directory (env ABC_PIPELINE_OUTPUT_DIR)")
    p.add_argument("--log-level", help="DEBUG, INFO, WARNING or ERROR")
    p.add_argument("--dev-dir", help="Isolated DEVELOPMENT database directory (env ABC_PIPELINE_DEV_DIR)")
    p.add_argument("--database", dest="database_dir",
                   help="Governed database directory (env ABC_PIPELINE_DATABASE_DIR)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="abc_pipeline", description="ABC seismology ingestion pipeline")
    sub = parser.add_subparsers(dest="command", required=True)

    ing = sub.add_parser("ingest", help="Scan the raw directory and update the dataset")
    _add_common(ing)
    ing.add_argument("--register-dir",
                     help="Historical multi-event sources (vibration registers and documents belonging to no event "
                          "folder), read-only; development ingestion only (env ABC_PIPELINE_REGISTER_DIR)")
    ing.add_argument("--require-ready", dest="require_ready_marker", action="store_true", default=None,
                     help="Only ingest event folders that contain the READY marker")
    ing.add_argument("--profile", choices=["local", "shared_onedrive"],
                     help="Initial defaults: local (5 s settle, READY not required) or shared_onedrive "
                        "(30 s settle, READY required); explicit options override (env ABC_PIPELINE_PROFILE)")
    ing.add_argument("--ready-marker", dest="ready_marker_name", help="Marker file name (default READY.txt)")
    ing.add_argument("--settle-seconds", type=float,
                     help="Defer files modified more recently than this (default 5)")
    ing.add_argument("--allow-empty-root", action="store_true", default=None,
                     help="Do not abort when the raw directory is empty but data were processed before")
    ing.add_argument("--dry-run", action="store_true",
                     help="Preview what an ingestion would do (changes, extractions, reprocessing). Writes NOTHING")
    ing.add_argument("--reprocess", action="append", metavar="SELECTOR", default=[],
                     help="Controlled reprocessing of stored extractions (needs --dev-dir). SELECTOR: source:<sha256 "
                          "prefix, >= 8 hex>, doc-type:<document type>, or all. Repeatable. Stale extractions "
                          "(changed extractor, dependency or convention) are reprocessed automatically")

    st = sub.add_parser("status", help="Ingestion state of a development database (read-only; no raw scan)")
    _add_common(st)

    ins = sub.add_parser("inspect", help="Show published tables: dimensions, columns, sample rows")
    _add_common(ins)
    ins.add_argument("--table", choices=sorted(TABLES), help="Only this table")
    ins.add_argument("--limit", type=int, default=5, help="Sample rows per table")

    ver = sub.add_parser("verify", help="Validate CURRENT.json and snapshots (exit 0 = intact)")
    _add_common(ver)
    ver.add_argument("--all-snapshots", action="store_true",
                     help="Also validate every historical snapshot directory (read-only)")
    ver.add_argument("--structure-only", action="store_true", help="Skip content-hash recomputation")

    gov = sub.add_parser("governance", help="Read-only governance checks (M4B development; never writes)")
    _add_common(gov)
    gov.add_argument("action", choices=["status", "verify-backup"])
    gov.add_argument("--bundle", help="Bundle directory for verify-backup")

    ass = sub.add_parser("assess", help="Write the population assessment of a development snapshot (read-only on "
                                        "the database). The output describes real evidence: keep it out of Git")
    _add_common(ass)
    ass.add_argument("--out", required=True, help="Directory for population_assessment.json and .md, and their "
                                                  "counts-only *_aggregate companions")

    mig = sub.add_parser("migrate", help="Create a governed database of the proposed production schema beside the schema-3 one "
                                         "(--output-dir is read, never written)")
    _add_common(mig)
    mig.add_argument("--kind", required=True, choices=["rehearsal", "production"])
    mig.add_argument("--confirm", default="", help="Required for --kind production; see docs/M7_MIGRATION_PLAN.md")

    bak = sub.add_parser("backup", help="Manifest-verified backup and restore of databases, sources, governance")
    bak.add_argument("action", choices=["create", "verify", "restore"])
    bak.add_argument("--part", action="append", default=[], metavar="LABEL=PATH", help="create: what to back up")
    bak.add_argument("--path", help="verify / restore: the backup directory")
    bak.add_argument("--out", help="create / restore: a new directory")

    acc = sub.add_parser("accept", help="Compare a database with an expected-results manifest (read-only)")
    _add_common(acc)
    acc.add_argument("--manifest", required=True)

    sch = sub.add_parser("schema", help="Print the schema reference (Markdown)")
    sch.add_argument("--markdown", action="store_true", help=argparse.SUPPRESS)
    return parser


def _cfg(args: argparse.Namespace):
    keys = ("profile", "raw_dir", "output_dir", "require_ready_marker", "ready_marker_name",
            "settle_seconds", "allow_empty_root", "log_level", "dev_dir", "register_dir", "database_dir")
    cli = {k: getattr(args, k, None) for k in keys}
    return load_config(cli, config_file=args.config)


def _operational_cfg(args: argparse.Namespace):
    """The configuration with the database to work on in ``dev_dir``: an explicit --dev-dir, else the governed
    database. A governed database is never created by naming it."""
    if getattr(args, "dev_dir", None) and getattr(args, "database_dir", None):
        raise ConfigError("give --dev-dir or --database, not both")
    cfg = _cfg(args)
    if cfg.database_dir is None or getattr(args, "dev_dir", None) or (cfg.dev_dir and not args.database_dir):
        return cfg
    if devstore.database_kind(cfg.database_dir) not in devstore.GOVERNED_KINDS:
        raise IngestError(f"{cfg.database_dir} is not a governed database: create it with `migrate`")
    return replace(cfg, dev_dir=cfg.database_dir)


def _selection(specs: list[str]) -> Selection:
    sources, types, everything = [], [], False
    for spec in specs:
        kind, _, value = spec.partition(":")
        if spec == "all":
            everything = True
        elif kind == "source" and value:
            sources.append(value)
        elif kind == "doc-type" and value:
            types.append(value)
        else:
            raise SelectionError(f"--reprocess {spec!r}: use source:<sha256 prefix>, doc-type:<document type> or all")
    return Selection(tuple(sources), tuple(types), everything)


def _cmd_ingest(args: argparse.Namespace) -> int:
    from . import devingest

    cfg = _operational_cfg(args)
    selection = _selection(args.reprocess)
    if selection.active and cfg.dev_dir is None:
        raise IngestError("--reprocess needs a development database: give --dev-dir (or set dev_dir / "
                          "ABC_PIPELINE_DEV_DIR). Production reprocessing is not available in M5.")
    if args.register_dir and cfg.dev_dir is None:
        raise IngestError("--register-dir is read by development ingestion only: give --dev-dir (or set dev_dir / "
                          "ABC_PIPELINE_DEV_DIR). Production ingestion does not read historical registers.")
    if cfg.dev_dir is not None or args.dry_run:
        if cfg.dev_dir is not None:
            rep = devingest.run(cfg, dev_dir=cfg.dev_dir, dry_run=args.dry_run, selection=selection)
        else:
            rep = devingest.plan_preview(cfg, cfg.output_dir, selection)
        for line in rep.lines():
            print(line)
        return 0
    summary = run_ingest(cfg)
    s = summary.stats
    print(f"run_id            : {summary.run_id}")
    print(f"snapshot          : {summary.snapshot_id} ({'published' if summary.changed else 'unchanged - nothing published'})")
    print(f"events            : {s['events_total']} (new {s['events_new']}, awaiting READY {s['events_awaiting_ready']}, missing {s['events_missing']})")
    print(f"files registered  : {s['files_seen_ok']} seen, {s['sources_new']} new sources, {s['paths_new']} new paths")
    print(f"files deferred    : {s['deferred_files']}   ignored: {s['ignored_files']}")
    print(f"open failures     : {s['failures_open']}   open flags: {s['flags_open']}")
    for event_id, path, code in s["deferred_detail"]:
        print(f"  deferred [{code}] {path}")
    return 0


def _cmd_assess(args: argparse.Namespace) -> int:
    from . import assessment

    cfg = _operational_cfg(args)
    if cfg.dev_dir is None:
        raise IngestError("assess needs a development database: give --dev-dir (or set dev_dir / ABC_PIPELINE_DEV_DIR)")
    out, dev = Path(args.out).resolve(), Path(cfg.dev_dir).resolve()
    if out == dev or dev in out.parents:
        raise IngestError("--out must be outside the development database")
    info = devstore.inspect(cfg.dev_dir)
    from .governance import GovernanceStore
    governance = GovernanceStore(cfg.decisions_dir, cfg.governance_dir, witness_dirs=cfg.governance_witness_dirs)
    result = assessment.assess(info["tables"], {"snapshot_id": info["snapshot_id"],
                                                "schema_version": info["manifest"]["schema_version"]},
                               operational=assessment.research_access(cfg.dev_dir, governance))
    out.mkdir(parents=True, exist_ok=True)
    for name, text in (("population_assessment.json", json.dumps(result, indent=1, sort_keys=True, ensure_ascii=False)),
                       ("population_assessment.md", assessment.markdown(result)),
                       ("population_assessment_aggregate.json",
                        json.dumps(assessment.aggregate(result), indent=1, sort_keys=True, ensure_ascii=False)),
                       ("population_assessment_aggregate.md", assessment.markdown_aggregate(result))):
        (out / name).write_text(text, encoding="utf-8")
        print(out / name)
    return 0


def _cmd_inspect(args: argparse.Namespace) -> int:
    from .query import connect

    cfg = _cfg(args)
    con = connect(cfg.output_dir)
    names = [args.table] if args.table else list(TABLES)
    for name in names:
        n = con.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0]
        cols = con.execute(f'DESCRIBE "{name}"').fetchall()
        print(f"\n=== {name}: {n} rows x {len(cols)} columns (populated from milestone {TABLES[name].milestone})")
        schema = TABLES[name]
        print("  columns: " + ", ".join(f"{c[0]}:{c[1]}" for c in cols[:12]) + (" ..." if len(cols) > 12 else ""))
        if n:
            cur = con.execute(f'SELECT * FROM "{name}" LIMIT {int(args.limit)}')
            names_ = [d[0] for d in cur.description]
            for row in cur.fetchall():
                shown = {k: v for k, v in zip(names_, row) if v is not None}
                print("  " + repr(shown))
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    from . import devingest

    cfg = _operational_cfg(args)
    if cfg.dev_dir is None:
        raise IngestError("status needs a development database: give --dev-dir (or set dev_dir / ABC_PIPELINE_DEV_DIR)")
    for line in devingest.status(cfg.dev_dir):
        print(line)
    return 0


def _cmd_verify_dev(args: argparse.Namespace, dev_dir: Path) -> int:
    from . import devingest

    ok, lines = devingest.verify(dev_dir, deep=not args.structure_only, all_snapshots=args.all_snapshots)
    for line in lines:
        print(line)
    return 0 if ok else 3


def _cmd_verify(args: argparse.Namespace) -> int:
    from .filechecks import FileChecks, snapshot_references
    from .store import SNAPSHOT_DIR, SnapshotIntegrityError, TMP_PREFIX, snapshot_path, validate_current, validate_snapshot

    cfg = _operational_cfg(args)
    if cfg.dev_dir is not None:
        return _cmd_verify_dev(args, cfg.dev_dir)
    out = cfg.output_dir
    deep = not args.structure_only
    failed = False
    info = validate_current(out, deep=deep)  # raises (exit 3) when the current snapshot is damaged
    if info is None:
        print(f"No database initialised in {out}")
        return 0
    print(f"CURRENT {info['snapshot_id']}: OK (schema {info['schema_version']}, {len(info['tables'])} tables, "
          f"{'content hashes verified' if deep else 'structure only'})")
    checks = FileChecks(out)

    def references(snapshot_id: str) -> None:
        nonlocal failed
        ok, text = (snapshot_references(snapshot_path(out, snapshot_id), checks) if deep
                    else (True, "referenced files: not checked (structure only)"))
        failed = failed or not ok
        print(f"  {text}")

    references(info["snapshot_id"])
    if args.all_snapshots:
        for d in sorted((out / SNAPSHOT_DIR).iterdir()):
            if d.is_dir() and not d.name.startswith(TMP_PREFIX) and d.name != info["snapshot_id"]:
                try:
                    r = validate_snapshot(snapshot_path(out, d.name), d.name, deep=deep)
                    note = f"; retired columns (older schema): {r['retired_columns']}" if r["retired_columns"] else ""
                    if r["unenforced_constraints"]:
                        note += (f"; frozen definition {r['definition_provenance']} - primary/foreign keys and value "
                                 "constraints unknown, not enforced")
                    print(f"snapshot {d.name}: tables OK (schema {r['schema_version']}, {len(r['tables'])} tables{note})")
                    references(d.name)
                except SnapshotIntegrityError as exc:
                    failed = True
                    print(f"snapshot {d.name}: FAILED\n  - " + "\n  - ".join(exc.problems))
    return 3 if failed else 0


def _cmd_governance(args: argparse.Namespace) -> int:
    """Read-only: report the governance state or verify a backup bundle. Writing operations (initialise, append,
    recover, backup, restore) are Python APIs only in M4B and are exercised with synthetic data."""
    from .governance import GovernanceStore
    from .governance.backup import verify_bundle

    if args.action == "verify-backup":
        if not args.bundle:
            print("--bundle is required", file=sys.stderr)
            return 2
        rep = verify_bundle(Path(args.bundle))
        print(f"bundle {rep.path.name}: {'OK' if rep.ok else 'FAILED'}")
        for p in rep.problems + rep.warnings:
            print(f"  - {p}")
        return 0 if rep.ok else 3
    cfg = _cfg(args)
    status = GovernanceStore(cfg.decisions_dir, cfg.governance_dir, witness_dirs=cfg.governance_witness_dirs).status()
    print(f"governance: {status['state']} ({cfg.decisions_dir} | {cfg.governance_dir})")
    for key in ("problems", "warnings", "disclosures"):
        for item in status.get(key) or []:
            print(f"  {key[:-1]}: {item}")
    return 0 if status["state"] in ("initialized", "uninitialized") else 3


def _cmd_migrate(args: argparse.Namespace) -> int:
    from .governance import GovernanceStore
    from .migration import MigrationError, migrate_database

    cfg = _cfg(args)
    if cfg.database_dir is None:
        raise IngestError("migrate needs the destination: --database DIR")
    governance = GovernanceStore(cfg.decisions_dir, cfg.governance_dir, witness_dirs=cfg.governance_witness_dirs)
    try:
        record = migrate_database(cfg.output_dir, cfg.database_dir, governance, args.kind, confirm=args.confirm,
                                  input_dirs=(cfg.raw_dir, cfg.register_dir))
    except MigrationError as exc:
        raise IngestError(str(exc)) from exc
    print(f"migrated          : {record['migration']} ({record['kind']})")
    print(f"source snapshot   : {record['source_snapshot_id']} (unchanged)")
    print(f"target snapshot   : {record['target_snapshot_id']}")
    print(f"preserved tables  : {record['preserved_tables']}; files copied: {record['files_copied']}")
    return 0


def _cmd_backup(args: argparse.Namespace) -> int:
    from . import dbbackup

    if args.action == "create":
        parts = dict(p.split("=", 1) for p in args.part if "=" in p)
        if not args.out or not parts or len(parts) != len(args.part):
            raise ConfigError("backup create needs --out DIR and --part LABEL=PATH (labels distinct)")
        print(dbbackup.create({k: Path(v) for k, v in parts.items()}, Path(args.out)))
        return 0
    if not args.path or (args.action == "restore" and not args.out):
        raise ConfigError("backup verify needs --path DIR; restore needs --path DIR and --out DIR")
    if args.action == "verify":
        problems = dbbackup.verify(Path(args.path))
        for line in problems or ["backup verified"]:
            print(line)
        return 3 if problems else 0
    for label, path in dbbackup.restore(Path(args.path), Path(args.out)).items():
        print(f"{label}: {path}")
    return 0


def _cmd_accept(args: argparse.Namespace) -> int:
    from . import acceptance
    from .governance import GovernanceStore

    cfg = _operational_cfg(args)
    if cfg.dev_dir is None:
        raise IngestError("accept needs a database: --database DIR or --dev-dir DIR")
    governance = GovernanceStore(cfg.decisions_dir, cfg.governance_dir, witness_dirs=cfg.governance_witness_dirs)
    try:
        report = acceptance.run(Path(args.manifest), cfg.dev_dir, governance=governance)
    except acceptance.ManifestError as exc:
        raise ConfigError(str(exc)) from exc
    print(json.dumps(report, indent=1))
    return 0 if report["failed"] == 0 else 3


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    for stream in (sys.stdout, sys.stderr):  # accented file names must not crash the console
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        if args.command == "ingest":
            return _cmd_ingest(args)
        if args.command == "assess":
            return _cmd_assess(args)
        if args.command == "inspect":
            return _cmd_inspect(args)
        if args.command == "verify":
            return _cmd_verify(args)
        if args.command == "status":
            return _cmd_status(args)
        if args.command == "governance":
            return _cmd_governance(args)
        if args.command == "migrate":
            return _cmd_migrate(args)
        if args.command == "backup":
            return _cmd_backup(args)
        if args.command == "accept":
            return _cmd_accept(args)
        sys.stdout.write(schema_markdown())
        return 0
    except (ConfigError, SelectionError) as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2
    except (IngestError, RuntimeError, FileNotFoundError, PublicationError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 3
