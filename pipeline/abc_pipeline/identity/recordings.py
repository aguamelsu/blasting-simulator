"""Physical recording and receiver-deployment identity, rule set ``id2`` (M4D R2).

Two pure functions:

* :func:`evidence` (schema-3 tables + the M4C items) -> ``recordings`` and ``recording_evidence_links``. Nothing in it
  depends on governance, so it can be part of an evidence fingerprint.
* :func:`apply` (that evidence + the lifecycle evaluation of a ledger) -> ``recording_deployment_associations``,
  ``recording_deployment_effective``, ``receiver_deployments`` and ``comparison_identity_applicability``.

What a ``recordings`` row is
----------------------------
A **candidate group**: documents of one event and one instrument that state the same instrument recording reference
(or one waveform file that names its instrument but no reference). It is a grouping key. It is NOT proof that the
documents describe one physical acquisition: a reused counter, a repeated export or a transcribed value can give two
acquisitions one reference, and the absence of contradicting evidence is not evidence of identity. ``identity_status``
therefore says what the evidence supports:

``single_document``                  exactly one stating document (the group is that document's own statement)
``corroborated_by_acquisition_time`` several stating documents that each state one instrument acquisition time and
                                     all state the same time (never time alone: the same instrument, event and
                                     reference are required as well)
``unestablished_candidate_group``    NO stating document (only provisional members: an amplitude-matched waveform has
                                     nothing independent to establish it) or several stating documents without such
                                     agreement (no timestamp, one missing)
``conflicting_evidence``             contradicting evidence (different acquisition times, different waveform
                                     contents under one reference, one content attached to several groups)

Documents join a group in one of four ways (``source_basis_json``): ``states_reference`` and
``states_instrument_only`` (stating documents: the only ones that count), ``content_duplicate_member`` (schema 3
grouped it with a waveform because the numerical content is identical: that proves the same numbers, never the same
acquisition) and ``amplitude_match_member`` (matched to a report by comparing values: circular, provisional).

A group with several stating documents also has one ``source_candidate`` row per stating document, so that an explicit
engineering decision on the group (``recording_identity`` target kind) can separate the documents without touching
any original evidence. The group row and its history are kept.

Other entities (architecture rev 3, sections 2-3; addendum A.7)
---------------------------------------------------------------
physical event = ``events.event_id`` (user-assigned folder, unchanged); instrument = ``instruments.instrument_id``
(vendor:serial; model, job number and counters never identify it); receiver deployment = ``deployments.deployment_id``
(legacy natural key) or a ``dep_`` id minted by an engineering decision.

Never identity: identical samples, identical file hashes, matching counters, matching values, timestamps alone, model,
job number, paths. Evidence is never merged, discarded or overwritten.
"""

from __future__ import annotations

import json
import unicodedata
from collections import defaultdict
from typing import Any

from ..governance import canonical
from ..governance.fingerprint import key_of, measurement_key, source_event_key
from .tables import IDENTITY_ESTABLISHED, RULE_SET

REC_CONSTRUCTION, SRC_CONSTRUCTION, DEP_CONSTRUCTION = "rec1", "rec1s", "dep1"
NEW_DEPLOYMENT = "new_deployment"
TIME_FIELD = "instrument_event_datetime"
IDENTITY_KIND, IDENTITY_DIM, DEPLOYMENT_DIM, EVENT_DIM = ("recording_identity", "deployment_identity",
                                                          "deployment_identity", "event_association")
NUM_DIM = "measurement_validity_numerical"
STATING = ("states_reference", "states_instrument_only")
_RANK = {"states_reference": 3, "states_instrument_only": 2, "content_duplicate_member": 1, "amplitude_match_member": 0}
PROVISIONAL_LINKS = ("transcription_single_reference", "waveform_amplitude_match")
RECEIVER_GEO_FIELDS = ("location", "gps_coordinates", "distance_to_source", "gps_location", "gps_source_location",
                       "distance", "gps_distance", "gps_sensor_latitude", "gps_sensor_longitude",
                       "gps_source_latitude", "gps_source_longitude", "seismograph_location",
                       "report.seismograph_location", "seismograph_distance", "title_location")
