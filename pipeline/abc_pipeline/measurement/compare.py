"""Deterministic measurement comparison, rule set ``cm3`` (M4C; supersedes the review candidates ``cm1``, ``cm2``).

``build(dataset)`` is a pure function of a schema-3 dataset. It returns the three M4C tables and never modifies the
input: original values, units and discrepancies stay in ``deployment_measurements``, ``field_assertions`` and
``measurement_reconciliation`` exactly as ingested.

Measurement items
-----------------
* ``measurement`` - one ``deployment_measurements`` row (instrument-reported or waveform-derived). The printed text of
  a reported value is the ``field_assertions`` row ``reported.<metric>.<channel>`` with the same source, locator and
  deployment.
* ``assertion``   - an engineering-document transcription of a measured value (``quantities.TRANSCRIPTION_FIELDS``).
* ``derived``     - the maximum component PPV of one recording in one instrument-reported source, derived ONLY when the
  source's own recorded evidence, independent of which PPV values are available (``COMPONENT_EVIDENCE``), names the
  expected components, every one is present exactly once with a printed value and a documented velocity unit, and the
  recording reference is stated (``deployments.component_scheme`` is not used). Its precision is
  the derived numerical precision bound max(u_i) over all components (not the selected component's resolution).

Associations are PROVISIONAL: ``deployment_id + recording_ref`` is a legacy reference, not a verified physical
recording identity (M4D), and nothing here establishes research eligibility (M4E).

Pairs (only within one event; never across distinct provisional recording references)
--------------------------------------------------------------------------------------
1. Milestone-2 rows of ``measurement_reconciliation`` with a waveform counterpart are ADOPTED unchanged (method
   ``m2_reported_vs_waveform``): reported vs waveform-derived of the same acquisition - not independent measurements.
2. Instrument-reported values of the same deployment, channel and metric from different sources (repeated reports).
3. Each transcription vs every instrument-reported (or derived) item of the same quantity family and sensor class.
4. Transcriptions of the same family and sensor class from different sources.
Items whose provisional recording references are both stated and different (distinct recordings or deployments) are
never paired, merged or pooled, whatever their values. Where a reference is not stated the pair is kept with
association ``unresolved`` and no number is compared. Every other pair's association is PROVISIONAL.

Outcome precedence (first applicable): missing_numerical_evidence > insufficient_association > incompatible_units >
incompatible_quantities > quantity_definition_unresolved > unit_unresolved > unresolved (no usable tolerance) >
consistent | inconsistent. Every applicable reason is listed in ``reason_codes_json``.
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal, InvalidOperation
from typing import Any

from .. import reconcile
from ..governance import canonical
from ..governance.fingerprint import key_of, measurement_key, reconciliation_key
from . import quantities as Q
from .tables import M4C_TABLE_NAMES

METHOD_SET = "cm3"                  # 4.dev-m4c.2 ... 4.dev-m4e.1 (rows and hash never change)
HISTORICAL_METHOD_SET = "cm4"       # 4.dev-m6.1 = cm3 + register transcriptions + directly reported maximum PPV
COMPONENT_METHOD_SET = "cm5"        # 4.dev-m7.3 = cm4 + printed-header component evidence + report-local derivation
GEOPHONE_HEADER_FIELD = "geophone_channel_header"
GEOPHONE_CHANNEL_NAMES = frozenset({"tran", "vert", "long", "transverse", "vertical", "longitudinal", "radial"})
GEOPHONE_HEADER_BASIS = "printed geophone section header ('ISEE Triaxial Geophone')"
REPORT_LOCAL = "report-local"
MICROPHONE_LABEL_NOMIS = ("Air", "Overpressure")
SENSOR_CHECK_FIELDS = ("sensor_check_result.", "sensor_check_frequency.", "sensor_check_overswing_ratio.")
NOT_AVAILABLE_FIELDS = ("sensor_check_not_available.", "sensor_check_frequency_not_available.",
                        "sensor_check_overswing_ratio_not_available.")
COMPONENT_EVIDENCE = {
    "nomis_event_report_pdf": "field assertion channel_names of the source (the printed channel header line, stored "
                              "verbatim); geophone components = the names printed before the microphone label "
                              "'Air Overpressure'. Independent of how many PPV values carry a unit",
    "instantel_csv_full_header": "waveform_registry.channel_names of the waveform file registered from the source (its "
                                 "recorded sample columns); geophone components = columns other than microphone "
                                 "columns (names beginning 'Mic', the extractor's microphone rule). Independent of "
                                 "which <channel>PPV header keys are present",
    "instantel_event_report_pdf": "field assertions sensor_check_result / sensor_check_frequency / "
                                  "sensor_check_overswing_ratio .<channel> of the source: the channel names printed in "
                                  "the 'ISEE Triaxial Geophone' section header, recorded from the Sensor Check rows. "
                                  "Independent of the Peak Particle Velocity row",
}
OUTCOME_PRECEDENCE = ("missing_numerical_evidence", "insufficient_association", "incompatible_units",
                      "incompatible_quantities", "quantity_definition_unresolved", "unit_unresolved", "unresolved")
REVIEW_OUTCOMES = ("inconsistent", "quantity_definition_unresolved", "unit_unresolved", "insufficient_association",
                   "unresolved")

M2_METHOD = {
    "method_id": "m2_reported_vs_waveform", "method_version": "1", "method_kind": "comparison",
    "description": "Milestone-2 reconciliation of an instrument-reported value with the value recomputed from the raw "
                   "samples of the same acquisition, adopted unchanged from measurement_reconciliation.",
    "definition": {
        "implementation": "abc_pipeline.reconcile (Milestone 2); rows adopted, never recomputed",
        "metrics": list(reconcile.RECONCILABLE),
        "tolerance": {"amplitude": "10^-d_reported + 10^-d_waveform_samples",
                      "time_of_peak": "10^-d_reported + 1/sample_rate (closest near-tied peak candidate)"},
        "difference": "reported minus waveform-derived", "eps": canonical.num(reconcile.EPS),
        "status_map": {"match_within_precision": "consistent", "mismatch": "inconsistent"},
        "dependence": "same physical acquisition: not independent measurements",
        "circularity": "when the waveform was linked to the deployment by matching its ppv / peak_pressure peaks "
                       "(corroborated_by_report), agreement on those metrics is circular and is not assessed",
        "conditional_association": "for every other metric of such a waveform the pairing rests only on that "
                                   "amplitude match (association provisional_amplitude_match): the numbers are "
                                   "compared but not automatically assessed, and are never independent corroboration"},
}
PP_METHOD = {
    "method_id": "printed_precision", "method_version": "2", "method_kind": "comparison",
    "description": "Two decimal values of the same documented quantity in the same canonical unit agree when "
                   "|a - b| <= u_a + u_b; u = printed resolution converted with the documented exact factor, or for a "
                   "derived maximum component PPV the derived numerical precision bound max(u_i).",
    "definition": {
        "values": "printed decimal text, converted exactly (decimal arithmetic, 34 significant digits) to the "
                  "canonical unit; a derived maximum is max over its components' canonical values",
        "tolerance": "u_a + u_b; u = 10^printed_exponent * factor for a printed value",
        "derived_precision_bound": "for max_component_ppv derived from components x_i printed with canonical "
                                   "resolution u_i: u_max = max(u_i). If |x_i - v_i| <= u_i for every component then "
                                   "|max(x_i) - max(v_i)| <= max(u_i). It is a numerical precision bound of a derived "
                                   "value, not a printed resolution, an instrument resolution or an uncertainty",
        "rounding_convention": "not assumed: the bound holds for round-to-nearest, truncation and ceiling on either "
                               "side; it is a numerical comparison tolerance, not a measurement uncertainty",
        "boundary": "inclusive (|a - b| == tolerance is consistent)",
        "difference": {"transcription_of_report": "transcribed minus instrument-reported",
                       "same_acquisition_repeated_report": "a minus b, ordered by item id (no reference)",
                       "repeated_transcription": "a minus b, ordered by item id (no reference)"},
        "relative_difference": "(a - b) / b only for transcription_of_report (b = the original); not computed when "
                               "|b| <= tolerance (reference indistinguishable from zero at printed precision)"},
}
RC_METHOD = {
    "method_id": "rounding_check", "method_version": "2", "method_kind": "diagnostic",
    "description": "Rounding compatibility under explicitly HYPOTHETICAL reporting conventions; the conventions of the "
                   "sources are not documented. Rounding compatibility is not physical agreement.",
    "definition": {"round_half_to_nearest": "true value in the closed interval [v - u/2, v + u/2]; both tie "
                                            "boundaries are included because the tie convention is not documented "
                                            "(conservative hypothetical diagnostic)",
                   "truncation_toward_zero": "true value in [v, v + u) for v > 0, (v - u, v] for v < 0, (-u, u) for "
                                             "v = 0 (signed values; no physical-domain restriction is imposed - for "
                                             "two non-negative printed values the result equals the one restricted "
                                             "to x >= 0)",
                   "compatible": "the two implied intervals intersect (open bounds respected)",
                   "derived_items": "not applicable: a derived maximum was not itself rounded or truncated by an "
                                    "instrument"},
}
METHOD_VERSIONS = {m["method_id"]: m["method_version"] for m in (M2_METHOD, PP_METHOD, RC_METHOD)}
UNCERTAINTY_RULE = ("an uncertainty-based test |a - b| <= k * sqrt(u_a^2 + u_b^2) is performed only when both standard "
                    "uncertainties are documented AND independence (or the covariance) of the two values is "
                    "documented; otherwise no combined uncertainty is calculated")
SET_DEFINITION = {
    "method_set": METHOD_SET, "quantities": Q.definition(),
    "pairing": ["adopt measurement_reconciliation rows that have a waveform counterpart",
                "instrument-reported vs instrument-reported: same deployment, channel and metric, different source",
                "transcription vs instrument-reported (or derived max component): same event, family, sensor class",
                "transcription vs transcription: same event, family, sensor class, different source",
                "never pair two items with different provisional recording references (distinct recordings or "
                "deployments)"],
    "association": {"provisional_recording_reference": "both items carry the same provisional recording reference "
                                                       "(deployment_id + recording_ref): a legacy reference, NOT a "
                                                       "verified physical recording identity",
                    "provisional_amplitude_match": "a waveform tied to the deployment only by matching its "
                                                   "amplitudes to the report (corroborated_by_report)",
                    "unresolved": "an item's recording or deployment is not identified; nothing numerical is compared",
                    "transcription": "a transcription linked to a deployment (instrument serial mention) takes its "
                                     "recording reference only when the deployment has exactly one stated recording "
                                     "reference (provisional single association)"},
    "derived_max_component_ppv": {
        "rule": "only when the source's own recorded evidence, independent of which PPV values are available, names "
                "the expected native geophone components (no empty, repeated or case-equal names); the source reports "
                "exactly those components, once each, for one stated recording reference and no other; every "
                "component has a printed value and a documented velocity unit; no other instrument source of the same "
                "recording documents a different component set; and, for a NOMIS report, the channel labels are not "
                "possibly shifted. Otherwise nothing is derived and the component measurements remain",
        "component_evidence": COMPONENT_EVIDENCE,
        "not_used": "deployments.component_scheme (some extractors build it from the available values) and any "
                    "deployment-level or other-recording scheme",
        "nomis_channel_assignment": "when a NOMIS report's printed channel header names more geophone components "
                                    "than PPV values were extracted (or cannot be read), every value of that report "
                                    "keeps its number but its channel is not established: quantity_status "
                                    "undocumented (comparisons: quantity_definition_unresolved, no automated "
                                    "conclusion)"},
    "outcome_precedence": list(OUTCOME_PRECEDENCE) + ["consistent | inconsistent"],
    "automated_status": "consistent -> automated_consistent, inconsistent -> automated_inconsistent, unless the "
                        "association is provisional_amplitude_match; any other outcome -> not_assessed. A numerical "
                        "status only: never physical validity, verification or research eligibility",
    "uncertainty": UNCERTAINTY_RULE,
    "methods": [M2_METHOD["method_id"], PP_METHOD["method_id"], RC_METHOD["method_id"]],
}


def method_rows(method_set: str = METHOD_SET) -> list[dict[str, Any]]:
    """The method definitions of a set. cm4 is cm3 unchanged plus one row stating what it adds, so nothing computed
    under cm3 is redefined (and no earlier decision goes stale). cm5 (M7 R4) is cm4 unchanged plus one row."""
    if method_set == COMPONENT_METHOD_SET:
        definition = {
            "method_set": method_set, "extends": HISTORICAL_METHOD_SET,
            "base_method_set_sha256": method_set_sha256(HISTORICAL_METHOD_SET),
            "instantel_component_evidence": (
                "the geophone channel header printed in the report (recorded verbatim as the assertion "
                f"{GEOPHONE_HEADER_FIELD}) documents the component set independently of every measurement row; the "
                "Sensor Check rows stay separate quality evidence and remain an alternative basis; a header and Sensor "
                "Check rows that name different components make the mapping contradictory and nothing is derived; "
                "values are mapped to channels only when the row has one documented-unit value per printed channel; "
                "identical repetitions of the header are one component set, different headers document nothing; an "
                "unavailable (N/A) Sensor Check slot is still a positional component of the printed header"),
            "numerical_validity": (
                "every derivation path of this set (Sensor Check basis, printed-header basis, report-local) requires "
                "finite, non-negative component values; cm3 and cm4 snapshots keep their frozen behaviour"),
            "report_local_derivation": (
                "a NOMIS report whose printed channel header documents a complete component set and that states no "
                "recording reference yields a derived maximum component PPV that is REPORT-LOCAL: acquisition_status "
                "recording_unidentified, no acquisition key, no recording link, never merged with another report and "
                "never an event-receiver observation; source identity, component items and the derived precision "
                "bound are kept; a peak vector sum is never a maximum component"),
            "labelling": "only the derived maximum component PPV items defined by these additions carry method_set cm5"}
        text = canonical.dumps(definition)
        extension = {"method_id": method_set, "method_version": "1", "method_set": method_set,
                     "method_kind": "method_set", "definition_json": text,
                     "definition_sha256": canonical.sha256_hex(text),
                     "description": "Extension cm5 (M7 R4): printed-header component evidence and report-local "
                                    "derivation of the maximum component PPV; every cm4 rule unchanged."}
        return sorted(method_rows(HISTORICAL_METHOD_SET) + [extension], key=lambda r: r["method_id"])
    if method_set == HISTORICAL_METHOD_SET:
        definition = {"method_set": method_set, "extends": METHOD_SET,
                      "base_method_set_sha256": method_set_sha256(METHOD_SET),
                      "register_fields": {k: list(v) for k, v in Q.REGISTER_FIELDS.items()},
                      "direct_metrics": dict(Q.DIRECT_METRICS),
                      "historical_register_transcription": "one item per register value; never paired: a register "
                                                           "row is not linked to an event, deployment or recording",
                      "event_less_items": "a transcription of a document that belongs to no event is never paired",
                      "labelling": "only items defined by these additions carry method_set cm4"}
        text = canonical.dumps(definition)
        extension = {"method_id": method_set, "method_version": "1", "method_set": method_set,
                     "method_kind": "method_set", "definition_json": text,
                     "definition_sha256": canonical.sha256_hex(text),
                     "description": "Extension cm4 (M6): historical register transcriptions and a directly reported "
                                    "maximum component PPV; every cm3 rule unchanged."}
        return sorted(method_rows(METHOD_SET) + [extension], key=lambda r: r["method_id"])
    if method_set != METHOD_SET:
        raise ValueError(f"unknown comparison method set {method_set!r}")
    rows = []
    for m in (M2_METHOD, PP_METHOD, RC_METHOD):
        text = canonical.dumps(m["definition"])
        rows.append({"method_id": m["method_id"], "method_version": m["method_version"], "method_set": METHOD_SET,
                     "method_kind": m["method_kind"], "definition_json": text,
                     "definition_sha256": canonical.sha256_hex(text), "description": m["description"]})
    text = canonical.dumps({**SET_DEFINITION, "method_hashes": {r["method_id"]: r["definition_sha256"] for r in rows}})
    rows.append({"method_id": METHOD_SET, "method_version": "1", "method_set": METHOD_SET, "method_kind": "method_set",
                 "definition_json": text, "definition_sha256": canonical.sha256_hex(text),
                 "description": f"Measurement comparison rule set {METHOD_SET} (M4C): quantities, units, pairing, "
                                "outcomes."})
    return sorted(rows, key=lambda r: r["method_id"])


def method_set_sha256(method_set: str = METHOD_SET) -> str:
    return next(r["definition_sha256"] for r in method_rows(method_set) if r["method_id"] == method_set)


def item_id(kind: str, key: str) -> str:
    return "mi1_" + canonical.sha256_hex(f"{kind}|{key}")[:32]


def _f(d: Decimal | None) -> float | None:
    return None if d is None else float(d)


# --------------------------------------------------------------------------- #
# Items
# --------------------------------------------------------------------------- #
class _Index:
    def __init__(self, data: dict[str, list[dict[str, Any]]], extended: bool = True):
        self.data = data
        self.extended = extended          # False: a snapshot written before cm5 is rebuilt without the R4 additions
        self.printed = {(a["source_id"], a["locator"], a["entity_id"], a["field_name"]): a
                        for a in data.get("field_assertions", [])}
        self.refs_by_dep: dict[str, set[str]] = defaultdict(set)
        for m in data.get("deployment_measurements", []):
            self.refs_by_dep[m["deployment_id"]].add(m["recording_ref"])
        self.deployments = {d["deployment_id"]: d for d in data.get("deployments", [])}
        self.waveforms = {w["waveform_id"]: w for w in data.get("waveform_registry", [])}
        self.doc_type = {s["source_id"]: s.get("doc_type") for s in data.get("source_registry", [])}
        self.assertions_by_source: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for a in data.get("field_assertions", []):
            self.assertions_by_source[a["source_id"]].append(a)
        self.ppv_channels: dict[str, list[str]] = defaultdict(list)
        for m in data.get("deployment_measurements", []):
            if m["origin"] == "instrument_reported" and m["metric"] == "ppv":
                self.ppv_channels[m["source_id"]].append(m["channel_native"])
        self._components: dict[str, tuple[list[str] | None, str]] = {}

    def components(self, source_id: str) -> tuple[list[str] | None, str]:
        if source_id not in self._components:
            self._components[source_id] = source_components(self, source_id)
        return self._components[source_id]

    def assignment_unreliable(self, source_id: str) -> str | None:
        """Reason why the channel labels of a NOMIS report's values cannot be trusted, else None. The NOMIS
        extractor (M3) assigns values to channel names by position among the unit-bearing values, so a missing (N/A)
        geophone value can shift every later label; that is detectable when the printed channel header names more
        geophone components than PPV values were extracted (or when the header cannot be read)."""
        if self.doc_type.get(source_id) != "nomis_event_report_pdf":
            return None
        expected, basis = self.components(source_id)
        observed = self.ppv_channels.get(source_id, [])
        if expected is None:
            return f"channel assignment cannot be checked ({basis})"
        if sorted(observed) != sorted(expected):
            return (f"the printed channel header names geophone components {'|'.join(expected)} but PPV values were "
                    f"extracted for {'|'.join(observed) or 'none'}: positional channel labels may be shifted")
        return None


def source_components(ix: _Index, source_id: str) -> tuple[list[str] | None, str]:
    """Expected native geophone components of ONE instrument source, from that source's own recorded evidence that
    does not depend on which PPV values are available (``COMPONENT_EVIDENCE``). ``deployments.component_scheme`` is
    NOT used: some extractors build it from the values that happen to be present. Returns (names, basis) or
    (None, reason)."""
    doc = ix.doc_type.get(source_id)
    names: list[str] = []
    if doc == "nomis_event_report_pdf":
        lines = [a for a in ix.assertions_by_source.get(source_id, []) if a["field_name"] == "channel_names"]
        if len(lines) != 1 or not lines[0]["value_original"]:
            return None, "NOMIS channel header line not recorded once for the source"
        toks = lines[0]["value_original"].split()
        if tuple(toks[-2:]) != MICROPHONE_LABEL_NOMIS or len(toks) < 3:
            return None, "NOMIS channel header line does not end with the printed microphone label 'Air Overpressure'"
        names, basis = toks[:-2], "printed NOMIS channel header line"
    elif doc == "instantel_csv_full_header":
        wfs = [w for w in ix.waveforms.values() if w["source_id"] == source_id
               or source_id in (w.get("duplicate_source_ids") or "").split("|")]
        if len({w["channel_names"] for w in wfs}) != 1:
            return None, "no single waveform file registered for the source"
        names = [c for c in wfs[0]["channel_names"].split("|") if not c.lower().startswith("mic")]
        basis = "recorded sample columns of the source's waveform file"
    elif doc == "instantel_event_report_pdf":
        seen: list[str] = []
        for a in sorted(ix.assertions_by_source.get(source_id, []), key=lambda a: (a["field_name"], a["locator"])):
            for p in SENSOR_CHECK_FIELDS:
                if a["field_name"].startswith(p) and a["field_name"][len(p):] not in seen:
                    seen.append(a["field_name"][len(p):])
        headers = sorted((a for a in ix.assertions_by_source.get(source_id, [])
                          if ix.extended and a["field_name"] == GEOPHONE_HEADER_FIELD), key=lambda a: a["locator"])
        unavailable = {a["field_name"].split(".", 1)[1] for a in ix.assertions_by_source.get(source_id, [])
                       if ix.extended and a["field_name"].startswith(NOT_AVAILABLE_FIELDS)}
        printed: list[str] = []
        if len({tuple(n.casefold() for n in (a["value_normalized"] or "").split("|")) for a in headers}) > 1:
            return None, "the report prints geophone section headers that name different components"
        if headers:
            printed = [n for n in (headers[0]["value_normalized"] or "").split("|") if n]
            if len({n.casefold() for n in printed}) != len(printed) or \
                    any(n.casefold() not in GEOPHONE_CHANNEL_NAMES for n in printed):
                return None, ("the printed geophone header does not name distinct documented geophone components "
                              f"({'|'.join(printed)}); the mapping is ambiguous")
            if (seen or unavailable) and {n.casefold() for n in printed} != {n.casefold() for n in (*seen, *unavailable)}:
                return None, ("the printed geophone header and the Sensor Check rows name different components "
                              f"({'|'.join(printed)} vs {'|'.join(sorted(seen))}): the mapping is contradictory")
        if ix.extended and unavailable - set(seen):
            # a Sensor Check slot is "N/A": the slot is still a positional component of the printed header, so the set is
            # documented by the printed header (and the slots must agree with it), never by the available slots alone
            if not printed or {n.casefold() for n in printed} != {n.casefold() for n in (*seen, *unavailable)}:
                return None, ("the Sensor Check slots (including unavailable ones) and the printed geophone header do "
                              "not name the same components")
            names, basis = printed, GEOPHONE_HEADER_BASIS
        elif seen:
            # the Sensor Check rows name the set (a printed header, when present, was verified to agree): the evidence
            # and its description are exactly those of every earlier snapshot, so no earlier decision goes stale
            names, basis = sorted(seen), "geophone section channel names recorded from the Sensor Check rows"
        elif printed:
            names, basis = printed, GEOPHONE_HEADER_BASIS
        else:
            return None, ("no geophone channel names recorded for the source (no printed geophone header, no Sensor "
                          "Check rows)")
    else:
        return None, f"no source-specific component evidence is defined for document type {doc!r}"
    if not names or any(not n for n in names) or len({n.casefold() for n in names}) != len(names):
        return None, "component names empty, repeated or ambiguous"
    return names, basis


def _blank_item() -> dict[str, Any]:
    return {"measurement_key": None, "assertion_id": None, "derived_from_json": None, "deployment_id": None,
            "recording_ref": None, "source_id": None, "waveform_id": None, "acquisition_key": None,
            "channel_native": None, "quantity_qualifier_text": None, "value_text": None, "printed_exponent": None,
            "value_original_f64": None, "unit_original": None, "canonical_unit": None, "conversion_rule": None,
            "value_canonical_text": None, "value_canonical": None, "printed_resolution_canonical_text": None,
            "instrument_resolution_value": None, "instrument_resolution_unit": None,
            "instrument_resolution_basis_ref": None, "uncertainty_value": None, "uncertainty_unit": None,
            "uncertainty_kind": None, "uncertainty_coverage_factor": None, "uncertainty_basis_ref": None,
            "method_set": METHOD_SET}


def _apply_value(item: dict[str, Any], quantity: str, value: Decimal | None) -> None:
    """Unit status, canonical value and canonical printed resolution (documented exact factors only)."""
    unit = item["unit_original"]
    rule = Q.unit_rule(unit)
    if unit is None or not str(unit).strip():
        item["unit_status"], item["conversion_rule"] = "absent", "no unit documented with the value; none inferred"
        return
    if rule is None:
        item["unit_status"], item["conversion_rule"] = "unrecognised", f"unit {unit!r} has no documented rule; none inferred"
        return
    canon, dim, num, den, note = rule
    if dim != Q.dimension(quantity):
        item["unit_status"] = "dimension_mismatch"
        item["conversion_rule"] = f"unit {unit!r} is a {dim} unit but {quantity} is a {Q.dimension(quantity)}"
        return
    item["unit_status"], item["canonical_unit"] = "documented", canon
    item["conversion_rule"] = f"x {num}/{den} ({note})"
    if value is not None:
        cv = Q.to_canonical(value, num, den)
        item["value_canonical_text"], item["value_canonical"] = Q.dec_text(cv), float(cv)
    if item["printed_exponent"] is not None:
        item["printed_resolution_canonical_text"] = Q.dec_text(
            Q.to_canonical(Decimal(1).scaleb(item["printed_exponent"]), num, den))


def _measurement_item(m: dict[str, Any], ix: _Index) -> dict[str, Any]:
    key = measurement_key(m)
    quantity = {**Q.METRIC_QUANTITY, **Q.DIRECT_METRICS}[m["metric"]]
    reported = m["origin"] == "instrument_reported"
    it = _blank_item()
    it.update(item_id=item_id("measurement", key), item_kind="measurement", measurement_key=key,
              event_id=ix.deployments.get(m["deployment_id"], {}).get("event_id") or m["deployment_id"].split("__")[0],
              deployment_id=m["deployment_id"], recording_ref=m["recording_ref"], source_id=m["source_id"],
              waveform_id=m.get("waveform_id"), channel_native=m["channel_native"],
              evidence_role="instrument_report" if reported else "waveform_derivation",
              quantity_id=quantity, quantity_family=Q.family(quantity),
              quantity_status=("undocumented" if not Q.documented(quantity) else
                               "defined_by_source_label" if reported else "defined_by_method"),
              sensor_class=Q.sensor_class(m["metric"], m["channel_native"]),
              value_original_f64=m["value"], unit_original=m["unit"])
    unreliable = ix.assignment_unreliable(m["source_id"]) if reported else None
    if unreliable:
        # the value is kept; which channel (component) it belongs to is not established
        it["quantity_status"] = "undocumented"
        it["quantity_qualifier_text"] = f"channel assignment unreliable: {unreliable}"
    if m["recording_ref"] != "-":
        it["acquisition_key"] = key_of([m["deployment_id"], m["recording_ref"]])
        it["acquisition_status"] = "provisional_reference"
        if reported:
            it["acquisition_basis"] = ("recording reference stated by the instrument document (provisional legacy "
                                       "reference, not a verified physical recording identity)")
        else:
            w = ix.waveforms.get(m.get("waveform_id")) or {}
            it["acquisition_basis"] = (f"waveform linked to the deployment: {w.get('deployment_link_status')} "
                                       f"({w.get('deployment_link_evidence')}); provisional reference")
    else:
        it["acquisition_status"] = "recording_unidentified"
        it["acquisition_basis"] = "the document does not identify the recording"
    value: Decimal | None
    if reported:
        a = ix.printed.get((m["source_id"], m.get("locator"), m["deployment_id"],
                            f"reported.{m['metric']}.{m['channel_native']}"))
        token = Q.printed_token(a["value_original"]) if a else None
        d = Q.parse_decimal(token)
        if a is not None:
            it["assertion_id"] = a["assertion_id"]
        if d is None:
            it["precision_status"], value = "printed_text_unavailable", Q.parse_decimal(repr(m["value"]))
        elif float(d) != m["value"]:
            it["precision_status"], value = "printed_text_inconsistent", Q.parse_decimal(repr(m["value"]))
        else:
            it.update(precision_status="printed_text", value_text=token, printed_exponent=Q.resolution_exponent(d))
            value = d
    else:
        it["precision_status"], value = "computed_from_samples", Q.parse_decimal(repr(m["value"]))
    _apply_value(it, quantity, value)
    return it


def _transcription_item(a: dict[str, Any], ix: _Index, qualifiers: dict[tuple, str]) -> dict[str, Any]:
    register = a["field_name"] in Q.REGISTER_FIELDS
    quantity, sclass = (Q.REGISTER_FIELDS if register else Q.TRANSCRIPTION_FIELDS)[a["field_name"]]
    it = _blank_item()
    it.update(item_id=item_id("assertion", a["assertion_id"]), item_kind="assertion", assertion_id=a["assertion_id"],
              event_id=a["event_id"], source_id=a["source_id"], evidence_role="engineering_transcription",
              quantity_id=quantity, quantity_family=Q.family(quantity), sensor_class=sclass,
              quantity_status="defined_by_source_label" if Q.documented(quantity) else "undocumented",
              unit_original=a["unit_original"],
              quantity_qualifier_text=qualifiers.get((a["source_id"], a["entity_id"], a["locator"], a["field_name"])))
    if a["entity_type"] == "deployment":
        dep = a["entity_id"]
        refs = sorted(ix.refs_by_dep.get(dep, ()))
        it["deployment_id"] = dep
        if len(refs) == 1 and refs[0] != "-":
            it.update(recording_ref=refs[0], acquisition_key=key_of([dep, refs[0]]),
                      acquisition_status="provisional_reference",
                      acquisition_basis="document linked to the deployment by its instrument serial mention; the "
                                        "deployment has exactly one stated recording reference (provisional single "
                                        "association; not a verified physical recording identity)")
        else:
            it.update(acquisition_status="recording_unresolved",
                      acquisition_basis=f"document linked to the deployment, which has {len(refs)} recording "
                                        "reference(s); the transcribed recording is not identified")
    elif register:
        it.update(evidence_role="historical_register_transcription", acquisition_status="deployment_unresolved",
                  acquisition_basis="historical register row: the register identifies no event, instrument "
                                    "deployment or recording for the value")
    else:
        it.update(acquisition_status="deployment_unresolved",
                  acquisition_basis=f"{a['entity_type']}-level assertion: the document does not link the value to an "
                                    "instrument deployment or recording")
    token = Q.printed_token(a["value_original"])
    d = Q.parse_decimal(token)
    value: Decimal | None = None
    if d is None:
        try:
            value = Q.parse_decimal(repr(float(a["value_normalized"]))) if a["value_normalized"] is not None else None
        except ValueError:
            value = None
        it["precision_status"] = "not_numeric" if value is None else "printed_text_unavailable"
    elif a["locator"].startswith("xlsx:") and Q.is_bare_number(a["value_original"]):
        it["precision_status"], value = "stored_number_display_format_unknown", d   # cell number, display format unknown
    else:
        consistent = True
        rule = Q.unit_rule(a["unit_original"])
        if a["value_normalized"] is not None and (rule is None or (rule[2] == 1 and rule[3] == 1)):
            try:
                consistent = float(a["value_normalized"]) == float(d)
            except ValueError:
                consistent = False
        if consistent:
            it.update(precision_status="printed_text", value_text=token, printed_exponent=Q.resolution_exponent(d))
        else:
            it["precision_status"] = "printed_text_inconsistent"
        value = d
    it["value_original_f64"] = _f(value)
    _apply_value(it, quantity, value)
    return it


def _derived_max_items(items: list[dict[str, Any]], ix: _Index) -> list[dict[str, Any]]:
    """max_component_ppv per (deployment, recording reference, source), only when the source's OWN recorded evidence,
    independent of which PPV values are available (``source_components``), names the expected components and all of
    them are present (C01, R3); its precision is the derived bound max(u_i) over ALL components (C02)."""
    groups: dict[tuple, list[dict[str, Any]]] = defaultdict(list)
    refs_of_source: dict[str, set[str]] = defaultdict(set)
    sources_of_recording: dict[tuple, set[str]] = defaultdict(set)
    for it in items:
        if it["evidence_role"] == "instrument_report":
            refs_of_source[it["source_id"]].add(it["recording_ref"])
            sources_of_recording[(it["deployment_id"], it["recording_ref"])].add(it["source_id"])
            if it["quantity_id"] == "component_ppv":
                groups[(it["deployment_id"], it["recording_ref"], it["source_id"])].append(it)
    out = []
    for (dep, ref, sid), comps in sorted(groups.items()):
        channels = [c["channel_native"] for c in comps]
        # M7 R4: a NOMIS report that states no recording reference may support a REPORT-LOCAL derivation: the maximum
        # of a complete component set documented by its own printed header. It identifies no recording, so it is not
        # attached to one, merged with another report or promoted to an event-receiver observation.
        report_local = (ix.extended and ix.doc_type.get(sid) == "nomis_event_report_pdf" and ref == "-"
                        and all(c["acquisition_status"] == "recording_unidentified" for c in comps))
        if not report_local and (ref == "-" or any(c["acquisition_status"] != "provisional_reference" for c in comps)):
            continue                                      # recording not stated
        if len(refs_of_source[sid]) != 1:
            continue                                      # source evidence cannot be attributed to one recording
        expected, basis = ix.components(sid)
        if expected is None or ix.assignment_unreliable(sid):
            continue                                      # no independent component evidence / labels may be shifted
        others = {frozenset(n.casefold() for n in e) for o in sources_of_recording[(dep, ref)]
                  for e in [ix.components(o)[0]] if e is not None}
        if len(others) > 1 and not report_local:
            continue                                      # sources of this recording document different component sets
        if len({ch.casefold() for ch in channels}) != len(channels) or sorted(channels) != sorted(expected):
            continue                                      # incomplete / extra / ambiguous components
        if any(c["unit_status"] != "documented" or c["canonical_unit"] != "in/s" or c["precision_status"] != "printed_text"
               or c["value_canonical_text"] is None or c["printed_resolution_canonical_text"] is None for c in comps):
            continue                                      # a component lacks a value, printed precision or unit
        if ix.extended and not all(_finite_non_negative(c["value_canonical_text"]) for c in comps):
            continue                                      # cm5: EVERY derivation path needs finite, non-negative components
        vmax =max(Decimal(c["value_canonical_text"]) for c in comps)
        umax = max(Decimal(c["printed_resolution_canonical_text"]) for c in comps)
        winners = sorted(c["channel_native"] for c in comps if Decimal(c["value_canonical_text"]) == vmax)
        first = comps[0]
        key = key_of([dep, ref, sid, "max_component_ppv"])
        it = _blank_item()
        it.update({k: first[k] for k in ("event_id", "deployment_id", "recording_ref", "source_id", "acquisition_key",
                                         "acquisition_status", "acquisition_basis", "sensor_class")})
        it.update(item_id=item_id("derived", key), item_kind="derived", evidence_role="derived_from_instrument_report",
                  derived_from_json=canonical.dumps(sorted(c["item_id"] for c in comps)),
                  quantity_id="max_component_ppv", quantity_status="derived_by_rule",
                  quantity_family=Q.family("max_component_ppv"), precision_status="derived_precision_bound",
                  unit_status="documented", canonical_unit="in/s",
                  conversion_rule="max over the components' canonical values (each converted with its documented "
                                  "exact factor)",
                  value_canonical_text=Q.dec_text(vmax), value_canonical=float(vmax),
                  printed_resolution_canonical_text=Q.dec_text(umax),
                  quantity_qualifier_text=f"maximum over the component set {'|'.join(expected)} documented by the "
                                          f"source ({basis})" +
                                          f"; selected {'|'.join(winners)}" + (" (tie)" if len(winners) > 1 else "") +
                                          f"; derived precision bound max(u_i) = {Q.dec_text(umax)} in/s" +
                                          ("; REPORT-LOCAL derivation: the report identifies no recording, so the "
                                           "value belongs to this report only (no recording, no event-receiver "
                                           "observation)" if report_local else ""))
        if report_local or basis == GEOPHONE_HEADER_BASIS:
            it["method_set"] = COMPONENT_METHOD_SET
        out.append(it)
    return out


def _finite_non_negative(text: str | None) -> bool:
    try:
        number = Decimal(text)
    except (InvalidOperation, TypeError):
        return False
    return number.is_finite() and number >= 0


def characteristics(data: dict[str, list[dict[str, Any]]], method_set: str | None = None) -> list[dict[str, Any]]:
    """``method_set``: the set of the target schema (None = the current one, cm5)."""
    ix = _Index(data, extended=method_set in (None, COMPONENT_METHOD_SET))
    fields = set(Q.TRANSCRIPTION_FIELDS) | set(Q.REGISTER_FIELDS)
    items = [_measurement_item(m, ix) for m in data.get("deployment_measurements", [])]
    qual = {}
    by_field = {(a["source_id"], a["entity_id"], a["locator"], a["field_name"]): a for a in data.get("field_assertions", [])}
    for (sid, eid, loc, fld), a in by_field.items():
        for main, qf in Q.QUALIFIER_FIELDS.items():
            if fld == qf:
                qual[(sid, eid, loc, main)] = a["value_original"]
    items += [_transcription_item(a, ix, qual) for a in data.get("field_assertions", [])
              if a["field_name"] in fields]
    items += _derived_max_items(items, ix)
    for it in items:                       # only what the cm4 additions define is labelled cm4
        if it["evidence_role"] == "historical_register_transcription" or (
                it["item_kind"] == "measurement" and it["quantity_id"] == "max_component_ppv"):
            it["method_set"] = HISTORICAL_METHOD_SET
    return sorted(items, key=lambda r: r["item_id"])


# --------------------------------------------------------------------------- #
# Comparison
# --------------------------------------------------------------------------- #
def _associate(a: dict[str, Any], b: dict[str, Any]) -> tuple[str, str] | None:
    """('provisional_recording_reference' | 'unresolved', basis), or None when the items carry different provisional
    recording references (never paired)."""
    ka, kb = a["acquisition_key"], b["acquisition_key"]
    if ka and kb:
        if ka != kb:
            return None
        return ("provisional_recording_reference",
                f"same provisional recording reference {ka} (not a verified physical recording identity)")
    if a["deployment_id"] and b["deployment_id"] and a["deployment_id"] != b["deployment_id"]:
        return None
    return "unresolved", f"a: {a['acquisition_status']}; b: {b['acquisition_status']}"


def interval(v: Decimal, u: Decimal, convention: str) -> tuple[Decimal, Decimal, bool, bool]:
    """Interval (lo, hi, lo_closed, hi_closed) of true values implied by printed v with resolution u."""
    if convention == "round_half_to_nearest":
        h = u / 2
        return v - h, v + h, True, True
    if convention == "truncation_toward_zero":
        if v > 0:
            return v, v + u, True, False
        if v < 0:
            return v - u, v, False, True
        return -u, u, False, False                       # a printed zero: any true value with |x| < u
    raise ValueError(convention)


def intervals_intersect(x: tuple, y: tuple) -> bool:
    lo = max((x[0], not x[2]), (y[0], not y[2]))         # the larger lower bound; open wins on ties
    hi = min((x[1], x[3]), (y[1], y[3]))                 # the smaller upper bound; open wins on ties
    if lo[0] < hi[0]:
        return True
    return lo[0] == hi[0] and not lo[1] and hi[1]


def rounding_check(va: Decimal, ua: Decimal, vb: Decimal, ub: Decimal) -> dict[str, Any]:
    out = {conv: intervals_intersect(interval(va, ua, conv), interval(vb, ub, conv))
           for conv in ("round_half_to_nearest", "truncation_toward_zero")}
    out["assumption"] = ("hypothetical reporting conventions applied to both values; the sources do not document "
                         "theirs. Tie boundaries of round-half-to-nearest are included (conservative). Rounding "
                         "compatibility is not physical agreement.")
    return out


RC_NOT_APPLICABLE = {"status": "not_applicable",
                     "reason": "a derived maximum component PPV was not itself rounded or truncated by an instrument; "
                               "hypothetical rounding diagnostics apply only to directly printed values"}


def uncertainty_comparison(a: dict[str, Any], b: dict[str, Any], *, independence_documented: bool,
                           k: float | None = None) -> dict[str, Any]:
    """Uncertainty-based test (architecture 6, rule 3). Never computes a combined uncertainty without documented
    standard uncertainties AND documented independence (no covariance is assumed)."""
    if a.get("uncertainty_value") is None or b.get("uncertainty_value") is None or \
            a.get("uncertainty_kind") != "standard" or b.get("uncertainty_kind") != "standard":
        return {"status": "not_performed_uncertainty_undocumented"}
    if not independence_documented or k is None:
        return {"status": "not_performed_dependence_undocumented"}
    ua, ub = Decimal(repr(a["uncertainty_value"])), Decimal(repr(b["uncertainty_value"]))
    bound = Decimal(repr(k)) * Q.DEC.sqrt(ua * ua + ub * ub)
    diff = abs(Decimal(a["value_canonical_text"]) - Decimal(b["value_canonical_text"]))
    return {"status": "performed", "k": k, "combined_standard_uncertainty": Q.dec_text(Q.DEC.sqrt(ua * ua + ub * ub)),
            "within": diff <= bound, "assumption": "independence documented by the caller; covariance zero"}


def _difference_definition(method_id: str, relationship: str) -> str:
    if method_id == M2_METHOD["method_id"]:
        return "value_a - value_b = instrument-reported minus waveform-derived (Milestone-2 convention)"
    if relationship == "transcription_of_report":
        return "value_a - value_b = transcribed value minus the instrument-reported value it may transcribe"
    return "value_a - value_b with a, b ordered by item id (neither is a reference)"


def _compare(method_id: str, a: dict[str, Any], b: dict[str, Any], relationship: str, assoc: tuple[str, str],
             circular: bool = False, m2: dict[str, Any] | None = None) -> dict[str, Any]:
    reasons: list[str] = []
    row: dict[str, Any] = {
        "comparison_id": "cmp1_" + canonical.sha256_hex(f"{method_id}|{a['item_id']}|{b['item_id']}")[:32],
        "event_id": a["event_id"], "item_a_id": a["item_id"], "item_b_id": b["item_id"], "relationship": relationship,
        "association_status": assoc[0], "association_basis": assoc[1],
        "association_depends_on_compared_values": circular, "quantity_a": a["quantity_id"],
        "quantity_b": b["quantity_id"], "canonical_unit": None, "method_id": method_id,
        "method_version": METHOD_VERSIONS[method_id], "value_a_text": None, "value_b_text": None, "value_a": None, "value_b": None,
        "difference_definition": _difference_definition(method_id, relationship), "signed_difference": None,
        "absolute_difference": None, "relative_difference": None, "relative_difference_status": "not_applicable",
        "tolerance_kind": None, "tolerance_value": None, "tolerance_basis": None, "rounding_check_json": None,
        "numerical_coincidence_json": None, "source_reconciliation_key": None}
    for side, it in (("a", a), ("b", b)):
        if it["value_text"] is None and it["value_original_f64"] is None and it["value_canonical_text"] is None:
            reasons.append(f"missing_numerical_value:{side}")
        if it["unit_status"] == "dimension_mismatch":
            reasons.append(f"unit_dimension_mismatch:{side}")
        elif it["unit_status"] in ("absent", "unrecognised"):
            reasons.append(f"unit_{it['unit_status']}:{side}")
        if it["quantity_status"] == "undocumented":
            reasons.append(f"quantity_undocumented:{side}")
            if Q.documented(it["quantity_id"]):
                reasons.append(f"channel_assignment_unreliable:{side}")
    if assoc[0] == "unresolved":
        reasons.append("association_unresolved")
    elif assoc[0] == "provisional_amplitude_match" and not circular:
        reasons.append("association_supported_only_by_amplitude_match")
    if a["unit_status"] == b["unit_status"] == "documented" and a["canonical_unit"] != b["canonical_unit"]:
        reasons.append("canonical_units_not_interconvertible")
    qa, qb = a["quantity_id"], b["quantity_id"]
    if Q.documented(qa) and Q.documented(qb):
        if qa != qb:
            reasons.append("different_quantities")
        elif qa in Q.COMPONENT_QUANTITIES and (a["channel_native"] is None or b["channel_native"] is None):
            reasons.append("quantity_undocumented:component_not_identified")
        elif qa in Q.COMPONENT_QUANTITIES and a["channel_native"] != b["channel_native"]:
            reasons.append("different_components")
    if circular:
        reasons.append("association_established_by_compared_values")

    def has(prefix: str) -> bool:
        return any(r.startswith(prefix) for r in reasons)

    precedence = (("missing_numerical_evidence", has("missing_numerical_value")),
                  ("insufficient_association", has("association_unresolved")),
                  ("incompatible_units", has("unit_dimension_mismatch")),
                  ("incompatible_quantities", has("different_quantities") or has("different_components")),
                  ("quantity_definition_unresolved", has("quantity_undocumented")),
                  ("unit_unresolved", has("unit_absent") or has("unit_unrecognised")
                   or has("canonical_units_not_interconvertible")))
    outcome = next((o for o, hit in precedence if hit), None)
    units_ok = not (has("unit_") or has("canonical_units_not_interconvertible"))
    if units_ok and a["unit_status"] == "documented":
        row["canonical_unit"] = a["canonical_unit"]

    printed = a["printed_resolution_canonical_text"] is not None and b["printed_resolution_canonical_text"] is not None
    if m2 is not None and outcome is None:
        row.update(value_a=m2["reported_value"], value_b=m2["waveform_value"],
                   value_a_text=Q.dec_text(Decimal(repr(m2["reported_value"]))),
                   value_b_text=Q.dec_text(Decimal(repr(m2["waveform_value"]))),
                   signed_difference=m2["difference"], absolute_difference=abs(m2["difference"]),
                   tolerance_kind="m2_reconciliation", tolerance_value=m2["tolerance"],
                   tolerance_basis=m2["tolerance_basis"], source_reconciliation_key=reconciliation_key(m2),
                   relative_difference_status="no_reference_established", canonical_unit=m2["unit"])
        outcome = M2_METHOD["definition"]["status_map"][m2["status"]]
    elif outcome is None and not printed:
        reasons.append("printed_precision_unknown")
        outcome = "unresolved"
    elif outcome is None:
        va, vb = Decimal(a["value_canonical_text"]), Decimal(b["value_canonical_text"])
        ua, ub = Decimal(a["printed_resolution_canonical_text"]), Decimal(b["printed_resolution_canonical_text"])
        tol, diff = ua + ub, va - vb
        outcome = "consistent" if abs(diff) <= tol else "inconsistent"
        row.update(value_a_text=Q.dec_text(va), value_b_text=Q.dec_text(vb), value_a=float(va), value_b=float(vb),
                   signed_difference=float(diff), absolute_difference=float(abs(diff)),
                   tolerance_kind="printed_precision_sum", tolerance_value=float(tol),
                   tolerance_basis=f"printed resolution {Q.dec_text(ua)} + {Q.dec_text(ub)} {row['canonical_unit']}",
                   rounding_check_json=canonical.dumps(
                       RC_NOT_APPLICABLE if "derived" in (a["item_kind"], b["item_kind"])
                       else rounding_check(va, ua, vb, ub)))
        if relationship != "transcription_of_report":
            row["relative_difference_status"] = "no_reference_established"
        elif abs(vb) <= tol:
            row["relative_difference_status"] = "reference_indistinguishable_from_zero"
        else:
            row["relative_difference_status"] = "computed"
            row["relative_difference"] = float(Q.DEC.divide(diff, vb))
    elif outcome == "quantity_definition_unresolved" and assoc[0] != "unresolved" and units_ok and printed:
        va, vb = Decimal(a["value_canonical_text"]), Decimal(b["value_canonical_text"])
        tol = Decimal(a["printed_resolution_canonical_text"]) + Decimal(b["printed_resolution_canonical_text"])
        row["numerical_coincidence_json"] = canonical.dumps({
            "statement": "numbers compared only to show whether they coincide; the quantity definition is not "
                         "documented, so this is NOT a conclusion that the two values denote the same quantity",
            "absolute_difference": Q.dec_text(abs(va - vb)), "printed_precision_tolerance": Q.dec_text(tol),
            "unit": row["canonical_unit"], "within_printed_precision": abs(va - vb) <= tol})
    row["outcome"] = outcome
    row["reason_codes_json"] = canonical.dumps(sorted(set(reasons)))
    conditional = assoc[0] == "provisional_amplitude_match"       # includes the circular metrics
    row["automated_status"] = ("not_assessed" if conditional else
                               "automated_consistent" if outcome == "consistent" else
                               "automated_inconsistent" if outcome == "inconsistent" else "not_assessed")
    unc = uncertainty_comparison(a, b, independence_documented=False)
    row["uncertainty_comparison_status"] = unc["status"]
    row["requires_review"] = outcome in REVIEW_OUTCOMES or circular or conditional
    return row


def comparisons(data: dict[str, list[dict[str, Any]]], items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    meas ={i["measurement_key"]: i for i in items if i["item_kind"] == "measurement"}
    waves = {w["waveform_id"]: w for w in data.get("waveform_registry", [])}
    out: dict[str, dict[str, Any]] = {}

    def add(row: dict[str, Any]) -> None:
        out[row["comparison_id"]] = row

    # 1. Milestone-2 reconciliation rows with a waveform counterpart, adopted unchanged
    for r in data.get("measurement_reconciliation", []):
        if r["status"] not in M2_METHOD["definition"]["status_map"] or not r.get("waveform_id"):
            continue
        rep = meas.get(key_of([r["deployment_id"], r["recording_ref"], "instrument_reported", r["channel_native"],
                               r["metric"], r["reported_source_id"]]))
        der = next((i for i in items if i["item_kind"] == "measurement" and i["evidence_role"] == "waveform_derivation"
                    and i["waveform_id"] == r["waveform_id"] and i["deployment_id"] == r["deployment_id"]
                    and i["recording_ref"] == r["recording_ref"] and i["channel_native"] == r["channel_native"]
                    and i["quantity_id"] == Q.METRIC_QUANTITY[r["metric"]]), None)
        if rep is None or der is None:
            continue
        w = waves.get(r["waveform_id"]) or {}
        amplitude = w.get("deployment_link_status") == "corroborated_by_report"
        circular = amplitude and r["metric"] in ("ppv", "peak_pressure")
        assoc = ("provisional_amplitude_match" if amplitude else "provisional_recording_reference",
                 f"waveform {w.get('deployment_link_status')}: {w.get('deployment_link_evidence')}"
                 + ("; the deployment association rests on matching amplitudes to this report" if amplitude else
                    "; provisional recording reference, not a verified physical recording identity"))
        add(_compare(M2_METHOD["method_id"], rep, der, "same_acquisition_derived", assoc, circular, m2=r))

    reported = [i for i in items if i["evidence_role"] in ("instrument_report", "derived_from_instrument_report")]
    trans = [i for i in items if i["evidence_role"] == "engineering_transcription" and i["event_id"] is not None]
    # 2. repeated instrument reports of the same deployment, channel and metric
    groups: dict[tuple, list[dict[str, Any]]] = defaultdict(list)
    for i in reported:
        if i["item_kind"] == "measurement":
            groups[(i["deployment_id"], i["channel_native"], i["quantity_id"])].append(i)
    for lst in groups.values():
        lst.sort(key=lambda i: i["item_id"])
        for x in range(len(lst)):
            for y in range(x + 1, len(lst)):
                a, b = lst[x], lst[y]
                if a["source_id"] == b["source_id"]:
                    continue
                assoc = _associate(a, b)
                if assoc:
                    rel = "same_acquisition_repeated_report" if assoc[0] != "unresolved" else "unresolved"
                    add(_compare(PP_METHOD["method_id"], a, b, rel, assoc))
    # 3. transcription vs instrument-reported / derived
    for t in trans:
        for c in reported:
            if c["event_id"] != t["event_id"] or c["quantity_family"] != t["quantity_family"] or \
                    c["sensor_class"] != t["sensor_class"]:
                continue
            assoc = _associate(t, c)
            if assoc:
                rel = "transcription_of_report" if assoc[0] != "unresolved" else "unresolved"
                add(_compare(PP_METHOD["method_id"], t, c, rel, assoc))
    # 4. transcription vs transcription
    trans.sort(key=lambda i: i["item_id"])
    for x in range(len(trans)):
        for y in range(x + 1, len(trans)):
            a, b = trans[x], trans[y]
            if a["source_id"] == b["source_id"] or a["event_id"] != b["event_id"] or \
                    a["quantity_family"] != b["quantity_family"] or a["sensor_class"] != b["sensor_class"]:
                continue
            assoc = _associate(a, b)
            if assoc:
                rel = "repeated_transcription" if assoc[0] != "unresolved" else "unresolved"
                add(_compare(PP_METHOD["method_id"], a, b, rel, assoc))
    return [out[k] for k in sorted(out)]


def build(data: dict[str, list[dict[str, Any]]], method_set: str | None = None) -> dict[str, list[dict[str, Any]]]:
    """The three M4C tables for a dataset (pure; the input is not modified). ``method_set``: the set the target
    schema declares; None = cm4 exactly when the data hold something only cm4 defines."""
    items = characteristics(data, method_set)
    if method_set is None:
        extended = any(i["method_set"] == HISTORICAL_METHOD_SET for i in items)
        method_set = HISTORICAL_METHOD_SET if extended else METHOD_SET
        if any(i["method_set"] == COMPONENT_METHOD_SET for i in items):
            method_set = COMPONENT_METHOD_SET
    return {"measurement_characteristics": items, "comparison_methods": method_rows(method_set),
            "comparisons": comparisons(data, items)}


__all__ = ["build", "characteristics", "comparisons", "method_rows", "method_set_sha256", "item_id",
           "uncertainty_comparison", "rounding_check", "reconciliation_key", "M4C_TABLE_NAMES", "METHOD_SET"]
