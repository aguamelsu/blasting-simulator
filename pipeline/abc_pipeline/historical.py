"""Historical multi-event sources (M6): the rows and documented predictions of a vibration register, and the successor
development schema ``4.dev-m6.1`` that can hold evidence belonging to no event.

A register row is a documentary transcription. Nothing here creates an event, a deployment, a recording, an instrument
or a prediction pairing, and nothing is associated by bank label, date, value or position in the sheet.
"""

from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
from typing import Any

from . import units
from .extractors.common import Extraction
from .extractors import prediction_transcription as transcription
from .measurement import quantities as Q

M6_DEV_SCHEMA_ID = "4.dev-m6.1"
M6_R2_DEV_SCHEMA_ID = "4.dev-m6.2"
PREDICTION_PREFIX = "reg1_"                     # predictions read from a register (rebuilt on every ingestion)
EVENTLESS_TABLES = ("source_paths", "ingestion_failures", "field_assertions", "measurement_characteristics",
                    "recording_evidence_links", "predictions")
PPV_QUANTITIES = ("max_component_ppv",)         # only a documented PPV quantity gets a standardised PPV


def prediction_id(source_id: str, sheet: str, cell: str) -> str:
    return PREDICTION_PREFIX + hashlib.sha1(f"{source_id}|{sheet}|{cell}".encode("utf-8")).hexdigest()[:24]


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def register_rows(source_id: str, extraction: Extraction) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(``historical_measurements`` rows, ``predictions`` rows) of one extracted register."""
    rows, predictions = [], []
    for record in extraction.records:
        f, vib = record["fields"], record["vibration"]
        value = vib["number"] if vib and vib["status"] == "numeric" else None
        unit = vib["unit_original"] if vib else None
        rule = Q.unit_rule(unit)
        documented = rule is not None and rule[1] == "velocity"
        ppv = None
        if value is not None and documented and vib["quantity"] in PPV_QUANTITIES:
            ppv = units.standardize(value, unit)[0]
        row = {"source_id": source_id, "sheet_name": record["sheet"], "source_row": record["row"],
               **{k: v for k, v in f.items() if k != "weather"},
               "measurement_date": dt.date.fromisoformat(f["measurement_date"]) if f["measurement_date"] else None,
               "vibration_reported_value": value, "vibration_unit_original": unit,
               "vibration_unit_status": "documented" if documented else "unconfirmed", "ppv_standardized_in_s": ppv,
               "weather_json": _json(f["weather"]) if f["weather"] else None,
               "original_values_json": _json({"cells": record["cells"], "headers": record["headers"]}),
               "quality_flags": "|".join(record["flags"]) or None,
               "association_status": "unverified", "verified_event_id": None}
        rows.append(row)
        for pred in record["predictions"]:
            # an unnamed column is evidence of a prediction, not evidence of who made it
            predictions.append({
                "prediction_id": prediction_id(source_id, record["sheet"], pred["cell"]),
                "prediction_origin": "supplier_independent" if pred["provider_label"] else "unidentified",
                "provider_label": pred["provider_label"], "independence_status": "not_documented",
                "source_id": source_id, "event_id": None,
                "locator": f"xlsx:'{record['sheet']}'!{pred['cell']}", "quantity_id": None,
                "value_text": pred["value_original"], "value_original_f64": pred["number"],
                "unit_original": pred["unit_original"],
                "target_description": (f"register row {record['sheet']}!{record['row']}: bank {f['bank_label']}, date "
                                       f"{f['date_original']}; column as headed: {pred['header']}. The register names "
                                       "no receiver; a value on the same row is a candidate counterpart only, never a "
                                       "pairing.")})
    return rows, predictions


def transcription_rows(source_id: str, extraction: Extraction) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(``prediction_transcriptions`` rows, ``predictions`` rows) of one manual transcription. The evidence of a
    prediction is the DOCUMENT it was read from; the transcription file is its provenance. Quantity, independence,
    event and receiver stay unestablished."""
    rows, predictions = [], []
    for record in extraction.records:
        key = f"{source_id}|{record['index']}"
        pid = transcription.PREDICTION_PREFIX + hashlib.sha1(key.encode("utf-8")).hexdigest()[:24]
        rows.append({
            "transcription_id": "trn1_" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:24], "prediction_id": pid,
            "document_source_id": record["document_sha256"], "transcription_source_id": source_id,
            "page": record["page"], "image_locator": record["image"], "value_original": record["value"],
            "unit_label": record["unit"], "quantity_label": record["quantity_label"],
            "component_label": record["component_label"], "location_label": record["location_label"],
            "transcribed_by": record["transcribed_by"], "transcribed_on": record["transcribed_on"],
            "interpretation_note": record["note"], "verification_status": "unverified"})
        described = ", ".join(f"{label} {record[k]}" for k, label in (
            ("location_label", "location"), ("component_label", "component"), ("quantity_label", "quantity label"))
            if record[k]) or "no label transcribed"
        predictions.append({
            "prediction_id": pid,
            "prediction_origin": "supplier_independent" if record["provider_label"] else "unidentified",
            "provider_label": record["provider_label"], "independence_status": "not_documented",
            "source_id": record["document_sha256"], "event_id": None,
            "locator": f"pdf:p{record['page']}:{record['image']}", "quantity_id": None,
            "value_text": record["value"], "value_original_f64": transcription.number(record["value"]),
            "unit_original": record["unit"],
            "target_description": f"transcribed by hand from an image ({described}); unverified"})
    return rows, predictions


