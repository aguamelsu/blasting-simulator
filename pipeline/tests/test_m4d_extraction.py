"""M4D end to end: synthetic raw documents -> the real extractors and run_ingest -> load_current -> M4C + identity.

Synthetic documents only (``synthetic.Recording``, invented NOMIS text)."""

from __future__ import annotations

import json

from abc_pipeline import store
from abc_pipeline.ingest import run_ingest
from conftest import make_pdf_bytes, write_file
from m4d_fixtures import children, effective, groups, identity, recs_by
from synthetic import Recording


def ingest(cfg, raw, files: dict[str, bytes | str]):
    for name, data in files.items():
        write_file(raw / name, data)
    run_ingest(cfg)
    return store.load_current(cfg.output_dir)


def nomis(event_no: int, when: str, ppv=("0.011", "0.022", "0.033"), serial="99001") -> bytes:
    return make_pdf_bytes(pages=[["Nomis Seismographs", f"Evento # {event_no}", f"Event Date And Time: {when} (15 seconds)",
                                  f"Serial Number: {serial}", "Samples Per Second: 2048",
                                  "Radial Transverse Vertical Air Overpressure",
                                  f"Peak Particle Velocity: {ppv[0]} in/s {ppv[1]} in/s {ppv[2]} in/s "
                                  "101.1 dB(L) / 0.000555 psi"]])


def maxima(t):
    return [i for i in t["m4c"]["measurement_characteristics"] if i["quantity_id"] == "max_component_ppv"]


def test_report_full_export_and_stripped_copy_are_one_recording(cfg, raw):
    rec = Recording()
    d = ingest(cfg, raw, {"EV1/report.pdf": rec.pdf(), "EV1/full.csv": rec.csv_full(),
                          "EV1/copy/stripped.csv": rec.csv_stripped()})
    t = identity(d)
    [r] = groups(t)
    assert (r["recording_ref_canonical"], r["instrument_id"]) == (rec.stem, f"instantel:{rec.serial}")
    assert r["identity_status"] == "corroborated_by_acquisition_time"       # report and export state one time
    basis = json.loads(r["source_basis_json"])
    assert sorted(basis.values()) == ["content_duplicate_member", "states_reference", "states_reference"]
    assert len(children(t, r["recording_id"])) == 2                          # the report and the full-header export
    assert {lk["recording_id"] for lk in t["links"].values()} == {r["recording_id"]}
    assert len(maxima(t)) >= 2 and {t["rec_of_item"](m["item_id"]) for m in maxima(t)} == {r["recording_id"]}
    assert effective(t)[r["recording_id"]]["effective_status"] == "automatic_single"


def test_report_and_export_without_an_acquisition_time_stay_an_unestablished_candidate_group(cfg, raw):
    rec = Recording()
    d = ingest(cfg, raw, {"EV1/report.pdf": rec.pdf(), "EV1/full.csv": rec.csv_full(drop=("EventTime", "EventDate"))})
    t = identity(d)
    [r] = groups(t)
    assert r["identity_status"] == "unestablished_candidate_group"
    assert sorted(json.loads(r["source_basis_json"]).values()) == ["states_reference", "states_reference"]
    e = effective(t)[r["recording_id"]]
    assert (e["effective_status"], e["status_reason"]) == ("unresolved", "recording_identity_unestablished")
    assert {a["same_acquisition_supported"] for a in t["comparison_identity_applicability"]
            if a["applicability"] != "same_document"} <= {False}


def test_two_reports_with_one_reference_and_one_time_are_corroborated_but_their_values_still_disagree(cfg, raw):
    rec = Recording()
    d = ingest(cfg, raw, {"EV1/a.pdf": rec.pdf(), "EV1/b.pdf": rec.pdf(ppv_scale=1.5)})
    t = identity(d)
    [r] = groups(t)
    assert r["identity_status"] == "corroborated_by_acquisition_time"       # the numbers play no part in identity
    assert any(c["outcome"] == "inconsistent" for c in t["m4c"]["comparisons"])      # M4C reports the discrepancy


def test_stripped_export_matched_only_by_amplitude_is_a_circular_provisional_link(cfg, raw):
    rec = Recording()
    d = ingest(cfg, raw, {"EV1/report.pdf": rec.pdf(), "EV1/stripped.csv": rec.csv_stripped()})
    t = identity(d)
    [w] = d["waveform_registry"]
    lk = t["links"][("waveform", w["waveform_id"])]
    assert w["deployment_link_status"] == "corroborated_by_report"
    assert lk["link_status"] == "waveform_amplitude_match" and lk["link_depends_on_compared_values"]
    derived = [x for x in t["links"].values() if x["link_status"] == "derived_from_linked_waveform"]
    assert derived and all(x["link_depends_on_compared_values"] for x in derived)


