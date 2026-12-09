# Milestone 4 proposal (revised after the Milestone 3 review) - NOT STARTED

Awaiting independent review and explicit authorization.

## Scope

1. **Report-vs-instrument-vs-waveform comparison.** Compare transcriptions (blast report, workbook, NOMIS
   report) with instrument values and waveform-derived values, with explicit unit handling and a stated
   tolerance basis per comparison. Disagreements are reported, never silently resolved; instrument-reported
   measurements are never overwritten.
2. **Review-resolution workflow** for flags: a recorded decision (who/when/why/evidence) that can verify or
   reject a value, preserving history; manual resolutions survive re-ingestion.
3. **Quality dimensions as first-class, separately resolvable states** (see `RESEARCH_ELIGIBILITY.md`): event
   association, measurement validity, unit verification, geographic verification, timestamp verification,
   research eligibility. Each is upgraded only by evidence/decision, independently of the others.
   Provisional associations stay ingestible/retrievable/usable for labelled exploratory analysis but are
   excluded by default from validated training sets, supplier benchmarking and formal conclusions.
4. **Timestamp authority.** Resolve the disputed event time by verifying its authoritative source (e.g.
   instrument clock setting, field log); only then may `detonation_time_local` be set for a
   `provisional_disputed` event, and only if a time zone is documented may `event_time_zone`/`event_time_utc`
   be populated.
5. **Cross-document consistency** of geometry and distance (blast area vs instrument location, reported vs
   measured distance).
6. **Deployment identity proposal (design first, no silent conflation).** Distinguish *repeated recordings*
   of one deployment from *distinct deployments* of the same instrument in one event:
   * a recording is identified by the instrument's own `recording_ref`; a deployment additionally by
     documented setup evidence (location/GPS, sensor orientation/setup file, installation time, operator
     note);
   * `DEPLOYMENT_SETUP_CONFLICT` (interim safeguard from M3) is replaced by an explicit, reviewable decision
     `same_deployment` / `distinct_deployments` stored with its evidence; until decided, measurements of
     the recordings stay separate and are never pooled or compared as one;
   * if a schema change proves necessary (e.g. a `recording_id` layer between deployments and measurements, or
     a `deployment_instance` suffix), it is proposed and explained BEFORE implementation; existing
     `deployment_id`s are preserved.

7. **Deployment-level and purpose-specific research eligibility** (design requirement; nothing implemented yet).
   Eligibility is not one event-level flag. It is evaluated per **deployment** (an event can have a verified
   instrument and an unverified one) and per **purpose**, each from explicit, separately stored quality dimensions:

   | Purpose | Minimum evidence (proposed; to be confirmed in review) |
   |---|---|
   | Exploratory waveform analysis | waveform file integrity verified; sampling metadata documented; association may be provisional; results labelled exploratory |
   | Historical PPV analysis | reported PPV with documented unit and instrument; waveform-derived PPV agrees within stated tolerance or the disagreement is recorded; event association at least corroborated; timestamp only needed to the documented date |
   | Geospatial environmental research | geographic verification of blast and instrument positions and of distance (placeholders or unverified distances excluded); documented coordinate reference |
   | Independent supplier benchmarking | independently verified event association, measurement validity and units, verified charge/design identity and distance, deployment identity resolved (no `DEPLOYMENT_SETUP_CONFLICT` open); no data supplied only through the supplier's own transcription |
   | Validated statistical research | every dimension verified by a recorded resolution (authority, evidence, date), authoritative timestamp (and documented time zone if absolute time is used), no open flag affecting the used variables |

   Rules: an eligibility is derived from dimension states plus open flags, never edited directly; each purpose has an
   explicit, versioned rule set; the default for any query not naming a purpose is the most restrictive; a purpose
   can be granted for one deployment and refused for another of the same event; eligibility results carry the reasons
   (which dimension/flag blocks it). Until this exists, the Milestone 3 views (`event_quality`,
   `event_research_eligibility`) remain event-level and conservative (`exploratory_only`).

## Acceptance criteria

* Every comparison states its tolerance basis and unit conversion; no unit is assumed.
* No automatic resolution of a documented conflict; every resolution carries an authority, evidence and date.
* Re-ingestion preserves resolutions; resolved/unresolved states are queryable per dimension.
* Default eligibility filter demonstrably excludes provisional events; exploratory access still works.
* Real-data results shown for the validation event (values kept only in the private fixture); a test for every rule; synthetic tests run without real data.
* No Milestone 5/6/7 work (no historical workbook import, no notebooks, no machine learning).
