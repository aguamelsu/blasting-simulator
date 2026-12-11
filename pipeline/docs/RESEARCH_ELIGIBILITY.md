# Research eligibility and quality dimensions

> **M4E approved at the development stage (rule set `er1`, development-only):** the requirement below is realised by purpose-specific, versioned
> eligibility rules (`er1`) described in `ELIGIBILITY.md`; this file keeps the original requirement.

## Requirement (recorded for Milestone 4)

* A **provisional** event association must **not** prevent ingestion, document retrieval, or explicitly
  labelled exploratory analysis.
* Provisional associations must be **excluded by default** from validated statistical training datasets,
  supplier benchmarking and formal scientific conclusions.
* Separate quality dimensions are kept (never collapsed into one score):
  event association, measurement validity, unit verification, geographic verification, timestamp
  verification, research eligibility.

## Current (Milestone 3) implementation - deliberately minimal

No new stored table and no review workflow. Two DuckDB views over existing tables (`abc_pipeline/query.py`):

* `event_quality`: `event_association` (`corroborated` / `provisional` / `conflicting` / `no_sources`, from
  `source_event_associations`), `measurement_validity` (`verified_against_waveform` / `partially_verified` /
  `mismatch` / `unverified`, from `deployments.ppv_validation_status`), `unit_verification` (always
  `not_assessed`: units are as documented by the source, verification is Milestone 4), `geographic_verification`
  (`unverified` while a geographic placeholder/unverified-distance flag is open), `timestamp_verification`
  (`corroborated_not_authoritative` / `provisional` / `not_documented`, from `events.detonation_time_status`).
* `event_research_eligibility`: `research_eligibility` is `exploratory_only` unless every dimension is
  `verified` (impossible before Milestone 4). It is a **default filter**, not a verdict.

```sql
-- validated analyses use this by default
SELECT e.* FROM events e JOIN event_research_eligibility q USING (event_id)
WHERE q.research_eligibility = 'eligible_for_validated_use';
-- explicitly labelled exploratory analysis may use everything
SELECT * FROM event_research_eligibility;
```

The views are derived on read, so they never go stale and cannot be edited into a false state.
Upgrading a dimension (e.g. verifying the time source) requires the Milestone 4 resolution workflow.
