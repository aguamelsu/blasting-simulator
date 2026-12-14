"""PRIVATE, read-only M6 checks against local data (each test skips without its data).

No real value, name or path is embedded: only structural invariants are asserted. Inputs are never written; every
development database is built in tmp_path with a SYNTHETIC governance state and NO decision about any real evidence.

Historical registers are read from the directory named by ``ABC_PIPELINE_M6_REGISTER_DIR``."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import shutil
from pathlib import Path

import openpyxl
import pytest

from abc_pipeline import devingest, devstore, historical
from abc_pipeline.config import DEFAULT_OUTPUT_DIR, DEFAULT_RAW_DIR
from abc_pipeline.extractors import register_xlsx
from abc_pipeline.store import CURRENT_FILE, load_current
from governance_fixtures import Clock, new_store
from m6_fixtures import RegisterEnv

pytestmark = pytest.mark.integration
REGISTER_DIR = os.environ.get("ABC_PIPELINE_M6_REGISTER_DIR")
M4E = "4.dev-m4e.1"
M6 = "4.dev-m6.1"
HAS_PRODUCTION = (DEFAULT_OUTPUT_DIR / CURRENT_FILE).is_file()
CELL = re.compile(r"xlsx:'(.*)'!([A-Z]+\d+)$")
NUMERIC = re.compile(r"[-+]?\d+(?:\.\d+)?")


def digest_tree(root: Path) -> dict[str, str]:
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


@pytest.mark.skipif(not HAS_PRODUCTION, reason="no local production database (pipeline/data/CURRENT.json)")
def test_the_successor_schema_leaves_existing_production_evidence_and_results_unchanged(tmp_path):
    before = digest_tree(DEFAULT_OUTPUT_DIR)
    prod = load_current(DEFAULT_OUTPUT_DIR)
    state = new_store(tmp_path, Clock()).read_state()
    tables = {}
    for schema in (M4E, M6):
        dev = devstore.init_dev_database(tmp_path / schema, production_output_dir=DEFAULT_OUTPUT_DIR)
        devstore.publish(dev, prod, state, "private-m6", production_output_dir=DEFAULT_OUTPUT_DIR, schema_id=schema)
        tables[schema] = devstore.inspect(dev)["tables"]
    for name in ("measurement_characteristics", "comparisons", "recordings", "recording_evidence_links",
                 "eligibility_results", "eligibility_reasons"):
        # booleans, not the rows: a failing assertion must not print real values
        same = sorted(map(str, tables[M4E][name])) == sorted(map(str, tables[M6][name]))
        assert same, name
    assert digest_tree(DEFAULT_OUTPUT_DIR) == before


VOLATILE = {"first_run_id", "first_seen_utc", "last_run_id", "last_seen_utc", "extracted_run_id"}
COMPARED = ("source_registry", "source_paths", "field_assertions", "historical_measurements", "predictions",
            "deployment_measurements", "waveform_registry", "measurement_characteristics", "comparisons", "recordings",
            "eligibility_results", "eligibility_reasons")


@pytest.mark.skipif(not (REGISTER_DIR and Path(REGISTER_DIR).is_dir()), reason="set ABC_PIPELINE_M6_REGISTER_DIR")
def test_incremental_ingestion_of_the_actual_sources_equals_a_full_rebuild(tmp_path):
    """Copies of the historical sources (and of the raw events, when present) added one at a time or all at once."""
    sources = sorted(p for p in Path(REGISTER_DIR).rglob("*") if p.is_file())
    full, step = (RegisterEnv(tmp_path / n) for n in ("full", "step"))
    for env in (full, step):
        if DEFAULT_RAW_DIR.is_dir():
            shutil.copytree(DEFAULT_RAW_DIR, env.raw, dirs_exist_ok=True)

    def add(env: RegisterEnv, path: Path) -> None:
        target = env.registers / path.relative_to(REGISTER_DIR)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)

    for path in sources:
        add(full, path)
    full.ingest()
    for path in sources:
        add(step, path)
        step.ingest()
    last = step.pointer()
    step.ingest()
    assert step.pointer() == last, "an unchanged re-run published a new snapshot"

    a, b = full.state(), step.state()
    for name in COMPARED:
        left, right = (sorted(str({k: v for k, v in row.items() if k not in VOLATILE}) for row in t[name])
                       for t in (a, b))
        same = left == right                 # a boolean: a failing assertion must not print real values
        assert same, name
    assert devingest.verify(full.dev)[0] and devingest.verify(step.dev)[0]


def registers() -> list[Path]:
    if not REGISTER_DIR:
        return []
    return [p for p in sorted(Path(REGISTER_DIR).rglob("*.xlsx")) if register_xlsx.is_register(p)]


@pytest.mark.skipif(not registers(), reason="set ABC_PIPELINE_M6_REGISTER_DIR to a folder holding historical registers")
@pytest.mark.parametrize("index", range(max(len(registers()), 1)))
def test_every_register_row_is_accounted_and_every_value_is_found_at_its_cell(index):
    path = registers()[index]
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    ex = register_xlsx.extract(path)
    wb = openpyxl.load_workbook(path, data_only=True)

    record_rows = {(r["sheet"], r["row"]) for r in ex.records}
    assert len(record_rows) == len(ex.records), "one record per row"
    classified = {a.locator.split("'")[1]: a for a in ex.assertions if a.field_name == "register.sheet_classification"}
    assert set(classified) == set(wb.sheetnames), "every worksheet is classified"
    for name, a in classified.items():
        if a.value_normalized != "record_sheet":
            continue
        header = int(a.value_original.split("header row ")[1].split(";")[0])
        below = {row[0].row for row in wb[name].iter_rows(min_row=header + 1)
                 if any(c.value is not None and str(c.value).strip() for c in row)}
        excluded = {int(x.locator.rsplit("!", 1)[1].split(":")[0]) for x in ex.assertions
                    if x.field_name == "register.excluded_row" and x.locator.split("'")[1] == name}
        unaccounted = below - {r for s, r in record_rows if s == name} - excluded
        assert not unaccounted, f"{len(unaccounted)} row(s) of a record sheet neither extracted nor excluded"

    mismatched = 0
    for r in ex.records:
        for cell in r["cells"].values():
            stored, got = wb[r["sheet"]][cell["cell"]].value, cell["value"]
            if isinstance(stored, str) and not stored.strip():
                stored = None
            if isinstance(stored, dt.datetime):
                mismatched += not str(got).startswith(stored.date().isoformat())
            elif isinstance(stored, (dt.date, dt.time)):
                mismatched += got != stored.isoformat()
            else:
                mismatched += got != stored
    assert mismatched == 0, "extracted cell values differ from the workbook"

    def cell_number(sheet: str, ref: str) -> float:
        return float(str(wb[sheet][ref].value).strip().replace(",", "."))

    values = [a for a in ex.assertions if a.field_name.startswith("register.") and CELL.match(a.locator)]
    wrong = sum(float(a.value_normalized) != cell_number(*CELL.match(a.locator).groups()) for a in values
                if a.value_normalized and NUMERIC.fullmatch(a.value_normalized))
    assert values and wrong == 0, f"{wrong} traced value(s) differ from the cell their locator names"

    rows, predictions = historical.register_rows("0" * 64, ex)
    assert len(rows) == len(ex.records)
    for row in rows:
        cells = json.loads(row["original_values_json"])["cells"]
        headers = json.loads(row["original_values_json"])["headers"]
        column = next(k for k, h in headers.items() if (register_xlsx.column_of(h) or ("",))[0] == "vibration")
        if row["vibration_reported_value"] is None:
            assert cells.get(column, {}).get("status", "missing") != "numeric"
        else:
            assert row["vibration_reported_value"] == cell_number(row["sheet_name"], f"{column}{row['source_row']}")
        assert (row["vibration_unit_status"] == "documented") <= (row["vibration_unit_original"] is not None)
        assert row["verified_event_id"] is None
    for p in predictions:
        assert p["value_original_f64"] == cell_number(*CELL.match(p["locator"]).groups()) and p["event_id"] is None
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