def test_stripped_export_alone_has_no_instrument_and_no_recording(cfg, raw):
    d = ingest(cfg, raw, {"EV1/stripped.csv": Recording().csv_stripped()})
    t = identity(d)
    assert t["recordings"] == []
    assert [lk["link_status"] for lk in t["links"].values() if lk["evidence_kind"] == "waveform"] == \
        ["instrument_unidentified"]


def test_one_instrument_two_recordings_in_one_event_are_kept_apart(cfg, raw):
    a = Recording(stem="TEST001_20260101120000")
    b = Recording(stem="TEST001_20260101121500", peaks={"Tran": (80, 0.2101), "Vert": (90, 0.0642), "Long": (70, -0.0583)})
    d = ingest(cfg, raw, {"EV1/a.pdf": a.pdf(), "EV1/b.pdf": b.pdf()})
    t = identity(d)
    assert sorted(r["recording_ref_canonical"] for r in t["recordings"]) == sorted([a.stem, b.stem])
    assert all(e["status_reason"] == "multiple_recordings_of_instrument_in_event"
               for e in t["recording_deployment_effective"])
    assert len({t["rec_of_item"](m["item_id"]) for m in maxima(t)}) == 2            # one maximum per recording


def test_reused_nomis_counter_in_two_events_gives_two_recordings(cfg, raw):
    d = ingest(cfg, raw, {"EV1/n.pdf": nomis(12, "05-mar.-2027 02:41:25 p. m."),
                          "EV2/n.pdf": nomis(12, "09-mar.-2027 10:02:11 a. m.", ppv=("0.014", "0.020", "0.031"))})
    t = identity(d)
    rs = recs_by(t, "event_id")
    assert set(rs) == {"EV1", "EV2"} and rs["EV1"]["recording_id"] != rs["EV2"]["recording_id"]
    assert rs["EV1"]["recording_ref_canonical"] == rs["EV2"]["recording_ref_canonical"]
    assert all(r["identity_status"] == "single_document" for r in t["recordings"])


def test_same_nomis_counter_with_two_acquisition_times_in_one_event_is_a_conflict(cfg, raw):
    d = ingest(cfg, raw, {"EV1/n1.pdf": nomis(12, "05-mar.-2027 02:41:25 p. m."),
                          "EV1/n2.pdf": nomis(12, "07-mar.-2027 09:00:00 a. m.", ppv=("0.044", "0.010", "0.012"))})
    t = identity(d)
    [r] = groups(t)
    assert r["identity_status"] == "conflicting_evidence"
    assert "acquisition_time_conflict" in json.loads(r["identity_conflicts_json"])
    assert effective(t)[r["recording_id"]]["status_reason"] == "recording_identity_conflicting"


def test_identical_samples_under_two_serial_numbers_are_not_one_acquisition(cfg, raw):
    a, b = Recording(serial="TEST001"), Recording(serial="TEST002", stem="TEST002_20260101120000")
    d = ingest(cfg, raw, {"EV1/a.csv": a.csv_full(), "EV1/b.csv": b.csv_full()})
    t = identity(d)
    assert len(t["recordings"]) == 2 and len({r["instrument_id"] for r in t["recordings"]}) == 2
    assert all("waveform_content_shared_with_other_recording" in json.loads(r["identity_conflicts_json"])
               for r in t["recordings"])


def test_identity_is_stable_under_relocation_and_reingestion(cfg, raw):
    rec = Recording()
    d1 = ingest(cfg, raw, {"EV1/report.pdf": rec.pdf(), "EV1/full.csv": rec.csv_full()})
    t1 = identity(d1)
    (raw / "EV1" / "full.csv").rename(raw / "EV1" / "renamed export.csv")
    (raw / "EV1" / "sub").mkdir()
    (raw / "EV1" / "report.pdf").rename(raw / "EV1" / "sub" / "report.pdf")
    run_ingest(cfg)
    t2 = identity(store.load_current(cfg.output_dir))
    for n in ("recordings", "recording_evidence_links", "receiver_deployments", "recording_deployment_effective"):
        assert t2[n] == t1[n]
