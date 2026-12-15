"""Rule set ``er4``: ``er3`` with the corrections of the independent M7 review.

* physical amplitude needs a documented channel definition and a unit of that channel's quantity on every channel;
* a sampled signal needs a finite, positive sampling rate;
* a stated number that the floating-point output cannot hold is not a usable value.

``er3`` above is unchanged: snapshots written under it are re-evaluated with it."""

from __future__ import annotations

import math
from decimal import Decimal, InvalidOperation
from typing import Any

from ..measurement import quantities as Q
from . import rules as R
from . import validity as V
from .er3 import CODE, UNUSABLE, Evaluator3

NOT_REPRESENTABLE = "not_representable"


def representable(item: dict[str, Any]) -> bool:
    """False when a stated non-zero or finite number would become zero or infinity as a 64-bit float."""
    for text in (item["value_canonical_text"], item["value_text"]):
        if text is None:
            continue
        try:
            number = Decimal(text)
        except InvalidOperation:
            continue
        if number.is_finite():
            as_float = float(number)
            if math.isinf(as_float) or (as_float == 0.0 and number != 0):
                return False
    return True


def channel_problems(names: list[str], units: list[str]) -> list[str]:
    """Reason codes that keep a waveform's amplitudes from being physical quantities (empty: none)."""
    keys = [n.strip().lower() for n in names]
    if not keys or len(set(keys)) != len(keys) or any(k not in R.CHANNEL_QUANTITY for k in keys):
        return ["channel_definition_unknown"]
    if len(units) != len(names):
        return ["amplitude_unit_unknown"]
    rules = [Q.unit_rule(u.strip()) if u.strip() else None for u in units]
    if any(r is None for r in rules):
        return ["amplitude_unit_unknown"]
    if any(r[1] != R.CHANNEL_QUANTITY[k] for k, r in zip(keys, rules)):
        return ["amplitude_unit_incompatible"]
    return []


class Evaluator4(Evaluator3):
    rule_set = R.RULE_SET_4
    unusable = UNUSABLE | {NOT_REPRESENTABLE}
    codes = {**CODE, NOT_REPRESENTABLE: "value_not_representable"}

    def value_of(self, i: dict[str, Any]) -> str:
        own = super().value_of(i)
        if own in (V.VALID, V.ZERO_UNCONFIRMED) and not all(representable(x) for x in self.closure(i)):
            return NOT_REPRESENTABLE
        return own

    def _gate_value(self, res, status: str, *, physical: bool) -> None:
        if status == NOT_REPRESENTABLE:
            res.add("value_not_representable", "exclusion", "quantity", "A", "documented_source_assertion")
            return
        super()._gate_value(res, status, physical=physical)

    def primary_targets(self, res, its):
        valid, explained = super().primary_targets(res, its)
        usable = [i for i in valid if self.value_of(i) != NOT_REPRESENTABLE]
        if len(usable) != len(valid):
            res.add("value_not_representable", "exclusion", "quantity",
                    R.level("primary_event_receiver_ppv", "quantity"), "missing")
            return usable, True
        return valid, explained

    def waveform_rules(self) -> None:
        super().waveform_rules()
        for w in self.waveforms:
            wid = w["waveform_id"]
            amplitude = self.results[("waveform_signal/physical_amplitude", wid)]
            for key in [k for k in amplitude.reasons if k[0] in ("amplitude_units_established",
                                                                  "amplitude_unit_unknown")]:
                del amplitude.reasons[key]
            names = [x for x in (w["channel_names"] or "").split("|") if x]
            units = w["channel_units"].split("|") if w.get("channel_units") else []
            problems = channel_problems(names, units)
            if not problems:
                amplitude.add("amplitude_units_established", "inclusion", None, None, "documented_source_assertion")
            for code in problems:
                if code == "amplitude_unit_incompatible":
                    amplitude.add(code, "conflicting_evidence", None, None, "conflicting_evidence")
                else:
                    amplitude.add(code, "missing_evidence", None, None, "missing")
            rate = w.get("sample_rate_hz")
            if rate is not None and math.isinf(rate) and rate > 0:
                sampled = self.results[("waveform_signal/sampled_signal", wid)]
                sampled.reasons.pop(("sampling_rate_established", "inclusion", None), None)
                sampled.add("sampling_rate_invalid", "missing_evidence", None, None, "missing")
