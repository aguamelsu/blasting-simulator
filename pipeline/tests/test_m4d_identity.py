"""M4D (R2) - candidate recording groups, identity status, links and applicability (rule set id2), dataset level.

A ``recordings`` row is a CANDIDATE group: a shared reference is a grouping key, not proof of one physical
acquisition. Every scenario runs M4C + M4D through ``m4d_fixtures.identity``, which also checks invariants that must
hold for any dataset (originals unchanged, one link per evidence row, no derived value or comparison across groups,
no association on an unestablished identity). Synthetic data only."""

from __future__ import annotations

import json
from collections import Counter

import pytest

from abc_pipeline.governance import canonical
from abc_pipeline.identity import recordings as idr
from abc_pipeline.identity.tables import RECEIVER_DEPLOYMENTS
from abc_pipeline.measurement import compare
from m4c_fixtures import S_CSV, standard
from m4d_fixtures import (BLAST, CSV, EV1, EV2, NOMIS, PDF, Builder, children, deep, effective, groups, identity,
                          recs_by, sid, with_times)

T1, T2 = "2026-01-15T10:30:00", "2026-01-20T08:00:00"
S_WAVE = "2" * 64                                                   # the waveform-bearing full-header export of standard()


def one_report(ref="R1", serial="S1", event=EV1, n=1, time=None):
    b = Builder()
    dep = b.deployment(event, serial)
    b.report(dep, ref, b.source(sid(n), PDF, event), time=time)
    return b, dep


def basis(r):
    return json.loads(r["source_basis_json"])


# ---------------------------------------------------------------- construction and stability
def test_ids_are_deterministic_and_independent_of_the_deployment_and_documents():
    b, dep = one_report()
    [r] = groups(identity(b.d))
    assert r["recording_id"] == "rec_" + canonical.sha256_hex(f"rec1|{EV1}|synvendor:S1|R1")[:16]
    assert r["recording_id"] == idr.recording_id(EV1, "synvendor:S1", "R1") and dep not in r["recording_id"]
    assert (r["construction"], r["record_scope"], r["ref_kind"]) == ("rec1", "candidate_group", "instrument_reference")
    assert r["identity_status"] == "single_document" and children(identity(b.d)) == []
    b.report(dep, "R1", b.source(sid(2), CSV, EV1), values=(("Tran", "0.1000"),))         # an additional document
    t = identity(b.d)
    assert recs_by(t, "recording_ref_canonical")["R1"]["recording_id"] == r["recording_id"]
    assert sorted(c["recording_id"] for c in children(t)) == sorted(
        idr.source_candidate_id(EV1, "synvendor:S1", "R1", s) for s in (sid(1), sid(2)))


def test_identifiers_are_stable_under_irrelevant_metadata_and_deterministic():
    b, dep = one_report(time=T1)
    b.waveform(EV1, dep, b.source(sid(2), CSV, EV1), "R1", "a" * 64)
    t = identity(b.d)
    x = deep(b.d)
    for s in x["source_registry"]:
        s.update(first_file_name="renamed.bin", parser_version="syn-9", first_run_id="r9")
    for a in x["field_assertions"]:
        a.update(parser_version="syn-9", extracted_run_id="r9")
    for w in x["waveform_registry"]:
        w.update(waveform_path="moved/elsewhere.parquet", deployment_link_evidence="reworded")
    x = {n: list(reversed(rows)) for n, rows in x.items()}
    u = identity(x)
    for name in ("recordings", "recording_evidence_links", "receiver_deployments",
                 "recording_deployment_associations", "recording_deployment_effective",
                 "comparison_identity_applicability"):
        assert u[name] == t[name]
    assert identity(b.d)["recordings"] == t["recordings"]                  # repeat run: identical


def test_reference_text_is_canonicalised_not_reinterpreted():
    b = Builder()
    dep = b.deployment(EV1, "S1")
    b.report(dep, " R1 ", b.source(sid(1), PDF, EV1))
    b.report(dep, "R1", b.source(sid(2), CSV, EV1), values=(("Tran", "0.1000"),), sensor_check=False)
    assert [r["recording_ref_canonical"] for r in groups(identity(b.d))] == ["R1"]


