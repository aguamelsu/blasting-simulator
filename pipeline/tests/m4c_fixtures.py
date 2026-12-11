"""Synthetic M4C fixtures: invented instruments, documents and values (nothing describes a real measurement).

Builds a schema-3 dataset (valid foreign keys) on top of ``governance_fixtures.dataset()`` with:
* instrument report S_REPORT and a second instrument export S_CSV of the same recording R1 of deployment DEP;
* a waveform-derived value and its Milestone-2 reconciliation row;
* engineering transcriptions (blast-report PDF linked to DEP by serial; spreadsheet event-level).
Every helper returns rows; tests compose them freely.
"""

from __future__ import annotations

import copy
import uuid
from typing import Any

from abc_pipeline.governance.fingerprint import EvidenceContext
from governance_fixtures import DEP, EV1, S_BLAST, S_REPORT, S_WAVE, WF, _src, dataset

S_CSV, S_XLSX = "5" * 64, "6" * 64
INSTR2 = "synvendor:SYN0002"
DEP2 = f"{EV1}__{INSTR2}"


def reported(ch: str, metric: str, text: str | None, unit: str | None, *, src: str = S_REPORT, ref: str = "R1",
             dep: str = DEP, value: float | None = None, printed: bool = True) -> tuple[dict, dict | None]:
    loc = f"syn:{src[:2]}:{metric}:{ch}"
    v = float(text) if value is None else value
    m = {"deployment_id": dep, "recording_ref": ref, "origin": "instrument_reported", "channel_native": ch,
         "metric": metric, "source_id": src, "waveform_id": None, "value": v, "unit": unit,
         "value_standardized": v, "unit_standardized": unit, "conversion_note": "synthetic", "sample_index": None,
         "locator": loc}
    a = None
    if printed:
        a = {"assertion_id": uuid.uuid5(uuid.NAMESPACE_OID, f"{dep}{ref}{src}{metric}{ch}").hex,
             "event_id": EV1, "entity_type": "deployment", "entity_id": dep, "field_name": f"reported.{metric}.{ch}",
             "value_original": f"{text} {unit}" if unit else text, "value_normalized": text, "unit_original": unit,
             "unit_standard": unit, "source_id": src, "locator": loc, "parser_version": "syn-1",
             "extracted_run_id": "r1"}
    return m, a


def derived(ch: str, metric: str, value: float, unit: str = "in/s", ref: str = "R1") -> dict:
    return {"deployment_id": DEP, "recording_ref": ref, "origin": "waveform_derived", "channel_native": ch,
            "metric": metric, "source_id": S_WAVE, "waveform_id": WF, "value": value, "unit": unit,
            "value_standardized": value, "unit_standardized": unit, "conversion_note": "none (identity)",
            "sample_index": 100, "locator": f"waveform:{WF}"}


def recon(ch: str, metric: str, rep: float, wf: float, tol: float, status: str, unit: str = "in/s") -> dict:
    return {"deployment_id": DEP, "recording_ref": "R1", "channel_native": ch, "metric": metric,
            "reported_source_id": S_REPORT, "waveform_id": WF, "reported_value": rep, "waveform_value": wf,
            "difference": rep - wf, "tolerance": tol, "tolerance_basis": "synthetic printed decimals", "unit": unit,
            "status": status}


def transcription(field: str, original: str | None, unit: str | None, *, src: str = S_BLAST,
                  entity_type: str = "deployment", entity_id: str = DEP, locator: str = "pdf:p1:syn",
                  normalized: str | None = "auto") -> dict:
    if normalized == "auto":
        from abc_pipeline.measurement.quantities import printed_token
        normalized = printed_token(original)
    return {"assertion_id": uuid.uuid5(uuid.NAMESPACE_OID, f"{field}{src}{entity_id}{locator}").hex, "event_id": EV1,
            "entity_type": entity_type, "entity_id": entity_id, "field_name": field, "value_original": original,
            "value_normalized": normalized, "unit_original": unit, "unit_standard": unit, "source_id": src,
            "locator": locator, "parser_version": "syn-1", "extracted_run_id": "r1"}


SCHEME = "Tran|Vert|Long"