ID2_DEFINITION: dict[str, Any] = {
    "rule_set": RULE_SET,
    "supersedes": "id1 (4.dev-m4d.1): presented a shared reference as an established recording",
    "candidate_group_id": "rec_ + sha256('rec1|' + event_id + '|' + instrument_id + '|' + canonical_ref)[:16]; "
                          "canonical_ref = the instrument's own recording reference (NFC, trimmed) or 'wf:' + "
                          "waveform_id when a waveform with a documented instrument states none (never the content "
                          "fingerprint); no group without an instrument or a reference",
    "source_candidate_id": "rec_ + sha256('rec1s|' + event_id + '|' + instrument_id + '|' + canonical_ref + '|' + "
                           "source_id)[:16], only for groups with two or more stating documents",
    "deployment_id_minted": "dep_ + sha256('dep1|' + decision entry id + '|0')[:16] for a valid select_value "
                            "decision with outcome 'new_deployment[:label]' on a recordings row's deployment_identity",
    "never_identity": ["identical samples", "identical file hashes", "matching instrument counters", "matching values",
                       "timestamps alone", "model or job number", "absence of contradicting evidence"],
    "identity_status": {
        "single_document": "exactly one stating document",
        "corroborated_by_acquisition_time": "two or more stating documents, each stating exactly one "
                                            "instrument_event_datetime, all equal",
        "unestablished_candidate_group": "no stating document (provisional members only), or two or more stating "
                                         "documents without that agreement",
        "conflicting_evidence": "acquisition_time_conflict | multiple_waveform_contents | "
                                "waveform_content_shared_with_other_recording"},
    "source_basis": "states_reference | states_instrument_only (stating) ; content_duplicate_member ; "
                    "amplitude_match_member (never corroboration)",
    "identity_decisions": {
        "target": "recording_identity on a candidate group with two or more stating documents; dimension "
                  "deployment_identity (am1: engineering_authority)",
        "verify": "the stating documents describe one acquisition -> confirmed_same_acquisition; refused for "
                  "conflicting evidence (a decision never overrides it)",
        "reject": "the stating documents do not describe one acquisition -> the group is superseded_by_split; each "
                  "stating document is its own distinct_source_acquisition (the group, its evidence and its history "
                  "are kept); also the only way out of conflicting evidence",
        "disputed or stale": "the group is unestablished",
        "not_applicable, select_value": "not defined for identity (refused when appended)"},
    "links": "measurement rows by instrument, deployment and stated reference; waveform-derived rows through their "
             "waveform; waveforms by the instrument named in the file (or, provisionally and circularly, by an "
             "amplitude match to a report); M4C transcriptions only through the M4C provisional single association; "
             "M4C derived values through their components (all must share one candidate group and one document)",
    "effective_association": {
        "order": ["row not in effect (split)", "human not_applicable (deployment)",
                  "event association not_applicable", "event association rejected | disputed | review_required | "
                  "value_selected (document, recording, parent group or deployment target)",
                  "identity conflicting", "identity not established",
                  "automatic event-association conflict (unless the recording's event association is verified)",
                  "deployment decision: verify | select_value | reject | disputed | stale",
                  "no decision: exactly one row in effect for the instrument in the event -> automatic_single "
                  "(provisional); several -> unresolved"],
        "never": "pooling, averaging or selecting a representative recording; reinstating an earlier association; "
                 "letting a deployment decision establish recording identity or override an event association"},
    "comparison_applicability": {
        "recording_unlinked": "an item has no recording (or no row after a split)",
        "identity_conflicting": "the effective recording has conflicting evidence",
        "distinct_acquisitions": "the items belong to different rows in effect",
        "provisional_link": "an item's link rests on a provisional inference (single-reference transcription, "
                            "amplitude match)",
        "same_document": "both items come from one document",
        "same_acquisition_established": "one row in effect whose identity is established",
        "same_candidate_group_unestablished": "one row whose identity is not established",
        "supported": ["same_document", "same_acquisition_established"]},
}


class IdentityInvariantError(RuntimeError):
    """An identity invariant that the rules guarantee does not hold (never silently repaired)."""


def canonical_ref(ref: str) -> str:
    return unicodedata.normalize("NFC", ref).strip()


def recording_id(event_id: str, instrument_id: str, ref: str) -> str:
    return "rec_" + canonical.sha256_hex(f"{REC_CONSTRUCTION}|{event_id}|{instrument_id}|{ref}")[:16]


def source_candidate_id(event_id: str, instrument_id: str, ref: str, source_id: str) -> str:
    return "rec_" + canonical.sha256_hex(f"{SRC_CONSTRUCTION}|{event_id}|{instrument_id}|{ref}|{source_id}")[:16]


def minted_deployment_id(decision_entry_id: str) -> str:
    return "dep_" + canonical.sha256_hex(f"{DEP_CONSTRUCTION}|{decision_entry_id}|0")[:16]


def link_id(kind: str, key: str) -> str:
    return "rl1_" + canonical.sha256_hex(f"{kind}|{key}")[:32]


def association_id(rid: str, dep: str, origin: str, decision_id: str | None) -> str:
    return "rda1_" + canonical.sha256_hex(f"{rid}|{dep}|{origin}|{decision_id or ''}")[:32]


def rules_sha256() -> str:
    return canonical.sha256_hex(canonical.dumps(ID2_DEFINITION))


def item_link_key(item: dict[str, Any]) -> tuple[str, str]:
    """The ``recording_evidence_links`` key of an M4C measurement item."""
    if item["item_kind"] == "measurement":
        return "measurement", item["measurement_key"]
    return ("transcription" if item["item_kind"] == "assertion" else "derived_value"), item["item_id"]


