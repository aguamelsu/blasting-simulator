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
    "prediction_pairing": (),          # predictions exist from M4E; decisions on it are not yet possible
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
        return None

    def target_event(self, kind: str, key: str) -> str | None:
        row = self.target_row(kind, key)
        if row is None or kind == "source":
            return None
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

    def fingerprint(self, version: str, dimension: str, kind: str, key: str) -> Fingerprint | None:
        """Current fingerprint of the evidence for (dimension, target); None when the target does not exist."""
        if version != VERSION:
            raise UnsupportedTarget(f"unknown fingerprint version {version!r}")
        items = self.select(dimension, kind, key)
        if items is None:
            return None
        unique = {(i["kind"], i["stable_id"]): i for i in items}
        ordered = tuple(unique[k] for k in sorted(unique))
        root = "fp1:" + canonical.digest({"target": [dimension, kind, key],
                                         "items": [[i["kind"], i["stable_id"], i["content_hash"]] for i in ordered]})
        return Fingerprint(VERSION, root, ordered)