def build(measurements=(), assertions=(), reconciliation=(), *, second_deployment: bool = False,
          scheme: str | None = SCHEME) -> dict[str, list]:
    """A valid schema-3 dataset holding exactly the given measurement rows / assertions / reconciliation rows.
    ``scheme``: the geophone channels the instrument report S_REPORT (an Instantel PDF) records in its Sensor Check rows
    - the source-specific component evidence used by M4C (``deployments.component_scheme`` is NOT used by M4C and is
    left as the M2 extractors would have it)."""
    d = dataset()
    d["deployments"][0]["component_scheme"] = scheme
    d["source_registry"] += [_src(S_CSV, "syn_export.csv", "instantel_csv_full_header"),
                             _src(S_XLSX, "syn_book.xlsx", "spreadsheet_xlsx")]
    d["source_event_associations"] += [
        {"event_id": EV1, "source_id": s, "association_basis": "user_assigned_folder",
         "corroboration_status": "not_assessed", "corroboration_evidence": None, "first_run_id": "r1"}
        for s in (S_CSV, S_XLSX)]
    if second_deployment:
        d["instruments"].append({"instrument_id": INSTR2, "vendor": "synvendor", "model": None,
                                 "serial_number": "SYN0002"})
        d["deployments"].append({"deployment_id": DEP2, "event_id": EV1, "instrument_id": INSTR2,
                                 "recording_count": 1, "has_waveform": False, "component_scheme": scheme})
    rows, extra = [], []
    for x in measurements:
        if isinstance(x, tuple):
            rows.append(x[0])
            if x[1] is not None:
                extra.append(x[1])
        else:
            rows.append(x)
    d["deployment_measurements"] = rows
    d["measurement_reconciliation"] = list(reconciliation)
    d["field_assertions"] = [a for a in d["field_assertions"] if a["assertion_id"] != "a03"] + extra + list(assertions)
    if scheme:
        d["field_assertions"] += [sensor_check(ch) for ch in scheme.split("|")]
    return d


def sensor_check(ch: str, *, src: str = S_REPORT, dep: str = DEP) -> dict:
    """Instantel PDF Sensor Check result of one geophone channel (as the M2 extractor records it)."""
    return transcription(f"sensor_check_result.{ch}", "Passed", None, src=src, entity_id=dep,
                         locator="pdf:p1:Sensor Check", normalized=None)


def channel_header(line: str, *, src: str, dep: str = DEP) -> dict:
    """NOMIS printed channel header line (field ``channel_names``, as the M3 extractor records it)."""
    return transcription("channel_names", line, None, src=src, entity_id=dep, locator="pdf:p1:channel header",
                         normalized=None)


def standard() -> dict[str, list]:
    """Report + export of recording R1, a waveform-derived peak, M2 row, two transcriptions (synthetic values)."""
    return build(
        measurements=[reported("Tran", "ppv", "0.125", "in/s"), reported("Vert", "ppv", "0.250", "in/s"),
                      reported("Long", "ppv", "0.050", "in/s"), reported("VectorSum", "vector_sum", "0.300", "in/s"),
                      reported("Tran", "ppv", "0.1250", "in/s", src=S_CSV),
                      reported("Vert", "ppv", "0.260", "in/s", src=S_CSV),
                      derived("Tran", "ppv", 0.1251)],
        reconciliation=[recon("Tran", "ppv", 0.125, 0.1251, 0.0011, "match_within_precision")],
        assertions=[transcription("report.vibration_reading", "0.250 in/s", "in/s"),
                    transcription("report.vibration_reading", "0.25 in/s 12 Hz (Vert)", "in/s", src=S_XLSX,
                                  entity_type="event", entity_id=EV1, locator="xlsx:'Hoja'!B7")])


def by_outcome(rows, **kw) -> list[dict]:
    return [r for r in rows if all(r[k] == v for k, v in kw.items())]


def decision_fp(ctx: EvidenceContext, *, version: str, kind: str, key: str, dimension: str, person: str,
                evidence_type: str = "comparison_record", action: str = "verify") -> dict[str, Any]:
    fp = ctx.fingerprint(version, dimension, kind, key)
    return {"submission_id": uuid.uuid4().hex, "action": action, "target_kind": kind, "target_key": key,
            "target_event_id": ctx.target_event(kind, key), "dimension": dimension, "outcome_value": None,
            "person_id": person, "claimed_role": None, "reasoning": f"synthetic {action}",
            "evidence": [{"evidence_type": evidence_type, "source_id": S_REPORT, "locator": None,
                          "external_reference": None, "description": "synthetic"}],
            "fingerprint_version": fp.version, "evidence_fingerprint": fp.fingerprint,
            "evidence_items": [dict(i) for i in fp.items], "supersedes": [], "withdraws": None, "reaffirms": None,
            "decided_at": None}


def deep(d):
    return copy.deepcopy(d)
