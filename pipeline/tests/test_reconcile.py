"""Reconciliation methodology: tolerances, tie-aware peak times, amplitude mismatches (Milestone 2 corrections)."""

import numpy as np
import pytest

from abc_pipeline import reconcile, store
from abc_pipeline.ingest import run_ingest

from conftest import write_file
from synthetic import Recording

RATE = 100.0


# ------------------------------- pure functions ------------------------------------------------------
def test_candidate_window_is_one_printed_unit_of_the_maximum():
    s = np.array([0.0, 0.0950, 0.0960, 0.0958, 0.0959, 0.0940])
    assert reconcile.candidate_indices(s, 4) == [2, 4]               # 0.0959 is within 1e-4 of 0.0960; 0.0958 is not
    assert reconcile.candidate_indices(np.array([0.0, 0.5, 0.2]), 4) == [1]     # unique maximum


def test_unique_maximum_behaves_like_plain_comparison():
    res = reconcile.compare_peak_time(0.285, 3, [0.28564], 0.28564, 2048, 4)
    assert res["status"] == "match_within_precision" and res["n_candidates"] == 1 and "ambiguous" not in res["basis"]
    far = reconcile.compare_peak_time(0.40, 3, [0.28564], 0.28564, 2048, 4)
    assert far["status"] == "mismatch" and far["waveform_value"] == 0.28564


def test_near_tied_maxima_reported_time_matches_a_valid_candidate():
    res = reconcile.compare_peak_time(0.283, 3, [0.28125, 0.28271], 0.28125, 2048, 4)
    assert res["status"] == "match_within_precision" and res["n_candidates"] == 2
    assert res["waveform_value"] == 0.28271                          # closest candidate, not the argmax
    assert "numerical argmax at 0.28125" in res["basis"] and "0.28271" in res["basis"]


def test_reported_time_matching_no_candidate_is_a_mismatch():
    res = reconcile.compare_peak_time(0.350, 3, [0.28125, 0.28271], 0.28125, 2048, 4)
    assert res["status"] == "mismatch"
    assert abs(res["difference"]) > res["tolerance"]


def test_tie_awareness_never_applies_to_amplitudes():
    tol, _ = reconcile.tolerance("vector_sum", 4, 4, None)
    diff, status = reconcile.compare(0.0990, 0.0960, tol)           # genuine amplitude disagreement
    assert status == "mismatch" and diff == pytest.approx(0.003)
    assert reconcile.compare(0.0960, 0.09604, tol)[1] == "match_within_precision"


def test_time_tolerance_includes_one_sample_period():
    tol, basis = reconcile.tolerance("time_of_peak", 3, 4, 2048.0)
    assert tol == pytest.approx(1e-3 + 1 / 2048) and "sampling interval" in basis
    assert reconcile.tolerance("time_of_peak", 3, 4, None)[0] is None       # no rate, no claim


# ------------------------------- end-to-end with a genuine vector-sum near-tie ------------------------------
class TiedRecording(Recording):
    """A recording whose vector sum has two near-tied maxima 30 samples apart."""
    gap: int = 30

    def samples(self):
        a = super().samples()
        mag = np.sqrt((a[:, :3] ** 2).sum(axis=1))
        i = int(mag.argmax())
        j = i + self.gap
        a[j, :3] = a[i, :3]
        a[j, 0] -= np.sign(a[i, 0]) * 0.0001 if a[i, 0] != 0 else 0.0      # lower by < one printed unit
        return a


def _tie_indices(rec):
    a = rec.samples()
    mag = np.sqrt((a[:, :3] ** 2).sum(axis=1))
    return int(mag.argmax()), [int(j) for j in reconcile.candidate_indices(mag, 4)]


def _ingest(cfg, raw, rec, **pdf_kwargs):
    write_file(raw / "EV1" / "report.pdf", rec.pdf(**pdf_kwargs))
    write_file(raw / "EV1" / "wave.csv", rec.csv_stripped())
    run_ingest(cfg)
    rec_rows = {(r["channel_native"], r["metric"]): r for r in store.load_current(cfg.output_dir)["measurement_reconciliation"]}
    meas = {(m["channel_native"], m["metric"]): m for m in store.load_current(cfg.output_dir)["deployment_measurements"]
            if m["origin"] == "waveform_derived"}
    return rec_rows, meas


def test_e2e_tie_reported_time_at_second_candidate_matches_and_argmax_is_preserved(cfg, raw):
    rec = TiedRecording()
    i, cands = _tie_indices(rec)
    assert len(cands) == 2 and cands[0] == i
    t_second = (cands[1] - rec.trigger_idx) / rec.rate
    rows, meas = _ingest(cfg, raw, rec, vector_time=t_second)
    r = rows[("VectorSum", "time_of_peak")]
    assert r["status"] == "match_within_precision" and "ambiguous" in r["tolerance_basis"]
    assert r["waveform_value"] == pytest.approx(t_second)                      # candidate used for the comparison
    m = meas[("VectorSum", "time_of_peak")]                                    # stored argmax unaffected
    assert m["sample_index"] == i and m["value"] == pytest.approx((i - rec.trigger_idx) / rec.rate)
    assert meas[("VectorSum", "vector_sum")]["sample_index"] == i


def test_e2e_tie_reported_time_matching_no_candidate_is_flagged(cfg, raw):
    rec = TiedRecording()
    i, cands = _tie_indices(rec)
    rows, _ = _ingest(cfg, raw, rec, vector_time=(cands[1] - rec.trigger_idx) / rec.rate + 0.5)
    assert rows[("VectorSum", "time_of_peak")]["status"] == "mismatch"
    flags = {(f["code"], f["status"]) for f in store.load_current(cfg.output_dir)["review_flags"]}
    assert ("MEASUREMENT_MISMATCH", "open") in flags


def test_e2e_amplitude_mismatch_is_not_hidden_by_ties(cfg, raw):
    rec = TiedRecording()
    write_file(raw / "EV1" / "full.csv", rec.csv_full())          # names its instrument: no corroboration needed
    write_file(raw / "EV1" / "report.pdf", rec.pdf(ppv_scale=1.10))   # report inflates component PPVs; ties present
    run_ingest(cfg)
    rows = {(r["channel_native"], r["metric"], r["reported_source_id"]): r
            for r in store.load_current(cfg.output_dir)["measurement_reconciliation"]}
    rows = {(c, m): r for (c, m, s), r in rows.items() if r["status"] == "mismatch" or m != "ppv"}
    assert all(rows[(c, "ppv")]["status"] == "mismatch" for c in ("Tran", "Vert", "Long"))
    dep = store.load_current(cfg.output_dir)["deployments"][0]
    assert dep["ppv_validation_status"] == "mismatch"


def test_e2e_unique_maximum_has_no_ambiguity_note(cfg, raw):
    rows, _ = _ingest(cfg, raw, Recording())
    assert all("ambiguous" not in (r["tolerance_basis"] or "") for r in rows.values())