# --------------------------------------------------------------------------- #
# Evidence-derived tables
# --------------------------------------------------------------------------- #
def evidence(data: dict[str, list[dict[str, Any]]], items: list[dict[str, Any]] | None = None
             ) -> dict[str, list[dict[str, Any]]]:
    """``recordings`` and ``recording_evidence_links`` (pure; the input is not modified). ``items``: the M4C
    measurement characteristics (computed when not given)."""
    if items is None:
        from ..measurement import compare
        items = compare.characteristics(data)
    deps = {d["deployment_id"]: d for d in data.get("deployments", [])}
    groups: dict[str, dict[str, Any]] = {}
    links: list[dict[str, Any]] = []

    def group(dep_id: str, ref: str, kind: str) -> dict[str, Any] | None:
        d = deps.get(dep_id)
        if d is None:
            return None
        rid = recording_id(d["event_id"], d["instrument_id"], ref)
        g = groups.setdefault(rid, {"id": rid, "event_id": d["event_id"], "instrument_id": d["instrument_id"],
                                    "ref": ref, "ref_kind": kind, "dep": dep_id, "basis": {}, "waveforms": {},
                                    "meas": defaultdict(int)})
        if (g["ref"], g["dep"]) != (ref, dep_id):
            raise IdentityInvariantError(f"recording id collision for {rid}")
        return g

    def basis(g: dict[str, Any], source: str, b: str) -> None:
        if _RANK[b] > _RANK.get(g["basis"].get(source), -1):
            g["basis"][source] = b

    def link(kind: str, key: str, event_id: str, g: dict[str, Any] | None, source: str | None, status: str,
             circular: bool, why: str) -> None:
        links.append({"link_id": link_id(kind, key), "evidence_kind": kind, "evidence_key": key, "event_id": event_id,
                      "recording_id": g["id"] if g else None, "source_id": source, "link_status": status,
                      "link_depends_on_compared_values": circular, "link_basis": why, "rule_set": RULE_SET})

    asserted_deps: dict[tuple[str, str], set[str]] = defaultdict(set)
    for a in data.get("field_assertions", []):
        if a["entity_type"] == "deployment" and a["entity_id"] in deps:
            asserted_deps[(a["event_id"], a["source_id"])].add(a["entity_id"])

    # ---- waveforms
    wf_group: dict[str, tuple[dict[str, Any] | None, bool]] = {}
    content_groups: dict[str, set[str]] = defaultdict(set)           # content fingerprint -> candidate groups
    content_sources: dict[str, set[str]] = defaultdict(set)          # content fingerprint -> documents holding it
    foreign: dict[str, set[str]] = defaultdict(set)                  # group -> contents its documents hold elsewhere
    for w in sorted(data.get("waveform_registry", []), key=lambda w: w["waveform_id"]):
        dups = {s for s in (w.get("duplicate_source_ids") or "").split("|") if s}
        content_sources[w["content_fingerprint"]] |= {w["source_id"], *dups}
        dep = w.get("deployment_id")
        if w["deployment_link_status"] == "unresolved" or dep not in deps:
            instr = {deps[x]["instrument_id"] for s in {w["source_id"], *dups}
                     for x in asserted_deps.get((w["event_id"], s), ())}
            status = "instrument_conflicting" if len(instr) > 1 else "instrument_unidentified"
            link("waveform", w["waveform_id"], w["event_id"], None, w["source_id"], status, False,
                 f"waveform not linked to an instrument deployment ({len(instr)} instrument identities asserted by "
                 "its documents); no recording group is formed")
            wf_group[w["waveform_id"]] = (None, False)
            continue
        ref = canonical_ref(w.get("recording_ref") or "")
        has_ref = bool(ref) and ref != "-"
        g = group(dep, ref if has_ref else "wf:" + w["waveform_id"], "instrument_reference" if has_ref
                  else "waveform_identity")
        circular = w["deployment_link_status"] == "corroborated_by_report"
        basis(g, w["source_id"], "amplitude_match_member" if circular else
              "states_reference" if has_ref else "states_instrument_only")
        for s in dups:
            basis(g, s, "amplitude_match_member" if circular else "content_duplicate_member")
        g["waveforms"][w["waveform_id"]] = (w["source_id"], w["content_fingerprint"])
        content_groups[w["content_fingerprint"]].add(g["id"])
        link("waveform", w["waveform_id"], w["event_id"], g, w["source_id"],
             "waveform_amplitude_match" if circular else "waveform_documented_in_file", circular,
             "deployment tied to the waveform only by matching its peaks to an instrument report (circular for those "
             "values; provisional)" if circular else
             "instrument named in the waveform file; reference " + ("stated in its header" if has_ref else
                                                                    "absent: grouped by this waveform alone"))
        wf_group[w["waveform_id"]] = (g, circular)

    # ---- measurement rows
    for m in sorted(data.get("deployment_measurements", []), key=measurement_key):
        key = measurement_key(m)
        dep = deps.get(m["deployment_id"])
        event_id = dep["event_id"] if dep else m["deployment_id"].split("__")[0]
        if m["origin"] == "waveform_derived":
            g, circular = wf_group.get(m.get("waveform_id"), (None, False))
            link("measurement", key, event_id, g, m["source_id"],
                 "derived_from_linked_waveform" if g else "instrument_unidentified", circular,
                 "computed from the samples of the linked waveform" if g else
                 "computed from a waveform that is not linked to a recording")
        elif m["recording_ref"] == "-" or not canonical_ref(m["recording_ref"]):
            g = None
            link("measurement", key, event_id, None, m["source_id"], "recording_not_stated", False,
                 "the document does not identify the recording")
        else:
            g = group(m["deployment_id"], canonical_ref(m["recording_ref"]), "instrument_reference")
            if g:
                basis(g, m["source_id"], "states_reference")
            link("measurement", key, event_id, g, m["source_id"],
                 "instrument_reference" if g else "instrument_unidentified", False,
                 "instrument deployment and the recording reference stated by the document")
        if g:
            g["meas"][m["source_id"]] += 1

    # a document that states another reference but holds identical content shares that content with the other group
    for fp, sources in content_sources.items():
        for gid, g in groups.items():
            if {s for s, b in g["basis"].items() if b in STATING} & sources and \
                    fp not in {c for _s, c in g["waveforms"].values()}:
                content_groups[fp].add(gid)
                foreign[gid].add(fp)

    # ---- M4C transcriptions and derived values
    by_mkey = {lk["evidence_key"]: lk for lk in links if lk["evidence_kind"] == "measurement"}
    item_by_id = {i["item_id"]: i for i in items}
    for it in sorted(items, key=lambda i: i["item_id"]):
        if it["item_kind"] == "assertion":
            g = None
            if it["acquisition_status"] == "provisional_reference" and it["deployment_id"] in deps:
                d = deps[it["deployment_id"]]
                cand = recording_id(d["event_id"], d["instrument_id"], canonical_ref(it["recording_ref"]))
                g = groups.get(cand)
            link("transcription", it["item_id"], it["event_id"], g, it.get("source_id"),
                 "transcription_single_reference" if g else "transcription_unresolved", False,
                 "M4C provisional single association (the linked deployment has exactly one stated recording "
                 "reference); not a verified identity" if g else it["acquisition_basis"])
        elif it["item_kind"] == "derived":
            comps = json.loads(it["derived_from_json"])
            gids = {by_mkey[item_by_id[c]["measurement_key"]]["recording_id"] for c in comps}
            srcs = {item_by_id[c].get("source_id") for c in comps}
            if gids == {None} and len(srcs) == 1 and all(
                    by_mkey[item_by_id[c]["measurement_key"]]["link_status"] == "recording_not_stated" for c in comps):
                # M7 R4: a REPORT-LOCAL derivation (every component of one document, the document identifying no
                # recording). It is attributed to no recording group and to no other document: never merged or promoted.
                link("derived_value", it["item_id"], it["event_id"], None, it.get("source_id"),
                     "recording_not_stated", False,
                     "report-local derivation: every component comes from one document that identifies no recording")
                continue
            if len(gids) != 1 or None in gids or len(srcs) != 1:
                raise IdentityInvariantError(f"derived value {it['item_id']} combines components of {len(gids)} "
                                             f"candidate groups / {len(srcs)} documents (never allowed)")
            link("derived_value", it["item_id"], it["event_id"], groups[next(iter(gids))], it.get("source_id"),
                 "derived_from_components", False, "every component belongs to this one candidate group and document")

    # ---- group attributes
    refs_of_source: dict[str, set[str]] = defaultdict(set)
    for gid, g in groups.items():
        for s, b in g["basis"].items():
            if b in STATING:
                refs_of_source[s].add(gid)
    time_values: dict[tuple[str, str], set[str]] = defaultdict(set)      # (group, stating source) -> values
    for a in data.get("field_assertions", []):
        if a["field_name"] != TIME_FIELD or a["entity_type"] != "deployment":
            continue
        for gid, g in groups.items():
            if a["entity_id"] == g["dep"] and g["basis"].get(a["source_id"]) in STATING and \
                    len(refs_of_source[a["source_id"]]) == 1:
                v = a["value_normalized"] if a["value_normalized"] is not None else a["value_original"]
                if v is not None:
                    time_values[(gid, a["source_id"])].add(v)
    events_of_source: dict[str, dict[str, str]] = defaultdict(dict)
    for a in data.get("source_event_associations", []):
        events_of_source[a["source_id"]][a["event_id"]] = a["corroboration_status"]
    per_instrument = defaultdict(int)
    for g in groups.values():
        per_instrument[(g["event_id"], g["instrument_id"])] += 1

    def conflicts_of(gid: str, wfs: dict[str, tuple[str, str]], times: set[str], extra: set[str] = frozenset()
                     ) -> list[str]:
        out = set()
        if len(times) > 1:
            out.add("acquisition_time_conflict")
        contents = {c for _s, c in wfs.values()}
        if len(contents) > 1:
            out.add("multiple_waveform_contents")
        if any(content_groups[c] - {gid} for c in contents | set(extra)):
            out.add("waveform_content_shared_with_other_recording")
        return sorted(out)

    rows: list[dict[str, Any]] = []
    for gid, g in sorted(groups.items()):
        stating = sorted(s for s, b in g["basis"].items() if b in STATING)
        per_source = {s: time_values.get((gid, s), set()) for s in stating}
        times = set().union(*per_source.values()) if per_source else set()
        conflicts = conflicts_of(gid, g["waveforms"], times, foreign[gid])
        if conflicts:
            status = "conflicting_evidence"
        elif not stating:                                  # only provisional members (e.g. an amplitude-matched waveform)
            status = "unestablished_candidate_group"
        elif len(stating) == 1:
            status = "single_document"
        elif len(times) == 1 and all(len(v) == 1 for v in per_source.values()):
            status = "corroborated_by_acquisition_time"
        else:
            status = "unestablished_candidate_group"
        ev_status, ev_basis = _event_association(g["event_id"], sorted(g["basis"]), events_of_source)
        rows.append(_row(g, gid, REC_CONSTRUCTION, "candidate_group", None, g["basis"], g["waveforms"],
                         sum(g["meas"].values()), times, status, conflicts, ev_status, ev_basis,
                         per_instrument[(g["event_id"], g["instrument_id"])]))
        if len(stating) < 2:
            continue
        for s in stating:                                              # one source candidate per stating document
            wfs = {w: v for w, v in g["waveforms"].items() if v[0] == s}
            members = {s: g["basis"][s]}
            for w, (src, _c) in wfs.items():
                members.update({x: b for x, b in g["basis"].items() if x != s and b == "content_duplicate_member"
                                and x in content_sources[_c]})
            cid = source_candidate_id(g["event_id"], g["instrument_id"], g["ref"], s)
            c_conf = conflicts_of(gid, wfs, per_source[s])
            c_ev, c_basis = _event_association(g["event_id"], sorted(members), events_of_source)
            rows.append(_row(g, cid, SRC_CONSTRUCTION, "source_candidate", gid, members, wfs, g["meas"][s],
                             per_source[s], "conflicting_evidence" if c_conf else "single_document", c_conf, c_ev,
                             c_basis, per_instrument[(g["event_id"], g["instrument_id"])]))
    return {"recordings": sorted(rows, key=lambda r: r["recording_id"]),
            "recording_evidence_links": sorted(links, key=lambda x: x["link_id"])}