# ---------------------------------------------------------------- D01: a shared reference is only a candidate group
def test_reused_reference_without_timestamps_is_an_unestablished_candidate_group():
    b = Builder()
    dep = b.deployment(EV1, "S1")
    b.report(dep, "R1", b.source(sid(1), PDF, EV1))
    b.report(dep, "R1", b.source(sid(2), PDF, EV1), values=(("Tran", "0.300"), ("Vert", "0.400"), ("Long", "0.250")))
    t = identity(b.d)
    [g] = groups(t)
    assert g["identity_status"] == "unestablished_candidate_group" and g["identity_conflicts_json"] == "[]"
    assert basis(g) == {sid(1): "states_reference", sid(2): "states_reference"}            # source evidence preserved
    assert {c["identity_status"] for c in children(t, g["recording_id"])} == {"single_document"}
    assert len(children(t)) == 2                                    # each document remains separately addressable
    e = effective(t)
    assert (e[g["recording_id"]]["effective_status"], e[g["recording_id"]]["status_reason"]) == \
        ("unresolved", "recording_identity_unestablished")                       # not "the only candidate group"
    assert not e[g["recording_id"]]["identity_established"]
    assert {x["effective_status"] for x in e.values() if x["recording_id"] != g["recording_id"]} == {"not_in_effect"}
    assert [r["effective_recordings"] for r in t["receiver_deployments"]] == [0]
    assert g["same_instrument_candidate_groups_in_event"] == 1       # a count of groups, not of physical recordings


def test_reused_reference_with_different_reported_ppvs_and_times_is_conflicting_not_merged():
    b = Builder()
    dep = b.deployment(EV1, "S1")
    b.report(dep, "R1", b.source(sid(1), PDF, EV1), time=T1)
    b.report(dep, "R1", b.source(sid(2), PDF, EV1), values=(("Tran", "0.300"),), time=T2)
    [g] = groups(identity(b.d))
    assert g["identity_status"] == "conflicting_evidence"
    assert json.loads(g["identity_conflicts_json"]) == ["acquisition_time_conflict"]
    assert json.loads(g["acquisition_times_json"]) == [T1, T2]                          # both readings kept


def test_matching_metadata_but_insufficient_independent_evidence_does_not_establish_identity():
    b = Builder()
    dep = b.deployment(EV1, "S1")
    b.report(dep, "R1", b.source(sid(1), PDF, EV1), time=T1)
    b.report(dep, "R1", b.source(sid(2), CSV, EV1), values=(("Tran", "0.1000"),), sensor_check=False)   # no time
    b.report(dep, "R1", b.source(sid(3), CSV, EV1), values=(("Vert", "0.2000"),), sensor_check=False, time=T1)
    [g] = groups(identity(b.d))
    assert g["identity_status"] == "unestablished_candidate_group"       # one of three documents states no time
    assert json.loads(g["acquisition_times_json"]) == [T1]               # no contradiction: and still not identity


def test_documents_agreeing_on_one_acquisition_time_corroborate_the_group():
    b, dep = one_report(time=T1)
    b.report(dep, "R1", b.source(sid(2), CSV, EV1, status="corroborated"), values=(("Tran", "0.1000"),),
             time=T1, sensor_check=False)
    b.source(sid(3), BLAST, EV1)                                    # a third document of the event: not a member
    t = identity(b.d)
    [g] = groups(t)
    assert g["identity_status"] == "corroborated_by_acquisition_time" and g["event_id"] == EV1
    assert json.loads(g["source_ids_json"]) == [sid(1), sid(2)]
    e = effective(t)[g["recording_id"]]
    assert (e["effective_status"], e["identity_established"]) == ("automatic_single", True)
    assert {e_["event_id"] for e_ in b.d["events"]} == {EV1}


