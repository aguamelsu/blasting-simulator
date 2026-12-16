"""Purpose-specific research eligibility (M4E, rule set ``er1``).

``build(data, m4c, m4d, evaluation)`` is a pure, deterministic function of the schema-3 tables (plus the optional
prediction tables), the M4C tables, the M4D tables and a lifecycle evaluation of the governance ledger. It consumes
what M4B-M4D established (measurement characteristics, comparisons, effective recording identity, effective
deployment associations, evidence-link statuses, comparison identity applicability, scientific decisions) and adds no
parallel verification or identity system. It writes ``eligibility_rule_sets``, ``eligibility_results`` and
``eligibility_reasons``; excluded and unresolved observations are kept with their reasons.

A result is ``ineligible`` when an exclusion reason holds, ``unresolved`` when evidence is missing or conflicting,
``not_applicable`` when the rule does not apply to the observation, otherwise ``eligible``. Limitations stay attached.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from typing import Any

from ..governance import canonical
from ..identity.recordings import item_link_key
from ..measurement import quantities as Q
from . import rules as R
from .tables import RULE_SET

BLOCKING = ("rejected", "disputed", "stale", "review_required", "not_applicable")
DISTANCE_FIELDS = ("distance_to_source", "report.seismograph_distance", "seismograph_distance", "distance",
                   "gps_distance")
NUM_UNIT = re.compile(r"^\s*([+-]?\d+(?:\.\d+)?)\s*([A-Za-z]*)\s*$")
PRED_NUM_UNIT = re.compile(r"^\s*([+-]?\d+(?:\.\d+)?)\s*([A-Za-z/]*)\s*$")
REL_TOL = Decimal("1e-9")        # numerical-representation tolerance only (float formatting), never a physical threshold
ITEM_EVID = ("item_id", "item_kind", "measurement_key", "assertion_id", "derived_from_json", "event_id", "deployment_id",
             "recording_ref", "source_id", "waveform_id", "evidence_role", "acquisition_status", "quantity_id",
             "quantity_status", "quantity_family", "sensor_class", "channel_native", "value_text", "precision_status",
             "unit_original", "unit_status", "canonical_unit", "conversion_rule", "value_canonical_text")
REC_EVID = ("recording_id", "record_scope", "identity_status", "event_association_status", "source_basis_json",
            "source_ids_json", "legacy_deployment_id", "same_instrument_candidate_groups_in_event")
PRED_EVID = ("prediction_id", "prediction_origin", "provider_label", "independence_status", "source_id", "event_id",
             "locator", "quantity_id", "value_text", "unit_original", "target_description")
SRC_EVID = ("source_id", "doc_type", "parse_status")
WAVE_EVID = ("waveform_id", "event_id", "deployment_id", "deployment_link_status", "source_id", "duplicate_source_ids",
             "recording_ref", "n_samples", "sample_rate_hz", "expected_n_samples", "channel_names", "channel_units",
             "units_original", "content_fingerprint")
PAIR_EVID = ("pairing_id", "prediction_id", "deployment_id", "pairing_basis", "source_id", "locator")


def _pick(row: dict[str, Any], cols: tuple[str, ...]) -> dict[str, Any]:
    """The scientifically relevant columns of an evidence row (floats become exact text; no administrative metadata)."""
    out = {}
    for c in cols:
        v = row.get(c)
        out[c] = canonical.num(v) if isinstance(v, float) else v
    if "value_original_f64" in row:
        out["value_original_f64"] = canonical.num(row["value_original_f64"]) if row["value_original_f64"] is not None else None
    return out


def _dec(text: Any) -> Decimal | None:
    try:
        d = Decimal(str(text).strip())
    except (InvalidOperation, ValueError):
        return None
    return d if d.is_finite() else None


def _plain(d: Decimal) -> str:
    return format(d.normalize(), "f")


def _close(a: Decimal, b: Decimal) -> bool:
    return abs(a - b) <= REL_TOL * max(abs(a), abs(b))
# distance units: local, exact (the M4C unit rules cover velocity, frequency, pressure and small lengths only)
DISTANCE_UNITS = {"m": ("m", Decimal(1)), "meter": ("m", Decimal(1)), "meters": ("m", Decimal(1)),
                  "metre": ("m", Decimal(1)), "metres": ("m", Decimal(1)), "ft": ("m", Decimal("0.3048")),
                  "feet": ("m", Decimal("0.3048")), "foot": ("m", Decimal("0.3048"))}
PROVISIONAL_LINKS = ("transcription_single_reference", "waveform_amplitude_match")
UNSPECIFIED = ("vibration_velocity_unspecified", "frequency_unspecified", "air_overpressure_unspecified",
               "sound_level_unspecified")
EV_STATE = {"verified": "human_verified", "rejected": "human_rejected", "disputed": "conflicting_evidence",
            "stale": "stale_verification", "review_required": "review_required", "not_applicable": "not_applicable"}


def _ids(st: Any) -> list[str]:
    if st is None:
        return []
    return list(st.conflicting_ids if st.human_status == "disputed" else
                st.blocking_ids if st.human_status == "review_required" else st.active_ids)


class Res:
    """One result under construction."""

    def __init__(self, rule_id: str, kind: str, key: str, event_id: str | None = None):
        self.rule_id, self.kind, self.key, self.event_id = rule_id, kind, key, event_id
        self.reasons: dict[tuple, dict[str, Any]] = {}
        self.n_candidates, self.obs_key = 0, None
        self.chars: dict[str, Any] = {}
        self.ident: dict[str, Any] = {}
        self.dec: dict[str, Any] = {}
        self.evid: dict[str, Any] = {}          # the evidence consumed by the rule (hashed; never stored as a column)

    def add(self, code: str, role: str, dim: str | None = None, level: str | None = None, state: str | None = None,
            detail: str = "", ids: Any = ()) -> None:
        assert code in R.REASONS_5, code                  # each rule set's codes include the earlier ones
        k = (code, role, dim)
        row = self.reasons.setdefault(k, {"reason_code": code, "reason_role": role, "dimension": dim,
                                          "required_level": level, "actual_state": state,
                                          "detail": detail or R.REASONS_5[code], "ids": set()})
        row["ids"] |= set(ids)

    def roles(self) -> set[str]:
        return {r["reason_role"] for r in self.reasons.values()}

    def status(self) -> str:
        roles = self.roles()
        if "not_applicable" in roles:
            return "not_applicable"
        if "exclusion" in roles:
            return "ineligible"
        if roles & {"missing_evidence", "conflicting_evidence"}:
            return "unresolved"
        return "eligible"

    def codes(self, *roles: str) -> list[str]:
        return sorted({r["reason_code"] for r in self.reasons.values() if not roles or r["reason_role"] in roles})


class Evaluator:
    rule_set = RULE_SET

    def __init__(self, data: dict[str, list[dict[str, Any]]], m4c: dict[str, list[dict[str, Any]]],
                 m4d: dict[str, list[dict[str, Any]]], evaluation: Any = None):
        self.states = evaluation.states if evaluation is not None else {}
        self.effects = evaluation.effects if evaluation is not None else {}
        g = lambda n: data.get(n, [])  # noqa: E731
        self.sources = {r["source_id"]: r for r in g("source_registry")}
        self.deployments = {r["deployment_id"]: r for r in g("deployments")}
        self.waveforms = sorted(g("waveform_registry"), key=lambda w: w["waveform_id"])
        self.assertions = g("field_assertions")
        self.predictions = {r["prediction_id"]: r for r in g("predictions")}
        self.pairings = g("prediction_pairings")
        self.items = {r["item_id"]: r for r in m4c["measurement_characteristics"]}
        self.comps_of: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for c in m4c["comparisons"]:
            self.comps_of[c["item_a_id"]].append(c)
            self.comps_of[c["item_b_id"]].append(c)
        self.applic = {a["comparison_id"]: a for a in m4d["comparison_identity_applicability"]}
        self.recs = {r["recording_id"]: r for r in m4d["recordings"]}
        self.links = {(lk["evidence_kind"], lk["evidence_key"]): lk for lk in m4d["recording_evidence_links"]}
        self.eff = {e["recording_id"]: e for e in m4d["recording_deployment_effective"]}
        self.receivers = {d["deployment_id"]: d for d in m4d["receiver_deployments"]}
        self.children: dict[str, list[str]] = defaultdict(list)
        for r in self.recs.values():
            if r["parent_recording_id"]:
                self.children[r["parent_recording_id"]].append(r["recording_id"])
        self.in_effect = [rid for rid, e in sorted(self.eff.items()) if e["effective_status"] != "not_in_effect"]
        self.items_by_source: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.items_by_row: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.link_of_item: dict[str, dict[str, Any] | None] = {}
        for i in sorted(self.items.values(), key=lambda x: x["item_id"]):
            if i["source_id"]:
                self.items_by_source[i["source_id"]].append(i)
            lk = self.links.get(item_link_key(i))
            self.link_of_item[i["item_id"]] = lk
            row = self.row_of(lk)
            if row:
                self.items_by_row[row].append(i)
        self.results: dict[tuple[str, str], Res] = {}

    def qualify(self, res: Res) -> dict[str, Any]:
        """Extra result columns of the rule set; er1 has none."""
        return {}

    # ------------------------------------------------------------------ shared facts
    def row_of(self, lk: dict[str, Any] | None) -> str | None:
        """The recordings row IN EFFECT an evidence link resolves to (the group, or after a split the document's
        own candidate)."""
        if lk is None or not lk["recording_id"]:
            return None
        gid = lk["recording_id"]
        if self.eff.get(gid, {}).get("effective_status") != "not_in_effect":
            return gid
        for c in self.children.get(gid, []):
            if lk["source_id"] in json.loads(self.recs[c]["source_ids_json"]):
                return c
        return None

    def human(self, kind: str, key: str, dim: str) -> tuple[str, list[str]]:
        st = self.states.get((kind, key, dim))
        if st is None or st.human_status in ("no_human_decision", "value_selected"):
            return "none", []
        hs = st.human_status
        if hs == "review_required" and any(self.effects[i].effective_status == "stale" for i in st.blocking_ids
                                           if i in self.effects):
            hs = "stale"
        return hs, _ids(st)

    @staticmethod
    def combine(parts: list[tuple[str, list[str]]], any_verified: bool = False) -> tuple[str, list[str]]:
        ids = sorted({i for _s, x in parts for i in x})
        for s in ("disputed", "stale", "review_required", "rejected", "not_applicable"):
            if any(p[0] == s for p in parts):
                return s, sorted({i for st, x in parts if st == s for i in x})
        verified = [p[0] == "verified" for p in parts]
        if parts and (any(verified) if any_verified else all(verified)):
            return "verified", ids
        return "none", []

    def closure(self, item: dict[str, Any]) -> list[dict[str, Any]]:
        """The item plus the component items a derived value was computed from."""
        out = [item]
        if item["derived_from_json"]:
            out += [self.items[c] for c in json.loads(item["derived_from_json"]) if c in self.items]
        return out

    def unit_state(self, item: dict[str, Any]) -> tuple[str, list[str]]:
        parts = []
        for x in self.closure(item) if item["item_kind"] == "derived" else [item]:
            if x["item_kind"] == "measurement":
                parts.append(self.human("measurement", x["measurement_key"], "unit_verification"))
            elif x["item_kind"] == "assertion":
                parts.append(self.human("assertion", x["assertion_id"], "unit_verification"))
        return self.combine([p for p in parts]) if parts else ("none", [])

    def physical_state(self, item: dict[str, Any], did: str | None) -> tuple[str, list[str], int, int]:
        """(state, ids, verified components, components) for the physical validity of a derived value.

        Every contributing component needs its own active verification, or an active verification of the EFFECTIVE
        deployment covers the whole measurement set. One component never verifies the others. A broader verification
        applies only when the item belongs to the effective deployment (nothing is inherited after a reassignment);
        any blocking decision on a component or on the deployment blocks."""
        comps = [x for x in self.closure(item) if x["item_kind"] == "measurement"]
        parts = [self.human("measurement", x["measurement_key"], "measurement_validity_physical") for x in comps]
        dep = (self.human("deployment", did, "measurement_validity_physical")
               if did and item["deployment_id"] == did else ("none", []))
        n_ver = sum(p[0] == "verified" for p in parts)
        blocked = self.combine(parts + [dep])
        if blocked[0] not in ("verified", "none"):
            return blocked[0], blocked[1], n_ver, len(comps)
        if parts and n_ver == len(parts):
            return "verified", sorted({i for p in parts for i in p[1]}), n_ver, len(comps)
        if dep[0] == "verified":
            return "verified", dep[1], n_ver, len(comps)
        return "none", [], n_ver, len(comps)

    def event_state(self, rid: str) -> tuple[str, list[str]]:
        entries = json.loads(self.eff[rid]["blocking_decisions_json"])
        parts = []
        for e in entries:
            hs = e["human_status"]
            if hs == "review_required" and any(self.effects[i].effective_status == "stale" for i in e["decision_ids"]
                                               if i in self.effects):
                hs = "stale"
            parts.append(("none" if hs == "value_selected" else hs, e["decision_ids"]))
        return self.combine(parts, any_verified=True) if parts else ("none", [])

    def gate(self, res: Res, label: str, dim: str, level: str, human: tuple[str, list[str]], auto: bool | None,
             auto_state: str = "documented_source_assertion", conflict_code: str | None = None) -> None:
        if level == "-":
            return
        hs, ids = human
        if hs in BLOCKING:
            role = {"rejected": "exclusion", "disputed": "conflicting_evidence", "not_applicable": "not_applicable"
                    }.get(hs, "missing_evidence")
            suffix = {"rejected": "rejected", "disputed": "disputed", "stale": "verification_stale",
                      "review_required": "review_required", "not_applicable": "marked_not_applicable"}[hs]
            res.add(f"{label}_{suffix}", role, dim, level, EV_STATE[hs], ids=ids)
            return
        if hs == "verified":
            res.add(f"{label}_human_verified", "inclusion", dim, level, "human_verified", ids=ids)
            return
        if level == "H":
            res.add(f"{label}_not_human_verified", "missing_evidence", dim, level, auto_state if auto else "missing")
        elif auto:
            res.add(f"{label}_established",
                    "inclusion", dim, level, auto_state)
        elif auto is None and conflict_code:
            res.add(conflict_code, "conflicting_evidence", dim, level, "conflicting_evidence")
        else:
            res.add(f"{label}_not_established", "missing_evidence", dim, level, "missing")

    # ------------------------------------------------------------------ item-level checks
    @staticmethod
    def numeric(i: dict[str, Any]) -> bool:
        return i["value_canonical"] is not None or i["value_original_f64"] is not None or i["value_text"] is not None

    @staticmethod
    def quantity_ok(i: dict[str, Any]) -> bool:
        return i["quantity_status"] != "undocumented" and i["quantity_id"] not in UNSPECIFIED

    def unit_gate(self, res: Res, i: dict[str, Any], level: str) -> None:
        st = i["unit_status"]
        if st == "dimension_mismatch":
            res.add("unit_dimension_mismatch", "exclusion", "unit_verification", level, "documented_source_assertion")
            return
        human = self.unit_state(i)
        ok = st == "documented"
        if not ok and human[0] not in BLOCKING:
            res.add("unit_absent" if st == "absent" else "unit_unrecognised", "missing_evidence", "unit_verification",
                    level, "missing")
            return
        self.gate(res, "unit", "unit_verification", level, human, ok)

    def link_notes(self, res: Res, i: dict[str, Any]) -> None:
        lk = self.link_of_item.get(i["item_id"])
        if lk is None or not lk["recording_id"]:
            res.add("recording_not_identified", "limitation", None, None, "missing")
            return
        if lk["link_status"] in PROVISIONAL_LINKS or lk["link_depends_on_compared_values"]:
            res.add("recording_link_provisional", "limitation", None, None, "provisional_association")
        g = self.recs[lk["recording_id"]]
        if sum(b.startswith("states_") for b in json.loads(g["source_basis_json"]).values()) > 1:
            res.add("repeated_documentary_assertions_of_candidate_group", "limitation", None, None,
                    "documented_source_assertion")

    def disposed(self, c: dict[str, Any]) -> bool:
        """An inconsistent comparison is dispositioned only by a human rejection / not-applicable, or by a human
        verification the current identity supports (same-acquisition applicability)."""
        supported = self.applic.get(c["comparison_id"], {}).get("same_acquisition_supported", False)
        hs, _ = self.human("comparison", c["comparison_id"], "measurement_validity_numerical")
        return hs in ("rejected", "not_applicable") or (hs == "verified" and supported)

    def numerical_gate(self, res: Res, items: list[dict[str, Any]], level: str) -> None:
        if level == "-":
            return
        seen: set[str] = set()
        for it in items:
            for c in self.comps_of.get(it["item_id"], []):
                if c["comparison_id"] in seen:
                    continue
                seen.add(c["comparison_id"])
                supported = self.applic.get(c["comparison_id"], {}).get("same_acquisition_supported", False)
                hs, ids = self.human("comparison", c["comparison_id"], "measurement_validity_numerical")
                if c["outcome"] == "consistent":
                    res.add("numerical_agreement_supported" if supported else
                            "numerical_agreement_not_supported_by_identity", "inclusion" if supported else "limitation",
                            "measurement_validity_numerical", level, "numerical_compatibility")
                elif c["outcome"] == "inconsistent":
                    disposed = self.disposed(c)
                    if hs in ("verified",) and not supported:
                        res.add("numerical_verification_unsupported_by_identity", "limitation",
                                "measurement_validity_numerical", level, EV_STATE["verified"], ids=ids)
                    if not disposed:
                        res.add("numerical_discrepancy_open", "missing_evidence", "measurement_validity_numerical",
                                level, "conflicting_evidence", ids=ids)

    def put(self, res: Res) -> None:
        self.results[(res.rule_id, res.key)] = res

    # ------------------------------------------------------------------ populations and purposes
    def sources_rules(self) -> None:
        for sid, s in sorted(self.sources.items()):
            r = Res("pop.sources", "source_document", sid)
            r.add("source_registered", "inclusion", None, None, "documented_source_assertion")
            self.put(r)
            a = Res("source_inventory", "source_document", sid)
            a.add("source_included_in_inventory", "inclusion", None, None, "documented_source_assertion")
            its = self.items_by_source.get(sid, [])
            nums = [i for i in its if self.numeric(i)]
            if not nums:
                a.add("no_numerical_measurement_in_document", "limitation", None, None, "missing")
            if any(i["unit_status"] in ("absent", "unrecognised") for i in nums):
                a.add("unit_absent_or_unrecognised_in_document", "limitation", None, None, "missing")
            if any(not self.quantity_ok(i) for i in nums):
                a.add("quantity_undocumented_in_document", "limitation", None, None, "missing")
            if any(not self.link_of_item[i["item_id"]] or not self.link_of_item[i["item_id"]]["recording_id"]
                   for i in nums):
                a.add("recording_not_identified_in_document", "limitation", None, None, "missing")
            stats = {r_["event_association_status"] for r_ in self.recs.values()
                     if sid in json.loads(r_["source_ids_json"])}
            if "conflicting" in stats:
                a.add("event_association_conflicting_in_document", "limitation", None, None, "conflicting_evidence")
            if stats & {"user_assigned_folder", "uncorroborated"}:
                a.add("event_association_not_corroborated", "limitation", None, None, "provisional_association")
            if s["parse_status"] != "parsed":
                a.add("document_not_parsed", "limitation", None, None, "missing")
            a.chars = {"items": [i["item_id"] for i in its]}
            a.evid = {"source": _pick(s, SRC_EVID), "items": [_pick(i, ITEM_EVID) for i in its],
                      "events": sorted({(r_["recording_id"], r_["event_association_status"]) for r_ in self.recs.values()
                                        if sid in json.loads(r_["source_ids_json"])})}
            self.put(a)

    def item_rules(self) -> None:
        for iid, i in sorted(self.items.items()):
            ev = i["event_id"]
            n = Res("pop.numerical_measurements", "measurement_item", iid, ev)
            n.add("numerical_value_present" if self.numeric(i) else "no_numerical_value",
                  "inclusion" if self.numeric(i) else "exclusion", None, None,
                  "automatically_extracted" if self.numeric(i) else "missing")
            u = Res("pop.established_units", "measurement_item", iid, ev)
            if not self.numeric(i):
                u.add("no_numerical_value", "not_applicable")
            else:
                self.unit_gate(u, i, R.level("pop.established_units", "unit"))
            q = Res("pop.established_quantity", "measurement_item", iid, ev)
            if self.quantity_ok(i):
                q.add("quantity_defined", "inclusion", None, "A", "documented_source_assertion")
            else:
                q.add("quantity_definition_undocumented", "missing_evidence", None, "A", "missing")
            for r_ in (n, u, q):
                r_.evid = {"item": _pick(i, ITEM_EVID)}
                r_.chars = {"item": iid, "quantity_id": i["quantity_id"], "unit_status": i["unit_status"]}
                self.put(r_)
            d = Res("descriptive_vibration/documentary_assertion", "measurement_item", iid, ev)
            d.chars = {"item": iid, "quantity_id": i["quantity_id"], "canonical_unit": i["canonical_unit"],
                       "unit_status": i["unit_status"], "evidence_role": i["evidence_role"]}
            lk = self.link_of_item[iid]
            d.obs_key = self.row_of(lk)
            d.ident = {"link_status": lk["link_status"] if lk else None, "recording_row": d.obs_key}
            if i["item_kind"] == "derived":
                d.add("derived_value_not_an_independent_assertion", "not_applicable")
            elif i["quantity_family"] != "vibration_velocity" or i["sensor_class"] != "geophone":
                d.add("not_vibration_velocity_quantity", "not_applicable")
            else:
                if not self.numeric(i):
                    d.add("no_numerical_value", "exclusion")
                elif self.quantity_ok(i):
                    d.add("quantity_defined", "inclusion", "quantity", "A", "documented_source_assertion")
                else:
                    d.add("quantity_definition_undocumented", "missing_evidence", "quantity", "A", "missing")
                if self.numeric(i):
                    self.unit_gate(d, i, R.level(d.rule_id, "unit"))
                self.link_notes(d, i)
            lk = self.link_of_item.get(iid)
            d.evid = {"items": [_pick(x, ITEM_EVID) for x in self.closure(i)],
                      "link": [lk["link_status"], bool(lk["link_depends_on_compared_values"])] if lk else None}
            self.put(d)

    def recording_rules(self) -> None:
        doc = {k[1]: v for k, v in self.results.items() if k[0] == "descriptive_vibration/documentary_assertion"}
        for rid in self.in_effect:
            r, e = self.recs[rid], self.eff[rid]
            ev = r["event_id"]
            pe = Res("pop.event_association", "recording", rid, ev)
            self.event_gate(pe, rid, R.level("pop.event_association", "event"))
            pd = Res("pop.deployment_association", "recording", rid, ev)
            self.identity_gate(pd, rid, "A")
            if e["effective_status"] in ("confirmed", "automatic_single"):
                pd.add("deployment_association_human_verified" if e["effective_status"] == "confirmed" else
                       "deployment_association_provisional",
                       "inclusion" if e["effective_status"] == "confirmed" else "limitation", "deployment_identity",
                       "R", "human_verified" if e["effective_status"] == "confirmed" else "provisional_association")
            else:
                self.deployment_gate(pd, e, "R", report_gate=True)
            for x in (pe, pd):
                x.evid = {"recording": _pick(r, REC_EVID)}
                x.ident = self.ident_of(rid)
                self.put(x)
            members = [i for i in self.items_by_row.get(rid, []) if i["quantity_family"] == "vibration_velocity"
                       and i["sensor_class"] == "geophone" and i["item_kind"] != "derived"]
            b = Res("descriptive_vibration/physical_observation", "recording", rid, ev)
            b.ident, b.obs_key, b.n_candidates = self.ident_of(rid), rid, len(members)
            if not members:
                b.add("not_vibration_velocity_quantity", "not_applicable")
                self.put(b)
                continue
            self.identity_gate(b, rid, R.level(b.rule_id, "identity"))
            qual = []
            for i in members:
                dres = doc[i["item_id"]]
                lk = self.link_of_item[i["item_id"]]
                provisional = lk["link_status"] in PROVISIONAL_LINKS or lk["link_depends_on_compared_values"]
                if provisional:
                    b.add("recording_link_provisional", "limitation", None, None, "provisional_association")
                elif dres.status() == "eligible":
                    qual.append(i["item_id"])
            if not qual:
                b.add("no_qualifying_numerical_item", "missing_evidence", None, None, "missing")
                for i in members:
                    for c in doc[i["item_id"]].codes("exclusion", "missing_evidence"):
                        b.add(c, "limitation", None, None, "missing")
            b.chars = {"qualifying_items": qual, "members": [i["item_id"] for i in members]}
            b.evid = {"recording": _pick(r, REC_EVID), "members": [_pick(i, ITEM_EVID) for i in members],
                      "links": [[self.link_of_item[i["item_id"]]["link_status"],
                                 bool(self.link_of_item[i["item_id"]]["link_depends_on_compared_values"])]
                                for i in members]}
            self.put(b)

    def ident_of(self, rid: str) -> dict[str, Any]:
        e, r = self.eff[rid], self.recs[rid]
        return {"recording": rid, "scope": r["record_scope"], "identity_status": r["identity_status"],
                "identity_effective_status": e["identity_effective_status"],
                "identity_established": e["identity_established"], "effective_status": e["effective_status"],
                "status_reason": e["status_reason"], "effective_deployment_id": e["effective_deployment_id"],
                "candidate_groups_in_event": r["same_instrument_candidate_groups_in_event"]}

    def identity_gate(self, res: Res, rid: str, level: str) -> None:
        e = self.eff[rid]
        if level == "-":
            return
        st = e["identity_effective_status"]
        if e["identity_established"]:
            state = {"single_document": "documented_source_assertion",
                     "corroborated_by_acquisition_time": "metadata_corroboration"}.get(st, "human_verified")
            res.add("recording_identity_established", "inclusion", "deployment_identity", level, state)
            if st == "corroborated_by_acquisition_time":
                res.add("identity_metadata_corroboration_only", "limitation", "deployment_identity", level, state)
        elif st == "conflicting_evidence":
            res.add("recording_identity_conflicting", "conflicting_evidence", "deployment_identity", level,
                    "conflicting_evidence", ids=json.loads(e["identity_basis_decision_ids_json"]))
        else:
            res.add("recording_identity_unestablished", "missing_evidence", "deployment_identity", level, "missing",
                    ids=json.loads(e["identity_basis_decision_ids_json"]))

    def event_gate(self, res: Res, rid: str, level: str) -> None:
        r = self.recs[rid]
        stat = r["event_association_status"]
        auto = True if stat == "corroborated" else (None if stat == "conflicting" else False)
        state = "metadata_corroboration" if stat == "corroborated" else (
            "provisional_association" if stat in ("user_assigned_folder", "uncorroborated") else "conflicting_evidence")
        self.gate(res, "event_association", "event_association", level, self.event_state(rid), auto, state,
                  "event_association_conflicting")

    def deployment_gate(self, res: Res, e: dict[str, Any], level: str, report_gate: bool = False) -> None:
        reason = e["status_reason"]
        if e["effective_status"] in ("confirmed", "automatic_single"):
            if e["effective_status"] == "confirmed":
                res.add("deployment_association_human_verified", "inclusion", "deployment_identity", level, "human_verified",
                        ids=json.loads(e["basis_decision_ids_json"]))
            elif level == "H":
                res.add("deployment_association_not_human_verified", "missing_evidence", "deployment_identity", level,
                        "provisional_association")
            else:
                res.add("deployment_association_provisional", "limitation", "deployment_identity", level,
                        "provisional_association")
            return
        if reason.startswith(("event_association_", "recording_identity_")):
            if report_gate:                                      # the association population itself must say so
                res.add("deployment_association_gated_by_event_or_identity", "missing_evidence", "deployment_identity",
                        level, "missing", ids=json.loads(e["basis_decision_ids_json"]))
            return                                               # otherwise reported by the event / identity gates
        ids = json.loads(e["basis_decision_ids_json"])
        code, role, state = {
            "multiple_recordings_of_instrument_in_event": ("deployment_association_ambiguous_multiple_recordings",
                                                           "missing_evidence", "missing"),
            "association_rejected": ("deployment_association_rejected", "exclusion", "human_rejected"),
            "decision_disputed": ("deployment_association_disputed", "conflicting_evidence", "conflicting_evidence"),
            "decision_review_required": ("deployment_association_review_required", "missing_evidence", "review_required"),
            "selected_deployment_invalid": ("deployment_selection_invalid", "conflicting_evidence", "conflicting_evidence"),
            "decision_not_applicable": ("deployment_association_marked_not_applicable", "not_applicable", "not_applicable"),
            "superseded_by_split": ("deployment_association_ambiguous_multiple_recordings", "missing_evidence", "missing"),
        }.get(reason, ("deployment_association_ambiguous_multiple_recordings", "missing_evidence", "missing"))
        res.add(code, role, "deployment_identity", level, state, ids=ids)

    # ------------------------------------------------------------------ purpose C and D
    def receiver_rules(self) -> None:
        by_dep: dict[str, list[str]] = defaultdict(list)
        for rid in self.in_effect:
            e, r = self.eff[rid], self.recs[rid]
            by_dep[r["legacy_deployment_id"]].append(rid)
            if e["effective_deployment_id"] and e["effective_deployment_id"] != r["legacy_deployment_id"]:
                by_dep[e["effective_deployment_id"]].append(rid)
        for did, d in sorted(self.receivers.items()):
            self.primary(did, d, sorted(set(by_dep.get(did, []))))
            self.distance(did, d)

    def primary(self, did: str, d: dict[str, Any], cands: list[str]) -> None:
        rule = "primary_event_receiver_ppv"
        res = Res(rule, "receiver_deployment", did, d["event_id"])
        res.n_candidates = len(cands)
        res.ident = {"candidates": [self.ident_of(c) for c in cands]}
        lv = lambda dim: R.level(rule, dim)  # noqa: E731
        est = [c for c in cands if self.eff[c]["effective_status"] in ("confirmed", "automatic_single")
               and self.eff[c]["effective_deployment_id"] == did]
        rest = [c for c in cands if c not in est]
        if not cands:
            res.add("no_recording_for_deployment", "exclusion")
            self.put(res)
            return
        for c in rest:
            e = self.eff[c]
            self.identity_gate(res, c, lv("identity"))
            if e["status_reason"].startswith("event_association_"):
                self.event_gate(res, c, "A")
            self.deployment_gate(res, e, lv("deployment"))
        if not est:
            res.add("no_established_recording_in_deployment", "missing_evidence", "deployment_identity", None, "missing")
            res.evid = self.primary_evidence(cands, [])
            self.put(res)
            return
        res.evid = self.primary_evidence(cands, [])
        if len(est) > 1:
            res.add("repeated_recordings_no_selection_rule", "missing_evidence", "deployment_identity", None, "missing",
                    detail="established recordings: " + ", ".join(est))
            self.put(res)
            return
        if rest:
            res.add("additional_unresolved_recordings_in_deployment", "missing_evidence", "deployment_identity", None,
                    "missing")
        rid = est[0]
        res.obs_key = rid
        self.identity_gate(res, rid, lv("identity"))
        self.event_gate(res, rid, lv("event"))
        self.deployment_gate(res, self.eff[rid], lv("deployment"))
        its = self.items_by_row.get(rid, [])
        mx, explained = self.primary_targets(res, its)
        comps = [i for i in its if i["quantity_id"] == "component_ppv"]
        psv = [i for i in its if i["quantity_id"] == "peak_vector_sum"]
        unspec = [i for i in its if i["quantity_id"] == "vibration_velocity_unspecified"]
        if psv:
            res.add("peak_vector_sum_not_used", "limitation", "quantity", lv("quantity"), "documented_source_assertion")
        if not mx and explained:
            pass                                                 # the target rule already said why
        elif not mx:
            if comps:
                res.add("component_set_incomplete_or_ambiguous", "missing_evidence", "quantity", lv("quantity"), "missing")
            if unspec:
                res.add("quantity_definition_undocumented", "missing_evidence", "quantity", lv("quantity"), "missing")
            if comps or unspec:
                pass
            elif psv:
                res.add("peak_vector_sum_is_not_maximum_component", "exclusion", "quantity", lv("quantity"),
                        "documented_source_assertion")
            else:
                res.add("no_empirical_vibration_measurement", "exclusion", "quantity", lv("quantity"), "missing")
        else:
            res.add("quantity_defined", "inclusion", "quantity", lv("quantity"), "documented_source_assertion")
            vals = {_dec(i["value_canonical_text"]) for i in mx if i["value_canonical_text"] is not None}
            distinct = sorted({_plain(v) for v in vals if v is not None})
            res.chars = {"max_component_ppv_items": [i["item_id"] for i in mx], "canonical_unit": "in/s",
                         "values": distinct}
            for i in mx:
                self.unit_gate(res, i, lv("unit"))
                hs, ids, n_ver, n_all = self.physical_state(i, did)
                self.gate(res, "physical_validity", "measurement_validity_physical", lv("physical"), (hs, ids), False)
                if hs == "none" and n_ver:
                    res.add("physical_validity_partially_verified", "missing_evidence", "measurement_validity_physical",
                            lv("physical"), "missing", detail=f"{n_ver} of {n_all} contributing components verified")
            self.numerical_gate(res, [x for i in mx for x in self.closure(i)], lv("numerical"))
            if len(mx) > 1:
                self.repeated(res, mx)
            self.check_values(res, distinct)
            if len(distinct) > 1:      # a disposition of a discrepancy is not the selection of a numerical target
                res.add("multiple_distinct_numerical_values", "conflicting_evidence", "measurement_validity_numerical",
                        lv("numerical"), "conflicting_evidence")
        res.dec = {"event": list(self.event_state(rid)), "unit": [list(self.unit_state(i)) for i in mx]}
        res.evid = self.primary_evidence(est + rest, mx)
        self.put(res)

    def primary_targets(self, res: Res, its: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], bool]:
        """er1: (targets, whether an empty list has already been explained)."""
        # derived from a complete component set, or reported as such by an instrument (er1 'or reported as such');
        # a transcription (item_kind assertion) is never a primary value
        stated = [i for i in its if i["quantity_id"] == "max_component_ppv" and i["item_kind"] in ("derived", "measurement")]
        # a maximum of particle-velocity magnitudes cannot be negative: such a number is preserved, never a target
        mx = [i for i in stated if not (i["value_original_f64"] is not None and i["value_original_f64"] < 0)]
        if mx and len(mx) < len(stated):
            res.add("repeated_assertions_disagree", "conflicting_evidence", None, None, "conflicting_evidence")
        return mx, False

    def check_values(self, res: Res, distinct: list[str]) -> None:
        """er1 asks nothing more of the canonical values."""

    def primary_evidence(self, rids: list[str], mx: list[dict[str, Any]]) -> dict[str, Any]:
        """Evidence the primary rule consumed: recordings, their items and components, comparisons and applicability."""
        items: dict[str, dict[str, Any]] = {}
        for rid in rids:
            for i in self.items_by_row.get(rid, []):
                for x in self.closure(i):
                    items[x["item_id"]] = x
        for i in mx:
            for x in self.closure(i):
                items[x["item_id"]] = x
        comps = {}
        for iid in items:
            for c in self.comps_of.get(iid, []):
                comps[c["comparison_id"]] = c
        return {"recordings": [_pick(self.recs[r], REC_EVID) for r in sorted(rids)],
                "items": [_pick(items[k], ITEM_EVID) for k in sorted(items)],
                "comparisons": [{"comparison_id": k, "relationship": c["relationship"], "outcome": c["outcome"],
                                 "value_a_text": c["value_a_text"], "value_b_text": c["value_b_text"],
                                 "applicability": self.applic.get(k, {}).get("applicability"),
                                 "supported": bool(self.applic.get(k, {}).get("same_acquisition_supported"))}
                                for k, c in sorted(comps.items())]}

    def repeated(self, res: Res, mx: list[dict[str, Any]]) -> None:
        """Several documents state one established recording: they must agree, through the M4C comparisons of their
        components, under a same-acquisition reading the current identity supports. Nothing is averaged or chosen."""
        ok = True
        for k, a in enumerate(mx):
            for b in mx[k + 1:]:
                ca, cb = {x["item_id"] for x in self.closure(a)}, {x["item_id"] for x in self.closure(b)}
                cs = {c["comparison_id"]: c for it in ca for c in self.comps_of.get(it, [])
                      if {c["item_a_id"], c["item_b_id"]} & cb and {c["item_a_id"], c["item_b_id"]} & ca}
                if any(c["outcome"] == "inconsistent" and not self.disposed(c) for c in cs.values()):
                    res.add("repeated_assertions_disagree", "conflicting_evidence", None, None, "conflicting_evidence")
                    ok = False
                elif not cs or not all((c["outcome"] == "consistent" and self.applic.get(
                        c["comparison_id"], {}).get("same_acquisition_supported")) or c["outcome"] == "inconsistent"
                        for c in cs.values()):
                    res.add("repeated_assertions_unreconciled", "missing_evidence", None, None, "missing")
                    ok = False
        if ok:
            res.add("repeated_assertions_reconciled", "limitation", None, None, "numerical_compatibility")

    @staticmethod
    def distance_entry(a: dict[str, Any]) -> dict[str, Any]:
        """One distance assertion read ONCE: the original value with its original (or embedded) unit and, where it
        exists, the standardised value with its standardised unit. A standardised value is never combined with the
        original unit; when both representations exist they must agree. Originals are always preserved."""
        e = {"assertion_id": a["assertion_id"], "field": a["field_name"], "source_id": a["source_id"],
             "locator": a["locator"], "value_original": a["value_original"], "unit_original": a["unit_original"],
             "value_normalized": a["value_normalized"], "unit_standard": a["unit_standard"], "canonical_m": None,
             "problem": None}
        reps: list[Decimal] = []
        invalid = unit_unknown = False
        if a["value_original"] is not None:
            m = NUM_UNIT.match(str(a["value_original"]))
            num = _dec(m.group(1)) if m else None
            if num is None:
                invalid = True
            else:
                emb, uo = (m.group(2) or None), (a["unit_original"] or None)
                unit = uo or emb
                if uo and emb and uo.strip().lower() != emb.strip().lower():
                    e["problem"] = "inconsistent"
                u = DISTANCE_UNITS.get(unit.strip().lower()) if unit else None
                if u is None:
                    unit_unknown = True
                else:
                    reps.append(num * u[1])
        if a["value_normalized"] is not None:
            num = _dec(a["value_normalized"])
            if num is None:
                invalid = True
            else:
                unit = a["unit_standard"] or a["unit_original"]     # no standard unit: as extracted, in the original unit
                u = DISTANCE_UNITS.get(unit.strip().lower()) if unit else None
                if u is None:
                    unit_unknown = True
                else:
                    reps.append(num * u[1])
        if invalid or any(r < 0 for r in reps):
            e["problem"] = "invalid"
        elif not reps:
            e["problem"] = "unit_unknown" if unit_unknown else "invalid"
        elif len(reps) > 1 and not _close(reps[0], reps[1]):
            e["problem"] = "inconsistent"
        if e["problem"] is None:
            e["canonical_m"] = _plain(reps[0])
        if e["problem"] is None and reps and reps[0] == 0 and a["field_name"].endswith("gps_distance"):
            e["problem"], e["canonical_m"] = "placeholder", None
        return e

    def distance(self, did: str, d: dict[str, Any]) -> None:
        rule = "distance_vibration/default"
        res = Res(rule, "receiver_deployment", did, d["event_id"])
        prim = self.results[("primary_event_receiver_ppv", did)]
        res.n_candidates, res.ident = prim.n_candidates, prim.ident
        ps = prim.status()
        if ps != "eligible":
            res.add("primary_ppv_ineligible" if ps in ("ineligible", "not_applicable") else "primary_ppv_unresolved",
                    "exclusion" if ps in ("ineligible", "not_applicable") else "missing_evidence")
        else:
            res.add("primary_ppv_eligible", "inclusion")
        dep = self.deployments.get(did)
        defs: dict[str, list[dict[str, Any]]] = defaultdict(list)
        if dep is not None and dep.get("distance_to_blast_m") is not None:
            v = dep["distance_to_blast_m"]
            ok = isinstance(v, (int, float)) and _dec(repr(v)) is not None and v >= 0
            defs[f"deployment.distance_to_blast_m:{dep.get('distance_basis')}"].append(
                {"assertion_id": None, "field": "distance_to_blast_m", "source_id": None, "locator": None,
                 "value_original": canonical.num(float(v)) if ok else None, "unit_original": "m", "value_normalized": None,
                 "unit_standard": None, "canonical_m": _plain(_dec(repr(v))) if ok else None,
                 "problem": None if ok else "invalid"})
        event_level = False
        for a in self.assertions:
            if a["field_name"] not in DISTANCE_FIELDS:
                continue
            if a["entity_type"] == "event" and a["event_id"] == d["event_id"]:
                event_level = True
            if a["entity_type"] != "deployment" or a["entity_id"] != did:
                continue
            defs[f"assertion.{a['field_name']}"].append(self.distance_entry(a))
        problems = {k: sorted({x["problem"] for x in v if x["problem"]}) for k, v in defs.items()}
        usable = {k: sorted({x["canonical_m"] for x in v if x["canonical_m"]}, key=Decimal) for k, v in defs.items()}
        usable = {k: v for k, v in usable.items() if v}
        res.chars = {"definitions": {k: {"values_m": usable.get(k, []), "problems": problems[k], "entries": sorted(
            ({c: x[c] for c in ("assertion_id", "field", "source_id", "locator", "value_original", "unit_original",
                                "value_normalized", "unit_standard", "canonical_m", "problem")} for x in v),
            key=lambda x: (x["source_id"] or "", x["locator"] or "", x["assertion_id"] or ""))}
            for k, v in sorted(defs.items())}}
        everything = sorted({v for vs in usable.values() for v in vs}, key=Decimal)
        flat = [p for ps_ in problems.values() for p in ps_]
        if "invalid" in flat:
            res.add("distance_value_invalid", "missing_evidence", "geographic_verification", "A", "missing")
        if "inconsistent" in flat:
            res.add("distance_representations_inconsistent", "conflicting_evidence", "geographic_verification", "A",
                    "conflicting_evidence")
        if "placeholder" in flat:
            res.add("distance_placeholder_ignored", "limitation", "geographic_verification", "A", "missing")
        if "unit_unknown" in flat:
            res.add("distance_unit_not_established", "missing_evidence", "geographic_verification", "A", "missing")
        within = any(len(v) > 1 for v in usable.values())
        if within:
            res.add("distance_assertions_conflicting", "conflicting_evidence", "geographic_verification", "A",
                    "conflicting_evidence")
        if len(usable) > 1:
            if len(everything) > 1:
                res.add("distance_definitions_differ", "conflicting_evidence", "geographic_verification", "A",
                        "conflicting_evidence")
            else:
                res.add("distance_definitions_not_proven_equivalent", "limitation", "geographic_verification", "A",
                        "documented_source_assertion")
        if any(k.startswith("deployment.") for k in defs) and any(k.startswith("assertion.") for k in defs):
            res.add("distance_consolidated_value_not_independent", "limitation", "geographic_verification", "A",
                    "documented_source_assertion")
        if not defs:
            res.add("distance_association_unresolved" if event_level else "distance_not_documented",
                    "missing_evidence", "geographic_verification", "A", "missing")
        elif not usable and not ({"invalid", "inconsistent", "unit_unknown"} & set(flat)):
            res.add("distance_not_documented", "missing_evidence", "geographic_verification", "A", "missing")
        elif usable and not within and len(everything) <= 1 and not ({"invalid", "inconsistent", "unit_unknown"} & set(flat)):
            res.add("distance_documented", "inclusion", "geographic_verification", "A", "documented_source_assertion")
        hs, ids = self.human("deployment", did, "geographic_verification")
        if hs != "none":
            self.gate(res, "geographic", "geographic_verification", "A", (hs, ids), True)
        res.evid = {"definitions": res.chars["definitions"], "counterpart": {"status": ps, "codes": prim.codes(),
                                                                                "chars": prim.chars, "evid": prim.evid}}
        self.put(res)

    # ------------------------------------------------------------------ purpose E
    def waveform_rules(self) -> None:
        for w in self.waveforms:
            wid = w["waveform_id"]
            base = Res("waveform_signal/content", "waveform", wid, w["event_id"])
            names = [x for x in (w["channel_names"] or "").split("|") if x]
            units = (w.get("channel_units") or "").split("|") if w.get("channel_units") else []
            ok_units = bool(names) and len(units) == len(names) and all(
                u.strip() and Q.unit_rule(u.strip()) is not None for u in units)
            facts = {"n_samples": w["n_samples"], "sample_rate_hz": canonical.num(w["sample_rate_hz"]) if w.get("sample_rate_hz") is not None else None, "channels": names,
                     "channel_units": units, "deployment_link_status": w["deployment_link_status"]}
            if w.get("waveform_path") and w["n_samples"] > 0:
                base.add("waveform_content_available", "inclusion", None, None, "automatically_extracted")
            else:
                base.add("waveform_content_unavailable", "exclusion", None, None, "missing")
            if names:
                base.add("channel_definitions_documented", "inclusion", None, None, "documented_source_assertion")
            else:
                base.add("channel_definitions_missing", "missing_evidence", None, None, "missing")
            if w.get("expected_n_samples") is not None and w["expected_n_samples"] != w["n_samples"]:
                base.add("waveform_sample_count_mismatch", "conflicting_evidence", "waveform_integrity", "A",
                         "conflicting_evidence")
            if w["deployment_link_status"] == "unresolved" or not w["deployment_id"]:
                base.add("waveform_not_associated_with_a_deployment", "limitation", None, None, "missing")
            elif w["deployment_link_status"] == "corroborated_by_report":
                base.add("waveform_association_circular_amplitude_match", "limitation", None, None,
                         "provisional_association")
            lk = self.links.get(("waveform", wid))
            if lk and lk["recording_id"] and not self.eff[lk["recording_id"]]["identity_established"] and \
                    self.eff[lk["recording_id"]]["effective_status"] != "not_in_effect":
                base.add("waveform_recording_identity_unestablished", "limitation", None, None, "missing")
            if w.get("duplicate_source_ids"):
                base.add("waveform_content_identity_is_not_physical_equivalence", "limitation", None, None,
                         "documented_source_assertion")
            base.chars = facts
            base.evid = _pick(w, WAVE_EVID)
            self.put(base)
            for prof, rid in (("sampled_signal", "waveform_signal/sampled_signal"),
                              ("physical_amplitude", "waveform_signal/physical_amplitude")):
                x = Res(rid, "waveform", wid, w["event_id"])
                x.reasons = {k: dict(v, ids=set(v["ids"])) for k, v in base.reasons.items()}
                x.chars = facts
                x.evid = base.evid
                if prof == "sampled_signal":
                    if w.get("sample_rate_hz") and w["sample_rate_hz"] > 0:
                        x.add("sampling_rate_established", "inclusion", None, None, "documented_source_assertion")
                    else:
                        x.add("sampling_rate_unknown", "missing_evidence", None, None, "missing")
                elif ok_units:
                    x.add("amplitude_units_established", "inclusion", None, None, "documented_source_assertion")
                else:
                    x.add("amplitude_unit_unknown", "missing_evidence", None, None, "missing")
                self.put(x)

    # ------------------------------------------------------------------ purpose F
    @staticmethod
    def prediction_value(pr: dict[str, Any]) -> dict[str, Any]:
        """Validity of a predicted value: finite, non-negative for a maximum component PPV, textual and numerical
        forms (and an embedded unit) consistent. Nothing is corrected or converted."""
        text, f64 = pr["value_text"], pr["value_original_f64"]
        out: dict[str, Any] = {"missing": text is None and f64 is None, "malformed": False, "negative": False,
                               "inconsistent": False}
        nums: list[Decimal] = []
        if text is not None:
            m = PRED_NUM_UNIT.match(str(text))
            n = _dec(m.group(1)) if m else None
            if n is None:
                out["malformed"] = True
            else:
                nums.append(n)
                emb, uo = (m.group(2) or None), (pr["unit_original"] or None)
                if emb and uo and emb.strip().lower() != uo.strip().lower():
                    out["inconsistent"] = True
        if f64 is not None:
            n = _dec(repr(f64))
            if n is None:
                out["malformed"] = True
            else:
                nums.append(n)
        if len(nums) == 2 and not _close(nums[0], nums[1]):
            out["inconsistent"] = True
        out["negative"] = any(n < 0 for n in nums)
        return out

    def origin_gate(self, res: Res, pr: dict[str, Any]) -> bool:
        """False when the rule does not apply to a prediction of this origin."""
        if pr["prediction_origin"] == "supplier_independent":
            return True
        res.add("internal_prediction_not_supplier_benchmark", "not_applicable")
        return False

    def claim_states(self, claims: list[dict[str, Any]]) -> list[tuple[dict[str, Any], str, list[str]]]:
        return [(c, *self.human("prediction_pair", c["pairing_id"], "prediction_pairing")) for c in claims]

    def benchmark_rules(self) -> None:
        rule = "supplier_benchmarking"
        paired: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for p in sorted(self.pairings, key=lambda p: p["pairing_id"]):
            paired[p["prediction_id"]].append(p)
        supplied_deps = set()
        for pid, pr in sorted(self.predictions.items()):
            res = Res(rule, "prediction", pid, pr["event_id"])
            prs = paired.get(pid, [])
            res.n_candidates = len(prs)
            res.evid = {"prediction": _pick(pr, PRED_EVID), "claims": [_pick(c, PAIR_EVID) for c in prs]}
            if not self.origin_gate(res, pr):
                self.put(res)
                continue
            if pr["independence_status"] == "derived_from_measurement":
                res.add("prediction_derived_from_measurement", "exclusion", None, "A", "conflicting_evidence")
            elif pr["independence_status"] != "documented_independent":
                res.add("independence_not_documented", "missing_evidence", None, "A", "missing")
            else:
                res.add("prediction_independent_supplier", "inclusion", None, "A", "documented_source_assertion")
            if pr["quantity_id"] is None:
                res.add("prediction_quantity_undocumented", "missing_evidence", "quantity", "A", "missing")
            elif pr["quantity_id"] != "max_component_ppv":
                res.add("prediction_quantity_incompatible", "exclusion", "quantity", "A", "documented_source_assertion")
            u = Q.unit_rule(pr["unit_original"])
            v = self.prediction_value(pr)
            if v["missing"]:
                res.add("prediction_value_missing", "missing_evidence", None, "A", "missing")
            if v["malformed"]:
                res.add("prediction_value_malformed", "missing_evidence", None, "A", "missing")
            if v["negative"] and pr["quantity_id"] in (None, "max_component_ppv"):
                res.add("prediction_value_negative", "exclusion", None, "A", "documented_source_assertion")
            if v["inconsistent"]:
                res.add("prediction_value_inconsistent", "conflicting_evidence", None, "A", "conflicting_evidence")
            if not v["missing"] and (u is None or u[1] != "velocity"):
                res.add("prediction_unit_not_established", "missing_evidence", "unit_verification", "A", "missing")
            res.chars = {"prediction": {"quantity_id": pr["quantity_id"], "value_text": pr["value_text"],
                                        "value_original_f64": canonical.num(pr["value_original_f64"])
                                        if pr["value_original_f64"] is not None else None,
                                        "unit_original": pr["unit_original"], "provider_label": pr["provider_label"],
                                        "independence_status": pr["independence_status"]}}
            if not prs:
                res.add("no_measured_counterpart", "missing_evidence", "prediction_pairing", "H", "missing")
                self.put(res)
                continue
            states = self.claim_states(prs)
            by_dep: dict[str, list[tuple[dict[str, Any], str, list[str]]]] = defaultdict(list)
            for c, hs, ids in states:
                by_dep[c["deployment_id"]].append((c, hs, ids))
            res.dec = {"claims": [[c["pairing_id"], c["deployment_id"], hs, sorted(ids)] for c, hs, ids in states]}
            live, conflicted, rejected = [], [], []
            for dep_id, cs in sorted(by_dep.items()):
                hss = [hs for _c, hs, _i in cs]
                if "rejected" in hss and any(h != "rejected" for h in hss):
                    conflicted.append(dep_id)              # duplicate claims with incompatible decisions
                elif all(h == "rejected" for h in hss):
                    rejected.append(dep_id)
                else:
                    live.append(dep_id)
            ids_all = sorted({i for _c, _h, x in states for i in x})
            if conflicted:
                res.add("pairing_claims_conflicting", "conflicting_evidence", "prediction_pairing", "H",
                        "conflicting_evidence", ids=ids_all)
            if len(live) + len(conflicted) > 1:
                res.add("ambiguous_pairing", "conflicting_evidence", "prediction_pairing", "H", "conflicting_evidence")
            if not live and not conflicted:
                res.add("pairing_rejected", "exclusion", "prediction_pairing", "H", "human_rejected", ids=ids_all)
                self.put(res)
                continue
            if len(live) != 1 or conflicted:
                self.put(res)
                continue
            did = live[0]
            supplied_deps.add(did)
            cs = by_dep[did]
            human = self.combine([(hs, ids) for _c, hs, ids in cs], any_verified=True)
            documented = any(c["pairing_basis"] == "named_in_prediction_document" for c, _h, _i in cs)
            if documented:
                res.add("pairing_documented", "limitation", "prediction_pairing", "H", "documented_source_assertion")
            elif human[0] == "none":
                res.add("pairing_provisional", "limitation", "prediction_pairing", "H", "provisional_association")
            self.gate(res, "pairing", "prediction_pairing", "H", human, documented, "documented_source_assertion")
            dep = self.deployments.get(did)
            if dep is None or dep["event_id"] != pr["event_id"]:
                res.add("pairing_event_mismatch", "conflicting_evidence", "prediction_pairing", "H", "conflicting_evidence")
            twins = [o for o, op in self.predictions.items() if o != pid and op["provider_label"] == pr["provider_label"]
                     and op["quantity_id"] == pr["quantity_id"] and any(x["deployment_id"] == did for x in paired.get(o, []))]
            if twins:
                res.add("duplicate_predictions_for_deployment", "missing_evidence", None, None, "missing")
            prim = self.results.get(("primary_event_receiver_ppv", did))
            ps = prim.status() if prim else "ineligible"
            if ps in ("ineligible", "not_applicable"):
                res.add("measured_counterpart_ineligible", "exclusion", None, None, "missing")
            elif ps == "unresolved":
                res.add("measured_counterpart_unresolved", "missing_evidence", None, None, "missing")
            res.chars["deployment_id"] = did
            res.chars["measured_values"] = (prim.chars or {}).get("values") if prim else None
            res.evid["counterpart"] = ({"status": ps, "codes": prim.codes(), "chars": prim.chars, "evid": prim.evid}
                                       if prim else None)
            self.put(res)
        for did, d in sorted(self.receivers.items()):
            if did not in supplied_deps:
                res = Res(rule, "receiver_deployment", did, d["event_id"])
                res.add("no_supplier_prediction_for_deployment", "not_applicable")
                self.put(res)


def _row(rule: str, res: Res, rule_set: str = RULE_SET,
         extra: dict[str, Any] | None = None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    rd = R._tables(rule_set)[1][rule]
    status = res.status()
    rid = f"{rule_set}_" + canonical.sha256_hex(f"{rule_set}|{rule}|{res.kind}|{res.key}")[:32]
    reasons = []
    for (code, role, dim), r in sorted(res.reasons.items(), key=lambda kv: (kv[0][0], kv[0][1], kv[0][2] or "")):
        reasons.append({"reason_id": "erz_" + canonical.sha256_hex(f"{rid}|{code}|{role}|{dim}")[:32],
                        "result_id": rid, "rule_id": rule, "reason_code": code, "reason_role": role,
                        "dimension": dim, "required_level": r["required_level"], "actual_state": r["actual_state"],
                        "detail": r["detail"], "decision_ids_json": canonical.dumps(sorted(r["ids"]))})
    row = {"result_id": rid, "rule_id": rule, "purpose": rd["purpose"], "profile": rd["profile"],
           "rule_kind": rd["rule_kind"], "target_kind": res.kind, "target_key": res.key, "event_id": res.event_id,
           "status": status, "reason_codes_json": canonical.dumps(res.codes()),
           "physical_observation_key": res.obs_key, "n_candidates": res.n_candidates,
           "characteristics_json": canonical.dumps(res.chars), "identity_json": canonical.dumps(res.ident),
           "decisions_json": canonical.dumps(res.dec), "rule_set": rule_set, **(extra or {})}
    row["inputs_sha256"] = canonical.sha256_hex(canonical.dumps(
        {**(extra or {}), "rule": R.rule_sha256(rule, rule_set), "target": [res.kind, res.key], "status": status,
         "chars": res.chars,
         "identity": res.ident, "decisions": res.dec, "evidence": res.evid, "reasons": [[r["reason_code"], r["reason_role"], r["dimension"],
                                                                    r["actual_state"], r["decision_ids_json"]]
                                                                   for r in reasons]}))
    return row, reasons


def build(data: dict[str, list[dict[str, Any]]], m4c: dict[str, list[dict[str, Any]]],
          m4d: dict[str, list[dict[str, Any]]], evaluation: Any = None, rule_set: str = RULE_SET,
          decision_evidence: list[dict[str, Any]] = ()) -> dict[str, list[dict[str, Any]]]:
    """``rule_set`` is the one of the development schema being written or verified (``decision_evidence`` feeds er2's
    currency of the evidence that decisions cite)."""
    if rule_set == R.RULE_SET_5:
        from .er5 import Evaluator5
        ev: Evaluator = Evaluator5(data, m4c, m4d, evaluation, decision_evidence)
    elif rule_set == R.RULE_SET_4:
        from .er4 import Evaluator4
        ev = Evaluator4(data, m4c, m4d, evaluation, decision_evidence)
    elif rule_set == R.RULE_SET_3:
        from .er3 import Evaluator3
        ev = Evaluator3(data, m4c, m4d, evaluation, decision_evidence)
    elif rule_set == R.RULE_SET_2:
        from .er2 import Evaluator2
        ev = Evaluator2(data, m4c, m4d, evaluation, decision_evidence)
    elif rule_set == RULE_SET:
        ev = Evaluator(data, m4c, m4d, evaluation)
    else:
        raise ValueError(f"eligibility rule set {rule_set!r} is not implemented")
    ev.sources_rules()
    ev.item_rules()
    ev.recording_rules()
    ev.receiver_rules()
    ev.waveform_rules()
    ev.benchmark_rules()
    results, reasons = [], []
    for (rule, _key), res in sorted(ev.results.items()):
        row, rs = _row(rule, res, ev.rule_set, ev.qualify(res))
        results.append(row)
        reasons += rs
    return {"eligibility_rule_sets": R.rule_rows(ev.rule_set),
            "eligibility_results": sorted(results, key=lambda r: r["result_id"]),
            "eligibility_reasons": sorted(reasons, key=lambda r: r["reason_id"])}