def _row(g, rid, construction, scope, parent, basis, wfs, n_meas, times, status, conflicts, ev_status, ev_basis,
         n_groups) -> dict[str, Any]:
    return {"recording_id": rid, "construction": construction, "record_scope": scope, "parent_recording_id": parent,
            "event_id": g["event_id"], "instrument_id": g["instrument_id"], "recording_ref_canonical": g["ref"],
            "ref_kind": g["ref_kind"], "legacy_deployment_id": g["dep"],
            "source_ids_json": canonical.dumps(sorted(basis)), "source_basis_json": canonical.dumps(dict(sorted(basis.items()))),
            "waveform_ids_json": canonical.dumps(sorted(wfs)), "measurement_count": n_meas,
            "acquisition_times_json": canonical.dumps(sorted(times)), "identity_status": status,
            "identity_conflicts_json": canonical.dumps(sorted(conflicts)), "event_association_status": ev_status,
            "event_association_basis": ev_basis, "same_instrument_candidate_groups_in_event": n_groups,
            "rule_set": RULE_SET}


def _event_association(event_id: str, sources: list[str], events_of_source: dict[str, dict[str, str]]
                       ) -> tuple[str, str]:
    multi = [s for s in sources if len(events_of_source.get(s, {})) > 1]
    stats = [events_of_source.get(s, {}).get(event_id, "not_assessed") for s in sources]
    if multi or "conflicting" in stats:
        why = []
        if multi:
            why.append(f"{len(multi)} document(s) are associated with several events")
        if "conflicting" in stats:
            why.append("a document's content conflicts with the event")
        return "conflicting", "; ".join(why)
    if sources and all(s == "corroborated" for s in stats):
        return "corroborated", "every document of the recording is corroborated for the event (folder + content)"
    if "uncorroborated" in stats:
        return "uncorroborated", "a document of the recording is not corroborated by its content"
    return "user_assigned_folder", "documents placed in the event folder; content corroboration not assessed"