def test_one_document_stating_two_references_cannot_vouch_for_a_time():
    b = Builder()
    dep = b.deployment(EV1, "S1")
    s = b.source(sid(1), PDF, EV1)
    b.report(dep, "R1", s, time=T1)
    b.report(dep, "R2", s, values=(("Tran", "0.4"),), sensor_check=False)
    b.report(dep, "R1", b.source(sid(2), PDF, EV1), time=T1, sensor_check=False)
    r1 = recs_by(identity(b.d), "recording_ref_canonical")["R1"]
    assert r1["identity_status"] == "unestablished_candidate_group"


# ---------------------------------------------------------------- event and instrument identity
def test_distinct_events_with_reused_source_identifiers_stay_distinct():
    b = Builder()
    for n, ev in ((1, EV1), (2, EV2)):
        b.report(b.deployment(ev, "N1"), "nomis-event-12", b.source(sid(n), NOMIS, ev), sensor_check=False,
                 values=(("Radial", "0.01"),))
    t = identity(b.d)
    rs = recs_by(t, "event_id")
    assert rs[EV1]["recording_id"] != rs[EV2]["recording_id"]
    assert all(r["identity_status"] == "single_document" for r in groups(t))
    assert {e["status_reason"] for e in t["recording_deployment_effective"]} == {"single_recording_of_instrument_in_event"}


def test_matching_instrument_counter_with_conflicting_times_is_never_merged_silently():
    b = Builder()
    dep = b.deployment(EV1, "N1")
    b.report(dep, "nomis-event-12", b.source(sid(1), NOMIS, EV1), values=(("Radial", "0.01"),), sensor_check=False,
             time=T1)
    b.report(dep, "nomis-event-12", b.source(sid(2), NOMIS, EV1), values=(("Radial", "0.30"),), sensor_check=False,
             time=T2)
    t = identity(b.d)
    [g] = groups(t)
    assert g["identity_status"] == "conflicting_evidence"
    e = effective(t)[g["recording_id"]]
    assert (e["effective_status"], e["effective_deployment_id"], e["status_reason"]) == \
        ("unresolved", None, "recording_identity_conflicting")


def test_missing_instrument_identity_is_explicit():
    b = Builder()
    b.event(EV1)
    w = b.waveform(EV1, None, b.source(sid(1), "instantel_csv_stripped", EV1), None, "c" * 64, link="unresolved")
    t = identity(b.d)
    lk = t["links"][("waveform", w)]
    assert (lk["recording_id"], lk["link_status"]) == (None, "instrument_unidentified") and t["recordings"] == []


def test_conflicting_instrument_assertions_on_one_waveform_are_explicit():
    b = Builder()
    d1, d2 = b.deployment(EV1, "S1"), b.deployment(EV1, "S2")
    s1, s2 = b.source(sid(1), CSV, EV1), b.source(sid(2), CSV, EV1)
    b.assertion(EV1, "deployment", d1, "serial_number", "S1", s1, "csv:header:SerialNumber")
    b.assertion(EV1, "deployment", d2, "serial_number", "S2", s2, "csv:header:SerialNumber")
    w = b.waveform(EV1, None, s1, None, "d" * 64, dups=(s2,), link="unresolved")
    lk = identity(b.d)["links"][("waveform", w)]
    assert (lk["recording_id"], lk["link_status"]) == (None, "instrument_conflicting")


def test_a_value_without_recording_reference_creates_no_group():
    b = Builder()
    b.report(b.deployment(EV1, "S1"), "-", b.source(sid(1), PDF, EV1))
    t = identity(b.d)
    assert t["recordings"] == [] and {lk["link_status"] for lk in t["links"].values()} == {"recording_not_stated"}
    assert not [i for i in t["m4c"]["measurement_characteristics"] if i["item_kind"] == "derived"]


