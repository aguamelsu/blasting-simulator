"""Evidence fingerprints ``fp1`` (M4B.3).

A decision records the evidence items it relied on and their combined fingerprint. Re-evaluated later with the SAME
version, a different fingerprint means the scientifically relevant evidence changed and the decision becomes ``stale``
(with the list of added / removed / changed items).

Evidence item = ``{kind, stable_id, content_hash}``; ``content_hash = sha256(cj1(content))``. Content includes every
scientifically relevant value of the item - printed text, units, acquisition metadata, method parameters **and derived
results** (a changed derived value is detected even if no method version changed) - and excludes what is not evidence:
file paths and names, run ids, ingestion/extraction timestamps, parser versions, Office metadata (``office.*``), the
pipeline's free-text explanations, and row order. Numbers use exact canonical forms (``canonical.num``: binary64 as
``f64:<hex>``; printed decimals stay text), so nothing depends on float formatting.

Selectors (which items are relevant for a target and dimension) are fixed by the version. An unrelated new document
never enters a selector; a new document that asserts the *same* relevant fields for the same event/entity does.

``FP1_DEFINITION`` is the data form of this version (columns, field sets, selectors); it is hashed into snapshots and
copied into backup bundles. Changing any of it requires a new version (``fp2``); fp1 stays available forever.

``fp2`` (M4C) is fp1 unchanged plus the measurement-comparison evidence: measurement characteristics (quantity, unit
rule, printed precision, acquisition, resolution/uncertainty references), comparisons (values, differences, tolerance,
outcome) and the comparison method definitions; it adds the target kind ``comparison`` for numerical validity. A
decision is always re-evaluated with the version it names, so fp1 decisions are never affected by fp2.

``fp3`` (M4D) is fp2 unchanged plus the recording identity evidence (``identity.recordings``): recordings, their
evidence links, the evidence-origin (legacy) association claims and the identity rule set; it adds the target kind
``recording`` for deployment identity and event association. Decision-derived identity state (decision claims,
effective associations, minted deployments) is never evidence. fp1 and fp2 decisions are never affected by fp3.

``fp4`` (M4E) is fp3 unchanged plus the prediction evidence (``predictions``, ``prediction_pairings``); it adds the
target kind ``prediction_pair`` for the ``prediction_pairing`` dimension (a prediction is a benchmark, never a
measurement). Eligibility results are derived from decisions and are never evidence. fp1-fp3 decisions are never
affected by fp4.
"""

from __future__ import annotations

import datetime as dt
import json
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from . import canonical

VERSION = "fp1"
TIME_FIELDS = ("event_date", "report_date", "report_date_unlabeled", "instrument_event_datetime",
               "event_file_name_datetime", "detonation_time")
GEO_FIELDS = ("location", "gps_coordinates", "distance_to_source", "gps_location", "gps_source_location", "distance",
              "seismograph_location", "seismograph_distance", "blast_area_coordinates", "sample_hole_coordinate",
              "gps_distance")
EXCLUDED_FIELD_PREFIXES = ("office.",)

COLUMNS: dict[str, tuple[str, ...]] = {
    "source": ("size_bytes", "doc_type"),
    "assertion": ("event_id", "entity_type", "entity_id", "field_name", "value_original", "value_normalized",
                  "unit_original", "unit_standard", "source_id", "locator"),
    "association": ("event_id", "source_id", "association_basis", "corroboration_status"),
    "event_time": ("event_date", "detonation_time_local", "detonation_time_status", "event_time_zone", "event_time_utc"),
    "event_vertex": ("event_id", "vertex_seq", "latitude_deg", "longitude_deg", "source_id", "locator"),
    "instrument": ("instrument_id", "vendor", "model", "serial_number"),
    "deployment": ("deployment_id", "event_id", "instrument_id", "component_scheme", "sensor_latitude_deg",
                   "sensor_longitude_deg", "distance_to_blast_m", "distance_basis", "instrument_version_text",
                   "calibration_date", "sample_rate_hz", "pretrigger_s", "record_time_s", "trigger_source",
                   "trigger_level_geo_in_s", "trigger_level_mic_psi", "recording_count",
                   "max_component_ppv_reported_in_s", "max_component_ppv_reported_channel",
                   "max_component_ppv_waveform_in_s", "max_component_ppv_waveform_channel", "ppv_difference_in_s",
                   "ppv_precision_in_s", "ppv_validation_status", "has_waveform"),
    "deployment_geo": ("deployment_id", "event_id", "sensor_latitude_deg", "sensor_longitude_deg", "distance_to_blast_m",
                       "distance_basis"),
    "measurement": ("deployment_id", "recording_ref", "origin", "channel_native", "metric", "source_id", "waveform_id",
                    "value", "unit", "value_standardized", "unit_standardized", "conversion_note", "sample_index",
                    "locator"),
    "reconciliation": ("deployment_id", "recording_ref", "channel_native", "metric", "reported_source_id",
                       "waveform_id", "reported_value", "waveform_value", "difference", "tolerance", "tolerance_basis",
                       "unit", "status"),
    "waveform": ("waveform_id", "event_id", "deployment_id", "deployment_link_status", "source_id", "format_variant",
                 "recording_ref", "n_samples", "sample_rate_hz", "pretrigger_s", "record_time_s",
                 "sample_count_convention", "expected_n_samples", "trigger_sample_index", "time_reference_status",
                 "channel_names", "channel_units", "units_original", "acquisition_metadata_source",
                 "content_fingerprint"),
}

SUPPORTED: dict[str, tuple[str, ...]] = {
    "source_provenance": ("source", "assertion"),
    "event_association": ("source_event", "deployment", "waveform"),
    "deployment_identity": ("deployment", "waveform"),
    "measurement_validity_numerical": ("measurement", "reconciliation"),
    "measurement_validity_physical": ("measurement", "deployment"),
    "unit_verification": ("measurement", "assertion"),
    "geographic_verification": ("event", "deployment"),
    "timestamp_verification": ("event", "waveform"),
    "waveform_integrity": ("waveform",),
    "prediction_pairing": (),          # fp1-fp3: no prediction evidence; fp4 (M4E) selects target kind prediction_pair
}