# --------------------------------------------------------------------------- #
# Governance-derived tables
# --------------------------------------------------------------------------- #
def _geo(data: dict[str, list[dict[str, Any]]]) -> dict[str, tuple[str, list[str]]]:
    by_dep: dict[str, dict[str, set]] = defaultdict(lambda: defaultdict(set))
    ids: dict[str, list[str]] = defaultdict(list)
    for a in data.get("field_assertions", []):
        if a["entity_type"] == "deployment" and a["field_name"] in RECEIVER_GEO_FIELDS:
            v = a["value_normalized"] if a["value_normalized"] is not None else a["value_original"]
            by_dep[a["entity_id"]][a["field_name"]].add(v)
            ids[a["entity_id"]].append(a["assertion_id"])
    out = {}
    for dep, fields in by_dep.items():
        status = "assertions_conflicting" if any(len(v) > 1 for v in fields.values()) else "assertions_consistent"
        out[dep] = (status, sorted(ids[dep]))
    return out


def _original_select(eid: str, bodies: dict[str, dict[str, Any]]) -> str:
    """For a reaffirmation, the decision it ultimately reaffirms (the one that minted a deployment)."""
    seen = set()
    while bodies[eid]["action"] == "reaffirm" and eid not in seen:
        seen.add(eid)
        eid = bodies[eid]["reaffirms"]
    return eid


def _decision_ids(st: Any) -> list[str]:
    if st is None:
        return []
    return list(st.conflicting_ids if st.human_status == "disputed" else
                st.blocking_ids if st.human_status == "review_required" else st.active_ids)