# ---------------------------------------------------------------- deployments and repeated recordings
def test_one_event_with_multiple_receiver_deployments():
    b = Builder()
    for n, serial in ((1, "S1"), (2, "S2")):
        b.report(b.deployment(EV1, serial), "R1", b.source(sid(n), PDF, EV1))   # same reference text, two instruments
    t = identity(b.d)
    assert len({r["recording_id"] for r in groups(t)}) == 2
    assert {e["effective_status"] for e in t["recording_deployment_effective"]} == {"automatic_single"}
    assert [d["effective_recordings"] for d in t["receiver_deployments"]] == [1, 1]


def test_one_instrument_reused_across_events():
    b = Builder()
    for n, ev in ((1, EV1), (2, EV2)):
        b.report(b.deployment(ev, "S1"), f"R{n}", b.source(sid(n), PDF, ev))
    t = identity(b.d)
    assert {(r["event_id"], r["instrument_id"]) for r in groups(t)} == {(EV1, "synvendor:S1"), (EV2, "synvendor:S1")}
    assert {d["deployment_id"] for d in t["receiver_deployments"]} == {f"{EV1}__synvendor:S1", f"{EV2}__synvendor:S1"}


def test_one_deployment_with_multiple_references_stays_separate_and_unpooled():
    b = Builder()
    dep = b.deployment(EV1, "S1")
    b.report(dep, "R1", b.source(sid(1), PDF, EV1), values=(("Tran", "0.100"), ("Vert", "0.200"), ("Long", "0.050")))
    b.report(dep, "R2", b.source(sid(2), PDF, EV1), values=(("Tran", "0.900"), ("Vert", "0.300"), ("Long", "0.400")))
    t = identity(b.d)
    assert len(groups(t)) == 2 and all(r["same_instrument_candidate_groups_in_event"] == 2 for r in groups(t))
    for e in t["recording_deployment_effective"]:                    # the instrument may have moved: not assumed
        assert (e["effective_status"], e["status_reason"]) == ("unresolved", "multiple_recordings_of_instrument_in_event")
    [rd] = t["receiver_deployments"]
    assert (rd["recordings_with_evidence_claim"], rd["effective_recordings"]) == (2, 0)
    maxima = [i for i in t["m4c"]["measurement_characteristics"] if i["item_kind"] == "derived"]
    assert sorted(m["value_canonical_text"] for m in maxima) == ["0.2", "0.9"]       # one per group, never pooled
    assert len({t["rec_of_item"](m["item_id"]) for m in maxima}) == 2
    assert not set(RECEIVER_DEPLOYMENTS.column_names) & {"value", "max_component_ppv", "ppv"}


# ---------------------------------------------------------------- D02: waveform content is not acquisition identity
def test_identical_content_with_different_waveform_identities_and_no_reference_is_not_one_recording():
    b = Builder()
    dep = b.deployment(EV1, "S1")
    w1 = b.waveform(EV1, dep, b.source(sid(1), CSV, EV1), None, "a" * 64)
    w2 = b.waveform(EV1, dep, b.source(sid(2), CSV, EV1), None, "a" * 64)
    t = identity(b.d)
    assert len(groups(t)) == 2 and {r["ref_kind"] for r in groups(t)} == {"waveform_identity"}
    assert {r["recording_ref_canonical"] for r in groups(t)} == {"wf:" + w1, "wf:" + w2}      # not the content hash
    for r in groups(t):
        assert r["identity_status"] == "conflicting_evidence"
        assert json.loads(r["identity_conflicts_json"]) == ["waveform_content_shared_with_other_recording"]
        assert effective(t)[r["recording_id"]]["status_reason"] == "recording_identity_conflicting"
    assert {t["links"][("waveform", w)]["recording_id"] for w in (w1, w2)} == {r["recording_id"] for r in groups(t)}