SELECTORS = {
    "source_provenance/source": "source; its event associations; its source-level assertions (office.* excluded)",
    "source_provenance/assertion": "assertion; its source",
    "event_association/source_event": "association; source; the source's assertions for the event; every other "
                                      "source's event-level assertions of the same fields and of the time fields",
    "event_association/deployment": "deployment; instrument; deployment assertions; event-level time assertions; "
                                    "waveforms linked to the deployment",
    "event_association/waveform": "waveform; waveform assertions; linked deployment's time assertions; event-level "
                                  "time assertions",
    "deployment_identity/deployment": "deployment; instrument; deployment assertions; waveforms of the event linked "
                                      "to it or unresolved; its measurements' recording references",
    "deployment_identity/waveform": "waveform; waveform assertions; linked deployment",
    "measurement_validity_numerical/measurement": "measurement; printed assertion; reconciliation rows containing it "
                                                  "and their other measurement; waveform; derivation method",
    "measurement_validity_numerical/reconciliation": "reconciliation row; both measurements and printed assertions; "
                                                     "waveform; derivation method",
    "measurement_validity_physical/measurement": "measurement; deployment (setup, calibration, acquisition); "
                                                 "instrument; deployment assertions; waveform",
    "measurement_validity_physical/deployment": "deployment; instrument; deployment assertions; linked waveforms",
    "unit_verification/measurement": "measurement; printed assertion; source; waveform units if any",
    "unit_verification/assertion": "assertion; source",
    "geographic_verification/event": "event geometry vertices; deployments' positions/distances; geographic "
                                     "assertions of the event",
    "geographic_verification/deployment": "deployment position/distance; event geometry; geographic assertions of "
                                          "the deployment and of the event",
    "timestamp_verification/event": "event time fields; every time assertion of the event; the event's waveforms",
    "timestamp_verification/waveform": "waveform; time assertions of the waveform and its deployment; event time fields",
    "waveform_integrity/waveform": "waveform (content fingerprint, sample count, acquisition metadata); source",
}

METHOD_PARAMETERS = {
    "waveform_fingerprint": "abc-waveform-fp-v1",
    "sample_count_convention": "pretrigger_plus_record_time",
    "reconcilable_metrics": ["ppv", "vector_sum", "peak_pressure", "time_of_peak"],
    "reconcile_eps": canonical.num(1e-12),
    "derivation": "no filtering, resampling or baseline correction; peaks over raw samples",
}

FP1_DEFINITION: dict[str, Any] = {
    "version": VERSION, "canonical_serialisation": canonical.CANONICAL_VERSION, "numbers": "f64 hex / printed text",
    "root": "fp1: + sha256(cj1({target: [dimension, target_kind, target_key], items: sorted [kind, stable_id, content_hash]}))", "columns": {k: list(v) for k, v in COLUMNS.items()},
    "time_fields": list(TIME_FIELDS), "geo_fields": list(GEO_FIELDS),
    "excluded_field_prefixes": list(EXCLUDED_FIELD_PREFIXES), "supported": {k: list(v) for k, v in SUPPORTED.items()},
    "selectors": SELECTORS, "method_parameters": METHOD_PARAMETERS,
}


# --------------------------------------------------------------------------- #
# fp2 (M4C): fp1 unchanged + measurement characteristics, comparisons and comparison methods
# --------------------------------------------------------------------------- #
FP2_COLUMNS: dict[str, tuple[str, ...]] = {
    # everything scientifically relevant; excluded: acquisition_basis (the pipeline's explanation text)
    "measurement_characteristic": (
        "item_kind", "measurement_key", "assertion_id", "derived_from_json", "event_id", "deployment_id",
        "recording_ref", "source_id", "waveform_id", "evidence_role", "acquisition_key", "acquisition_status",
        "quantity_id", "quantity_status", "quantity_family", "sensor_class", "channel_native",
        "quantity_qualifier_text", "value_text", "printed_exponent", "precision_status", "value_original_f64",
        "unit_original", "unit_status", "canonical_unit", "conversion_rule", "value_canonical_text", "value_canonical",
        "printed_resolution_canonical_text", "instrument_resolution_value", "instrument_resolution_unit",
        "instrument_resolution_basis_ref", "uncertainty_value", "uncertainty_unit", "uncertainty_kind",
        "uncertainty_coverage_factor", "uncertainty_basis_ref", "method_set"),
    # excluded: association_basis, tolerance_basis, difference_definition (explanations; their content is fixed by
    # method, relationship, tolerance and the items)
    "comparison": (
        "event_id", "item_a_id", "item_b_id", "relationship", "association_status",
        "association_depends_on_compared_values", "quantity_a", "quantity_b", "canonical_unit", "method_id",
        "method_version", "value_a_text", "value_b_text", "value_a", "value_b", "signed_difference",
        "absolute_difference", "relative_difference", "relative_difference_status", "tolerance_kind",
        "tolerance_value", "outcome", "reason_codes_json", "automated_status", "rounding_check_json",
        "numerical_coincidence_json", "uncertainty_comparison_status", "source_reconciliation_key",
        "requires_review"),
}
SUPPORTED_FP2: dict[str, tuple[str, ...]] = {
    **SUPPORTED, "measurement_validity_numerical": SUPPORTED["measurement_validity_numerical"] + ("comparison",)}
SELECTORS_FP2_ADDED = {
    "measurement_validity_numerical/measurement": "fp1 items + its measurement characteristic + every comparison "
                                                  "containing it (directly or through a value derived from it) with "
                                                  "both items' characteristics and the comparison method",
    "measurement_validity_numerical/reconciliation": "fp1 items + the comparison adopting the row, its items' "
                                                     "characteristics and the comparison method",
    "measurement_validity_numerical/comparison": "comparison; comparison method; both items' characteristics; the "
                                                 "measurement rows, printed assertions, sources and waveforms behind "
                                                 "both items (and the components of a derived item)",
    "measurement_validity_physical/measurement": "fp1 items + its measurement characteristic (resolution and "
                                                 "uncertainty basis references)",
    "unit_verification/measurement": "fp1 items + its measurement characteristic (unit status, documented rule)",
    "unit_verification/assertion": "fp1 items + its measurement characteristic when it is a measurement item",
}


