# Document extractors (Milestone 3)

| doc_type | Extractor | Produces |
|---|---|---|
| `nomis_event_report_pdf` | `nomis_pdf-2` | Deployment `nomis:<serial>`, native channels (Radial/Transverse/Vertical/Air Overpressure), reported PPV, `reported_frequency`, peak time (ms kept, standardised to s), acceleration, displacement, vector sum, AOP as psi `peak_pressure` and dB(L) `peak_sound_level`; calibration date, sample rate, trigger levels, operator; placeholders for Location/GPS/Distance. **No waveform.** |
| `blast_report_pdf` | `blast_report_pdf-1` | Event-level and instrument-transcription assertions (executor, zone, phase, holes, as-performed time, weather, reading, frequency, distance, overpressure, calibration, location). Serial/model as an instrument *mention*. |
| `spreadsheet_xlsx` | `xlsx_report-1` | Labelled cell values from **all** worksheets (bank, phase, supervisor, zone, drilling geometry, density, volume, F/C, initiation, planned vs performed time, seismograph reading/location, sound level), `office.*` metadata, every embedded image. Explosive-material table not extracted. |
| `word_docx` | `docx_report-1` | Date, material, polygon vertices (-> `event_geometry` when a single source lists them), blank fields as placeholders, every embedded image (body/header/footer). |
| `native_engineering_file` | `native_asset-1` | DWG/DXF/KML/KMZ/SHP preserved as assets, not interpreted. |
| `instantel_event_report_pdf` | `instantel_pdf-2` | As before plus placeholders (blank GPS, zero distance, all-zero source location). |

Nothing is hardcoded for a specific event: labels are matched by vocabulary; unmatched content is ignored,
not guessed. A document that cannot be parsed is registered with its checksum, left unchanged, and appears
in `ingestion_failures` (`parse` stage) for review.

## Event curation (`curate.py`)

An `events` column is set only when **every** source stating the field agrees (accent/case-insensitive
text, numbers within 1e-9, unit-checked). Disagreement leaves the column NULL and raises
`EVENT_FIELD_CONFLICT` listing each source's value (e.g. `zone`: "ZONE-A WIDE" vs "ZONE-A").
Precedence for the displayed text of agreeing values: blast report > workbook > Word. `blast_type` /
`blast_purpose` are never curated. Instrument measurements are never overwritten by report values.

## Targeted flags

| Flag | Meaning |
|---|---|
| `REPORT_COMPONENT_LABEL_MISMATCH` | A report gives a value labelled with a component whose instrument value differs, while another instrument component matches (e.g. workbook "0.081 in/s (LONG)" vs Long 0.0583 and Tran 0.0701). Not corrected. |
| `ENGINEERING_MIC_FREQUENCY_DISCREPANCY` | Report overpressure frequency matches none of the instrument-reported acoustic frequencies. That it is a sensor-check frequency is **unverified** (the sensor-check chart text is not reliably parseable). |
| `REPORTED_DISTANCE_UNVERIFIED` | A report states a seismograph distance that no instrument/GPS field supports; kept as an assertion only. |
| `INSTRUMENT_DISTANCE_UNVERIFIED` | The instrument document's distance looks unset (0.0). |
| `INSTRUMENT_TIMESTAMP_CONFLICT` | See `TIME.md`. |
| `GEOGRAPHIC_INFO_MISSING_OR_PLACEHOLDER` | Placeholder/missing location, GPS or distance fields in a document. |
| `DOCUMENT_FIELD_BLANK` | Labelled non-geographic fields left blank. |
| `EVENT_FIELD_CONFLICT`, `EVENT_DATE_CONFLICT`, `EVENT_TIME_UNRESOLVED`, `EVENT_GEOMETRY_AMBIGUOUS` | Source disagreement left unresolved. |

## Component schemes and positional channel assignment (M5)

Four terms, used the same way by both extractors:

* **expected** components come from the document's documented header or layout (`acquisition.component_scheme`);
* **reported** fields are the ones present in the document; an expected component with no field is `not_reported.*`
  (Instantel CSV) or a printed `N/A` (`not_available.*`, NOMIS);
* **observed** components are the ones with a readable numerical value (`acquisition.components_observed`);
* a field that is present but cannot be read is `unreadable.*`. It is reported, not observed.

* **NOMIS (`nomis_pdf-2`)**: the geophone components expected are the channel names printed before `Air Overpressure`. Values
  are assigned to channels by their position in the row, and a printed `N/A` (or an unreadable value) keeps its position -
  a later value is never shifted onto an earlier channel. Missing and unreadable values are preserved as
  `not_available.<metric>.<channel>` / `unreadable.<metric>.<channel>` assertions (original text kept, no value invented) with a
  warning. A row with fewer values than positions and no marker is not assigned at all (`unassigned_row.<metric>`), because
  it cannot be known which value is missing.
* **Instantel full-header CSV (`instantel_csv_full_header-2`)**: the expected scheme is the header `Channel` entries (checked
  against the sample columns; a disagreement leaves the scheme unestablished with a warning); a component whose `<c>PPV` key is
  absent is recorded as `not_reported.ppv.<c>`, an unreadable value as `unreadable.ppv.<c>`.
* **Instantel PDF (`instantel_pdf-2`)**: unchanged; the scheme was already the printed header, and a short row is not shifted.

Comparison (cm3), identity (id2) and eligibility (er1) are unchanged and read the corrected evidence: an incomplete
component set never yields a maximum and blocks the eligibility that needs a complete set. Reprocessing of earlier
extractions is controlled by `docs/INGESTION.md`.

## Historical vibration register (M6, `register_xlsx-2`)

A workbook with a worksheet headed by bank, date and vibration columns is `historical_register_xlsx`, whatever its name.
It is read cell by cell from the register directory:

* unit: only the one stated in the value's own column header; a header without one leaves the unit unconfirmed;
* quantity: never more specific than the header ("VIBRACION" or "PPV" is a vibration velocity of undocumented
  definition; maximum component and vector sum only when the header says so);
* cell status: numeric, zero placeholder, negative, qualified (`>100`), marker, malformed, formula error, formula
  without cached value, missing. Only numeric cells become measurement assertions; all are preserved as written;
* formulas keep the expression and the cached value and are never recalculated;
* worksheets: `record_sheet`, `derived_compilation` or `not_a_record_sheet`; rows below a header are records or
  exclusions with a reason (`summary_row`, `formula_residue`, `no_observation_content`);
* a compilation (mostly rows of at least two other sheets): a row that a year sheet carries completely is counted as
  redundant; any other row is kept whole as `register.unresolved_compilation_row`, without unit or numeric value;
* repeated columns of one type are all kept; repeated measured columns give `register.unresolved_*_column` assertions
  and no vibration value; unrecognised headers are reported;
* malformed dates are preserved, not repaired; a date outside the year in the sheet name is flagged;
* every numeric cell of a prediction column yields `predictions` (provider only when the header names one), never
  measurements.

A register row is a documentary transcription: no event, deployment, recording, instrument or pairing is created from it.
A register found in an event folder is flagged `HISTORICAL_REGISTER_IN_EVENT_FOLDER` and no value of it is attributed
to that event (in production ingestion it is classified as a register and not derived).

## Full-header Instantel CSV

Both CSV variants are supported. The full-header extractor has been validated **on synthetic data only**;
no real full-header recording has been tested, so it must not be considered validated on real data until
one is.
