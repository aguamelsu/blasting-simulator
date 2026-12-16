"""Population assessment of one snapshot (M6, M7): what evidence exists, what is established and what is not.

Everything is computed from the snapshot tables and their eligibility results; nothing is decided, converted or edited
here. Every count names its grain, counts of different grains are never added together, and evidence whose file
content was replaced (superseded) or is no longer present (retained) is counted apart from current evidence, so that
it cannot inflate a population.

Currency (``eligibility.currency``) is read from each eligibility result, which follows the selected evidence AND the
evidence it relies on. Historical qualification (``status``) and qualification for current research
(``current_research_status``, rule set er2) are reported separately; a snapshot written under er1 has no current
qualification and says ``not_evaluated``. A newer file is NOT thereby a correction.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from typing import Any, Iterable

from .eligibility import currency as C
from .eligibility import rules as R
from .eligibility import validity as V
from .eligibility.er4 import NOT_REPRESENTABLE, representable
from .extractors import register_xlsx
from .extractors.common import fold

CURRENT, RETAINED, SUPERSEDED = C.CURRENT, C.RETAINED, C.SUPERSEDED
NOT_EVALUATED = "not_evaluated"
# mutually exclusive states of one vibration entry (``competing_assertions`` only exists at the row-key grain)
ENTRY_STATUSES = ("numeric", "zero_placeholder", "marker", "missing", "malformed", "qualified", "negative",
                  "formula_error", "formula_without_cached_value", "ambiguous_columns")
COMPETING = "competing_assertions"
BLOCKING_ROLES = ("exclusion", "missing_evidence", "conflicting_evidence")     # what keeps a target from eligible
CELL = re.compile(r"xlsx:'(.*)'!([A-Z]+)(\d+)$")
LIMITATIONS = (
    "A register row is a documentary transcription: it names no receiver or instrument and takes no part in physical "
    "identity, association or primary eligibility.",
    "Register row keys group repeated assertions; they are not counts of blasts, events or observations.",
    "Historical qualification (status) does not look at source currency; only current_research_status does. Nothing "
    "establishes that a newer file is a correction, so replaced evidence is neither retired nor ranked.",
    "A maximum component PPV reported directly and one derived from components of the same recording are not "
    "reconciled by any rule.",
    "Documents that no extractor reads (including predictions printed as images) contribute no value.",
    "Without authorised human verification no observation can reach primary or benchmarking eligibility; this "
    "assessment records no decision.",
    "No sample-size, prediction-error, safety or statistical acceptance threshold is defined here.",
)
FUNNEL = (("all documentary measurement items", "pop.numerical_measurements", False),
          ("numerical value", "pop.numerical_measurements", True),
          ("and established unit", "pop.established_units", True),
          ("and established quantity", "pop.established_quantity", True))


def _counts(values: Iterable[Any]) -> dict[str, int]:
    return dict(sorted(Counter(str(v) for v in values).items()))


class _Index:
    def __init__(self, t: dict[str, list[dict[str, Any]]]):
        self.t = t
        self.paths = C.source_currencies(t.get("source_paths", []))
        self.rule_set = next((r["rule_set"] for r in t.get("eligibility_rule_sets", [])
                              if r["rule_kind"] == "rule_set"), "er1")
        self.reasons = {R.RULE_SET_2: R.REASONS_2, R.RULE_SET_3: R.REASONS_3,
                        R.RULE_SET_4: R.REASONS_4, R.RULE_SET_5: R.REASONS_5}.get(self.rule_set, R.REASONS)
        in_events = {p["source_id"] for p in t.get("source_paths", []) if p["event_id"] is not None}
        self.historical = {p["source_id"] for p in t.get("source_paths", [])} - in_events    # belong to no event
        self.items = {i["item_id"]: i for i in t.get("measurement_characteristics", [])}
        self.assertions = {a["assertion_id"]: a for a in t.get("field_assertions", [])}
        self.recordings = {r["recording_id"]: r for r in t.get("recordings", [])}
        self.predictions = {p["prediction_id"]: p for p in t.get("predictions", [])}
        self.waveforms = {w["waveform_id"]: w for w in t.get("waveform_registry", [])}
        self.deployment_sources: dict[str, set[str]] = defaultdict(set)
        for m in t.get("deployment_measurements", []):
            self.deployment_sources[m["deployment_id"]].add(m["source_id"])
        for r in self.recordings.values():
            self.deployment_sources[r["legacy_deployment_id"]] |= set(json.loads(r["source_ids_json"]))
        self.rows = {(r["source_id"], r["sheet_name"], r["source_row"]): r
                     for r in t.get("historical_measurements", [])}

    def currency(self, source_id: str) -> str:
        return self.paths.get(source_id, C.UNRESOLVED)

    def of_result(self, r: dict[str, Any]) -> str:
        """The persisted currency; for a snapshot without it, the conservative combination of the target's sources."""
        return r.get("evidence_currency") or C.combine(
            self.target_sources(r["target_kind"], r["target_key"]), (), self.paths)

    def target_sources(self, kind: str, key: str) -> set[str]:
        if kind == "source_document":
            return {key}
        if kind == "measurement_item":
            return {self.items[key]["source_id"]} if key in self.items else set()
        if kind == "recording":
            r = self.recordings.get(key)
            return set(json.loads(r["source_ids_json"])) if r else set()
        if kind == "receiver_deployment":
            return self.deployment_sources.get(key, set())
        if kind == "prediction":
            return {self.predictions[key]["source_id"]} if key in self.predictions else set()
        if kind == "waveform":
            w = self.waveforms.get(key)
            return ({w["source_id"]} | set(filter(None, (w.get("duplicate_source_ids") or "").split("|")))) if w else set()
        return set()

    def item_row(self, item: dict[str, Any]) -> tuple[str, str, int] | None:
        """(source, sheet, row) of a register transcription item."""
        if item["evidence_role"] != "historical_register_transcription":
            return None
        a = self.assertions.get(item["assertion_id"])
        m = CELL.match(a["locator"]) if a else None
        return (item["source_id"], m.group(1), int(m.group(3))) if m else None


