"""M6 - deterministic extraction of a historical vibration register (synthetic workbooks only)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from abc_pipeline.classify import classify
from m6_fixtures import DOCUMENTED, UNDOCUMENTED, register_bytes, sheet
from office_builder import xlsx

REGISTER = "historical_register_xlsx"


def write(tmp_path: Path, data: bytes, name: str = "register.xlsx") -> Path:
    path = tmp_path / name
    path.write_bytes(data)
    return path


def extract(tmp_path: Path, data: bytes | None = None):
    from abc_pipeline.extractors import register_xlsx
    return register_xlsx.extract(write(tmp_path, register_bytes() if data is None else data))


def record(ex, sheet_name: str, row: int) -> dict:
    return next(r for r in ex.records if r["sheet"] == sheet_name and r["row"] == row)


def assertions(ex, field: str) -> dict[str, object]:
    return {a.locator: a for a in ex.assertions if a.field_name == field}


def test_register_is_recognised_by_content_not_by_file_name(tmp_path):
    assert classify(write(tmp_path, register_bytes(), "anything.xlsx")).doc_type == REGISTER


def test_an_individual_event_workbook_is_not_a_register(tmp_path):
    data = xlsx([{"name": "Reporte", "cells": {"A1": "Banco", "B1": "SYN-A", "A2": "Fecha", "B2": "05/01/2023"}}])
    assert classify(write(tmp_path, data)).doc_type == "spreadsheet_xlsx"


def test_unit_is_taken_only_from_the_column_header(tmp_path):
    ex = extract(tmp_path)
    got = assertions(ex, "register.vibration_velocity")
    documented, undocumented = got["xlsx:'VC2023'!J4"], got["xlsx:'VC2025'!J4"]
    assert (documented.value_original, documented.unit_original) == ("0.111", "IN/S")
    assert (undocumented.value_original, undocumented.unit_original) == ("0.333", None)


@pytest.mark.parametrize("header, field, unit", [
    ("VIBRACION", "register.vibration_velocity", None),
    ("PPV", "register.vibration_velocity", None),
    ("PPV MAXIMO", "register.vibration_velocity", None),
    ("PPV MÁXIMO COMPONENTE (in/s)", "register.max_component_ppv", "in/s"),
    ("PVS (mm/s)", "register.peak_vector_sum", "mm/s"),
])
def test_quantity_definition_is_never_more_specific_than_the_header(tmp_path, header, field, unit):
    data = xlsx([sheet("VC2023", ("BANCO", "FECHA", header), [("SYN-A", "05/01/2023", 0.5)])])
    ex = extract(tmp_path, data)
    [a] = [a for a in ex.assertions if a.locator == "xlsx:'VC2023'!C4"]
    assert (a.field_name, a.unit_original) == (field, unit)


@pytest.mark.parametrize("row, column, status", [
    (6, "J", "zero_placeholder"), (6, "K", "zero_placeholder"),
])
def test_placeholder_zeros_are_not_measurements(tmp_path, row, column, status):
    ex = extract(tmp_path)
    assert record(ex, "VC2023", row)["cells"][column]["status"] == status
    assert f"xlsx:'VC2023'!{column}{row}" not in {a.locator for a in ex.assertions}


@pytest.mark.parametrize("row, status", [(5, "marker"), (6, "negative"), (7, "malformed")])
def test_non_numeric_and_negative_values_are_preserved_but_never_numerical(tmp_path, row, status):
    ex = extract(tmp_path)
    cell = record(ex, "VC2025", row)["cells"]["J"]
    assert cell["status"] == status and cell["value"] is not None
    assert f"xlsx:'VC2025'!J{row}" not in {a.locator for a in ex.assertions}


def test_a_censored_value_is_preserved_as_qualified_and_not_read_as_a_number(tmp_path):
    ex = extract(tmp_path)
    assert record(ex, "VC2023", 5)["cells"]["K"] == {"cell": "K5", "value": ">100", "formula": None,
                                                     "status": "qualified"}
    assert record(ex, "VC2023", 5)["fields"]["frequency_hz"] == 100.0
    assert record(ex, "VC2023", 5)["fields"]["frequency_qualifier"] == ">"
    assert "xlsx:'VC2023'!K5" not in assertions(ex, "register.frequency")


def test_a_formula_keeps_formula_and_cached_value_and_is_never_recalculated(tmp_path):
    data = xlsx([sheet("VC2023", ("BANCO", "FECHA", "VIBRACIÓN (IN/S)"),
                       [("SYN-A", "05/01/2023", ("1+1", 0.7)), ("SYN-B", "06/01/2023", ("1+1", None))])])
    ex = extract(tmp_path, data)
    assert record(ex, "VC2023", 4)["cells"]["C"] == {"cell": "C4", "value": 0.7, "formula": "=1+1",
                                                     "status": "numeric"}
    assert record(ex, "VC2023", 5)["cells"]["C"]["status"] == "formula_without_cached_value"
    assert [a.locator for a in ex.assertions if a.field_name.startswith("register.vibration")] == ["xlsx:'VC2023'!C4"]


def test_a_formula_computed_measurement_is_flagged(tmp_path):
    data = xlsx([sheet("VC2023", ("BANCO", "FECHA", "VIBRACIÓN (IN/S)"), [("SYN-A", "05/01/2023", ("1+1", 0.7))])])
    assert "vibration_value_is_a_formula_result" in record(extract(tmp_path, data), "VC2023", 4)["flags"]


def test_summary_rows_are_accounted_as_excluded_not_as_observations(tmp_path):
    ex = extract(tmp_path)
    assert [r["row"] for r in ex.records if r["sheet"] == "VC2023"] == [4, 5, 6]
    excluded = assertions(ex, "register.excluded_row")
    assert excluded["xlsx:'VC2023'!7:7"].value_normalized == "summary_row"


def test_a_malformed_date_is_preserved_and_not_repaired(tmp_path):
    r = record(extract(tmp_path), "VC2023", 5)
    assert r["fields"]["date_original"] == "14/09/203" and r["fields"]["measurement_date"] is None
    assert "date_malformed" in r["flags"]


def test_a_sheet_that_pastes_other_sheets_together_yields_no_values(tmp_path):
    ex = extract(tmp_path)
    kinds = {a.locator: a.value_normalized for a in ex.assertions if a.field_name == "register.sheet_classification"}
    assert kinds["xlsx:'Hoja2'"] == "derived_compilation"
    assert kinds["xlsx:'Norma'"] == "not_a_record_sheet"
    assert kinds["xlsx:'VC2023'"] == kinds["xlsx:'VC2025'"] == "record_sheet"
    assert not [r for r in ex.records if r["sheet"] in ("Hoja2", "Norma")]
    assert not [a for a in ex.assertions if a.locator.startswith("xlsx:'Hoja2'!")]


def test_a_supplier_prediction_is_never_a_measurement(tmp_path):
    ex = extract(tmp_path)
    r = record(ex, "VC2025", 4)
    assert r["predictions"] == [{"cell": "K4", "value_original": "0.3", "number": 0.3, "unit_original": None,
                                 "header": "VIBRACION DYNO (PRED)", "provider_label": "DYNO"}]
    assert r["fields"]["dyno_prediction_reported"] == 0.3
    assert "xlsx:'VC2025'!K4" not in {a.locator for a in ex.assertions}


def test_geometry_without_a_documented_unit_is_not_standardised(tmp_path):
    header = tuple(h.replace("BORDO(m)", "BORDO") for h in DOCUMENTED)
    data = xlsx([sheet("VC2023", header, [("S", "SYN-A", "05/01/2023", "14:00", 10, 3, 3, "N-S", 100, 0.111)])])
    r = record(extract(tmp_path, data), "VC2023", 4)
    assert r["fields"]["burden_m"] is None and r["fields"]["spacing_m"] == 3.0
    assert "burden_unit_unconfirmed" in r["flags"]


def test_extraction_is_deterministic(tmp_path):
    assert extract(tmp_path).to_json() == extract(tmp_path).to_json()


def test_an_extraction_survives_the_cache_unchanged(tmp_path):
    from abc_pipeline.extractors.common import Extraction
    ex = extract(tmp_path)
    assert Extraction.from_json(json.loads(json.dumps(ex.to_json()))).to_json() == ex.to_json()


def test_column_layouts_of_both_periods_are_read(tmp_path):
    assert len(DOCUMENTED) == 13 and len(UNDOCUMENTED) == 15
    ex = extract(tmp_path)
    assert record(ex, "VC2025", 4)["fields"]["axis_native"] == "TRAN"
    assert record(ex, "VC2023", 4)["fields"]["axis_native"] == "LONG"
