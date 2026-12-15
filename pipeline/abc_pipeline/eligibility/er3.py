"""Rule set ``er3``: ``er2`` with the validity of every value gated in every population that serves values.

``er2`` refused invalid values only for the primary target. Under ``er3`` an invalid value is also kept out of the
numerical, unit and descriptive populations, and stays listed - with its status - in the documentary inventory
(``pop.value_assertions``)."""

from __future__ import annotations

from typing import Any

from . import rules as R
from . import validity as V
from .er2 import Evaluator2
from .evaluate import ITEM_EVID, Res, _pick

CODE = {V.UNPARSEABLE: "value_unparseable", V.NON_FINITE: "value_non_finite", V.NEGATIVE: "value_negative_magnitude",
        V.NEGATIVE_UNDOCUMENTED: "value_sign_not_interpretable", V.ZERO_UNCONFIRMED: "value_zero_unconfirmed"}
INVALID_COMPONENT = "invalid_component"
UNUSABLE = V.INVALID | {V.NEGATIVE_UNDOCUMENTED, INVALID_COMPONENT}


class Evaluator3(Evaluator2):
    rule_set = R.RULE_SET_3
    unusable = UNUSABLE          # successors extend these two; er3 itself is unchanged
    codes = CODE

    def value_of(self, i: dict[str, Any]) -> str:
        """The item's own status; a derived value is no better than the components it was computed from."""
        own = V.value_status(i)
        if own in (V.VALID, V.ZERO_UNCONFIRMED) and i["derived_from_json"]:
            if any(V.value_status(x) in V.INVALID | {V.NEGATIVE_UNDOCUMENTED} for x in self.closure(i)[1:]):
                return INVALID_COMPONENT
        return own

    def _gate_value(self, res: Res, status: str, *, physical: bool) -> None:
        """``physical``: the population serves physical observations, not merely numbers."""
        if status in (V.VALID, V.NO_VALUE):
            return
        if status == INVALID_COMPONENT:
            res.add("component_value_invalid", "exclusion", "quantity", "A", "documented_source_assertion")
        elif status in V.INVALID:
            res.add(CODE[status], "exclusion", "quantity", "A", "documented_source_assertion")
        elif status == V.NEGATIVE_UNDOCUMENTED:
            res.add(CODE[status], "missing_evidence", "quantity", "A", "missing")
        else:   # a documentary zero: no governance target can verify a document assertion as a physical measurement
            res.add("value_zero_unconfirmed", "missing_evidence" if physical else "limitation",
                    "measurement_validity_physical", "H", "missing")

    def item_rules(self) -> None:
        super().item_rules()
        for iid, i in sorted(self.items.items()):
            status = self.value_of(i)
            inventory = Res("pop.value_assertions", "measurement_item", iid, i["event_id"])
            if i["item_kind"] == "derived":
                inventory.add("derived_value_not_an_independent_assertion", "not_applicable")
            elif status == V.NO_VALUE:
                inventory.add("no_numerical_value", "exclusion")
            else:
                inventory.add("value_assertion_listed", "inclusion", None, None, "documented_source_assertion")
                if status in self.codes:
                    inventory.add(self.codes[status], "limitation", None, None, "documented_source_assertion")
            inventory.evid = {"item": _pick(i, ITEM_EVID)}
            inventory.chars = {"item": iid, "quantity_id": i["quantity_id"], "value_status": status}
            self.put(inventory)
            for rule in ("pop.numerical_measurements", "pop.established_units"):
                self._gate_value(self.results[(rule, iid)], status, physical=False)
            quantity = self.results[("pop.established_quantity", iid)]
            if status in self.unusable:
                quantity.add(self.codes.get(status, "component_value_invalid"), "limitation", None, None,
                             "documented_source_assertion")
            self._gate_value(self.results[("descriptive_vibration/documentary_assertion", iid)], status, physical=True)

    def sources_rules(self) -> None:
        super().sources_rules()
        for sid in self.sources:
            if any(self.value_of(i) in self.unusable for i in self.items_by_source.get(sid, [])):
                self.results[("source_inventory", sid)].add("invalid_value_in_document", "limitation", None, None,
                                                            "documented_source_assertion")

    def recording_rules(self) -> None:
        super().recording_rules()
        for rid in self.in_effect:
            res = self.results[("descriptive_vibration/physical_observation", rid)]
            members = [i for i in self.items_by_row.get(rid, []) if i["quantity_family"] == "vibration_velocity"
                       and i["sensor_class"] == "geophone"]
            if any(self.value_of(i) in self.unusable for i in members):
                res.add("recording_has_invalid_value", "limitation", None, None, "documented_source_assertion")