# --------------------------------------------------------------------------- #
# Successor development schema
# --------------------------------------------------------------------------- #
def definition_m6() -> dict:
    """The definition frozen as ``schema_history/dev/4.dev-m6.1.json``: ``4.dev-m4e.1`` with only additive relaxations
    (event-less evidence) and two added vocabulary values. No table, column, type or key changes."""
    from .eligibility.tables import M4E_DEV_SCHEMA_ID, definition_m4e
    defn = copy.deepcopy(definition_m4e())
    column = lambda table, name: next(c for c in defn["tables"][table]["columns"] if c["name"] == name)  # noqa: E731
    for table in EVENTLESS_TABLES:
        column(table, "event_id")["nullable"] = True
    column("measurement_characteristics", "evidence_role")["allowed"].append("historical_register_transcription")
    column("deployment_measurements", "metric")["allowed"].append("max_component_ppv")
    defn["schema_id"] = M6_DEV_SCHEMA_ID
    defn["provenance"] = {
        "known": defn["provenance"]["known"], "method": "code", "unknown": [],
        "notes": f"DEVELOPMENT schema of M6 (not a production release) = {M4E_DEV_SCHEMA_ID} with: event_id nullable in "
                 + ", ".join(EVENTLESS_TABLES) + " (historical multi-event sources belong to no event); "
                 "evidence_role adds historical_register_transcription (comparison method set cm4); "
                 "deployment_measurements.metric adds max_component_ppv (a maximum component PPV reported directly by "
                 "an instrument). Used only in isolated development databases.",
        "source": defn["provenance"]["source"] + " + abc_pipeline/historical.py"}
    return defn


def definition_m6_2() -> dict:
    """The definition frozen as ``schema_history/dev/4.dev-m6.2.json``: ``4.dev-m6.1`` (unchanged, still readable)
    with rule set er2's two result columns and identifier, and one added prediction origin."""
    from .eligibility.currency import CURRENCIES
    from .eligibility.tables import STATUSES
    defn = copy.deepcopy(definition_m6())
    results = defn["tables"]["eligibility_results"]["columns"]
    next(c for c in results if c["name"] == "result_id")["pattern"] = r"er2_[0-9a-f]{32}"
    results += [{"name": "evidence_currency", "dtype": "string", "nullable": False, "allowed": list(CURRENCIES)},
                {"name": "current_research_status", "dtype": "string", "nullable": False, "allowed": list(STATUSES)}]
    next(c for c in defn["tables"]["predictions"]["columns"]
         if c["name"] == "prediction_origin")["allowed"].append("unidentified")
    defn["schema_id"] = M6_R2_DEV_SCHEMA_ID
    defn["provenance"] = {
        "known": defn["provenance"]["known"], "method": "code", "unknown": [],
        "notes": f"DEVELOPMENT schema of M6 R2 (not a production release) = {M6_DEV_SCHEMA_ID} with: rule set er2 "
                 "(eligibility_results.evidence_currency and current_research_status; result ids er2_) and "
                 "predictions.prediction_origin 'unidentified'. Used only in isolated development databases.",
        "source": defn["provenance"]["source"] + " + abc_pipeline/eligibility/er2.py, currency.py"}
    return defn
