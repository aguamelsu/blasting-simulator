"""M7 R4 positive control: an end-to-end SYNTHETIC experiment that must succeed if, and only if, the evidence supports it.

Nothing is weakened and no identifier is hard-coded: documents are written by the synthetic generator, read by the REAL
extractors, ingested into an isolated development database, verified by authorised synthetic decisions, approved as
analysis specifications and served by ``research.validated``. Expectations are computed independently from the
generated waveform samples (never from pipeline output).

Scenario
  EV1  Instantel-style report WITHOUT Sensor Check rows (the geophone header documents the components) and a
       full-header waveform export (which documents its own sampling rate and units).
  EV2  the same kind of report and a STRIPPED waveform export whose metadata is inherited from the report through an
       amplitude match (a circular association).

Run on its own:  python tests/m7_r4_positive_control.py OUTPUT_DIR   (writes evidence.json; refuses a non-empty dir)
"""

from __future__ import annotations

import csv
import io
import json
import sys
from pathlib import Path

import pdfplumber

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from abc_pipeline import devstore, research                      # noqa: E402
from abc_pipeline.governance.fingerprint import EvidenceContext   # noqa: E402
from abc_pipeline.identity import recordings as idr               # noqa: E402
from abc_pipeline.measurement import compare                      # noqa: E402
from conftest import make_pdf_bytes                               # noqa: E402
from governance_fixtures import with_engineer                     # noqa: E402
from m4e_fixtures import DI, component_keys, put, verify_primary  # noqa: E402
from m5_fixtures import Env                                       # noqa: E402
from m7_fixtures import approve                                   # noqa: E402
from synthetic import Recording                                   # noqa: E402

PRIMARY, PHYSICAL = research.SPECS["primary_ppv"], research.SPECS["waveform_physical"]
DOCUMENTARY = research.SPECS["physical_vibration"]


def without_sensor_check(pdf: bytes) -> bytes:
    """The same report with the Sensor Check, its frequency and overswing rows removed."""
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        pages = [(page.extract_text() or "").splitlines() for page in doc.pages]
    drop = ("Sensor Check", "Frequency", "Overswing Ratio")
    return make_pdf_bytes(pages=[[ln for ln in page if not ln.startswith(drop)] for page in pages])


def independent_maximum(rec: Recording) -> float:
    """Maximum over the three geophone components of the absolute sample value, from the generated export itself."""
    rows = list(csv.reader(io.StringIO(rec.csv_stripped())))[1:]
    return max(abs(float(r[c])) for r in rows for c in range(3))


def keys(ds) -> set[str]:
    return {r["event_id"] for r in ds.rows}


