"""Synthetic M4D fixtures: invented events, instruments, documents and values (nothing describes a real one).

``Builder`` composes valid schema-3 datasets (foreign keys hold) for identity scenarios; ``identity`` runs M4C + M4D
on a dataset and checks the identity invariants that must hold for EVERY dataset.
"""

from __future__ import annotations

import copy
import datetime as dt
import json
import uuid
from typing import Any

from abc_pipeline.governance.fingerprint import EvidenceContext, measurement_key
from abc_pipeline.identity import recordings as idr
from abc_pipeline.measurement import compare
from abc_pipeline.schemas import empty_dataset

EV1, EV2 = "SYN-EVENT-001", "SYN-EVENT-002"
NOW = dt.datetime(2026, 2, 1, tzinfo=dt.timezone.utc)
PDF, CSV, NOMIS, BLAST = ("instantel_event_report_pdf", "instantel_csv_full_header", "nomis_event_report_pdf",
                          "blast_report_pdf")


def sid(n: int) -> str:
    return f"{n:064x}"


class Builder:
    def __init__(self):
        self.d = empty_dataset()

    # ---- entities
    def event(self, eid: str) -> str:
        if not any(e["event_id"] == eid for e in self.d["events"]):
            self.d["events"].append({"event_id": eid, "event_id_origin": "user_assigned_folder_name",
                                     "raw_folder_status": "present", "ready_marker_present": False,
                                     "review_status": "unreviewed", "first_run_id": "r1"})
        return eid

    def deployment(self, eid: str, serial: str) -> str:
        self.event(eid)
        iid = f"synvendor:{serial}"
        if not any(i["instrument_id"] == iid for i in self.d["instruments"]):
            self.d["instruments"].append({"instrument_id": iid, "vendor": "synvendor", "model": None,
                                          "serial_number": serial})
        dep = f"{eid}__{iid}"
        if not any(x["deployment_id"] == dep for x in self.d["deployments"]):
            self.d["deployments"].append({"deployment_id": dep, "event_id": eid, "instrument_id": iid,
                                          "recording_count": 1, "has_waveform": False})
        return dep

    def source(self, s: str, doc: str, *events: str, status: str = "not_assessed") -> str:
        if not any(x["source_id"] == s for x in self.d["source_registry"]):
            self.d["source_registry"].append({"source_id": s, "size_bytes": 10, "file_extension": ".bin",
                                              "first_file_name": f"syn_{s[-4:]}.bin", "doc_type": doc,
                                              "parse_status": "parsed", "parser_version": "syn-1",
                                              "first_run_id": "r1", "first_seen_utc": NOW})
        for e in events:
            self.event(e)
            self.d["source_event_associations"].append({"event_id": e, "source_id": s,
                                                        "association_basis": "user_assigned_folder",
                                                        "corroboration_status": status,
                                                        "corroboration_evidence": None, "first_run_id": "r1"})
        return s

    def assertion(self, eid: str, entity_type: str, entity_id: str, field: str, value: str | None, s: str,
                  locator: str, unit: str | None = None, normalized: str | None = "same") -> dict:
        a = {"assertion_id": uuid.uuid5(uuid.NAMESPACE_OID, f"{entity_id}|{field}|{s}|{locator}").hex,
             "event_id": eid, "entity_type": entity_type, "entity_id": entity_id, "field_name": field,
             "value_original": value, "value_normalized": value if normalized == "same" else normalized,
             "unit_original": unit, "unit_standard": unit, "source_id": s, "locator": locator,
             "parser_version": "syn-1", "extracted_run_id": "r1"}
        self.d["field_assertions"].append(a)
        return a

    # ---- documents
    def report(self, dep: str, ref: str, s: str, *, values=(("Tran", "0.100"), ("Vert", "0.200"), ("Long", "0.050")),
               time: str | None = None, sensor_check: bool = True) -> None:
        eid = self._event_of(dep)
        for ch, text in values:
            loc = f"syn:{s[-4:]}:{ref}:{ch}"
            self.d["deployment_measurements"].append({
                "deployment_id": dep, "recording_ref": ref, "origin": "instrument_reported", "channel_native": ch,
                "metric": "ppv", "source_id": s, "waveform_id": None, "value": float(text), "unit": "in/s",
                "value_standardized": float(text), "unit_standardized": "in/s", "conversion_note": "synthetic",
                "sample_index": None, "locator": loc})
            self.assertion(eid, "deployment", dep, f"reported.ppv.{ch}", f"{text} in/s", s, loc, "in/s",
                           normalized=text)
            if sensor_check:
                self.assertion(eid, "deployment", dep, f"sensor_check_result.{ch}", "Passed", s, "pdf:p1:Sensor Check",
                               normalized=None)
        if time is not None:
            self.assertion(eid, "deployment", dep, "instrument_event_datetime", time, s, f"syn:{s[-4:]}:time")

    def waveform(self, eid: str, dep: str | None, s: str, ref: str | None, content: str, *, dups=(),
                 link: str = "documented_in_file", channels: str = "Tran|Vert|Long|MicL") -> str:
        wid = f"{eid}__{content[:16]}" + ("" if not any(w["waveform_id"] == f"{eid}__{content[:16]}"
                                                         for w in self.d["waveform_registry"]) else f"__{s[-6:]}")
        self.d["waveform_registry"].append({
            "waveform_id": wid, "event_id": eid, "deployment_id": dep, "deployment_link_status": link,
            "deployment_link_evidence": "synthetic", "source_id": s, "duplicate_source_ids": "|".join(dups) or None,
            "format_variant": "instantel_full_header", "recording_ref": ref, "n_samples": 100,
            "time_reference_status": "not_established", "channel_names": channels, "content_fingerprint": content,
            "waveform_path": f"waveforms/{content[:8]}.parquet"})
        return wid

    def derived(self, dep: str, ref: str, wid: str, s: str, ch: str = "Tran", value: float = 0.1001) -> None:
        self.d["deployment_measurements"].append({
            "deployment_id": dep, "recording_ref": ref, "origin": "waveform_derived", "channel_native": ch,
            "metric": "ppv", "source_id": s, "waveform_id": wid, "value": value, "unit": "in/s",
            "value_standardized": value, "unit_standardized": "in/s", "conversion_note": "none (identity)",
            "sample_index": 10, "locator": f"waveform:{wid}"})

    def _event_of(self, dep: str) -> str:
        return next(x["event_id"] for x in self.d["deployments"] if x["deployment_id"] == dep)