# --------------------------------------------------------------------------- #
# fp3 (M4D): fp2 unchanged + recording identity and association evidence
# --------------------------------------------------------------------------- #
VERSIONS = ("fp1", "fp2", "fp3", "fp4")
FP3_COLUMNS: dict[str, tuple[str, ...]] = {
    # excluded: measurement_count (more extracted values of the same recording do not change its identity) and the
    # pipeline's explanation texts (event_association_basis, link_basis)
    "recording": ("recording_id", "construction", "record_scope", "parent_recording_id", "event_id", "instrument_id",
                  "recording_ref_canonical", "ref_kind", "legacy_deployment_id", "source_ids_json", "source_basis_json",
                  "waveform_ids_json", "acquisition_times_json", "identity_status", "identity_conflicts_json",
                  "event_association_status", "same_instrument_candidate_groups_in_event", "rule_set"),
    "recording_link": ("evidence_kind", "evidence_key", "event_id", "recording_id", "source_id", "link_status",
                       "link_depends_on_compared_values", "rule_set"),
    # evidence-origin claims only: decision claims are governance state, never evidence (a decision would otherwise
    # make itself stale)
    "recording_claim": ("recording_id", "deployment_id", "origin", "claim"),
}
SUPPORTED_FP3: dict[str, tuple[str, ...]] = {
    **SUPPORTED_FP2,
    "deployment_identity": SUPPORTED_FP2["deployment_identity"] + ("recording", "recording_identity"),
    "event_association": SUPPORTED_FP2["event_association"] + ("recording",),
}
SELECTORS_FP3_ADDED = {
    "deployment_identity/recording_identity": "candidate group (documents with their basis, waveforms, times, "
                                              "conflicts, status) and its per-document candidates; identity rule "
                                              "set; its waveform links; the time assertions of its documents; its "
                                              "waveforms; the other candidate groups of the instrument in the event",
    "deployment_identity/recording": "recording (documents, waveforms, times, conflicts) and, for a per-document "
                                     "candidate, its group; its legacy (evidence) "
                                     "association claim; identity rule set; its waveform links (how each waveform was "
                                     "attached); every other recording of the same instrument in the event; the "
                                     "legacy deployment, instrument and every deployment assertion (setup, position, "
                                     "time); its waveforms",
    "event_association/recording": "recording; identity rule set; every event association of its documents; event time "
                                   "fields and event-level time assertions; the time assertions of its documents",
    "deployment_identity/deployment": "fp2 items + every recording whose evidence names the deployment and its claim",
    "deployment_identity/waveform": "fp2 items + the waveform's link and its recording",
    "measurement_validity_numerical/measurement": "fp2 items + the recording links (and recordings) of the measurement "
                                                  "and of every item of the selected comparisons",
    "measurement_validity_numerical/reconciliation": "fp2 items + the recording links of both measurements",
    "measurement_validity_numerical/comparison": "fp2 items + the recording links (and recordings) of both items",
}


# --------------------------------------------------------------------------- #
# fp4 (M4E): fp3 unchanged + prediction and pairing evidence
# --------------------------------------------------------------------------- #
FP4_COLUMNS: dict[str, tuple[str, ...]] = {
    "prediction": ("prediction_id", "prediction_origin", "provider_label", "independence_status", "source_id",
                   "event_id", "locator", "quantity_id", "value_text", "value_original_f64", "unit_original",
                   "target_description"),
    "prediction_pairing": ("pairing_id", "prediction_id", "deployment_id", "pairing_basis", "source_id", "locator"),
}
SUPPORTED_FP4: dict[str, tuple[str, ...]] = {**SUPPORTED_FP3, "prediction_pairing": ("prediction_pair",)}
SELECTORS_FP4_ADDED = {
    "prediction_pairing/prediction_pair": "the pairing claim; its prediction (origin, independence, quantity, value, "
                                          "unit); the paired deployment and instrument; every recording of that "
                                          "deployment with the identity rule set; the other pairings of the prediction"}


def supported_kinds(version: str | None, dimension: str) -> tuple[str, ...]:
    """Target kinds a fingerprint version can select for a dimension (version None: any known version)."""
    if version == "fp1":
        return SUPPORTED.get(dimension, ())
    if version == "fp2":
        return SUPPORTED_FP2.get(dimension, ())
    if version == "fp3":
        return SUPPORTED_FP3.get(dimension, ())
    if version == "fp4":
        return SUPPORTED_FP4.get(dimension, ())
    if version is None:
        return tuple(dict.fromkeys(SUPPORTED.get(dimension, ()) + SUPPORTED_FP2.get(dimension, ())
                                   + SUPPORTED_FP3.get(dimension, ()) + SUPPORTED_FP4.get(dimension, ())))
    return ()


def fp3_definition() -> dict[str, Any]:
    """Static, like fp2: the identity rule set reaches fingerprints through the ``identity_rules`` item (sha256 of its
    definition) and the ``rule_set`` columns, so a rule change makes decisions stale instead of redefining fp3."""
    return {"version": "fp3", "extends": "fp2 (columns, selectors and comparison evidence unchanged)",
            "fp2_definition_sha256": canonical.sha256_hex(canonical.dumps(fp2_definition())),
            "identity_rules": "evidence item identity_rules [rule set id, sha256 of its canonical definition] in every "
                              "selector that uses identity evidence",
            "root": "fp3: + sha256(cj1({target: [dimension, target_kind, target_key], items: sorted [kind, stable_id, "
                    "content_hash]}))",
            "columns_added": {k: list(v) for k, v in FP3_COLUMNS.items()},
            "supported": {k: list(v) for k, v in SUPPORTED_FP3.items()}, "selectors_added": SELECTORS_FP3_ADDED,
            "derived_tables": "recordings / recording_evidence_links of the evidence dataset (computed with the identity "
                              "rule set when the dataset does not carry them); association claims of origin "
                              "legacy_schema3 only; nothing derived from decisions"}


def fp4_definition() -> dict[str, Any]:
    return {"version": "fp4", "extends": "fp3 (columns, selectors, identity and comparison evidence unchanged)",
            "fp3_definition_sha256": canonical.sha256_hex(canonical.dumps(fp3_definition())),
            "root": "fp4: + sha256(cj1({target: [dimension, target_kind, target_key], items: sorted [kind, stable_id, "
                    "content_hash]}))",
            "columns_added": {k: list(v) for k, v in FP4_COLUMNS.items()},
            "supported": {k: list(v) for k, v in SUPPORTED_FP4.items()}, "selectors_added": SELECTORS_FP4_ADDED,
            "evidence_tables": "predictions / prediction_pairings of the evidence dataset (empty when absent); "
                               "nothing derived from decisions or from eligibility results"}


