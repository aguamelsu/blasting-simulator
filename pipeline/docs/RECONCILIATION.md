# Reported vs waveform-derived reconciliation

Instrument-reported values (PDF/CSV header) are compared with values recomputed from the raw samples
(no filtering, resampling or baseline removal). Differences are reported, never forced to agree, and the
numerical argmax of the waveform is stored independently of any reconciliation.

## Tolerance methodology

A printed value has limited resolution, so agreement is judged within the sum of the two resolutions:

* `ppv`, `vector_sum`, `peak_pressure`: tolerance = `10^-d_reported + 10^-d_waveform`, where `d` is the
  number of printed decimals of the report and of the waveform export (the CSV samples).
* `time_of_peak`: tolerance = `10^-d_reported + 1/sample_rate`.
* Amplitude comparisons are **never** tie-aware: a genuine amplitude mismatch is reported even when the
  time of peak is ambiguous.

## Tie-aware peak time

When the waveform has several samples within one printed unit of its maximum (a plateau or near-tied local
maxima, notably in the vector sum), the reported time of peak is compared with the **closest candidate**
(`reconcile.candidate_indices`, `reconcile.compare_peak_time`). The status is `match_within_precision` if
that candidate is within tolerance, and a mismatch (flag `MEASUREMENT_MISMATCH`) if it matches no
candidate. The numerical argmax is still what `deployment_measurements` stores as waveform-derived.

## Limitations

* **Plateau weakening.** On a flat top the candidate set is wide, so a time match is weak evidence.
* **Printed-resolution window.** The candidate window is one printed unit of the waveform export; a
  peak that is distinguishable only at higher internal resolution than the CSV cannot be resolved.
* **Higher-resolution internal peaks.** The instrument may compute peaks from data at a higher
  resolution than the exported samples; small differences at the last printed digit are expected and are
  inside the stated tolerance, larger ones are reported.
* Reconciliation needs a waveform linked to the deployment (`documented_in_file` or
  `corroborated_by_report`); otherwise values are `reported_only`.
* Engineering report transcriptions (blast report, workbook) are **not** reconciled against waveforms in
  this milestone (Milestone 4); inconsistencies are surfaced as targeted flags only.