def test_documented_duplicate_exports_keep_member_evidence_without_stronger_identity():
    b = Builder()
    dep = b.deployment(EV1, "S1")
    s1, s2 = b.source(sid(1), CSV, EV1), b.source(sid(2), "instantel_csv_stripped", EV1)
    w = b.waveform(EV1, dep, s1, "R1", "1" * 64, dups=(s2,))             # schema 3 grouped the identical content
    b.report(dep, "R1", s1, sensor_check=False)
    b.derived(dep, "R1", w, s1)
    t = identity(b.d)
    [g] = groups(t)
    assert basis(g) == {sid(1): "states_reference", sid(2): "content_duplicate_member"}
    assert g["identity_status"] == "single_document"      # the duplicate adds no independent statement of identity
    assert children(t) == [] and json.loads(g["waveform_ids_json"]) == [w]
    assert t["links"][("waveform", w)]["link_status"] == "waveform_documented_in_file"


def test_identical_content_in_distinct_documented_acquisitions_is_flagged_on_both():
    b = Builder()
    d1, d2 = b.deployment(EV1, "S1"), b.deployment(EV1, "S2")
    b.waveform(EV1, d1, b.source(sid(1), CSV, EV1), "A1", "e" * 64)
    b.waveform(EV1, d2, b.source(sid(2), CSV, EV1), "B1", "e" * 64)        # identical samples, another instrument
    t = identity(b.d)
    assert len(groups(t)) == 2
    assert all(json.loads(r["identity_conflicts_json"]) == ["waveform_content_shared_with_other_recording"]
               for r in groups(t))


def test_identical_content_under_two_references_of_one_instrument_is_a_conflict():
    b = Builder()
    dep = b.deployment(EV1, "S1")
    s1, s2 = b.source(sid(1), CSV, EV1), b.source(sid(2), CSV, EV1)
    b.waveform(EV1, dep, s1, "A1", "f" * 64, dups=(s2,))              # merged by content; s2 states another reference
    b.report(dep, "A1", s1, sensor_check=False)
    b.report(dep, "A2", s2, sensor_check=False)
    t = identity(b.d)
    assert sorted(r["recording_ref_canonical"] for r in groups(t)) == ["A1", "A2"]
    assert all(r["identity_status"] == "conflicting_evidence" for r in groups(t))


def test_waveform_without_reference_does_not_join_a_reported_reference():
    b = Builder()
    dep = b.deployment(EV1, "S1")
    w = b.waveform(EV1, dep, b.source(sid(1), CSV, EV1), None, "2" * 64)
    b.report(dep, "R1", b.source(sid(2), PDF, EV1))
    t = identity(b.d)
    assert sorted(r["ref_kind"] for r in groups(t)) == ["instrument_reference", "waveform_identity"]
    assert all(e["effective_status"] == "unresolved" for e in t["recording_deployment_effective"])
    assert t["links"][("waveform", w)]["recording_id"] == recs_by(t, "ref_kind")["waveform_identity"]["recording_id"]


def test_amplitude_matched_waveform_is_a_circular_provisional_member_never_corroboration():
    b = Builder()
    dep = b.deployment(EV1, "S1")
    s2 = b.source(sid(2), "instantel_csv_stripped", EV1)
    w = b.waveform(EV1, dep, s2, "R1", "3" * 64, link="corroborated_by_report")
    b.report(dep, "R1", b.source(sid(1), PDF, EV1), time=T1)
    b.derived(dep, "R1", w, s2)
    t = identity(b.d)
    [g] = groups(t)
    assert basis(g) == {sid(1): "states_reference", sid(2): "amplitude_match_member"}
    assert g["identity_status"] == "single_document"
    assert t["links"][("waveform", w)]["link_status"] == "waveform_amplitude_match"
    derived_links = [lk for lk in t["links"].values() if lk["link_status"] == "derived_from_linked_waveform"]
    assert derived_links and all(lk["link_depends_on_compared_values"] for lk in derived_links)