def fp2_definition() -> dict[str, Any]:
    """Static: the definition does not embed the comparison rule set. A rule change reaches every affected
    fingerprint through the ``comparison_method`` items (definition sha256 + version) and the characteristics'
    ``method_set`` column, so it makes decisions stale instead of silently redefining fp2."""
    return {"version": "fp2", "extends": "fp1 (columns, selectors and method parameters unchanged)",
            "fp1_definition_sha256": canonical.sha256_hex(canonical.dumps(FP1_DEFINITION)),
            "comparison_rules": "evidence items: comparison_method [method_id, sha256(cj1({definition_sha256, "
                                "method_version}))] for every comparison selected; characteristic column method_set",
            "root": "fp2: + sha256(cj1({target: [dimension, target_kind, target_key], items: sorted [kind, "
                    "stable_id, content_hash]}))",
            "columns_added": {k: list(v) for k, v in FP2_COLUMNS.items()},
            "supported": {k: list(v) for k, v in SUPPORTED_FP2.items()}, "selectors_added": SELECTORS_FP2_ADDED,
            "derived_tables": "measurement_characteristics / comparisons / comparison_methods of the evidence dataset; "
                              "computed with the comparison method set when the dataset does not carry them"}


class UnsupportedTarget(ValueError):
    pass


def _canon(v: Any) -> Any:
    if isinstance(v, float):
        return canonical.num(v)
    if isinstance(v, (dt.date, dt.datetime)):
        return canonical.iso(v)
    return v


def content_hash(content: dict[str, Any]) -> str:
    return canonical.digest({k: _canon(v) for k, v in content.items()})


def key_of(values: list[Any]) -> str:
    """Composite target key: cj1 JSON array of the primary-key values."""
    return canonical.dumps([_canon(v) for v in values])


def measurement_key(r: dict[str, Any]) -> str:
    return key_of([r["deployment_id"], r["recording_ref"], r["origin"], r["channel_native"], r["metric"], r["source_id"]])


def reconciliation_key(r: dict[str, Any]) -> str:
    return key_of([r["deployment_id"], r["recording_ref"], r["channel_native"], r["metric"], r["reported_source_id"]])


def source_event_key(event_id: str, source_id: str) -> str:
    return key_of([event_id, source_id])


@dataclass(frozen=True)
class Fingerprint:
    version: str
    fingerprint: str
    items: tuple[dict[str, str], ...]

    def item_map(self) -> dict[tuple[str, str], str]:
        return {(i["kind"], i["stable_id"]): i["content_hash"] for i in self.items}


def diff(old_items: list[dict[str, str]], new: Fingerprint | None) -> dict[str, list[str]]:
    a = {(i["kind"], i["stable_id"]): i["content_hash"] for i in old_items}
    b = new.item_map() if new else {}
    fmt = lambda k: f"{k[0]}:{k[1]}"  # noqa: E731
    return {"added": sorted(fmt(k) for k in b.keys() - a.keys()),
            "removed": sorted(fmt(k) for k in a.keys() - b.keys()),
            "changed": sorted(fmt(k) for k in a.keys() & b.keys() if a[k] != b[k])}


