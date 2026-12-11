"""Measure incremental ingestion on a SYNTHETIC population (invented documents, isolated temporary directories).

    python examples/measure_ingestion.py [--events 20] [--json out.json]

Stages: initial ingestion, unchanged re-run, one added source, controlled reprocessing of everything, a dry run. For each:
wall time, per-stage seconds reported by the pipeline (discovery, planning, extraction, derivation, validation,
publication) and the extractions avoided. The M4C / M4D / M4E derivations are timed separately on the published tables.
No target is assumed; the numbers describe this computer only. Governance is an isolated synthetic store."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent / "tests")]

from abc_pipeline import devingest, devstore                       # noqa: E402
from abc_pipeline.eligibility import evaluate as m4e               # noqa: E402
from abc_pipeline.identity import recordings as m4d                # noqa: E402
from abc_pipeline.measurement import compare as m4c                # noqa: E402
from abc_pipeline.syncplan import Selection                        # noqa: E402
from governance_fixtures import Clock, new_store                   # noqa: E402
from m5_fixtures import Env, nomis_pdf                             # noqa: E402
from synthetic import Recording                                    # noqa: E402


def populate(env: Env, first: int, count: int) -> None:
    for i in range(first, first + count):
        scale = 1.0 + i / 1000
        rec = Recording(serial=f"MEAS{i:04d}", stem=f"MEAS{i:04d}_20260101120000",
                        peaks={"Tran": (80, 0.0801 * scale), "Vert": (90, 0.0642 * scale), "Long": (70, -0.0583 * scale)})
        env.put(f"EV{i:04d}/report.pdf", rec.pdf())
        env.put(f"EV{i:04d}/full.csv", rec.csv_full())
        env.put(f"EV{i:04d}/copy/stripped.csv", rec.csv_stripped())
        env.put(f"EV{i:04d}/nomis.pdf", nomis_pdf(ppv=f"0.0{i % 90 + 10} in/s N/A 0.0{(i * 7) % 90 + 10} in/s", event_no=i))


def stage(env: Env, label: str, **kw) -> dict:
    t0 = time.perf_counter()
    rep = env.ingest(**kw)
    wall = time.perf_counter() - t0
    e = rep.execution
    return {"stage": label, "wall_s": round(wall, 3), "occurrences": rep.occurrences_discovered,
            "distinct_contents": rep.distinct_contents, "extracted": e.get("extracted_new", 0),
            "extractions_avoided": e.get("from_cache", 0), "reprocessed": e.get("reprocessed", 0),
            "waveforms_written": rep.waveforms.get("written", 0), "waveforms_reused": rep.waveforms.get("reused", 0),
            "publication": rep.publication.get("outcome"), "stage_seconds": {k: round(v, 3) for k, v in rep.timings.items()}}


def derivations(env: Env) -> dict:
    t = env.state()
    base = {n: t[n] for n in devingest._base_input_names() if n in t}
    out = {}
    t0 = time.perf_counter()
    c = m4c.build(base)
    out["m4c_measurement_comparison_s"] = round(time.perf_counter() - t0, 3)
    base.update(c)
    t0 = time.perf_counter()
    base.update(m4d.evidence(base, base["measurement_characteristics"]))
    out["m4d_identity_evidence_s"] = round(time.perf_counter() - t0, 3)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--events", type=int, default=20, help="synthetic events (each: 4 documents)")
    ap.add_argument("--json", help="also write the results here")
    args = ap.parse_args()
    root = Path(tempfile.mkdtemp(prefix="abc-m5-measure-"))
    try:
        (root / "raw").mkdir()
        (root / "work").mkdir()
        env = Env(root / "work", root / "raw", gov=new_store(root, Clock()))
        populate(env, 0, args.events)
        results = [stage(env, "initial", dry_run=True) | {"stage": "dry run (nothing written)"},
                   stage(env, "initial ingestion"),
                   stage(env, "unchanged re-run"),
                   (populate(env, args.events, 1), stage(env, "one new event (4 sources)"))[1],
                   stage(env, "controlled reprocessing of everything", reprocess=Selection(everything=True))]
        derive = derivations(env)
        info = devstore.inspect(env.dev)
        n_rows = {n: len(r) for n, r in info["tables"].items() if n in ("source_registry", "deployment_measurements",
                                                                         "eligibility_results", "field_assertions")}
        report = {"events": args.events + 1, "rows": n_rows, "stages": results, "derivations_on_published_tables": derive}
        for r in results:
            print(f"{r['stage']:<42} wall {r['wall_s']:>7.2f}s  extracted {r['extracted']:>4}  avoided {r['extractions_avoided']:>4}  "
                  f"reprocessed {r['reprocessed']:>4}  waveforms {r['waveforms_written']}w/{r['waveforms_reused']}r  "
                  f"-> {r['publication']}")
            print("    " + ", ".join(f"{k} {v}" for k, v in r["stage_seconds"].items()))
        print("derivations:", derive, "| rows:", n_rows)
        if args.json:
            Path(args.json).write_text(json.dumps(report, indent=2), encoding="utf-8")
        return 0
    finally:
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