def apply(ev_tables: dict[str, list[dict[str, Any]]], data: dict[str, list[dict[str, Any]]],
          evaluation: Any = None, decision_records: list[dict[str, Any]] = ()) -> dict[str, list[dict[str, Any]]]:
    """Identity in effect, association claims and effective associations, receiver deployments and comparison
    applicability, from the identity evidence and a lifecycle evaluation (``engine.evaluate``) of the ledger
    ``decision_records``. Pure and deterministic. ``data`` carries the schema-3 and M4C tables (the M4C comparison
    tables are computed when absent)."""
    recs = {r["recording_id"]: r for r in ev_tables["recordings"]}
    deps = {d["deployment_id"]: d for d in data.get("deployments", [])}
    effects = evaluation.effects if evaluation is not None else {}
    states = evaluation.states if evaluation is not None else {}
    bodies = {r["entry_id"]: r["body"] for r in decision_records if r["record_type"] == "decision"}
    seqs = {r["entry_id"]: r["seq"] for r in decision_records if r["record_type"] == "decision"}
    children: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in recs.values():
        if r["parent_recording_id"]:
            children[r["parent_recording_id"]].append(r)

    # ---- identity in effect
    ident: dict[str, dict[str, Any]] = {}
    split = set()
    for rid, r in recs.items():
        if r["record_scope"] != "candidate_group":
            continue
        st = states.get((IDENTITY_KIND, rid, IDENTITY_DIM))
        hs = st.human_status if st else "no_human_decision"
        status, note = r["identity_status"], None
        if rid in children:
            if hs == "rejected":
                status = "superseded_by_split"
                split.add(rid)
            elif hs == "verified":
                if r["identity_status"] == "conflicting_evidence":
                    note = "a decision cannot override conflicting evidence; separate the documents instead"
                else:
                    status = "confirmed_same_acquisition"
            elif hs in ("disputed", "review_required") and r["identity_status"] != "conflicting_evidence":
                status = "unestablished_candidate_group"
        ident[rid] = {"status": status, "hs": hs, "ids": _decision_ids(st), "note": note}
    for rid, r in recs.items():
        if r["record_scope"] == "source_candidate":
            p = ident[r["parent_recording_id"]]
            if r["parent_recording_id"] in split:
                status = "conflicting_evidence" if r["identity_status"] == "conflicting_evidence" else \
                    "distinct_source_acquisition"
            else:
                status = "not_in_effect"
            ident[rid] = {"status": status, "hs": p["hs"], "ids": p["ids"], "note": None}
    in_effect = {rid for rid, i in ident.items() if i["status"] not in ("superseded_by_split", "not_in_effect")}
    n_effective: dict[tuple[str, str], int] = defaultdict(int)
    for rid in in_effect:
        n_effective[(recs[rid]["event_id"], recs[rid]["instrument_id"])] += 1

    # ---- deployments minted by valid select_value decisions
    minted: dict[str, dict[str, Any]] = {}
    for eid, b in sorted(bodies.items(), key=lambda kv: seqs[kv[0]]):
        e = effects.get(eid)
        if e is None or e.entry_status != "valid" or b["target_kind"] != "recording" or \
                b["dimension"] != DEPLOYMENT_DIM or b["action"] != "select_value" or \
                not (b["outcome_value"] or "").startswith(NEW_DEPLOYMENT) or b["target_key"] not in recs:
            continue
        r = recs[b["target_key"]]
        label = (b["outcome_value"][len(NEW_DEPLOYMENT) + 1:] or None) if ":" in b["outcome_value"] else None
        did = minted_deployment_id(eid)
        minted[did] = {"deployment_id": did, "event_id": r["event_id"], "instrument_id": r["instrument_id"],
                       "deployment_origin": "decision_minted", "construction": DEP_CONSTRUCTION,
                       "minted_by_decision_id": eid, "deployment_label": label}

    def resolve(r: dict[str, Any], value: str, eid: str) -> str | None:
        if value.startswith(NEW_DEPLOYMENT):
            did = minted_deployment_id(_original_select(eid, bodies))
            return did if did in minted else None
        cand = deps.get(value) or minted.get(value)
        if cand and (cand["event_id"], cand["instrument_id"]) == (r["event_id"], r["instrument_id"]):
            return value
        return None

    # ---- claims
    claims: list[dict[str, Any]] = []
    history: dict[str, list[list[Any]]] = defaultdict(list)
    for rid, r in sorted(recs.items()):
        aid = association_id(rid, r["legacy_deployment_id"], "legacy_schema3", None)
        claims.append({"association_id": aid, "recording_id": rid, "deployment_id": r["legacy_deployment_id"],
                       "origin": "legacy_schema3", "claim": "associates", "decision_id": None, "decision_seq": None,
                       "decision_effective_status": None, "rule_set": RULE_SET})
        history[rid].append([aid, "legacy_schema3", "associates", r["legacy_deployment_id"], None, None])
    for eid, b in sorted(bodies.items(), key=lambda kv: seqs[kv[0]]):
        e = effects.get(eid)
        if e is None or e.entry_status != "valid" or e.outcome is None or b["target_kind"] != "recording" or \
                b["dimension"] != DEPLOYMENT_DIM or b["target_key"] not in recs:
            continue
        r = recs[b["target_key"]]
        kind, value = e.outcome
        claim, dep = {"verified": ("associates", r["legacy_deployment_id"]),
                      "rejected": ("rejects", r["legacy_deployment_id"]),
                      "not_applicable": ("not_applicable", r["legacy_deployment_id"])}.get(kind, ("associates", None))
        if kind == "value_selected":
            dep = resolve(r, value or "", eid)
        if dep is None:
            history[r["recording_id"]].append([None, "decision", "invalid_selection", value, eid, e.effective_status])
            continue
        aid = association_id(r["recording_id"], dep, "decision", eid)
        claims.append({"association_id": aid, "recording_id": r["recording_id"], "deployment_id": dep,
                       "origin": "decision", "claim": claim, "decision_id": eid, "decision_seq": seqs[eid],
                       "decision_effective_status": e.effective_status, "rule_set": RULE_SET})
        history[r["recording_id"]].append([aid, "decision", claim, dep, eid, e.effective_status])
    ident_history: dict[str, list[list[Any]]] = defaultdict(list)
    for eid, b in sorted(bodies.items(), key=lambda kv: seqs[kv[0]]):
        e = effects.get(eid)
        if e is not None and e.entry_status == "valid" and b["target_kind"] == IDENTITY_KIND and \
                b["target_key"] in recs:
            for rid in [b["target_key"], *[c["recording_id"] for c in children.get(b["target_key"], [])]]:
                ident_history[rid].append([eid, b["action"], e.effective_status])

    # ---- upstream event-association gating
    def upstream(r: dict[str, Any]) -> tuple[list[dict[str, Any]], bool]:
        gid = r["parent_recording_id"] or r["recording_id"]
        targets = [("recording", r["recording_id"])] + ([("recording", gid)] if gid != r["recording_id"] else [])
        targets += [("source_event", source_event_key(r["event_id"], s)) for s in json.loads(r["source_ids_json"])]
        targets += [("waveform", w) for w in json.loads(r["waveform_ids_json"])]
        targets.append(("deployment", r["legacy_deployment_id"]))
        found, cleared = [], False
        for kind, key in targets:
            st = states.get((kind, key, EVENT_DIM))
            if st is None or st.human_status == "no_human_decision":
                continue
            found.append({"target_kind": kind, "target_key": key, "dimension": EVENT_DIM,
                          "human_status": st.human_status, "decision_ids": _decision_ids(st)})
            cleared = cleared or (kind == "recording" and st.human_status == "verified")
        return found, cleared

    # ---- effective association per recordings row
    effective = []
    for rid, r in sorted(recs.items()):
        i = ident[rid]
        st = states.get(("recording", rid, DEPLOYMENT_DIM))
        hs = st.human_status if st else "no_human_decision"
        blockers, cleared = upstream(r)
        by_status = {b["human_status"]: b for b in blockers}
        status, dep, reason = "unresolved", None, None
        if rid not in in_effect:
            status = "not_in_effect"
            reason = "superseded_by_split" if i["status"] == "superseded_by_split" else "group_not_split"
        elif hs == "not_applicable":
            status, reason = "not_applicable", "decision_not_applicable"
        elif "not_applicable" in by_status:
            status, reason = "not_applicable", "event_association_not_applicable"
        elif {"rejected", "disputed", "review_required", "value_selected"} & set(by_status):
            reason = next(f"event_association_{s}" for s in ("rejected", "disputed", "review_required",
                                                             "value_selected") if s in by_status)
        elif i["status"] == "conflicting_evidence":
            reason = "recording_identity_conflicting"
        elif i["status"] not in IDENTITY_ESTABLISHED:
            reason = "recording_identity_unestablished"
        elif r["event_association_status"] == "conflicting" and not cleared:
            reason = "event_association_conflicting"
        elif hs == "verified":
            status, dep, reason = "confirmed", r["legacy_deployment_id"], "decision_verified"
        elif hs == "value_selected":
            dep = resolve(r, st.outcome_value or "", st.active_ids[0])
            if dep is None:
                reason = "selected_deployment_invalid"
            else:
                status = "confirmed"
                reason = "decision_minted_deployment" if dep in minted else "decision_selected_deployment"
        elif hs == "rejected":
            reason = "association_rejected"
        elif hs == "disputed":
            reason = "decision_disputed"
        elif hs == "review_required":
            reason = "decision_review_required"
        elif n_effective[(r["event_id"], r["instrument_id"])] == 1:
            status, dep, reason = "automatic_single", r["legacy_deployment_id"], "single_recording_of_instrument_in_event"
        else:
            reason = "multiple_recordings_of_instrument_in_event"
        effective.append({"recording_id": rid, "identity_effective_status": i["status"],
                          "identity_established": rid in in_effect and i["status"] in IDENTITY_ESTABLISHED,
                          "identity_human_status": i["hs"], "identity_basis_decision_ids_json": canonical.dumps(i["ids"]),
                          "identity_history_json": canonical.dumps(ident_history[rid]),
                          "effective_status": status, "effective_deployment_id": dep, "status_reason": reason,
                          "human_status": hs, "blocking_decisions_json": canonical.dumps(blockers),
                          "basis_decision_ids_json": canonical.dumps(_decision_ids(st)),
                          "history_json": canonical.dumps(history[rid]), "rule_set": RULE_SET})
    eff_by_id = {e["recording_id"]: e for e in effective}

    # ---- receiver deployments: every legacy deployment + every minted one
    geo = _geo(data)
    claimed = defaultdict(int)
    for r in recs.values():
        if r["record_scope"] == "candidate_group":
            claimed[r["legacy_deployment_id"]] += 1
    eff_count = defaultdict(int)
    for e in effective:
        if e["effective_status"] in ("automatic_single", "confirmed"):
            eff_count[e["effective_deployment_id"]] += 1
    receivers = []
    for did, d in sorted(deps.items()):
        status, ids = geo.get(did, ("no_assertions", []))
        receivers.append({"deployment_id": did, "event_id": d["event_id"], "instrument_id": d["instrument_id"],
                          "deployment_origin": "legacy_natural_key", "construction": None, "minted_by_decision_id": None,
                          "deployment_label": None, "geographic_evidence_status": status,
                          "geographic_assertion_ids_json": canonical.dumps(ids),
                          "recordings_with_evidence_claim": claimed[did], "effective_recordings": eff_count[did],
                          "rule_set": RULE_SET})
    for did, m in sorted(minted.items()):
        receivers.append({**m, "geographic_evidence_status": "not_established", "geographic_assertion_ids_json": "[]",
                          "recordings_with_evidence_claim": 0, "effective_recordings": eff_count[did],
                          "rule_set": RULE_SET})
    return {"recording_deployment_associations": sorted(claims, key=lambda c: c["association_id"]),
            "recording_deployment_effective": effective,
            "receiver_deployments": sorted(receivers, key=lambda x: x["deployment_id"]),
            "comparison_identity_applicability": _applicability(ev_tables, data, recs, children, split, eff_by_id,
                                                                states, effects)}