class EvidenceContext:
    """Indexes over one schema-3 dataset ``{table: [rows]}`` (the evidence a decision can be checked against)."""

    def __init__(self, dataset: dict[str, list[dict[str, Any]]]):
        self._dataset = dataset
        self._m4c_index: dict[str, Any] | None = None
        self._m4d_index: dict[str, Any] | None = None
        g = lambda name: dataset.get(name, [])  # noqa: E731
        self.events = {r["event_id"]: r for r in g("events")}
        self.sources = {r["source_id"]: r for r in g("source_registry")}
        self.assoc = {(r["event_id"], r["source_id"]): r for r in g("source_event_associations")}
        self.assoc_by_source = defaultdict(list)
        for r in g("source_event_associations"):
            self.assoc_by_source[r["source_id"]].append(r)
        self.deployments = {r["deployment_id"]: r for r in g("deployments")}
        self.deployments_by_event = defaultdict(list)
        for r in g("deployments"):
            self.deployments_by_event[r["event_id"]].append(r)
        self.instruments = {r["instrument_id"]: r for r in g("instruments")}
        self.measurements = {measurement_key(r): r for r in g("deployment_measurements")}
        self.meas_by_dep = defaultdict(list)
        for r in g("deployment_measurements"):
            self.meas_by_dep[r["deployment_id"]].append(r)
        self.recon = {reconciliation_key(r): r for r in g("measurement_reconciliation")}
        self.recon_by_dep = defaultdict(list)
        for r in g("measurement_reconciliation"):
            self.recon_by_dep[r["deployment_id"]].append(r)
        self.waveforms = {r["waveform_id"]: r for r in g("waveform_registry")}
        self.wf_by_event = defaultdict(list)
        for r in g("waveform_registry"):
            self.wf_by_event[r["event_id"]].append(r)
        self.assertions = {r["assertion_id"]: r for r in g("field_assertions")
                           if not r["field_name"].startswith(EXCLUDED_FIELD_PREFIXES)}
        self.as_by_entity = defaultdict(list)
        self.as_by_event = defaultdict(list)
        self.as_by_source_event = defaultdict(list)
        self.as_printed = defaultdict(list)
        for r in self.assertions.values():
            self.as_by_entity[(r["entity_type"], r["entity_id"])].append(r)
            self.as_by_event[r["event_id"]].append(r)
            self.as_by_source_event[(r["source_id"], r["event_id"])].append(r)
            self.as_printed[(r["source_id"], r["locator"], r["entity_id"])].append(r)
        self.geometry = defaultdict(list)
        for r in g("event_geometry"):
            self.geometry[r["event_id"]].append(r)
        self.predictions = {r["prediction_id"]: r for r in g("predictions")}
        self.pairings = {r["pairing_id"]: r for r in g("prediction_pairings")}

    # ------------------------------------------------------------------ targets
    def target_row(self, kind: str, key: str) -> dict[str, Any] | None:
        if kind == "event":
            return self.events.get(key)
        if kind == "source":
            return self.sources.get(key)
        if kind == "source_event":
            try:
                e, s = json.loads(key)
            except (ValueError, TypeError):
                return None
            return self.assoc.get((e, s))
        if kind == "deployment":
            return self.deployments.get(key)
        if kind == "measurement":
            return self.measurements.get(key)
        if kind == "reconciliation":
            return self.recon.get(key)
        if kind == "waveform":
            return self.waveforms.get(key)
        if kind == "assertion":
            return self.assertions.get(key)
        if kind == "comparison":
            return self._m4c()["comparisons"].get(key)
        if kind in ("recording", "recording_identity"):
            return self._m4d()["recordings"].get(key)
        if kind == "prediction_pair":
            return self.pairings.get(key)
        return None

    def target_event(self, kind: str, key: str) -> str | None:
        row = self.target_row(kind, key)
        if row is None or kind == "source":
            return None
        if kind == "comparison":
            return row["event_id"]
        if kind == "prediction_pair":
            return self.predictions.get(row["prediction_id"], {}).get("event_id")
        if kind in ("measurement", "reconciliation"):
            dep = self.deployments.get(row["deployment_id"])
            return dep["event_id"] if dep else None
        return row.get("event_id")

    # ------------------------------------------------------------------ items
    @staticmethod
    def _item(kind: str, stable_id: str, row: dict[str, Any], columns_kind: str | None = None) -> dict[str, str]:
        cols = COLUMNS[columns_kind or kind]
        return {"kind": kind, "stable_id": stable_id, "content_hash": content_hash({c: row.get(c) for c in cols})}

    def _assertions(self, rows) -> list[dict[str, str]]:
        return [self._item("assertion", r["assertion_id"], r) for r in rows]

    def _source(self, sid: str | None) -> list[dict[str, str]]:
        r = self.sources.get(sid) if sid else None
        return [self._item("source", sid, r)] if r else []

    def _waveform(self, wid: str | None) -> list[dict[str, str]]:
        r = self.waveforms.get(wid) if wid else None
        return [self._item("waveform", wid, r)] if r else []

    def _deployment(self, did: str | None, geo: bool = False) -> list[dict[str, str]]:
        r = self.deployments.get(did) if did else None
        if not r:
            return []
        items = [self._item("deployment_geo" if geo else "deployment", did, r)]
        if not geo and r["instrument_id"] in self.instruments:
            items.append(self._item("instrument", r["instrument_id"], self.instruments[r["instrument_id"]]))
        return items

    def _event_time(self, eid: str | None) -> list[dict[str, str]]:
        r = self.events.get(eid) if eid else None
        return [self._item("event_time", eid, r)] if r else []

    def _time_assertions(self, rows) -> list[dict[str, str]]:
        return self._assertions(r for r in rows if r["field_name"] in TIME_FIELDS)

    def _printed(self, m: dict[str, Any]) -> list[dict[str, str]]:
        return self._assertions(self.as_printed.get((m["source_id"], m.get("locator"), m["deployment_id"]), []))

    def _measurement(self, m: dict[str, Any]) -> list[dict[str, str]]:
        items = [self._item("measurement", measurement_key(m), m)] + self._printed(m)
        if m.get("waveform_id"):
            items += self._waveform(m["waveform_id"])
        if m["origin"] == "waveform_derived":
            items.append({"kind": "method", "stable_id": "waveform_derivation",
                          "content_hash": canonical.digest(METHOD_PARAMETERS)})
        return items

    def _recon_rows_for(self, m: dict[str, Any]) -> list[dict[str, Any]]:
        out = []
        for r in self.recon_by_dep.get(m["deployment_id"], []):
            if (r["recording_ref"], r["channel_native"], r["metric"]) != (m["recording_ref"], m["channel_native"], m["metric"]):
                continue
            if (m["origin"] == "instrument_reported" and r["reported_source_id"] == m["source_id"]) or \
                    (m["origin"] == "waveform_derived" and r.get("waveform_id") and r["waveform_id"] == m.get("waveform_id")):
                out.append(r)
        return out

    def _recon_measurements(self, r: dict[str, Any]) -> list[dict[str, Any]]:
        out = []
        for m in self.meas_by_dep.get(r["deployment_id"], []):
            if (m["recording_ref"], m["channel_native"], m["metric"]) != (r["recording_ref"], r["channel_native"], r["metric"]):
                continue
            if (m["origin"] == "instrument_reported" and m["source_id"] == r["reported_source_id"]) or \
                    (m["origin"] == "waveform_derived" and r.get("waveform_id") and m.get("waveform_id") == r["waveform_id"]):
                out.append(m)
        return out

    # ------------------------------------------------------------------ selectors
    def select(self, dimension: str, kind: str, key: str) -> list[dict[str, str]] | None:
        if dimension not in SUPPORTED or kind not in SUPPORTED[dimension]:
            raise UnsupportedTarget(f"fp1 has no selector for dimension {dimension!r} on target kind {kind!r}")
        row = self.target_row(kind, key)
        if row is None:
            return None
        sel = f"{dimension}/{kind}"
        items: list[dict[str, str]] = []
        if sel == "source_provenance/source":
            items += self._source(key) + [self._item("association", key_of([a["event_id"], key]), a)
                                          for a in self.assoc_by_source.get(key, [])]
            items += self._assertions(self.as_by_entity.get(("source", key), []))
        elif sel == "source_provenance/assertion":
            items += self._assertions([row]) + self._source(row["source_id"])
        elif sel == "event_association/source_event":
            e, s = row["event_id"], row["source_id"]
            own = self.as_by_source_event.get((s, e), [])
            fields = {a["field_name"] for a in own if a["entity_type"] == "event"} | set(TIME_FIELDS)
            items += [self._item("association", key, row)] + self._source(s) + self._assertions(own) + self._event_time(e)
            items += self._assertions(a for a in self.as_by_event.get(e, [])
                                      if a["entity_type"] == "event" and a["field_name"] in fields)
        elif sel == "event_association/deployment":
            items += self._deployment(key) + self._assertions(self.as_by_entity.get(("deployment", key), []))
            items += self._event_time(row["event_id"])
            items += self._time_assertions(a for a in self.as_by_event.get(row["event_id"], []) if a["entity_type"] == "event")
            items += [i for w in self.wf_by_event.get(row["event_id"], []) if w.get("deployment_id") == key
                      for i in self._waveform(w["waveform_id"])]
        elif sel == "event_association/waveform":
            items += self._waveform(key) + self._assertions(self.as_by_entity.get(("waveform", key), []))
            if row.get("deployment_id"):
                items += self._time_assertions(self.as_by_entity.get(("deployment", row["deployment_id"]), []))
            items += self._event_time(row["event_id"])
            items += self._time_assertions(a for a in self.as_by_event.get(row["event_id"], []) if a["entity_type"] == "event")
        elif sel == "deployment_identity/deployment":
            items += self._deployment(key) + self._assertions(self.as_by_entity.get(("deployment", key), []))
            items += [i for w in self.wf_by_event.get(row["event_id"], [])
                      if w.get("deployment_id") in (key, None) for i in self._waveform(w["waveform_id"])]
            refs = sorted({m["recording_ref"] for m in self.meas_by_dep.get(key, [])})
            items.append({"kind": "recording_refs", "stable_id": key, "content_hash": canonical.digest(refs)})
        elif sel == "deployment_identity/waveform":
            items += self._waveform(key) + self._assertions(self.as_by_entity.get(("waveform", key), []))
            items += self._deployment(row.get("deployment_id"))
        elif sel == "measurement_validity_numerical/measurement":
            items += self._measurement(row)
            for r in self._recon_rows_for(row):
                items.append(self._item("reconciliation", reconciliation_key(r), r))
                for m in self._recon_measurements(r):
                    items += self._measurement(m)
        elif sel == "measurement_validity_numerical/reconciliation":
            items.append(self._item("reconciliation", key, row))
            for m in self._recon_measurements(row):
                items += self._measurement(m)
            items += self._waveform(row.get("waveform_id"))
        elif sel == "measurement_validity_physical/measurement":
            items += self._measurement(row) + self._deployment(row["deployment_id"])
            items += self._assertions(self.as_by_entity.get(("deployment", row["deployment_id"]), []))
        elif sel == "measurement_validity_physical/deployment":
            items += self._deployment(key) + self._assertions(self.as_by_entity.get(("deployment", key), []))
            items += [i for w in self.wf_by_event.get(row["event_id"], []) if w.get("deployment_id") == key
                      for i in self._waveform(w["waveform_id"])]
        elif sel == "unit_verification/measurement":
            items += [self._item("measurement", key, row)] + self._printed(row) + self._source(row["source_id"])
            items += self._waveform(row.get("waveform_id"))
        elif sel == "unit_verification/assertion":
            items += self._assertions([row]) + self._source(row["source_id"])
        elif sel == "geographic_verification/event":
            items += [self._item("event_vertex", key_of([key, v["vertex_seq"]]), v) for v in self.geometry.get(key, [])]
            items += [i for d in self.deployments_by_event.get(key, []) for i in self._deployment(d["deployment_id"], geo=True)]
            items += self._assertions(a for a in self.as_by_event.get(key, []) if a["field_name"] in GEO_FIELDS)
        elif sel == "geographic_verification/deployment":
            e = row["event_id"]
            items += self._deployment(key, geo=True)
            items += [self._item("event_vertex", key_of([e, v["vertex_seq"]]), v) for v in self.geometry.get(e, [])]
            items += self._assertions(a for a in self.as_by_event.get(e, []) if a["field_name"] in GEO_FIELDS
                                      and (a["entity_type"] == "event" or a["entity_id"] == key))
        elif sel == "timestamp_verification/event":
            items += self._event_time(key) + self._time_assertions(self.as_by_event.get(key, []))
            items += [i for w in self.wf_by_event.get(key, []) for i in self._waveform(w["waveform_id"])]
        elif sel == "timestamp_verification/waveform":
            items += self._waveform(key) + self._time_assertions(self.as_by_entity.get(("waveform", key), []))
            if row.get("deployment_id"):
                items += self._time_assertions(self.as_by_entity.get(("deployment", row["deployment_id"]), []))
            items += self._event_time(row["event_id"])
        elif sel == "waveform_integrity/waveform":
            items += self._waveform(key) + self._source(row["source_id"])
        return items

    # ------------------------------------------------------------------ fp2 (M4C)
    def _m4c(self) -> dict[str, Any]:
        """M4C tables of this evidence: the dataset's own (development snapshot) or computed with the comparison
        method set (a pure function of the schema-3 tables)."""
        if self._m4c_index is None:
            from ..measurement import compare
            d = self._dataset
            t = d if d.get("comparison_methods") else compare.build(d)
            chars = {r["item_id"]: r for r in t.get("measurement_characteristics", [])}
            comps = {r["comparison_id"]: r for r in t.get("comparisons", [])}
            by_item: dict[str, list[dict[str, Any]]] = defaultdict(list)
            for c in comps.values():
                by_item[c["item_a_id"]].append(c)
                by_item[c["item_b_id"]].append(c)
            derived_of: dict[str, list[str]] = defaultdict(list)
            for r in chars.values():
                if r["derived_from_json"]:
                    for comp in json.loads(r["derived_from_json"]):
                        derived_of[comp].append(r["item_id"])
            self._m4c_index = {
                "chars": chars, "comparisons": comps, "by_item": by_item, "derived_of": derived_of,
                "methods": {r["method_id"]: r for r in t.get("comparison_methods", [])},
                "by_measurement": {r["measurement_key"]: r for r in chars.values() if r["item_kind"] == "measurement"},
                "by_assertion": {r["assertion_id"]: r for r in chars.values() if r["item_kind"] == "assertion"},
                "by_recon": {c["source_reconciliation_key"]: c for c in comps.values() if c["source_reconciliation_key"]}}
        return self._m4c_index

    def _char_item(self, row: dict[str, Any] | None) -> list[dict[str, str]]:
        if row is None:
            return []
        return [{"kind": "measurement_characteristic", "stable_id": row["item_id"],
                 "content_hash": content_hash({c: row.get(c) for c in FP2_COLUMNS["measurement_characteristic"]})}]

    def _item_evidence(self, item_id: str, depth: int = 0) -> list[dict[str, str]]:
        """The characteristic of an item plus the original evidence behind it."""
        x = self._m4c()
        row = x["chars"].get(item_id)
        if row is None:
            return []
        items = self._char_item(row)
        if row["item_kind"] == "measurement" and row["measurement_key"] in self.measurements:
            items += self._measurement(self.measurements[row["measurement_key"]])
        elif row["item_kind"] == "assertion" and row["assertion_id"] in self.assertions:
            a = self.assertions[row["assertion_id"]]
            items += self._assertions([a]) + self._source(a["source_id"])
        elif row["item_kind"] == "derived" and depth == 0:
            for comp in json.loads(row["derived_from_json"]):
                items += self._item_evidence(comp, depth + 1)
        return items

    def _comparison_items(self, c: dict[str, Any], with_evidence: bool) -> list[dict[str, str]]:
        x = self._m4c()
        items = [{"kind": "comparison", "stable_id": c["comparison_id"],
                  "content_hash": content_hash({k: c.get(k) for k in FP2_COLUMNS["comparison"]})}]
        m = x["methods"].get(c["method_id"])
        items.append({"kind": "comparison_method", "stable_id": c["method_id"],
                      "content_hash": canonical.digest({"definition_sha256": m["definition_sha256"] if m else None,
                                                        "method_version": c["method_version"]})})
        for iid in (c["item_a_id"], c["item_b_id"]):
            items += self._item_evidence(iid) if with_evidence else self._char_item(x["chars"].get(iid))
        return items

    def select_fp2(self, dimension: str, kind: str, key: str) -> list[dict[str, str]] | None:
        if dimension not in SUPPORTED_FP2 or kind not in SUPPORTED_FP2[dimension]:
            raise UnsupportedTarget(f"fp2 has no selector for dimension {dimension!r} on target kind {kind!r}")
        x = self._m4c()
        if kind == "comparison":
            c = x["comparisons"].get(key)
            return None if c is None else self._comparison_items(c, with_evidence=True)
        items = self.select(dimension, kind, key)
        if items is None:
            return None
        sel = f"{dimension}/{kind}"
        if sel == "measurement_validity_numerical/measurement":
            ch = x["by_measurement"].get(key)
            items += self._char_item(ch)
            if ch is not None:
                for iid in [ch["item_id"]] + x["derived_of"].get(ch["item_id"], []):
                    items += self._char_item(x["chars"].get(iid))
                    for c in x["by_item"].get(iid, []):
                        items += self._comparison_items(c, with_evidence=False)
        elif sel == "measurement_validity_numerical/reconciliation":
            c = x["by_recon"].get(key)
            if c is not None:
                items += self._comparison_items(c, with_evidence=False)
        elif sel in ("measurement_validity_physical/measurement", "unit_verification/measurement"):
            items += self._char_item(x["by_measurement"].get(key))
        elif sel == "unit_verification/assertion":
            items += self._char_item(x["by_assertion"].get(key))
        return items

    # ------------------------------------------------------------------ fp3 (M4D)
    def _m4d(self) -> dict[str, Any]:
        """Identity EVIDENCE of this dataset: its own ``recordings`` / ``recording_evidence_links`` (development
        snapshot) or computed with the identity rule set. Never anything derived from decisions."""
        if self._m4d_index is None:
            from ..identity import recordings as idr
            d = self._dataset
            if "recordings" in d and "recording_evidence_links" in d:
                t = {"recordings": d["recordings"], "recording_evidence_links": d["recording_evidence_links"]}
            else:
                t = idr.evidence(d, list(self._m4c()["chars"].values()))
            recs = {r["recording_id"]: r for r in t["recordings"]}
            links = {(r["evidence_kind"], r["evidence_key"]): r for r in t["recording_evidence_links"]}
            by_rec: dict[str, list[dict[str, Any]]] = defaultdict(list)
            for r in links.values():
                if r["recording_id"]:
                    by_rec[r["recording_id"]].append(r)
            by_dep: dict[str, list[str]] = defaultdict(list)
            by_instr: dict[tuple[str, str], list[str]] = defaultdict(list)       # candidate groups only
            children: dict[str, list[str]] = defaultdict(list)
            for r in recs.values():
                if r["parent_recording_id"]:
                    children[r["parent_recording_id"]].append(r["recording_id"])
                    continue
                by_dep[r["legacy_deployment_id"]].append(r["recording_id"])
                by_instr[(r["event_id"], r["instrument_id"])].append(r["recording_id"])
            self._m4d_index = {"recordings": recs, "links": links, "by_rec": by_rec, "by_dep": by_dep,
                               "by_instr": by_instr, "children": children,
                               "rules": {"kind": "identity_rules", "stable_id": idr.RULE_SET,
                                         "content_hash": canonical.digest({"definition_sha256": idr.rules_sha256()})}}
        return self._m4d_index

    def _recording_items(self, rid: str | None, claim: bool = True) -> list[dict[str, str]]:
        r = self._m4d()["recordings"].get(rid) if rid else None
        if r is None:
            return []
        items = [{"kind": "recording", "stable_id": rid,
                  "content_hash": content_hash({c: r.get(c) for c in FP3_COLUMNS["recording"]})}]
        if claim:
            c = {"recording_id": rid, "deployment_id": r["legacy_deployment_id"], "origin": "legacy_schema3",
                 "claim": "associates"}
            items.append({"kind": "recording_claim", "stable_id": key_of([rid, r["legacy_deployment_id"],
                                                                          "legacy_schema3"]),
                          "content_hash": content_hash(c)})
        return items

    def _link_items(self, kind: str, key: str) -> list[dict[str, str]]:
        lk = self._m4d()["links"].get((kind, key))
        if lk is None:
            return []
        return [{"kind": "recording_link", "stable_id": lk["link_id"],
                 "content_hash": content_hash({c: lk.get(c) for c in FP3_COLUMNS["recording_link"]})}
                ] + self._recording_items(lk["recording_id"])

    def _item_identity(self, item_id: str) -> list[dict[str, str]]:
        from ..identity.recordings import item_link_key
        row = self._m4c()["chars"].get(item_id)
        return self._link_items(*item_link_key(row)) if row else []

    def select_fp3(self, dimension: str, kind: str, key: str) -> list[dict[str, str]] | None:
        if dimension not in SUPPORTED_FP3 or kind not in SUPPORTED_FP3[dimension]:
            raise UnsupportedTarget(f"fp3 has no selector for dimension {dimension!r} on target kind {kind!r}")
        x = self._m4d()
        if kind == "recording_identity":
            r = x["recordings"].get(key)
            if r is None or r["parent_recording_id"]:
                return None
            dep, srcs = r["legacy_deployment_id"], json.loads(r["source_ids_json"])
            items = self._recording_items(key) + [x["rules"]]
            items += [i for c in x["children"].get(key, []) for i in self._recording_items(c, claim=False)]
            items += [i for lk in x["by_rec"].get(key, []) if lk["evidence_kind"] == "waveform"
                      for i in self._link_items("waveform", lk["evidence_key"])]
            items += [i for o in x["by_instr"].get((r["event_id"], r["instrument_id"]), []) if o != key
                      for i in self._recording_items(o)]
            items += self._time_assertions(a for a in self.as_by_entity.get(("deployment", dep), [])
                                           if a["source_id"] in srcs)
            items += [i for w in json.loads(r["waveform_ids_json"]) for i in self._waveform(w)]
            return items
        if kind == "recording":
            r = x["recordings"].get(key)
            if r is None:
                return None
            items = self._recording_items(key) + [x["rules"]]
            if r["parent_recording_id"]:
                items += self._recording_items(r["parent_recording_id"])
            srcs = json.loads(r["source_ids_json"])
            dep = r["legacy_deployment_id"]
            if dimension == "deployment_identity":
                items += [i for lk in x["by_rec"].get(key, []) if lk["evidence_kind"] == "waveform"
                          for i in self._link_items("waveform", lk["evidence_key"])]
                items += [i for o in x["by_instr"].get((r["event_id"], r["instrument_id"]), []) if o != key
                          for i in self._recording_items(o)]
                items += self._deployment(dep) + self._assertions(self.as_by_entity.get(("deployment", dep), []))
                items += [i for w in json.loads(r["waveform_ids_json"]) for i in self._waveform(w)]
            else:                                                                  # event_association
                items += [self._item("association", key_of([a["event_id"], s]), a)
                          for s in srcs for a in self.assoc_by_source.get(s, [])]
                items += self._event_time(r["event_id"])
                items += self._time_assertions(a for a in self.as_by_event.get(r["event_id"], [])
                                               if a["entity_type"] == "event")
                items += self._time_assertions(a for a in self.as_by_entity.get(("deployment", dep), [])
                                               if a["source_id"] in srcs)
            return items
        items = self.select_fp2(dimension, kind, key)
        if items is None:
            return None
        sel = f"{dimension}/{kind}"
        m4c = self._m4c()
        if sel == "deployment_identity/deployment":
            items += [x["rules"]] + [i for rid in x["by_dep"].get(key, []) for i in self._recording_items(rid)]
        elif sel == "deployment_identity/waveform":
            items += [x["rules"]] + self._link_items("waveform", key)
        elif sel == "measurement_validity_numerical/measurement":
            items += [x["rules"]] + self._link_items("measurement", key)
            ch = m4c["by_measurement"].get(key)
            if ch is not None:
                for iid in [ch["item_id"]] + m4c["derived_of"].get(ch["item_id"], []):
                    for c in m4c["by_item"].get(iid, []):
                        items += self._item_identity(c["item_a_id"]) + self._item_identity(c["item_b_id"])
        elif sel == "measurement_validity_numerical/reconciliation":
            items += [x["rules"]] + [i for m in self._recon_measurements(self.recon[key])
                                     for i in self._link_items("measurement", measurement_key(m))]
        elif sel == "measurement_validity_numerical/comparison":
            c = m4c["comparisons"][key]
            items += [x["rules"]] + self._item_identity(c["item_a_id"]) + self._item_identity(c["item_b_id"])
        return items

    # ------------------------------------------------------------------ fp4 (M4E)
    def select_fp4(self, dimension: str, kind: str, key: str) -> list[dict[str, str]] | None:
        if dimension not in SUPPORTED_FP4 or kind not in SUPPORTED_FP4[dimension]:
            raise UnsupportedTarget(f"fp4 has no selector for dimension {dimension!r} on target kind {kind!r}")
        if kind != "prediction_pair":
            return self.select_fp3(dimension, kind, key)
        row = self.pairings.get(key)
        pred = self.predictions.get(row["prediction_id"]) if row else None
        if row is None or pred is None:
            return None
        x = self._m4d()
        items = [{"kind": "prediction_pairing", "stable_id": key,
                  "content_hash": content_hash({c: row.get(c) for c in FP4_COLUMNS["prediction_pairing"]})},
                 {"kind": "prediction", "stable_id": pred["prediction_id"],
                  "content_hash": content_hash({c: pred.get(c) for c in FP4_COLUMNS["prediction"]})}, x["rules"]]
        items += [{"kind": "prediction_pairing", "stable_id": o["pairing_id"],
                   "content_hash": content_hash({c: o.get(c) for c in FP4_COLUMNS["prediction_pairing"]})}
                  for o in self.pairings.values() if o["prediction_id"] == row["prediction_id"]]
        items += self._deployment(row["deployment_id"])
        items += [i for rid in x["by_dep"].get(row["deployment_id"], []) for i in self._recording_items(rid)]
        return items

    def identity_tables(self, evaluation: Any, records: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
        """The decision-applied identity tables for a lifecycle evaluation of ``records`` (new-decision guard and
        tools). Evidence is this context's own; nothing is written anywhere."""
        from ..identity import recordings as idr
        x, m4c = self._m4d(), self._m4c()
        data = {**self._dataset, "comparisons": list(m4c["comparisons"].values()),
                "measurement_characteristics": list(m4c["chars"].values())}
        ev = {"recordings": list(x["recordings"].values()), "recording_evidence_links": list(x["links"].values())}
        return idr.apply(ev, data, evaluation, records)

    def fingerprint(self, version: str, dimension: str, kind: str, key: str) -> Fingerprint | None:
        """Current fingerprint of the evidence for (dimension, target); None when the target does not exist.
        fp1 is evaluated exactly as released; fp2 adds the M4C evidence (``select_fp2``); fp3 the M4D identity
        evidence (``select_fp3``)."""
        if version == "fp1":
            items = self.select(dimension, kind, key)
        elif version == "fp2":
            items = self.select_fp2(dimension, kind, key)
        elif version == "fp3":
            items = self.select_fp3(dimension, kind, key)
        elif version == "fp4":
            items = self.select_fp4(dimension, kind, key)
        else:
            raise UnsupportedTarget(f"unknown fingerprint version {version!r}")
        if items is None:
            return None
        unique = {(i["kind"], i["stable_id"]): i for i in items}
        ordered = tuple(unique[k] for k in sorted(unique))
        root = f"{version}:" + canonical.digest({"target": [dimension, kind, key],
                                                 "items": [[i["kind"], i["stable_id"], i["content_hash"]]
                                                           for i in ordered]})
        return Fingerprint(version, root, ordered)
