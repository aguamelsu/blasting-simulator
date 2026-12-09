"""Tolerances for comparing instrument-reported and waveform-derived values.

Justification (documented, not tuned): every number is a decimal rendering of
an underlying quantity, rounded (or truncated) to its printed precision. The
reported value is printed with d_rep decimals and the waveform samples with
d_wf decimals, so each rendering can differ from the underlying value by up to
one unit in its last printed digit (this covers both rounding and truncation).
The tolerance is therefore the sum of the two last-digit units:

* ppv, vector_sum, peak_pressure:  10**-d_rep + 10**-d_wf
* time_of_peak:                    10**-d_rep + 1/sample_rate
  (waveform times are multiples of the sampling interval)

A difference within the tolerance is 'match_within_precision'; anything larger
is 'mismatch' and is reported, never forced to agree. Metrics that cannot be
computed from raw samples (zero-crossing frequency, acceleration, displacement,
FFT dominant frequency) are not reconciled in this milestone.

Peak times and near-ties
------------------------
The primary result of a waveform analysis is ALWAYS the numerical argmax (first
sample of the maximum); it is stored in deployment_measurements and is never
altered by reconciliation. When several samples lie within one printed-resolution
unit (10**-d_wf) of the maximum, the printed amplitude cannot distinguish them:
the instrument may legitimately report any of them (e.g. two near-tied local
maxima of a vector sum). ``compare_peak_time`` then compares the reported time
with the CLOSEST such candidate and records every candidate and the argmax in the
basis text. Properties and limitations (see docs/RECONCILIATION.md):

* amplitude metrics are never tie-aware: a genuine amplitude disagreement stays a mismatch;
* a reported time that matches no candidate within tolerance is a mismatch;
* a broad plateau yields many candidates and weakens the test; the candidate count is stored;
* the candidate window is defined at the printed resolution of the waveform samples; an
  instrument that computes peaks from higher-resolution internal data may select a sample
  outside this window - such cases are reported as mismatches, not forced.
"""

from __future__ import annotations

EPS = 1e-12
RECONCILABLE = ("ppv", "vector_sum", "peak_pressure", "time_of_peak")


def tolerance(metric: str, d_rep: int, d_wf: int, sample_rate_hz: float | None) -> tuple[float | None, str]:
    if metric == "time_of_peak":
        if not sample_rate_hz:
            return None, "sample rate unknown"
        tol = 10.0 ** -d_rep + 1.0 / sample_rate_hz
        return tol, (f"1e-{d_rep} (last printed digit of reported time) + 1/{sample_rate_hz:g} s "
                     "(sampling interval of the waveform time axis)")
    tol = 10.0 ** -d_rep + 10.0 ** -d_wf
    return tol, f"1e-{d_rep} (last printed digit, reported) + 1e-{d_wf} (last printed digit, waveform samples)"


def compare(reported: float, waveform: float, tol: float) -> tuple[float, str]:
    diff = reported - waveform
    return diff, "match_within_precision" if abs(diff) <= tol + EPS else "mismatch"


def candidate_indices(series_abs, d_wf: int) -> list[int]:
    """Indices of every sample within one printed unit (10**-d_wf) of the maximum, ascending."""
    import numpy as np
    top = float(series_abs.max())
    return [int(j) for j in np.where(series_abs >= top - 10.0 ** -d_wf - 1e-12)[0]]


def compare_peak_time(reported: float, d_rep: int, candidate_times: list[float], argmax_time: float,
                      sample_rate_hz: float | None, d_wf: int) -> dict:
    """Compare a reported peak time with the waveform's peak time (tie-aware, see module docstring).

    Returns waveform_value (time used for the comparison), difference, tolerance, basis, status,
    n_candidates. ``argmax_time`` is reported in the basis but never replaced in the measurements.
    """
    tol, basis = tolerance("time_of_peak", d_rep, d_wf, sample_rate_hz)
    if tol is None:
        return {"waveform_value": None, "difference": None, "tolerance": None, "basis": basis,
                "status": "reported_only", "n_candidates": 0}
    options = sorted(set(candidate_times)) or [argmax_time]
    used = argmax_time
    if len(options) > 1:
        used = min(options, key=lambda t: abs(t - reported))
        basis += (f"; peak position ambiguous at printed resolution: {len(options)} samples within 1e-{d_wf} of the "
                  f"maximum (times {', '.join(f'{t:.5f}' for t in options)} s); closest candidate used, "
                  f"numerical argmax at {argmax_time:.5f} s")
    diff, status = compare(reported, used, tol)
    return {"waveform_value": used, "difference": diff, "tolerance": tol, "basis": basis, "status": status,
            "n_candidates": len(options)}