def _applicability(ev_tables, data, recs, children, split, eff_by_id, states, effects) -> list[dict[str, Any]]:
    from ..measurement import compare
    comps, chars = data.get("comparisons"), data.get("measurement_characteristics")
    if comps is None or chars is None:
        m4c = compare.build(data)
        comps, chars = m4c["comparisons"], m4c["measurement_characteristics"]
    items = {i["item_id"]: i for i in chars}
    links = {(lk["evidence_kind"], lk["evidence_key"]): lk for lk in ev_tables["recording_evidence_links"]}

    def effective_row(lk: dict[str, Any] | None) -> str | None:
        if lk is None or lk["recording_id"] is None:
            return None
        gid = lk["recording_id"]
        if gid not in split:
            return gid
        for c in children.get(gid, []):                              # after a split: the document's own row
            if lk["source_id"] in json.loads(c["source_basis_json"]):
                return c["recording_id"]
        return None

    out = []
    for c in sorted(comps, key=lambda c: c["comparison_id"]):
        la = links.get(item_link_key(items[c["item_a_id"]]))
        lb = links.get(item_link_key(items[c["item_b_id"]]))
        ra, rb = effective_row(la), effective_row(lb)
        if ra is None or rb is None:
            app, why = "recording_unlinked", "an item has no recording (or no document-level row after a split)"
        elif "conflicting_evidence" in (eff_by_id[ra]["identity_effective_status"],
                                        eff_by_id[rb]["identity_effective_status"]):
            app, why = "identity_conflicting", "the recording's identity evidence conflicts"
        elif ra != rb:
            app, why = "distinct_acquisitions", "the items belong to different recordings"
        elif any(lk["link_status"] in PROVISIONAL_LINKS or lk["link_depends_on_compared_values"] for lk in (la, lb)):
            app, why = "provisional_link", "an item's recording link is a provisional inference (not independent)"
        elif la["source_id"] is not None and la["source_id"] == lb["source_id"]:
            app, why = "same_document", "both items come from one document"
        elif eff_by_id[ra]["identity_established"]:
            app, why = "same_acquisition_established", "documents of one recording whose identity is established"
        else:
            app, why = ("same_candidate_group_unestablished",
                        "the documents share a candidate group whose identity is not established")
        supported = app in ("same_document", "same_acquisition_established")
        unsupported = []
        if not supported and c["relationship"] != "unresolved":
            st = states.get(("comparison", c["comparison_id"], NUM_DIM))
            unsupported = [d for d in (st.active_ids if st else [])
                           if effects[d].outcome and effects[d].outcome[0] in ("verified", "value_selected")]
        out.append({"comparison_id": c["comparison_id"], "event_id": c["event_id"], "item_a_recording_id": ra,
                    "item_b_recording_id": rb, "applicability": app, "same_acquisition_supported": supported,
                    "reason": why, "decisions_on_unsupported_json": canonical.dumps(unsupported),
                    "rule_set": RULE_SET})
    return out


def build(data: dict[str, list[dict[str, Any]]], m4c: dict[str, list[dict[str, Any]]] | None = None,
          evaluation: Any = None, decision_records: list[dict[str, Any]] = ()) -> dict[str, list[dict[str, Any]]]:
    """All six identity tables (without decisions when ``evaluation`` is None). ``m4c``: the M4C tables."""
    from ..measurement import compare
    m4c = m4c or compare.build(data)
    ev = evidence(data, m4c["measurement_characteristics"])
    return {**ev, **apply(ev, {**data, **m4c}, evaluation, decision_records)}


__all__ = ["evidence", "apply", "build", "recording_id", "source_candidate_id", "minted_deployment_id",
           "canonical_ref", "item_link_key", "ID2_DEFINITION", "rules_sha256", "IdentityInvariantError",
           "NEW_DEPLOYMENT", "key_of"]
