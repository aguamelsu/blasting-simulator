# Document extractors (Milestone 3)

| doc_type | Extractor | Produces |
|---|---|---|
| `nomis_event_report_pdf` | `nomis_pdf-1` | Deployment `nomis:<serial>`, native channels (Radial/Transverse/Vertical/Air Overpressure), reported PPV, `reported_frequency`, peak time (ms kept, standardised to s), acceleration, displacement, vector sum, AOP as psi `peak_pressure` and dB(L) `peak_sound_level`; calibration date, sample rate, trigger levels, operator; placeholders for Location/GPS/Distance. **No waveform.** |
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

## Full-header Instantel CSV

Both CSV variants are supported. The full-header extractor has been validated **on synthetic data only**;
no real full-header recording has been tested, so it must not be considered validated on real data until
one is.
