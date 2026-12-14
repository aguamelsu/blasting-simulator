"""Rule set ``er2``: ``er1`` with the corrections of the independent M6 review.

* a primary maximum component PPV needs a finite, non-negative canonical value from an instrument report or from a
  derivation whose components are all valid; an invalid candidate is never dropped to make another one qualify;
* a prediction whose maker is not identified is unresolved, never a supplier benchmark;
* every result carries the currency of its evidence and, separately from its historical ``status``, whether it is
  qualified for current research."""

from __future__ import annotations

import json
import math
from collections import defaultdict
from typing import Any

from . import currency as C
from . import rules as R
from .evaluate import DISTANCE_FIELDS, Evaluator, Res, _dec

DERIVED_ROLE = ("derived", "derived_from_instrument_report", "derived_by_rule")
REPORTED_ROLE = ("measurement", "instrument_report", "defined_by_source_label")


def invalid_number(item: dict[str, Any]) -> bool:
    """A particle-velocity magnitude that is negative or not finite, as stated or as converted."""
    for value in (item["value_original_f64"], item["value_canonical"]):
        if value is not None and (not math.isfinite(value) or value < 0):
            return True
    text = item["value_canonical_text"]
    if text is None:
        return False
    number = _dec(text)
    return number is None or number < 0


