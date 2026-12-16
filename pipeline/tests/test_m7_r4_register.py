"""M7 R4 - compilation-sheet evidence of a historical register (F-06) and ambiguous measurement columns (F-09).

Synthetic workbooks only. The extractor reads cells and formula text; it never evaluates a formula, never turns a
non-record cell into a measurement and never associates anything by position or by numerical agreement."""

from __future__ import annotations

import datetime as dt
import json
from collections import Counter

import openpyxl

from abc_pipeline.extractors import register_xlsx
from m6_fixtures import RegisterEnv

PERIOD, VIEW = "VC2024", "Vibraciones por norma 2024"


def workbook(path, *, constant_at: str | None = None, extra_vibration_column: bool = False):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = PERIOD
    header = ["BANCO", "FECHA", "VIBRACION (in/s)"] + (["PPV (in/s)"] if extra_vibration_column else [])
    for c, h in enumerate(header, 1):
        ws.cell(3, c, h)
    for i, value in enumerate((0.10, 0.20, 0.30), start=4):
        ws.cell(i, 1, f"B{i}")
        ws.cell(i, 2, dt.datetime(2024, 3, i))
        ws.cell(i, 3, value)
        if extra_vibration_column:
            ws.cell(i, 4, value * 2)
    view = wb.create_sheet(VIEW)
    view["B2"] = "Valores por norma"
    view["B3"] = "Vibracion (mm/s)"
    for i in (4, 5, 6):
        view.cell(i, 2, f"='{PERIOD}'!C{i}")
    view["C4"] = "=B4*2"                                          # not a direct reference: never evaluated
    if constant_at:
        view[constant_at] = 0.123
    wb.save(path)
    return path


def cells(ex):
    return {json.loads(a.value_original)["cell"]: json.loads(a.value_original)
            for a in ex.assertions if a.field_name == "register.sheet_cell"}


def test_a_formula_view_keeps_every_cell_with_formula_text_and_association_status(tmp_path):
    ex = register_xlsx.extract(workbook(tmp_path / "r.xlsx"))
    assert ex.extractor == "register_xlsx-3"
    got = cells(ex)
    assert set(got) == {"B4", "B5", "B6", "C4"}
    b4 = got["B4"]
    assert b4["formula"] == f"='{PERIOD}'!C4" and b4["sheet"] == VIEW and b4["header_context"] == "Vibracion (mm/s)"
    assert b4["unit_context"] == "mm/s"                                    # the header's own unit, never another sheet's
    assert b4["association"] == {"status": "formula_reference_unambiguous", "target_sheet": PERIOD, "target_cell": "C4",
                                 "target_sheet_present": True,
                                 "basis": "the formula is exactly one direct reference to one cell"}
    assert got["C4"]["association"]["status"] == "formula_not_a_direct_reference" and got["C4"]["formula"] == "=B4*2"
    assert not ex.diagnostics


def test_no_cached_value_is_stated_not_invented(tmp_path):
    ex = register_xlsx.extract(workbook(tmp_path / "r.xlsx"))              # openpyxl writes no cached values
    assert all(c["cached_value_available"] is False and c["original"] is None for c in cells(ex).values())
    assert not [r for r in ex.records if r["sheet"] == VIEW]               # the view yields no record


def test_a_constant_in_a_formula_column_is_preserved_and_flagged_without_a_measurement(tmp_path):
    ex = register_xlsx.extract(workbook(tmp_path / "r.xlsx", constant_at="B6"))
    got = cells(ex)
    assert got["B6"]["formula"] is None and got["B6"]["original"] == "0.123"
    assert got["B6"]["association"]["status"] == "constant_in_formula_column"
    assert [d["code"] for d in ex.diagnostics] == ["REGISTER_FORMULA_COLUMN_HAS_CONSTANT"]
    assert ex.diagnostics[0]["locator"].endswith("!B6")
    assert not [r for r in ex.records if r["sheet"] == VIEW]
    assert not any(a.field_name.startswith("register.") and a.field_name.endswith("vibration_velocity")
                   and VIEW in a.locator for a in ex.assertions)          # never a register measurement


def test_a_workbook_without_formula_views_has_no_new_assertions(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = PERIOD
    for c, h in enumerate(["BANCO", "FECHA", "VIBRACION (in/s)"], 1):
        ws.cell(3, c, h)
    ws.append(["B1", dt.datetime(2024, 3, 1), 0.5])
    wb.save(tmp_path / "r.xlsx")
    ex = register_xlsx.extract(tmp_path / "r.xlsx")
    assert cells(ex) == {} and ex.diagnostics == []


def test_repeated_measurement_columns_raise_an_explicit_review_diagnostic_and_keep_every_value(tmp_path):
    ex = register_xlsx.extract(workbook(tmp_path / "r.xlsx", extra_vibration_column=True))
    assert [d["code"] for d in ex.diagnostics] == ["REGISTER_AMBIGUOUS_MEASUREMENT_COLUMNS"]
    assert "C, D" in ex.diagnostics[0]["message"]
    kept = [a for a in ex.assertions if a.field_name == "register.unresolved_vibration_column"]
    assert len(kept) == 6                                                  # every header cell value of both columns
    assert all(r["vibration"] is None for r in ex.records)                 # none chosen, none promoted


# ------------------------------------------------------------------ the pipeline: C17-like replacement
def open_codes(t):
    return {f["code"] for f in t["review_flags"] if f["status"] == "open"}


def test_replacing_a_formula_with_a_number_is_detected_and_creates_no_observation(tmp_path):
    env = RegisterEnv(tmp_path)
    env.put_register(data=workbook(tmp_path / "a.xlsx").read_bytes())
    env.ingest()
    first = env.state()
    assert "REGISTER_FORMULA_COLUMN_HAS_CONSTANT" not in open_codes(first)
    env.put_register(data=workbook(tmp_path / "b.xlsx", constant_at="B6").read_bytes())
    env.ingest()
    t = env.state()
    assert "REGISTER_FORMULA_COLUMN_HAS_CONSTANT" in open_codes(t)             # the replaced evidence is detected
    paths = {p["source_id"]: p["path_status"] for p in t["source_paths"]}
    assert Counter(paths.values()) == Counter(superseded=1, present=1)       # the earlier version is superseded, kept
    by_path = {}
    for a in t["field_assertions"]:
        if a["field_name"] == "register.sheet_cell":
            by_path.setdefault(paths[a["source_id"]], {})[json.loads(a["value_original"])["cell"]] = json.loads(a["value_original"])
    assert by_path["superseded"]["B6"]["formula"] == f"='{PERIOD}'!C6"          # the original formula reference survives
    assert by_path["present"]["B6"]["formula"] is None and by_path["present"]["B6"]["original"] == "0.123"
    # the compilation evidence adds no independent physical observation: records and measurement items are unchanged
    assert len(t["historical_measurements"]) == len(first["historical_measurements"]) * 1 + 3     # 3 rows re-extracted
    items = [i for i in t["measurement_characteristics"] if i["evidence_role"] == "historical_register_transcription"]
    assert all(VIEW not in (i["quantity_qualifier_text"] or "") for i in items)


def test_ambiguous_columns_surface_as_a_review_flag_through_the_pipeline(tmp_path):
    env = RegisterEnv(tmp_path)
    env.put_register(data=workbook(tmp_path / "a.xlsx", extra_vibration_column=True).read_bytes())
    env.ingest()
    assert "REGISTER_AMBIGUOUS_MEASUREMENT_COLUMNS" in open_codes(env.state())
