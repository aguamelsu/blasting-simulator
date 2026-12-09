# Dates, times and time zones

## What is stored (nothing is overwritten)

| Concept | Where | Notes |
|---|---|---|
| **Original** instrument clock reading (naive) | `field_assertions.instrument_event_datetime` | As printed by the instrument report / CSV header (Instantel, NOMIS) |
| **Original** Instantel file-name stamp | `field_assertions.event_file_name_datetime` | `<serial>_<yyyymmddHHMMSS>`; a separate assertion, never merged with the header reading |
| **Transcribed** time (as performed) | `field_assertions.detonation_time` | Typed by a person in the blast report / workbook; may be copied from an instrument report |
| Planned time | `field_assertions.planned_detonation_time` | Never used for the event time |
| Document / report dates | `event_date`, `report_date`, `report_date_unlabeled` | Unlabelled workbook dates are recorded as such |
| Time zone / UTC | `events.event_time_zone`, `events.event_time_utc` | **NULL unless a source documents the zone.** None does for the validation event; none is assigned |

Every assertion keeps its source document and locator. All clock readings are naive local readings.

## Curation rules (`curate.py`, recomputed every run)

* **Calendar date.** `events.event_date` is set when all stated dates (instrument clock dates and document
  dates) agree; `event_date_basis` states how many instrument clocks and documents support it. Disagreement
  leaves it NULL (`EVENT_DATE_CONFLICT`). A disputed *hour* never invalidates a corroborated *date*.
* **Time of the blast.** Agreement between documents is **not** independent corroboration: a report or
  workbook may simply repeat an instrument value. Only **distinct instruments** (each with its own clock)
  count as independent origins; transcribed times are listed in the basis but never counted.
  * `detonation_time_status = corroborated_by_independent_instruments`: >= 2 distinct instruments state the
    same minute and no instrument original states another minute -> `detonation_time_local` is set.
  * `provisional_disputed`: a minute is stated by >= 2 instruments, but some instrument original (e.g. an
    Instantel file-name stamp) states a different minute -> `detonation_time_local` stays NULL; the candidate
    and the dissent are in `detonation_time_basis`; `EVENT_TIME_UNRESOLVED` (warning).
  * `provisional_uncorroborated`: no minute is supported by two distinct instruments -> NULL.
  * The time becomes authoritative only when its authoritative source is verified - a Milestone 4 task
    (review resolution). Until then the disputed time is provisional.
* `INSTRUMENT_TIMESTAMP_CONFLICT` (header vs file-name stamp inside one instrument document) stays open and
  unresolved; its message appends the event-level assessment.

## Worked example: the validation event (values deliberately omitted from the repository)

The real validation event is a case where two distinct instruments state the same minute (the candidate time), an
Instantel file-name stamp differs from that minute (by one hour), and the blast report and workbook transcribe the
candidate time (listed but not counted). The result is a corroborated calendar date, `detonation_time_local = NULL` and
`detonation_time_status = provisional_disputed`. No time zone is documented, so the one-hour difference might be a
clock/time-zone offset - unverified. The actual values are kept only in the git-ignored private test fixture
(`tests/private/real_expectations.json`); synthetic tests cover every rule with invented values.
## Limitations of grouping timestamps by minute

* Readings are compared at `HH:MM` resolution. Two readings seconds apart can fall in different groups
  (14:41:59 vs 14:42:01) and then fail to corroborate; two readings 59 s apart can fall in the same group.
  This is covered by a test; such cases come out as `provisional_uncorroborated`, never as a merged time.
* The instrument clocks are assumed unsynchronised; two instruments agreeing to the minute does not prove
  both were correct (they could have been set from the same wrong source).
* Seconds, clock drift, time zones and daylight-saving offsets are not modelled.
* A reading's role (trigger time vs detonation time) is not distinguished: an instrument trigger time can
  differ from the detonation time by the propagation delay.

## Association corroboration

`source_event_associations.corroboration_status`: `not_assessed` without date/time/identifier evidence;
`corroborated` when the document names the event id, or its date (and time vs the candidate time) agree (for
an instrument report the serial must additionally be named by another document); `uncorroborated`
(provisional) otherwise - e.g. the NOMIS report, whose serial is named nowhere else and which has no
GPS/distance data; `conflicting` when its date differs.
