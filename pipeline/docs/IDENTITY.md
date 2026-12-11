# Identity rules

## Instruments and deployments

* `instrument_id = <vendor>:<serial>`; `deployment_id = <event_id>__<instrument_id>` (**unchanged** - no
  schema migration, existing ids preserved).
* Several recordings of one instrument in one event are distinguished by `recording_ref` (the instrument's
  own event file name / event number) in `deployment_measurements` and by `waveform_id` in
  `waveform_registry`. They are not silently merged into one measurement.
* `MULTIPLE_RECORDINGS_PER_DEPLOYMENT` (info) is raised when a deployment has several recordings.
  `DEPLOYMENT_SETUP_CONFLICT` (warning) is raised when those recordings state **different** acquisition
  setups (rate, pre-trigger, record time, trigger, calibration, ...): they may be distinct deployments of
  the same instrument. They are neither merged silently nor split without evidence.
* NOMIS and Instantel are different vendors; channels are never assumed equivalent
  (`Radial/Transverse/Vertical` vs `Tran/Vert/Long`); nothing is reconciled across vendors.
* A document that only *mentions* an instrument (the engineering blast report) is linked to a deployment
  only when exactly one deployment of the event has that serial; it never creates a deployment.

## Waveform identity vs recording identity

* The numerical identity of a waveform is a fingerprint of its sample array. Identical numbers do **not**
  imply the same physical recording when instrument serial, channel names/roles/units, sample rate,
  pre-trigger or record time conflict.
* `waveform_id = <event>__<fp16>` when all files with that fingerprint are semantically compatible;
  otherwise one recording per semantic class: `<event>__<fp16>__<semantics hash>`. Classes share one stored
  Parquet file (numerical storage is shared) but have independent associations and semantics, and
  `WAVEFORM_METADATA_CONFLICT` is raised.
* Metadata-free (stripped) copies are never auto-assigned when two or more classes exist.
* Waveforms are never merged across events (`WAVEFORM_CONTENT_SHARED_ACROSS_EVENTS`).

## Physical recording identity (M4D R2, rule set `id2`)

A *physical recording* is an acquisition by one instrument in one event, distinct from its documents, its waveform
content and its values. M4D identifies **candidate groups**: `recording_id = rec_ + sha256("rec1|event|instrument|
canonical reference")[:16]`, where the reference is the one the instrument prints (event file name stem, NOMIS event
number) or, for a waveform file that states none, `wf:<waveform_id>` (never the content). A shared reference is a
grouping key, not proof: a group's `identity_status` is `single_document`, `corroborated_by_acquisition_time`,
`unestablished_candidate_group` (also: no stating document at all, only provisional members) or `conflicting_evidence`. Candidate-group counts are not counts of verified acquisitions; agreeing times corroborate but do not equal independent human verification. Identical samples, identical file hashes, matching counters,
matching values, timestamps alone or the absence of contradicting evidence never establish identity; contradictory
evidence is reported, never merged. Documents of a group with a different basis (content duplicate, amplitude match) are
members, not statements. An explicit `recording_identity` decision (verify = one acquisition, reject = separate
acquisitions) resolves an ambiguous group without touching the evidence. Association with a receiver deployment is a
claim resolved through governance, never an overwritten column, and never rests on an unestablished identity. See
`M4D_STATUS.md`. M4E consumes these tables unchanged (`ELIGIBILITY.md` section 7); eligibility never edits identity.

## Assets

`asset_id` = SHA-256 of the bytes (physical identity); occurrences carry event/source/position. See
`ENGINEERING_ASSETS.md`.