# --------------------------------------------------------------------------- #
# Running M4C + M4D with invariant checks
# --------------------------------------------------------------------------- #
def identity(d: dict[str, list[dict[str, Any]]], evaluation=None, records=()) -> dict[str, Any]:
    """M4C + M4D tables of ``d`` after checking the invariants every dataset must satisfy."""
    frozen = copy.deepcopy(d)
    m4c = compare.build(d)
    t = idr.build(d, m4c, evaluation, records)
    assert d == frozen                                               # originals never modified
    links = {(lk["evidence_kind"], lk["evidence_key"]): lk for lk in t["recording_evidence_links"]}
    items = {i["item_id"]: i for i in m4c["measurement_characteristics"]}
    n_items = sum(i["item_kind"] in ("assertion", "derived") for i in items.values())
    assert len(links) == len(d["deployment_measurements"]) + len(d["waveform_registry"]) + n_items
    for m in d["deployment_measurements"]:
        assert ("measurement", measurement_key(m)) in links
    rec = lambda i: links[idr.item_link_key(items[i])]["recording_id"]  # noqa: E731
    for i, it in items.items():                       # a derived maximum never combines recordings
        if it["item_kind"] == "derived":
            comps = json.loads(it["derived_from_json"])
            if rec(i) is None:       # M7 R4: only a REPORT-LOCAL derivation (components of one report naming no recording)
                assert {rec(c) for c in comps} == {None} and links[idr.item_link_key(it)]["link_status"] == "recording_not_stated"
            else:
                assert {rec(c) for c in comps} == {rec(i)}
    for c in m4c["comparisons"]:                      # never compares items of two different recordings
        ra, rb = rec(c["item_a_id"]), rec(c["item_b_id"])
        assert ra is None or rb is None or ra == rb
    recs = {r["recording_id"]: r for r in t["recordings"]}
    assert all(lk["recording_id"] in recs and recs[lk["recording_id"]]["record_scope"] == "candidate_group"
               for lk in links.values() if lk["recording_id"])                        # links name groups only
    for r in recs.values():                                           # per-document rows only below a real group
        if r["record_scope"] == "source_candidate":
            p = recs[r["parent_recording_id"]]
            stating = [s for s, b in json.loads(p["source_basis_json"]).items() if b.startswith("states_")]
            assert len(stating) >= 2 and json.loads(r["source_ids_json"])[0] and \
                {s for s, b in json.loads(r["source_basis_json"]).items() if b.startswith("states_")} <= set(stating)
        else:
            assert r["parent_recording_id"] is None and r["identity_status"] != "multiple_documents"
    eff = {e["recording_id"]: e for e in t["recording_deployment_effective"]}
    assert set(eff) == set(recs)
    for e in eff.values():                      # an association never rests on an unestablished identity
        if e["effective_status"] in ("automatic_single", "confirmed"):
            assert e["identity_established"] and e["effective_deployment_id"]
    assert {a["comparison_id"] for a in t["comparison_identity_applicability"]} == \
        {c["comparison_id"] for c in m4c["comparisons"]}
    return {"m4c": m4c, **t, "links": links, "rec_of_item": rec}


def groups(t) -> list[dict[str, Any]]:
    """Candidate groups (not the per-document candidates)."""
    return [r for r in t["recordings"] if r["record_scope"] == "candidate_group"]


def children(t, group_id: str | None = None) -> list[dict[str, Any]]:
    return [r for r in t["recordings"] if r["record_scope"] == "source_candidate"
            and (group_id is None or r["parent_recording_id"] == group_id)]


def recs_by(t, *cols: str) -> dict[Any, dict[str, Any]]:
    """Candidate groups keyed by one column (or a tuple of columns)."""
    return {(r[cols[0]] if len(cols) == 1 else tuple(r[c] for c in cols)): r for r in groups(t)}


def effective(t) -> dict[str, dict[str, Any]]:
    return {r["recording_id"]: r for r in t["recording_deployment_effective"]}


def deep(d):
    return copy.deepcopy(d)


def fp(d, version, dim, kind, key):
    f = EvidenceContext(d).fingerprint(version, dim, kind, key)
    return None if f is None else f.fingerprint


def with_times(d, **by_source):
    """A copy of ``d`` in which the given documents (source id -> value) state an instrument acquisition time for the
    first deployment (a new assertion; nothing existing is modified)."""
    x = copy.deepcopy(d)
    b = Builder()
    b.d = x
    dep = x["deployments"][0]
    for source, value in by_source.items():
        b.assertion(dep["event_id"], "deployment", dep["deployment_id"], "instrument_event_datetime", value, source,
                    "syn:time")
    return x