def test_group_without_any_stating_document_is_never_established():
    """D06: a report that states no reference, and a waveform tied to it only by matching peaks."""
    b = Builder()
    dep = b.deployment(EV1, "S1")
    b.report(dep, "-", b.source(sid(1), PDF, EV1))
    s2 = b.source(sid(2), CSV, EV1)
    w = b.waveform(EV1, dep, s2, None, "a" * 64, link="corroborated_by_report")
    b.derived(dep, "-", w, s2)
    t = identity(b.d)
    [g] = groups(t)
    assert basis(g) == {sid(2): "amplitude_match_member"}                  # nothing independent states this recording
    assert g["identity_status"] == "unestablished_candidate_group"
    e = effective(t)[g["recording_id"]]
    assert (e["identity_established"], e["effective_status"], e["status_reason"]) == \
        (False, "unresolved", "recording_identity_unestablished")
    assert children(t, g["recording_id"]) == []                             # nothing for a decision to separate
    assert t["links"][("waveform", w)]["link_status"] == "waveform_amplitude_match"


def test_several_provisional_members_without_a_stating_document_stay_unestablished():
    b = Builder()
    dep = b.deployment(EV1, "S1")
    s2, s3 = b.source(sid(2), CSV, EV1), b.source(sid(3), CSV, EV1)
    b.waveform(EV1, dep, s2, "R1", "3" * 64, link="corroborated_by_report", dups=(sid(4),))
    b.waveform(EV1, dep, s3, "R1", "3" * 64, link="corroborated_by_report")
    t = identity(b.d)
    [g] = groups(t)
    assert set(basis(g).values()) == {"amplitude_match_member"} and len(basis(g)) == 3
    assert g["identity_status"] == "unestablished_candidate_group"
    assert not effective(t)[g["recording_id"]]["identity_established"]


def test_one_stating_document_is_still_single_document_and_provisional_members_are_not_established_by_it():
    b = Builder()
    dep = b.deployment(EV1, "S1")
    s2 = b.source(sid(2), "instantel_csv_stripped", EV1)
    w = b.waveform(EV1, dep, s2, "R1", "3" * 64, link="corroborated_by_report", dups=(sid(3),))
    b.report(dep, "R1", b.source(sid(1), PDF, EV1), time=T1)
    b.derived(dep, "R1", w, s2)
    t = identity(b.d)
    [g] = groups(t)
    assert g["identity_status"] == "single_document"                        # exactly one stating document
    assert basis(g) == {sid(1): "states_reference", sid(2): "amplitude_match_member", sid(3): "amplitude_match_member"}
    assert effective(t)[g["recording_id"]]["effective_status"] == "automatic_single"
    # the group's status concerns the stating document; the members keep their own provisional, circular links
    assert t["links"][("waveform", w)]["link_status"] == "waveform_amplitude_match"
    assert t["links"][("waveform", w)]["link_depends_on_compared_values"]
    assert children(t, g["recording_id"]) == []


def test_unresolved_and_conflicting_event_associations():
    b = Builder()
    shared = b.source(sid(1), CSV, EV1, EV2)                          # the same bytes filed under two events
    for ev in (EV1, EV2):
        b.report(b.deployment(ev, "S1"), "R1", shared, sensor_check=False)
    t = identity(b.d)
    assert len(groups(t)) == 2 and {r["event_association_status"] for r in groups(t)} == {"conflicting"}
    assert {e["status_reason"] for e in t["recording_deployment_effective"]} == {"event_association_conflicting"}


def test_transcription_links_only_through_the_provisional_single_reference():
    b, dep = one_report()
    b.source(sid(9), BLAST, EV1)
    b.assertion(EV1, "deployment", dep, "report.vibration_reading", "0.200 in/s", sid(9), "pdf:p1:x", "in/s",
                normalized="0.200")
    t = identity(b.d)
    [lk] = [lk for lk in t["links"].values() if lk["evidence_kind"] == "transcription"]
    assert lk["link_status"] == "transcription_single_reference" and lk["recording_id"] and lk["source_id"] == sid(9)
    b.report(dep, "R2", b.source(sid(2), PDF, EV1))                    # a second group: no longer attributable
    [lk] = [lk for lk in identity(b.d)["links"].values() if lk["evidence_kind"] == "transcription"]
    assert (lk["link_status"], lk["recording_id"]) == ("transcription_unresolved", None)