class Evaluator2(Evaluator):
    rule_set = R.RULE_SET_2

    def __init__(self, data, m4c, m4d, evaluation=None, decision_evidence=()):
        super().__init__(data, m4c, m4d, evaluation)
        self.currencies = C.source_currencies(data.get("source_paths", []))
        self.cited: dict[str, set[str]] = defaultdict(set)          # decision -> sources it cites as evidence
        for row in decision_evidence:
            if row["source_id"]:
                self.cited[row["entry_id"]].add(row["source_id"])

    # ------------------------------------------------------------------ the numerical target
    def primary_targets(self, res: Res, its):
        stated = [i for i in its if i["quantity_id"] == "max_component_ppv" and i["item_kind"] in ("derived", "measurement")]
        bad_components = [i for i in its if i["quantity_id"] == "component_ppv" and invalid_number(i)]
        valid, invalid, unqualified = [], [], []
        for i in stated:
            role = (i["item_kind"], i["evidence_role"], i["quantity_status"])
            if any(invalid_number(x) for x in self.closure(i)):
                invalid.append(i)
            elif role in (DERIVED_ROLE, REPORTED_ROLE):
                valid.append(i)
            else:
                unqualified.append(i)

        def say(code, role, items):
            names = ", ".join(sorted(i["item_id"] for i in items))
            res.add(code, role, "quantity", R.level("primary_event_receiver_ppv", "quantity"),
                    "conflicting_evidence" if role == "conflicting_evidence" else "missing",
                    detail=f"{R.REASONS_2[code]} (items: {names})")

        if bad_components:
            say("component_value_invalid", "conflicting_evidence" if valid else "exclusion", bad_components)
        if valid and (invalid or bad_components):
            say("competing_target_invalid", "conflicting_evidence", invalid or bad_components)
        if invalid and not valid:
            say("target_value_invalid", "exclusion", invalid)
        if unqualified:
            say("target_not_qualified", "missing_evidence", unqualified)
        return valid, bool(invalid or unqualified or bad_components)

    def check_values(self, res: Res, distinct):
        if not distinct:
            res.add("no_canonical_target", "missing_evidence", "quantity",
                    R.level("primary_event_receiver_ppv", "quantity"), "missing")

    def origin_gate(self, res: Res, pr):
        if pr["prediction_origin"] == "unidentified":
            res.add("prediction_origin_unidentified", "missing_evidence", None, "A", "missing")
            return True
        return super().origin_gate(res, pr)

    # ------------------------------------------------------------------ currency
    def _item_sources(self, items) -> set[str]:
        return {x["source_id"] for i in items for x in self.closure(i) if x["source_id"]}

    def _recording_sources(self, rids) -> set[str]:
        return {s for r in rids for s in json.loads(self.recs[r]["source_ids_json"])}

    def _primary_sources(self, did: str) -> tuple[set[str], set[str], set[str]]:
        """(sources of the selected values, sources relied on, decisions applied) of a deployment's primary result."""
        res = self.results.get(("primary_event_receiver_ppv", did))
        if res is None:
            return set(), set(), set()
        rids = [c["recording"] for c in res.ident.get("candidates", [])]
        members = [i for r in rids for i in self.items_by_row.get(r, [])]
        selected = [self.items[i] for i in res.chars.get("max_component_ppv_items", [])]
        compared = {c[side] for i in (selected or members) for x in self.closure(i)
                    for c in self.comps_of.get(x["item_id"], []) for side in ("item_a_id", "item_b_id")}
        targets = self._item_sources(selected or members) or self._recording_sources(rids)
        support = self._recording_sources(rids) | self._item_sources(members) | \
            self._item_sources(self.items[i] for i in compared if i in self.items)
        decisions = {i for r in rids for i in json.loads(self.eff[r]["identity_basis_decision_ids_json"])}
        for x in (selected or members):
            for c in self.comps_of.get(x["item_id"], []):
                decisions |= set(self.human("comparison", c["comparison_id"], "measurement_validity_numerical")[1])
        return targets, support, decisions | self._applied(res)

    @staticmethod
    def _applied(res: Res) -> set[str]:
        return {i for reason in res.reasons.values() for i in reason["ids"]}

    def _sources(self, res: Res) -> tuple[set[str], set[str], set[str]]:
        kind, key = res.kind, res.key
        if kind == "source_document":
            return {key}, set(), set()
        if kind == "measurement_item":
            return self._item_sources([self.items[key]]), set(), self._applied(res)
        if kind == "waveform":
            w = next(w for w in self.waveforms if w["waveform_id"] == key)
            return {w["source_id"]} | set(filter(None, (w.get("duplicate_source_ids") or "").split("|"))), set(), set()
        if kind == "recording":
            support = self._recording_sources([key])
            used = res.chars.get("qualifying_items") or res.chars.get("members") or []
            return (self._item_sources(self.items[i] for i in used) or support, support,
                    self._applied(res) | set(json.loads(self.eff[key]["identity_basis_decision_ids_json"])))
        if kind == "receiver_deployment":
            targets, support, decisions = self._primary_sources(key)
            if res.rule_id == "distance_vibration/default":
                distances = {a["source_id"] for a in self.assertions if a["field_name"] in DISTANCE_FIELDS
                             and a["entity_type"] == "deployment" and a["entity_id"] == key}
                targets, support = targets | distances, support
            return targets, support, decisions | self._applied(res)
        # a benchmark: the prediction AND the measured counterpart are the evidence
        prediction = {self.predictions[key]["source_id"]}
        claims = [p for p in self.pairings if p["prediction_id"] == key]
        did = res.chars.get("deployment_id")
        if not did:
            return prediction, {c["source_id"] for c in claims if c["source_id"]}, self._applied(res)
        targets, support, decisions = self._primary_sources(did)
        support |= {c["source_id"] for c in claims if c["deployment_id"] == did and c["source_id"]}
        return prediction | targets, support, decisions | self._applied(res)

    def qualify(self, res: Res) -> dict[str, Any]:
        targets, support, decisions = self._sources(res)
        cited = {s for d in decisions for s in self.cited.get(d, ())}
        found = C.combine(targets, support | cited, self.currencies)
        if found != C.CURRENT:
            code = {C.MIXED: "evidence_mixed_currency", C.UNRESOLVED: "evidence_currency_unresolved"}.get(
                found, f"evidence_{found}")
            res.add(code, "limitation", None, None, "missing")
        status = res.status()
        return {"evidence_currency": found,
                "current_research_status": "unresolved" if status == "eligible" and found != C.CURRENT else status}
