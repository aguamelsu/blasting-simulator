"""Synthetic M6 fixtures: invented historical registers (nothing describes a real blast, instrument or measurement).

The layout mirrors the failure modes of real multi-year registers: a header row below a title, one sheet per period,
units stated only in some headers, a sheet that pastes the other sheets together under one header, summary rows,
formula residue, placeholder values, censored values, malformed dates and a supplier prediction column."""

from __future__ import annotations

import dataclasses
from pathlib import Path

from office_builder import xlsx

from m4d_fixtures import EV1

from m5_fixtures import Env

DOCUMENTED = ("TIPO", "BANCO", "FECHA", "HORARIO DET", "BARRENOS", "BORDO(m)", "ESPACIAMIENTO(m)", "DESPLAZAMIENTO",
              "M3", "VIBRACIÓN (IN/S)", "FRECUENCIA (HZ)", "EJE", "dB")
UNDOCUMENTED = ("TIPO", "BANCO", "FECHA", "HORARIO DET", "BARRENOS", "BORDO(m)", "ESPACIAMIENTO(m)", "DESPLAZAMIENTO",
                "M3", "VIBRACION SISMOGRAFO", "VIBRACION DYNO (PRED)", "SD", "FRECUENCIA (HZ)", "EJE", "dB")

# one row per blast, in column order; None = empty cell
ROWS_2023 = [
    ("S", "SYN-A", "05/01/2023", "14:00", 10, 3, 3, "N-S", 100, 0.111, 21.5, "LONG", 101.5),
    ("F", "SYN-B", "14/09/203", "15:30", 12, 3, 3, "N-S", 120, 0.222, ">100", "VERT", 102.5),     # malformed year
    ("S", "SYN-C", "07/01/2023", "16:00", 8, 3, 3, "N-S", 80, 0, 0, "-", 0),                      # placeholder zeros
]
ROWS_2025 = [
    ("S", "SYN-D", "05/01/2025", "12:00", 20, 3, 3, "N-S", 200, 0.333, 0.300, ("K4-J4", -0.033), 30, "TRAN", 103.0),
    ("S", "SYN-E", "06/01/2025", "13:00", 21, 3, 3, "N-S", 210, "-", 0.250, None, "-", "-", "-"),  # not measured
    ("S", "SYN-F", "07/01/2025", "13:30", 22, 3, 3, "N-S", 220, -0.5, None, None, 15, "VERT", 99),  # negative
    ("S", "SYN-G", "08/01/2025", "13:45", 23, 3, 3, "N-S", 230, "sin dato", None, None, 15, "VERT", 99),
]


def _letters(n: int) -> list[str]:
    return [chr(ord("A") + i) for i in range(n)]


def sheet(name: str, header: tuple[str, ...], rows: list[tuple], header_row: int = 3, extra: dict | None = None) -> dict:
    cells: dict = {"A1": "REGISTRO SINTETICO"}
    for col, text in zip(_letters(len(header)), header):
        cells[f"{col}{header_row}"] = text
    for i, row in enumerate(rows, start=header_row + 1):
        for col, value in zip(_letters(len(header)), row):
            if value is not None:
                cells[f"{col}{i}"] = value
    cells.update(extra or {})
    return {"name": name, "cells": cells}


def compilation(rows_documented: list[tuple], rows_undocumented: list[tuple]) -> dict:
    """All periods pasted under the FIRST sheet's header (which states a unit)."""
    narrowed = [r[:10] + r[12:] for r in rows_undocumented]
    return sheet("Hoja2", DOCUMENTED, list(rows_documented) + narrowed, header_row=1)


def register_bytes(rows_2023=ROWS_2023, rows_2025=ROWS_2025, with_compilation: bool = True,
                   summary: bool = True) -> bytes:
    summary_row = 4 + len(rows_2023)
    sheets = [
        sheet("VC2023", DOCUMENTED, rows_2023, extra=(
            {f"A{summary_row}": "Promedio", f"J{summary_row}": ("SUBTOTAL(101,J4:J6)", 0.111)} if summary else None)),
        sheet("VC2025", UNDOCUMENTED, rows_2025),
        sheet("Norma", ("Tipo", "Frecuencia", "Vibración"), [("S", 21.5, 0.111)]),
    ]
    if with_compilation:
        sheets.append(compilation(rows_2023, rows_2025))
    return xlsx(sheets)


def present(d, by_source: dict[str, list[str]] | None = None):
    """Occurrence records for every source of a hand-built dataset: ``present`` unless statuses are given."""
    for s in d["source_registry"]:
        for n, status in enumerate((by_source or {}).get(s["source_id"], ["present"])):
            d["source_paths"].append({
                "source_id": s["source_id"], "event_id": EV1, "relative_path": f"EV1/{s['source_id']}_{n}.bin",
                "file_name": f"{s['source_id'][:8]}_{n}.bin", "path_status": status, "first_seen_utc": None,
                "last_seen_utc": None, "first_run_id": "syn", "last_run_id": "syn"})


class RegisterEnv(Env):
    """An M5 environment with a register directory next to the (possibly empty) raw directory."""

    def __init__(self, tmp_path: Path):
        raw = tmp_path / "raw"
        raw.mkdir(parents=True, exist_ok=True)
        super().__init__(tmp_path, raw)
        self.registers = tmp_path / "registers"
        self.registers.mkdir(parents=True, exist_ok=True)
        self.cfg = dataclasses.replace(self.cfg, register_dir=self.registers)

    def put_register(self, name: str = "register.xlsx", data: bytes | None = None) -> Path:
        path = self.registers / name
        path.write_bytes(register_bytes() if data is None else data)
        return path