@pytest.mark.parametrize("values,status", [((), "no_assertions"),
                                           ((("location", "Bench 3"), ("location", "Bench 3")), "assertions_consistent"),
                                           ((("location", "Bench 3"), ("location", "Bench 7")), "assertions_conflicting")])
def test_geographic_evidence_is_referenced_never_filled(values, status):
    b, dep = one_report()
    for n, (field, v) in enumerate(values):
        b.assertion(EV1, "deployment", dep, field, v, b.source(sid(10 + n), NOMIS, EV1), f"pdf:p1:{field}")
    [rd] = identity(b.d)["receiver_deployments"]
    assert rd["geographic_evidence_status"] == status and len(json.loads(rd["geographic_assertion_ids_json"])) == len(values)
    assert not any("latitude" in c or "longitude" in c or "distance" in c for c in RECEIVER_DEPLOYMENTS.column_names)
    assert b.d["deployments"][0].get("sensor_latitude_deg") is None


def test_maximum_component_ppv_is_never_combined_across_groups_or_unresolved_references():
    b = Builder()
    dep = b.deployment(EV1, "S1")
    s = b.source(sid(1), PDF, EV1)
    b.report(dep, "R1", s, values=(("Tran", "0.100"), ("Vert", "0.200")))     # one source split over two references
    b.report(dep, "R2", s, values=(("Long", "0.900"),))
    assert not [i for i in identity(b.d)["m4c"]["measurement_characteristics"] if i["item_kind"] == "derived"]
    b2 = Builder()
    b2.report(b2.deployment(EV1, "S1"), "-", b2.source(sid(1), PDF, EV1))
    assert not [i for i in identity(b2.d)["m4c"]["measurement_characteristics"] if i["item_kind"] == "derived"]


# ---------------------------------------------------------------- D05: comparison applicability (cm3 untouched)
def _app(t):
    return Counter(a["applicability"] for a in t["comparison_identity_applicability"])


def test_numerical_results_do_not_change_and_applicability_is_a_separate_judgement():
    d = standard()
    t = identity(d)
    assert t["m4c"]["comparisons"] == compare.build(d)["comparisons"]           # cm3 rows identical
    counts = _app(t)
    assert counts["same_candidate_group_unestablished"] == 3     # reported vs derived and repeated reports: documents
    assert counts["provisional_link"] == 7                       # single-reference transcriptions
    assert counts["recording_unlinked"] == 8
    assert not any(a["same_acquisition_supported"] for a in t["comparison_identity_applicability"])


def test_agreeing_times_support_the_same_acquisition_reading_and_other_links_stay_provisional():
    t = identity(with_times(standard(), **{S_CSV: "2026-01-15T10:30:00", S_WAVE: "2026-01-15T10:30:00"}))
    [g] = [r for r in groups(t) if len(basis(r)) > 1]
    assert g["identity_status"] == "corroborated_by_acquisition_time"
    counts = _app(t)
    assert counts["same_acquisition_established"] == 3 and counts["provisional_link"] == 7
    assert sum(a["same_acquisition_supported"] for a in t["comparison_identity_applicability"]) == 3


def test_a_contradicting_time_makes_every_same_acquisition_reading_unsupported():
    t = identity(with_times(standard(), **{S_CSV: "2026-01-15T10:30:00", S_WAVE: "2026-02-02T01:00:00"}))
    counts = _app(t)
    assert counts["identity_conflicting"] == 10 and counts["same_acquisition_established"] == 0   # 3 + 7 linked
    assert not any(a["same_acquisition_supported"] for a in t["comparison_identity_applicability"])


def test_items_from_distinct_candidate_groups_are_distinct_acquisitions():
    d = standard()
    x = deep(d)
    for m in x["deployment_measurements"]:                         # one export states another reference
        if m["source_id"] == S_CSV:
            m["recording_ref"] = "OTHER"
    t = identity(x)
    assert {r["recording_ref_canonical"] for r in groups(t)} >= {"OTHER"}
    assert not any(a["same_acquisition_supported"] and a["applicability"] != "same_document"
                   for a in t["comparison_identity_applicability"])