def run(root: Path) -> dict:
    raw = root / "raw"
    raw.mkdir(parents=True)
    env = Env(root, raw)
    with_engineer(env.gov)
    rec_a = Recording(serial="PCA1", stem="PCA1_20260101120000")
    rec_b = Recording(serial="PCB1", stem="PCB1_20260101130000", header_time="13:00:00", pdf_time="13:00:00",
                      peaks={"Tran": (80, 0.0552), "Vert": (90, 0.0421), "Long": (70, -0.0383)})
    report_a, report_b = without_sensor_check(rec_a.pdf()), without_sensor_check(rec_b.pdf())
    env.put("EV1/report.pdf", report_a)
    env.put("EV1/full.csv", rec_a.csv_full())
    env.put("EV2/report.pdf", report_b)
    env.put("EV2/stripped.csv", rec_b.csv_stripped())
    evidence: dict = {"steps": []}

    def step(name: str, **facts) -> None:
        evidence["steps"].append({"step": name, **facts})

    env.ingest()
    tables = env.state()
    derived = [i for i in tables["measurement_characteristics"] if i["quantity_id"] == "max_component_ppv"]
    step("ingested", derived_maxima=[{"event": i["event_id"], "method_set": i["method_set"], "value": i["value_canonical_text"],
                                      "basis": i["quantity_qualifier_text"]} for i in derived])
    assert not [a for a in tables["field_assertions"] if a["field_name"].startswith("sensor_check_result.")]

    # authorised verification decisions (synthetic engineer), then approval of the specifications
    deployments = {d["event_id"]: d["deployment_id"] for d in tables["deployments"]}
    for event in ("EV1", "EV2"):
        verify_primary(env.gov, tables, deployments[event])
    approve(env.gov, PRIMARY, PHYSICAL, DOCUMENTARY)
    env.ingest()
    first = research.validated(env.dev, "primary_ppv", governance=env.gov)
    expected = {"EV1": independent_maximum(rec_a), "EV2": independent_maximum(rec_b)}
    step("primary_ppv_validated", rows=[{k: r[k] for k in ("event_id", "deployment_id", "quantity", "value_in_s", "unit",
                                                           "value_text", "recording_ids_json", "item_ids_json")}
                                        for r in first.rows],
         expected_independent=expected, metadata={k: first.metadata[k] for k in ("schema_version", "rule_set", "spec_sha256",
                                                                               "snapshot_id", "n_included")})
    evidence["primary_rows"] = first.rows
    evidence["expected"] = expected
    evidence["deployments"] = deployments

    # waveform_physical: the full-header export qualifies on its own documentation, the inherited one does not
    waves = {w["event_id"]: w["waveform_id"] for w in env.state()["waveform_registry"]}
    before = research.validated(env.dev, "waveform_physical", governance=env.gov)
    step("waveform_physical_before_verification", included=sorted(keys(before)),
         excluded=[{"key": e.get("key"), "reasons": e.get("reasons")} for e in before.excluded])
    evidence["waveform_before"] = {"included_events": sorted(keys(before)), "excluded": before.excluded}
    put(env.gov, env.state(), "waveform", waves["EV2"], DI)
    env.ingest()
    after = research.validated(env.dev, "waveform_physical", governance=env.gov)
    step("waveform_physical_after_verification", included=sorted(keys(after)))
    evidence["waveform_after"] = sorted(keys(after))

    # a required supporting item goes missing, returns, then is replaced: current validated research follows
    report_path = "EV1/report.pdf"
    env.remove(report_path)
    env.ingest()
    missing = research.validated(env.dev, "primary_ppv", governance=env.gov)
    step("supporting_report_missing", included=sorted(keys(missing)), excluded=[e.get("reasons") for e in missing.excluded])
    env.put(report_path, report_a)
    env.ingest()
    restored = research.validated(env.dev, "primary_ppv", governance=env.gov)
    step("supporting_report_restored", included=sorted(keys(restored)))
    env.put(report_path, without_sensor_check(rec_a.pdf(ppv_scale=1.5)))
    again = env.ingest()
    replaced = research.validated(env.dev, "primary_ppv", governance=env.gov)
    step("supporting_report_replaced", included=sorted(keys(replaced)), excluded=[e.get("reasons") for e in replaced.excluded])
    steady = env.ingest()
    step("idempotent_reingestion", outcome=steady.publication["outcome"])
    evidence["missing"], evidence["restored"], evidence["replaced"] = sorted(keys(missing)), sorted(keys(restored)), sorted(keys(replaced))
    evidence["idempotent"] = steady.publication["outcome"]
    del again
    return evidence


if __name__ == "__main__":
    out = Path(sys.argv[1])
    if out.exists() and any(out.iterdir()):
        sys.exit(f"{out} is not empty")
    result = run(out / "work")
    summary = {k: v for k, v in result.items() if k in ("steps", "expected", "deployments", "waveform_after", "missing",
                                                         "restored", "replaced", "idempotent")}
    (out / "evidence.json").write_text(json.dumps(summary, indent=1, default=str), encoding="utf-8")
    print(json.dumps(summary["steps"], indent=1, default=str))