def _row_key(r: dict[str, Any]) -> tuple[str, ...]:
    """Which rows assert the same documentary entry: worksheet, date, time and bank label AS WRITTEN. A grouping for
    counting repeated assertions, never an identity of a blast."""
    return (r["sheet_name"], fold(r["date_original"] or ""), fold(r["detonation_time_original"] or ""),
            fold(r["bank_label"] or ""))


def _signature(r: dict[str, Any]) -> str:
    return json.dumps([r["vibration_reported_value"], r["vibration_unit_original"], r["frequency_hz"],
                       r["dyno_prediction_reported"],
                       sorted(f for f in (r["quality_flags"] or "").split("|") if f.startswith("vibration_"))])


def _flags(r: dict[str, Any]) -> set[str]:
    return set((r["quality_flags"] or "").split("|"))


def _vibration_columns(r: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """(header, cell) of every vibration column of a register row."""
    original = json.loads(r["original_values_json"])
    return [(header, original["cells"].get(letter) or {}) for letter, header in sorted(original["headers"].items())
            if (hit := register_xlsx.column_of(header)) and hit[0] == "vibration"]


def _vibration_cell(r: dict[str, Any]) -> tuple[str | None, str]:
    """(column header, entry status) of the vibration value of a register row."""
    columns = _vibration_columns(r)
    if len(columns) > 1:
        return None, "ambiguous_columns"
    header, cell = columns[0] if columns else (None, {})
    return header, cell.get("status", "missing")


def _vibration_entries(x: _Index) -> dict[str, Any]:
    """Vibration entries of current sources, in exclusive states, at the assertion grain and at the row-key grain."""
    rows: Counter = Counter()
    by_key: dict[tuple, set[tuple]] = defaultdict(set)
    malformed: set[tuple] = set()
    for (sid, _sheet, _row), r in x.rows.items():
        if x.currency(sid) != CURRENT:
            continue
        status = _vibration_cell(r)[1]
        rows[status] += 1
        by_key[_row_key(r)].add((status, json.dumps([cell.get("value") for _h, cell in _vibration_columns(r)]),
                                 r["vibration_unit_original"]))
        if "date_malformed" in _flags(r):
            malformed.add(_row_key(r))
    keys = Counter(next(iter(found))[0] if len(found) == 1 else COMPETING for found in by_key.values())
    return {
        "grain": "current sources; row_assertions counts one row of one source, distinct_row_keys counts one "
                 "worksheet, date, time and bank label however many rows assert it (competing_assertions: they state "
                 "different entries and none is chosen). A malformed date is not a vibration state",
        "row_assertions": {**{s: rows[s] for s in ENTRY_STATUSES}, "total": sum(rows.values())},
        "distinct_row_keys": {**{s: keys[s] for s in ENTRY_STATUSES + (COMPETING,)}, "total": len(by_key)},
        "distinct_row_keys_with_malformed_date": len(malformed),
    }


def _inventory(x: _Index) -> dict[str, Any]:
    t = x.t
    assertions = t.get("field_assertions", [])
    excluded = _counts(a["value_normalized"] for a in assertions if a["field_name"] == "register.excluded_row")
    unresolved = Counter(a["value_normalized"] for a in assertions
                         if a["field_name"] == "register.unresolved_compilation_row")
    return {
        "content_identities": len(t["source_registry"]),
        "occurrences_by_path_status": _counts(p["path_status"] for p in t.get("source_paths", [])),
        "sources_by_currency": _counts(x.currency(s["source_id"]) for s in t["source_registry"]),
        "sources_without_occurrence_record": sum(s["source_id"] not in x.paths for s in t["source_registry"]),
        "sources_by_document_type": _counts(s["doc_type"] for s in t["source_registry"]),
        "sources_by_parse_status": _counts(s["parse_status"] for s in t["source_registry"]),
        "open_ingestion_failures_by_code": _counts(f["code"] for f in t.get("ingestion_failures", [])
                                                   if f["status"] == "open"),
        "open_flags_by_code": _counts(f["code"] for f in t.get("review_flags", []) if f["status"] == "open"),
        "worksheets_by_classification": _counts(a["value_normalized"] for a in assertions
                                                if a["field_name"] == "register.sheet_classification"),
        "register_rows_examined": len(x.rows) + sum(excluded.values()),
        "register_rows_extracted": len(x.rows),
        "register_rows_excluded_by_reason": excluded,
        "register_rows_with_malformed_date": sum("date_malformed" in (r["quality_flags"] or "").split("|")
                                                 for r in x.rows.values()),
        "register_rows_with_repeated_columns": sum(any(f.endswith("_column_repeated") for f in _flags(r))
                                                   for r in x.rows.values()),
        "register_repeated_column_mappings": _counts(a["value_normalized"] for a in assertions
                                                     if a["field_name"] == "register.repeated_column"),
        "register_unrecognised_column_headers": sum(a["field_name"] == "register.unrecognised_column"
                                                    for a in assertions),
        "register_compilation_rows": {
            "redundant": sum(int(a["value_normalized"]) for a in assertions
                             if a["field_name"] == "register.compilation_redundant_rows"),
            "differs_from_period_sheet_rows": unresolved["differs_from_period_sheet_rows"],
            "no_matching_period_sheet_row": unresolved["no_matching_period_sheet_row"]},
    }


def _documentary_rows(x: _Index) -> dict[str, Any]:
    by_sheet: dict[tuple[str, str], Counter] = defaultdict(Counter)
    by_period: dict[str, dict[str, Any]] = {}
    keys: dict[str, dict[tuple, dict[str, list[str]]]] = {c: defaultdict(lambda: defaultdict(list))
                                                          for c in C.CURRENCIES}
    currency_counts: Counter = Counter()
    for (sid, sheet, _row), r in x.rows.items():
        currency = x.currency(sid)
        currency_counts[currency] += 1
        keys[currency][_row_key(r)][sid].append(_signature(r))
        value = r["vibration_reported_value"] is not None
        add = Counter(rows=1, numeric_vibration=int(value),
                      unit_documented=int(value and r["vibration_unit_status"] == "documented"),
                      unit_unconfirmed=int(value and r["vibration_unit_status"] != "documented"),
                      supplier_predictions=int(r["dyno_prediction_reported"] is not None))
        by_sheet[(sid, sheet)].update(add)
        if currency == CURRENT:
            period = str(r["measurement_date"])[:4] if r["measurement_date"] else "undated"
            p = by_period.setdefault(period, {"count": Counter(), "keys": set()})
            p["count"].update(add)
            p["keys"].add(_row_key(r))

    names = {s["source_id"]: s["first_file_name"] for s in x.t["source_registry"]}
    fields = ("rows", "numeric_vibration", "unit_documented", "unit_unconfirmed", "supplier_predictions")
    current = keys[CURRENT]
    differing = lambda sources: len({tuple(sorted(v)) for v in sources.values()}) > 1     # noqa: E731
    flat = lambda sources: sorted(s for v in sources.values() for s in v)                 # noqa: E731
    return {
        "grain": "register row assertion (one row of one source); a distinct row key = worksheet, date, time and bank "
                 "label as written. Neither is a blast, an event or a physical observation",
        "row_assertions_by_currency": dict(sorted(currency_counts.items())),
        "distinct_row_keys_current": len(current),
        "distinct_row_keys_only_retained": len(set(keys[RETAINED]) - set(current)),
        "distinct_row_keys_only_superseded": len(set(keys[SUPERSEDED]) - set(current) - set(keys[RETAINED])),
        "keys_asserted_by_several_current_sources": sum(len(s) > 1 for s in current.values()),
        "keys_with_differing_values_between_current_sources": sum(differing(s) for s in current.values()),
        "keys_with_several_rows_in_one_source": sum(any(len(v) > 1 for v in s.values()) for s in current.values()),
        "keys_whose_superseded_value_differs_from_current": sum(
            not set(flat(keys[SUPERSEDED][k])) <= set(flat(current[k])) for k in set(keys[SUPERSEDED]) & set(current)),
        "by_source_and_worksheet": [
            {"file_name": names.get(sid), "source_id_prefix": sid[:12], "sheet": sheet, "currency": x.currency(sid),
             **{f: c[f] for f in fields}} for (sid, sheet), c in sorted(by_sheet.items(), key=lambda kv: (
                 kv[0][1], str(names.get(kv[0][0])), kv[0][0]))],
        "by_period": [{"period": k, "row_assertions": v["count"]["rows"], "distinct_row_keys": len(v["keys"]),
                       **{f: v["count"][f] for f in fields if f != "rows"}} for k, v in sorted(by_period.items())],
    }


def _populations(x: _Index) -> list[dict[str, Any]]:
    by_rule: dict[str, list[dict[str, Any]]] = defaultdict(list)
    carried: dict[str, set[tuple[str, str]]] = defaultdict(set)          # result -> (reason, role)
    for z in x.t.get("eligibility_reasons", []):
        carried[z["result_id"]].add((z["reason_code"], z["reason_role"]))
    for r in x.t["eligibility_results"]:
        by_rule[r["rule_id"]].append(r)
    out = []
    for rule_id in R.RULE_IDS:
        results = by_rule.get(rule_id, [])
        statuses: dict[str, Counter] = defaultdict(Counter)
        research: Counter = Counter()
        families: dict[str, Counter] = defaultdict(Counter)
        reasons: Counter = Counter()
        eligible_rows: dict[str, list[tuple]] = defaultdict(list)
        for r in results:
            currency = x.of_result(r)
            statuses[currency][r["status"]] += 1
            research[r.get("current_research_status") or NOT_EVALUATED] += 1
            if currency in (SUPERSEDED, RETAINED):               # wholly replaced or removed: not listed
                continue
            for code, role in carried[r["result_id"]]:
                reasons[(r["status"], role, code)] += 1
            if currency == CURRENT and r["target_kind"] == "measurement_item":
                item = x.items[r["target_key"]]
                families[item["quantity_family"] or "undefined"][r["status"]] += 1
                row = x.item_row(item)
                if r["status"] == "eligible" and row in x.rows:
                    eligible_rows[item["quantity_family"] or "undefined"].append(
                        (_row_key(x.rows[row]), item["quantity_id"]))
        entry = {"rule_id": rule_id, "grain": R.RULES[rule_id]["grain"], "denominator": len(results),
                 # a rule may also list targets it does not apply to, at another grain: they are never hidden in one count
                 "targets_by_grain": dict(sorted(Counter(r["target_kind"] for r in results).items())),
                 "by_currency": {k: dict(sorted(v.items())) for k, v in sorted(statuses.items())},
                 "current_research": dict(sorted(research.items())),
                 "reasons": [{"status": s, "role": o, "reason": c, "targets": n}
                             for (s, o, c), n in sorted(reasons.items())]}
        if families:
            entry["current_by_quantity_family"] = {k: dict(sorted(v.items())) for k, v in sorted(families.items())}
        if eligible_rows:
            entry["register_transcriptions_current"] = {
                k: {"eligible_assertions": len(v), "eligible_distinct_row_keys": len(set(v))}
                for k, v in sorted(eligible_rows.items())}
        out.append(entry)
    return out


def _funnel(x: _Index) -> dict[str, Any]:
    eligible = defaultdict(set)
    targets = set()
    for r in x.t["eligibility_results"]:
        if r["rule_id"].startswith("pop.") and r["target_kind"] == "measurement_item":
            if x.of_result(r) != CURRENT:
                continue
            targets.add(r["target_key"])
            if r["status"] == "eligible":
                eligible[r["rule_id"]].add(r["target_key"])
    families = {}
    for family in sorted({x.items[k]["quantity_family"] or "undefined" for k in targets}):
        steps, left = [], {k for k in targets if (x.items[k]["quantity_family"] or "undefined") == family}
        for label, rule, narrows in FUNNEL:
            if narrows:
                left &= eligible[rule]
            steps.append({"filter": label, "rule_id": rule if narrows else None, "count": len(left)})
        families[family] = steps
    return {"grain": "measurement_item of current sources, one funnel per quantity family", "families": families,
            "note": "filters are applied in the order listed; each count is a subset of the one above"}


def _measurement(x: _Index) -> dict[str, Any]:
    items = [i for i in x.items.values() if x.currency(i["source_id"]) == CURRENT]
    maximum = [i for i in items if i["quantity_id"] == "max_component_ppv"]
    return {
        "grain": "measurement_item of current sources (documentary assertions and values derived from them)",
        "current_items": len(items),
        "current_by_evidence_role": _counts(i["evidence_role"] for i in items),
        "current_by_quantity": _counts(i["quantity_id"] or "undefined" for i in items),
        "current_by_unit_status": _counts(i["unit_status"] for i in items),
        "current_max_component_ppv": {
            "direct_instrument_reported": sum(i["item_kind"] == "measurement" for i in maximum),
            "derived_from_components": sum(i["item_kind"] == "derived" for i in maximum),
            "documentary_transcription": sum(i["item_kind"] == "assertion" for i in maximum)},
        "comparisons_by_outcome": _counts(c["outcome"] for c in x.t.get("comparisons", [])),
    }


def _physical(x: _Index) -> dict[str, Any]:
    t = x.t
    groups = [r for r in x.recordings.values() if r["record_scope"] == "candidate_group"]
    effective = t.get("recording_deployment_effective", [])
    primary = [r for r in t["eligibility_results"] if r["rule_id"] == "primary_event_receiver_ppv"]
    qualified = Counter({c: 0 for c in C.CURRENCIES})
    for r in primary:
        if r["status"] == "eligible":
            qualified[x.of_result(r)] += 1
    research = (NOT_EVALUATED if any(r.get("current_research_status") is None for r in primary) else
                sum(r["current_research_status"] == "eligible" for r in primary))

    def established(rule: str) -> int:
        return sum(r["rule_id"] == rule and r["status"] == "eligible" for r in t["eligibility_results"])

    return {
        "events": len(t["events"]),
        "candidate_recording_groups": len(groups),
        "candidate_recording_groups_by_identity_status": _counts(r["identity_status"] for r in groups),
        "recordings_with_established_event_association": established("pop.event_association"),
        "established_recordings": sum(bool(e["identity_established"]) and e["effective_status"] != "not_in_effect"
                                      for e in effective),
        "receiver_deployments": len(t.get("receiver_deployments", [])),
        "recordings_with_established_deployment_association": established("pop.deployment_association"),
        "recording_associations_by_effective_status": _counts(e["effective_status"] for e in effective),
        "deployments_with_several_recordings": sum(r["n_candidates"] > 1 for r in primary),
        "deployments_with_distinct_target_values": sum(
            "multiple_distinct_numerical_values" in r["reason_codes_json"] for r in primary),
        "qualified_primary_observations": dict(qualified),                 # historical, by evidence currency
        "current_research_qualified_primary_observations": research,
    }


def _supplier(x: _Index) -> dict[str, Any]:
    predictions = list(x.predictions.values())
    current = [p for p in predictions if x.currency(p["source_id"]) == CURRENT]
    rows = [r for (sid, _s, _r), r in x.rows.items()
            if r["dyno_prediction_reported"] is not None and x.currency(sid) == CURRENT]
    benchmarks = [r for r in x.t["eligibility_results"] if r["rule_id"] == "supplier_benchmarking"]
    verified = {r["target_key"] for r in benchmarks if "pairing_human_verified" in r["reason_codes_json"]}
    unread = [s["doc_type"] for s in x.t["source_registry"]
              if s["source_id"] in x.historical and s["parse_status"] != "parsed"
              and x.currency(s["source_id"]) == CURRENT]
    return {
        "grain": "documented prediction (a benchmark, never a measurement); counterparts are candidates only",
        "predictions_by_currency": _counts(x.currency(p["source_id"]) for p in predictions),
        "current_by_provider": _counts(p["provider_label"] or "not_identified" for p in current),
        "current_by_origin": _counts(p["prediction_origin"] for p in current),
        "current_with_established_unit": sum(bool(p["unit_original"]) for p in current),
        "current_with_documented_quantity": sum(bool(p["quantity_id"]) for p in current),
        "current_independence": _counts(p["independence_status"] for p in current),
        "current_distinct_register_row_keys": len({_row_key(r) for r in rows}),   # copies assert the same rows
        "current_same_row_measured_value_present":sum(r["vibration_reported_value"] is not None for r in rows),
        "current_without_same_row_measured_value": sum(r["vibration_reported_value"] is None for r in rows),
        "pairing_claims": len(x.t.get("prediction_pairings", [])),
        "current_pairings_human_verified": sum(p["prediction_id"] in verified for p in current),
        "eligible_benchmarks": _counts(x.of_result(r) for r in benchmarks
                                       if r["status"] == "eligible" and r["target_kind"] == "prediction"),
        "current_research_eligible_benchmarks": (
            NOT_EVALUATED if any(r.get("current_research_status") is None for r in benchmarks) else
            sum(r["current_research_status"] == "eligible" and r["target_kind"] == "prediction" for r in benchmarks)),
        "current_historical_documents_registered_only": _counts(unread),
    }


# what would have to be supplied for a blocked target; a reason not listed is answered by its own definition
NEEDED = {
    "unit_": "a primary record that states the unit, or an authorised human verification of it",
    "quantity_definition": "a source that defines the physical quantity (component, maximum component or vector sum)",
    "physical_validity": "an authorised engineering verification of the physical observation",
    "event_association": "content that ties the record to the event, or an authorised verification of the association",
    "recording_": "evidence that identifies the acquisition (serial, trigger time, waveform), or a human identity decision",
    "deployment_": "evidence of which receiver deployment the recording belongs to, or an authorised selection",
    "no_recording_for_deployment": "an instrument record of this deployment",
    "no_established_recording": "an instrument record of this deployment with established identity and association",
    "value_": "the original instrument record behind the stated value; the stated value itself is never corrected",
    "target_value_invalid": "the original instrument record behind the stated value",
    "component_": "the original instrument record with the complete set of components",
    "competing_target": "an explanation of the contradicting values from the source of the record",
    "multiple_distinct_numerical_values": "an authorised determination of which value applies (none is chosen here)",
    "repeated_": "an explanation of the repeated or differing records; no selection rule is approved",
    "distance_": "one documented distance definition with its unit for the deployment",
    "geographic_": "documented coordinates with their reference, and an authorised verification",
    "independence_": "a statement of how the prediction was produced and that it did not use the measurement",
    "prediction_": "the supplier's definition of the predicted quantity, unit and provider",
    "pairing_": "documentation that names which measurement the prediction belongs to, and a verification of it",
    "no_measured_counterpart": "a qualified measurement for the predicted receiver and event",
    "measured_counterpart": "qualification of the paired measurement (see the primary population)",
    "sampling_rate": "the sampling rate from the recording instrument",
    "amplitude_unit": "the amplitude unit of each channel from the instrument or its configuration",
    "waveform_": "the instrument record that identifies the waveform and its deployment",
    "evidence_": "confirmation of which file version is valid (a newer file is not assumed to correct an older one)",
}


def _needed(x: _Index, reason: str) -> str:
    return next((text for prefix, text in NEEDED.items() if reason.startswith(prefix)),
                x.reasons.get(reason, reason))


def _evidence_needed(x: _Index, populations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for p in populations:
        if p["rule_id"].startswith("pop.") or p["rule_id"] == "source_inventory":
            continue
        for r in p["reasons"]:
            if r["status"] != "eligible" and r["role"] in BLOCKING_ROLES:
                out.append({"population": p["rule_id"], "status": r["status"], "reason": r["reason"],
                            "targets": r["targets"], "needed": _needed(x, r["reason"])})
    return out


def _value_status(x: _Index, item: dict[str, Any]) -> str:
    """The validity of an item's value; a derived value is no better than its components."""
    own = V.value_status(item)
    parts = ([x.items[k] for k in json.loads(item["derived_from_json"]) if k in x.items]
             if item["derived_from_json"] else [])
    if own in (V.VALID, V.ZERO_UNCONFIRMED):
        if any(_value_status(x, i) in V.INVALID | {V.NEGATIVE_UNDOCUMENTED, NOT_REPRESENTABLE, "invalid_component"} for i in parts):
            return "invalid_component"
        if x.rule_set in (R.RULE_SET_4, R.RULE_SET_5) and not all(representable(i) for i in [item, *parts]):
            return NOT_REPRESENTABLE
    return own


def _value_validity(x: _Index) -> dict[str, Any]:
    items = [i for i in x.items.values() if x.currency(i["source_id"]) == CURRENT]
    status = {i["item_id"]: _value_status(x, i) for i in items}
    by_quantity: dict[str, Counter] = defaultdict(Counter)
    for i in items:
        by_quantity[i["quantity_id"] or "undefined"][status[i["item_id"]]] += 1
    return {
        "grain": "measurement_item of current sources",
        "current_by_status": _counts(status.values()),
        "current_by_quantity": {q: dict(sorted(c.items())) for q, c in sorted(by_quantity.items())},
    }


def research_access(database: Any, governance: Any = None) -> dict[str, dict[str, Any]]:
    """What validated research access serves today for every specification: a dataset state, or the refusal."""
    from . import research

    out = {}
    for name in research.SPECS:
        try:
            ds = research.validated(database, name, governance=governance)
            out[name] = {"state": ds.status, "rows": len(ds.rows)}
        except research.ResearchError as exc:
            out[name] = {"state": f"refused:{type(exc).__name__}", "rows": 0}
    return out


def _summary(x: _Index, physical: dict[str, Any], supplier: dict[str, Any], inventory: dict[str, Any],
             operational: dict[str, Any] | str) -> list[dict[str, Any]]:
    """One row per category, each at its own grain. Rows of different grains are never added or nested."""
    items = [i for i in x.items.values() if x.currency(i["source_id"]) == CURRENT]
    status = {i["item_id"]: _value_status(x, i) for i in items}

    def eligible(rule: str) -> set[str]:
        return {r["target_key"] for r in x.t["eligibility_results"] if r["rule_id"] == rule and r["status"] == "eligible"}

    units, quantities = eligible("pop.established_units"), eligible("pop.established_quantity")
    valid = [k for k, s in status.items() if s == V.VALID]
    item = "measurement_item of current sources"
    rows = [
        ("source_inventory", "content identity of a registered source", inventory["content_identities"]),
        ("documentary_assertions", item + " transcribed or stated, not derived",
         sum(i["item_kind"] != "derived" for i in items)),
        ("numerical_representations", item + " holding a number in any form",
         sum(s != V.NO_VALUE for s in status.values())),
        ("physically_valid_numbers", item + " whose number is valid for its quantity (not thereby observed)", len(valid)),
        ("valid_numbers_with_established_unit", item, sum(k in units for k in valid)),
        ("valid_numbers_with_established_quantity_and_unit", item, sum(k in units and k in quantities for k in valid)),
        ("recordings_with_established_event_association", "candidate recording group",
         physical["recordings_with_established_event_association"]),
        ("established_recording_identities", "recording", physical["established_recordings"]),
        ("recordings_with_established_deployment", "candidate recording group",
         physical["recordings_with_established_deployment_association"]),
        ("historically_qualified_primary_observations", "receiver_deployment",
         sum(physical["qualified_primary_observations"].values())),
        ("currently_qualified_primary_observations", "receiver_deployment",
         physical["current_research_qualified_primary_observations"]),
        ("operationally_validated_rows", "row of a validated dataset (primary_ppv)",
         NOT_EVALUATED if operational == NOT_EVALUATED else operational.get("primary_ppv", {}).get("rows", 0)),
        ("independent_supplier_predictions", "documented prediction with documented independence",
         sum(n for k, n in supplier["current_independence"].items() if k != "not_documented")),
    ]
    return [{"category": c, "grain": g, "count": n} for c, g, n in rows]


def _to_confirm(x: _Index, documentary: dict[str, Any], populations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Open items only the responsible engineer can close, each with its grain and count."""
    sets: dict[str, set] = defaultdict(set)
    categories: dict[str, str] = {}

    def note(category: str, item: str, key: tuple) -> None:
        sets[item].add(key)
        categories[item] = category

    for (sid, sheet, _row), r in x.rows.items():
        if x.currency(sid) != CURRENT:
            continue
        key = _row_key(r)
        header, status = _vibration_cell(r)
        flags = _flags(r)
        where = f"column '{header}' of worksheet '{sheet}'"
        if r["vibration_reported_value"] is not None:
            if r["vibration_unit_status"] != "documented":
                note("unit_of_register_values_not_stated",
                     f"unit of the values under {where} is not stated: confirm it from a primary record", key)
            if header and register_xlsx.quantity_of(header) != "max_component_ppv":
                note("quantity_of_register_column_not_defined",
                     f"physical quantity of {where} is not defined (component, maximum component or vector sum)", key)
            note("register_rows_name_no_receiver", "register rows name no receiver or instrument: associate with "
                 "primary evidence before any event-receiver use", key)
        elif status == "ambiguous_columns":
            note("repeated_vibration_columns", f"worksheet '{sheet}' has several vibration columns: confirm what each "
                 "one reports and which applies", key)
        elif status != "missing":
            note("non_numeric_vibration_entries",
                 f"vibration entries of worksheet '{sheet}' written as {status}: confirm what they mean", key)
        if "date_malformed" in flags or "date_year_differs_from_sheet_name" in flags:
            note("register_dates_to_check",
                 f"dates of worksheet '{sheet}' that are malformed or outside the sheet's year", key)
    out = [{"category": categories[item], "item": item, "count": len(found),
            "grain": "distinct register row key (current sources)"} for item, found in sorted(sets.items())]
    unresolved = sum(a["field_name"] == "register.unresolved_compilation_row" and x.currency(a["source_id"]) == CURRENT
                     for a in x.assertions.values())
    if unresolved:
        out.append({"category": "compilation_rows_not_reconciled", "item": "compilation worksheet rows that differ "
                    "from, or are missing in, the period worksheets: confirm which is correct (nothing was chosen)",
                    "count": unresolved, "grain": "compilation row of one source"})
    for field, item in (
            ("keys_with_differing_values_between_current_sources", "register entries whose values differ between "
             "current sources: confirm which is correct (nothing was chosen)"),
            ("keys_whose_superseded_value_differs_from_current", "register entries whose values differ from a replaced "
             "version of the file: confirm whether this is a correction"),
            ("keys_with_several_rows_in_one_source", "register entries repeated within one source with the same date, "
             "time and bank: confirm whether they are distinct blasts")):
        if documentary[field]:
            out.append({"category": field, "item": item, "count": documentary[field],
                        "grain": "distinct register row key"})
    current = [p for p in x.predictions.values() if x.currency(p["source_id"]) == CURRENT]
    for count, category, item in (
            (sum(p["independence_status"] == "not_documented" for p in current), "prediction_independence",
             "independence of the predictions from the measurements is not documented"),
            (sum(not p["unit_original"] for p in current), "prediction_unit", "unit of the predictions is not stated"),
            (sum(not p["quantity_id"] for p in current), "prediction_quantity",
             "quantity definition of the predictions is not stated"),
            (sum(p["prediction_origin"] == "unidentified" for p in current), "prediction_origin",
             "who made the predictions is not stated")):
        if count:
            out.append({"category": category, "item": item, "count": count, "grain": "documented prediction"})
    primary = next(p for p in populations if p["rule_id"] == "primary_event_receiver_ppv")
    for r in primary["reasons"]:
        if r["status"] != "eligible" and r["role"] in BLOCKING_ROLES:
            out.append({"category": r["reason"],
                        "item": f"primary PPV observation {r['status']}: {x.reasons.get(r['reason'], r['reason'])}",
                        "count": r["targets"], "grain": "receiver_deployment (reasons overlap)"})
    return out


def assess(tables: dict[str, list[dict[str, Any]]], basis: dict[str, Any] | None = None,
           operational: dict[str, Any] | None = None) -> dict[str, Any]:
    """The assessment of one dataset (pure and independent of row order)."""
    x = _Index(tables)
    documentary = _documentary_rows(x)
    populations = _populations(x)
    inventory, physical, supplier = _inventory(x), _physical(x), _supplier(x)
    access = NOT_EVALUATED if operational is None else operational
    return {
        "basis": basis or {},
        "approval_status": f"development assessment; eligibility rules {x.rule_set} are unapproved and not "
                           "scientific approval of any observation",
        "rule_set": x.rule_set,
        "summary": _summary(x, physical, supplier, inventory, access),
        "source_inventory": inventory,
        "value_validity": _value_validity(x),
        "operational": access,
        "evidence_needed": _evidence_needed(x, populations),
        "documentary_rows": documentary,
        "vibration_entries": _vibration_entries(x),
        "measurement": _measurement(x),
        "measurement_funnel": _funnel(x),
        "physical": physical,
        "supplier": supplier,
        "populations": populations,
        "to_confirm": _to_confirm(x, documentary, populations),
        "limitations": list(LIMITATIONS),
    }


# --------------------------------------------------------------------------- #
# Markdown (the same figures, for reading)
# --------------------------------------------------------------------------- #
def _table(rows: list[dict[str, Any]], columns: list[str]) -> list[str]:
    if not rows:
        return ["(none)", ""]
    text = lambda v: str(v).replace("|", "\\|")                                           # noqa: E731
    return ["| " + " | ".join(columns) + " |", "|" + "---|" * len(columns),
            *("| " + " | ".join(text(r.get(c, "")) for c in columns) + " |" for r in rows), ""]


def _facts(section: dict[str, Any], skip: tuple[str, ...] = ()) -> list[str]:
    return _table([{"figure": k, "value": json.dumps(v, ensure_ascii=False) if isinstance(v, dict) else v}
                   for k, v in section.items() if k not in skip], ["figure", "value"])


def _sections_m7(a: dict[str, Any]) -> list[str]:
    v, access = a["value_validity"], a["operational"]
    return ["## Summary by category", "", "Each row has its own grain; rows are not added or nested.", "",
            *_table(a["summary"], ["category", "grain", "count"]),
            "## Value validity", "", v["grain"], "",
            *_table([{"quantity": q, "statuses": json.dumps(s)} for q, s in v["current_by_quantity"].items()],
                    ["quantity", "statuses"]),
            "## Research access", "",
            *(["not evaluated for this report", ""] if access == NOT_EVALUATED else
              _table([{"specification": k, **s} for k, s in access.items()], ["specification", "state", "rows"])),
            "## Evidence needed", "",
            *_table(a["evidence_needed"], ["population", "status", "reason", "targets", "needed"])]


def markdown(a: dict[str, Any]) -> str:
    d = a["documentary_rows"]
    lines = ["# Population assessment", "", a["approval_status"], "",
             "Counts of different grains are never added. Reason counts overlap. Retained and superseded evidence is "
             "shown apart from current evidence.", ""]
    lines += _facts(a["basis"]) if a["basis"] else []
    lines += _sections_m7(a)
    lines += ["## Source inventory", "", *_facts(a["source_inventory"])]
    lines += ["## Documentary register rows", "", d["grain"], "",
              *_facts(d, ("grain", "by_source_and_worksheet", "by_period"))]
    fields = ["rows", "numeric_vibration", "unit_documented", "unit_unconfirmed", "supplier_predictions"]
    lines += ["### By source and worksheet", "",
              *_table(d["by_source_and_worksheet"], ["file_name", "source_id_prefix", "sheet", "currency", *fields])]
    lines += ["### By period (current sources)", "",
              *_table(d["by_period"], ["period", "row_assertions", "distinct_row_keys", *fields[1:]])]
    v = a["vibration_entries"]
    lines += ["## Vibration entries", "", v["grain"], "",
              *_table([{"entry": k, "row_assertions": v["row_assertions"].get(k, ""), "distinct_row_keys": n}
                       for k, n in v["distinct_row_keys"].items()], ["entry", "row_assertions", "distinct_row_keys"]),
              f"Distinct row keys with a malformed date (any vibration state): "
              f"{v['distinct_row_keys_with_malformed_date']}", ""]
    lines += ["## Measurement evidence", "", *_facts(a["measurement"])]
    f = a["measurement_funnel"]
    lines += [f"### Funnel ({f['grain']}; {f['note']})", "",
              *_table([{"quantity_family": k, **s} for k, steps in f["families"].items() for s in steps],
                      ["quantity_family", "filter", "count"])]
    lines += ["## Physical evidence", "", *_facts(a["physical"])]
    lines += ["## Supplier predictions", "", *_facts(a["supplier"])]
    lines += ["## Populations", "",
              "Each population has its own grain and denominator; they are not nested in one another.", ""]
    lines += ["Columns by evidence currency hold historical statuses. Only current_research qualifies an observation "
              "for current research.", ""]
    lines += _table([{"population": p["rule_id"], "grain": p["grain"],
                      "denominator": json.dumps(p["targets_by_grain"]),
                      **{c: json.dumps(p["by_currency"].get(c, {})) for c in C.CURRENCIES},
                      "current_research": json.dumps(p["current_research"])} for p in a["populations"]],
                    ["population", "grain", "denominator", *C.CURRENCIES, "current_research"])
    lines += ["### Measurement-item populations by quantity family (current sources)", ""]
    lines += _table([{"population": p["rule_id"], "quantity_family": k, "statuses": json.dumps(v)}
                     for p in a["populations"] for k, v in p.get("current_by_quantity_family", {}).items()],
                    ["population", "quantity_family", "statuses"])
    lines += ["### Eligible register transcriptions against distinct row keys (current sources)", "",
              "Several sources asserting one register entry are several assertions, not several entries.", ""]
    lines += _table([{"population": p["rule_id"], "quantity_family": k, **v}
                     for p in a["populations"] for k, v in p.get("register_transcriptions_current", {}).items()],
                    ["population", "quantity_family", "eligible_assertions", "eligible_distinct_row_keys"])
    lines += ["### Reasons (results not resting wholly on replaced or removed evidence; targets carrying each reason)", ""]
    lines += _table([{"population": p["rule_id"], **r} for p in a["populations"] for r in p["reasons"]],
                    ["population", "status", "role", "reason", "targets"])
    lines += ["## To be confirmed by the responsible engineer", "", *_table(a["to_confirm"], ["item", "count", "grain"])]
    lines += ["## Research limitations", "", *(f"* {text}" for text in a["limitations"]), ""]
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Counts only: no file name, source identifier, worksheet name, header text, label or value
# --------------------------------------------------------------------------- #
def aggregate(a: dict[str, Any]) -> dict[str, Any]:
    supplier = dict(a["supplier"])
    by_provider = supplier.pop("current_by_provider")
    supplier["current_with_identified_provider"] = sum(n for k, n in by_provider.items() if k != "not_identified")
    supplier["current_without_identified_provider"] = by_provider.get("not_identified", 0)
    documentary = {k: v for k, v in a["documentary_rows"].items() if k != "by_source_and_worksheet"}
    open_items: Counter = Counter()
    for c in a["to_confirm"]:                  # one row per category: its worksheets hold disjoint row keys
        open_items[(c["category"], c["grain"])] += c["count"]
    return {
        "content": "aggregate counts only, generated from one development snapshot",
        "rule_set": a["rule_set"],
        "schema_version": a["basis"].get("schema_version"),
        "approval_status": a["approval_status"],
        "summary": a["summary"],
        "value_validity": a["value_validity"],
        "operational": a["operational"],
        "evidence_needed": a["evidence_needed"],
        "source_inventory": a["source_inventory"],
        "vibration_entries": a["vibration_entries"],
        "documentary_rows": documentary,
        "measurement": a["measurement"],
        "measurement_funnel": a["measurement_funnel"],
        "physical": a["physical"],
        "supplier": supplier,
        "populations": [{k: v for k, v in p.items()} for p in a["populations"]],
        "to_confirm": [{"category": c, "count": n, "grain": g} for (c, g), n in sorted(open_items.items())],
        "limitations": a["limitations"],
    }


def markdown_aggregate(a: dict[str, Any]) -> str:
    g = aggregate(a)
    v = g["vibration_entries"]
    lines = ["# Population assessment (aggregate counts only)", "", g["approval_status"], "",
             f"Schema {g['schema_version']}, rule set {g['rule_set']}.", "",
             *_sections_m7(g),
             "## Source inventory", "", *_facts(g["source_inventory"]),
             "## Vibration entries", "", v["grain"], "",
             *_table([{"entry": k, "row_assertions": v["row_assertions"].get(k, ""), "distinct_row_keys": n}
                      for k, n in v["distinct_row_keys"].items()], ["entry", "row_assertions", "distinct_row_keys"]),
             f"Distinct row keys with a malformed date (any vibration state): "
             f"{v['distinct_row_keys_with_malformed_date']}", "",
             "## Documentary register rows", "", g["documentary_rows"]["grain"], "",
             *_facts(g["documentary_rows"], ("grain", "by_period")),
             "## Measurement evidence", "", *_facts(g["measurement"]),
             "## Physical evidence", "", *_facts(g["physical"]),
             "## Predictions", "", *_facts(g["supplier"]),
             "## Populations", ""]
    lines += _table([{"population": p["rule_id"], "grain": p["grain"],
                      "denominator": json.dumps(p["targets_by_grain"]),
                      "historical_status_by_currency": json.dumps(p["by_currency"]),
                      "current_research": json.dumps(p["current_research"])} for p in g["populations"]],
                    ["population", "grain", "denominator", "historical_status_by_currency", "current_research"])
    lines += ["## Open items", "", *_table(g["to_confirm"], ["category", "count", "grain"]),
              "## Research limitations", "", *(f"* {text}" for text in g["limitations"]), ""]
    return "\n".join(lines)
