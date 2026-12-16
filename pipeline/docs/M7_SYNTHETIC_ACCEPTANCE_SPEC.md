# M7 synthetic acceptance specification

For the independent reviewer who writes the ten fictional-event packages and the expected-results manifest. It states the
document contracts the pipeline reads, how to set up an isolated environment, and how results are compared.

**Status: the ten-package acceptance exercise has not been run.** Nothing in this repository claims it has.

Every block marked `example:` is executed by `tests/test_m7_acceptance.py` against the current parsers.

Rules for the corpus: invented identifiers, sites, people and numbers only; no real document, excerpt or measurement;
engineering images and project files are inert placeholders; no explosive design, firing sequence, drilling plan or
blasting instruction.

## 1. Isolated environment

Create one new directory for the exercise, outside the repository and outside every real data folder:

```
ACCEPT/
  SYNTHETIC_DATA.txt      any text; marks the whole directory as fictional
  raw/                    one folder per event (the folder name is the event id)
    SYNTHETIC_DATA.txt    repeat the marker here and in registers/
  registers/              multi-event sources: historical registers, supplier documents, transcriptions
  dev/                    development database (created by ingest; holds waveforms, assets, extraction cache)
  governance/             synthetic ledger:  governance/decisions, governance/governance
  exports/  reports/  backup/  rehearsal/
```

Synthetic material cannot reach production through this software: production ingestion never reads `register_dir`;
a `production` governed database refuses a source directory holding `SYNTHETIC_DATA.txt`, source paths containing
`synthetic`, and any governance state with a person flagged `synthetic`; a migration to kind `production` needs an
explicit confirmation text, refuses the same things and also refuses when its source database, raw or register
directory holds `SYNTHETIC_DATA.txt`. Validated datasets label synthetic identities and synthetic source paths as
non-operational. These are safeguards against accidents, not against someone who
removes the markers deliberately: keep the exercise on separate paths.

Configuration file (`ACCEPT/acceptance.toml`):

```toml
raw_dir = "raw"
register_dir = "registers"
output_dir = "unused_production_output"
dev_dir = "dev"
decisions_dir = "governance/decisions"
governance_dir = "governance/governance"
settle_seconds = 0.0
```

Relative paths are resolved against the folder of the configuration file.

## 2. Commands

From `pipeline/`, with the project environment (`requirements.txt`):

```
python -m abc_pipeline ingest  --config ACCEPT/acceptance.toml                 # add --dry-run to preview
python -m abc_pipeline verify  --config ACCEPT/acceptance.toml
python -m abc_pipeline status  --config ACCEPT/acceptance.toml
python -m abc_pipeline assess  --config ACCEPT/acceptance.toml --out ACCEPT/reports
python -m abc_pipeline accept  --config ACCEPT/acceptance.toml --manifest ACCEPT/manifest.json
```

`accept` prints `passed`, `failed` and every failure, and exits 0 only when nothing failed (3 otherwise, 2 for a
malformed manifest). Running `ingest` again after adding or changing files is the incremental test.

## 3. Document contracts

Files are recognised by content, never by name. A file that matches no contract is registered and not read
(`registered_only`); a recognised file that cannot be read is a recorded ingestion failure. PDFs need a text layer
containing the lines shown (any generator); there is no OCR.

### 3.1 Event folders

`raw/<EVENT_ID>/...` with any sub-folders. All files under the folder are associated with that event **by the folder
assignment only**, which is not a corroborated association. Ignored: hidden and temporary files. Deferred: zero bytes,
recently modified files, cloud placeholders. With `require_ready_marker = true` a folder is read only once it holds
`READY.txt`. Production ingestion reads events only; `dev` ingestion also reads `registers/`.

### 3.2 Instantel-compatible event report (PDF)

Recognised when page 1 holds `Waveform Trigger Source`, `Minimate` and `Serial Number`. Instrument identity is
`instantel:<serial>`; the recording reference is the stem of `Event File Name`; a trailing 14-digit group in it is read as
a file-name timestamp. A missing row is a warning, never a guess; a report without any peak particle velocity fails.

<!-- example: instantel_report_page_1 -->
```text
Event Report
Waveform Trigger Source Long at January 5, 2027 14:41:03 Serial Number SY90001
Trigger Level(s) Geo 0.0100 in/s Model Number Minimate Pro 4 10.75
Pre-Trigger/Record Time 0.25 sec/0.25 sec (Fixed) Unit Calibration October 7, 2026 by Instantel
Sample Rate 16 sps Geophone Calibration SE1, October 7, 2026 by Instantel
Operator Op Event File Name FICT_20270105144103.IDFW
ISEE Triaxial Geophone Tran Vert Long USBM RI8507 And OSMRE
Peak Particle Velocity 0.1200 in/s 0.3400 in/s 0.2100 in/s Velocity versus Frequency (Zero Crossing)
Zero Crossing Frequency 7.1 Hz 7.8 Hz 16.3 Hz
Time (Relative to Trigger) 0.010 sec 0.020 sec 0.030 sec
Peak Acceleration 0.016 g 0.016 g 0.026 g
Peak Displacement 0.002 in 0.002 in 0.002 in
Peak Vector Sum 0.3900 in/s at 0.020 sec
ISEE Linear Microphone
Peak Sound Pressure Level 0.000500 psi
Time (Relative to Trigger) 0.040 sec
Zero Crossing Frequency 4.9 Hz
```

Also read when present: `Location:`, `Client:`, `Distance <n> f`, `User Name:`, `General:`, `Source Location`,
`GPS Location`, and a second page with `<Channel> - Dominant Frequency <n> Hz, Amplitude <n> in/s|psi`.

A maximum component PPV is **derived** from a complete Tran/Vert/Long set of one recording; a report that prints only
some components yields no maximum. A negative or non-finite component leaves no usable maximum. (R4) The components are
documented either by the Sensor Check rows or, when the report has none, by the printed `ISEE Triaxial Geophone` header
(distinct names from `Tran/Vert/Long/Transverse/Vertical/Longitudinal/Radial`; a header that contradicts the Sensor Check
names, or appears twice, documents nothing). Sensor Check results stay separate quality information. A peak vector sum
never stands in for the maximum component.

Printed repetition (R4 addendum): identical repetitions of the geophone header or of a row count once and every occurrence
is kept (locator `#2` ...); a header or PPV row that repeats with different content documents nothing: every occurrence is
preserved verbatim, the diagnostic is `GEOPHONE_HEADER_CONFLICTING` / `PPV_ROW_CONFLICTING` and no component is derived.
A PPV row with more values than printed channels is ambiguous when an extra value carries a velocity unit
(`PPV_ROW_EXTRA_VALUES`: preserved verbatim, no measurement); other extra text is preserved (`PPV_ROW_EXTRA_TOKENS`) and the
printed chart title is not measurement evidence. The Sensor Check row is positional: `Sensor Check N/A Failed Passed` is
Tran=N/A, Vert=Failed, Long=Passed; a row that is not exactly one of Passed/Failed/N/A per channel is kept verbatim
(`SENSOR_CHECK_ROW_MALFORMED`) and maps nothing; the same holds for the Frequency and Overswing rows. **Status marks (M7 D-1):**
the genuine Instantel report prints `Sensor Check <check mark> Passed <check mark> Passed <check mark> Passed`. A mark from the
closed list (check marks U+2714 U+2713 U+2705 U+2611; cross marks U+2718 U+2717 U+2715 U+2716 U+274C) directly before a status
word, attached or separated by white space, is formatting; it must agree with the word (check mark with `Passed`, cross with
`Failed`, nothing with `N/A`), otherwise the row is kept verbatim and maps nothing (`SENSOR_CHECK_MARKER_CONTRADICTORY`).
The printed row is kept as `decorated_row.sensor_check`. Any other symbol, a mark without a word, two marks before one word, a
trailing mark, or a missing or additional status is `SENSOR_CHECK_ROW_MALFORMED`. Frequency and Overswing rows are **not**
normalised: the genuine report prints no marks there. A corpus must include this layout (acceptance coverage limitation found
in the production-backup rehearsal: the original ten-event corpus printed no marks). A unit that is
recognised but not a velocity (for example `psi`) is `PPV_UNIT_DIMENSION_MISMATCH`: the text is preserved and no velocity is
created.

A PPV row with a missing or unrecognised unit is **partial**: the numbers are kept as raw assertions
(`reported_unverified.ppv.<channel>`, unit empty) with diagnostics `PPV_UNIT_MISSING` / `PPV_UNIT_UNRECOGNISED` /
`PPV_ROW_INCOMPLETE`, event flag `PARTIAL_EXTRACTION`; no measurement and no PPV is qualified from it. A report with a
header but no PPV row at all is unreadable (`PDF_NO_PPV`).

### 3.3 Waveform CSV

Two formats. UTF-8. Every sample row has exactly as many fields as the column row.

**Full header** (first row `"EventType","Full Waveform"`): `"key","value"` rows, then the column row, then samples.
`SerialNumber` is required. When `SampleRate`, `Pre-triggerLength` and `RecordTime` are all present, fewer rows than
`rate x (pre + record)` is a truncated file (refused and retried).

<!-- example: full_csv -->
```csv
"EventType","Full Waveform"
"SerialNumber","SY90001"
"Version","Minimate Pro 4 10.75"
"FileName","FICT_20270105144103.IDFW"
"EventDate","2027-01-05"
"EventTime","14:41:03"
"SampleRate","16 sps"
"Pre-triggerLength","0.25 sec"
"RecordTime","0.25 sec"
"Units","in/s"
"TranPPV","0.1200 in/s"
"VertPPV","0.3400 in/s"
"LongPPV","0.2100 in/s"
"PeakVectorSum","0.3900 in/s"
"MicPSPL","0.000500 psi"
"Tran","Vert","Long","MicL"
0.000,0.000,0.000,0.000000
0.120,0.000,0.000,0.000000
0.000,-0.340,0.000,0.000000
0.000,0.000,0.210,0.000500
-0.050,0.050,-0.050,-0.000100
0.000,0.000,0.000,0.000000
0.000,0.000,0.000,0.000000
0.000,0.000,0.000,0.000000
```

**Stripped** (column names from `Tran`, `Vert`, `Long`, `Mic`/`MicL` only, then numbers). It carries no identity, time or
unit; they can only come from a corroborated report of the same event.

<!-- example: stripped_csv -->
```csv
Tran,Vert,Long,MicL
0.000,0.000,0.000,0.000000
0.120,0.000,0.000,0.000000
0.000,-0.340,0.000,0.000000
0.000,0.000,0.210,0.000500
```

Negative samples are valid signed data.

The *physical amplitude* profile needs a documented definition for every channel (`Tran`, `Vert`, `Long`: ground
velocity; `Mic`/`MicL`: air pressure; each named once) and a unit of that quantity for every channel. A unit of
another quantity (for example `psi` on `Tran`) keeps the amplitudes unresolved; the signal itself stays usable for
the content and sampling profiles. A sampling rate must be a finite positive number.

### 3.4 NOMIS-compatible report (PDF)

Recognised by `Nomis Seismographs` on page 1. `Serial Number` is required; the line above `Peak Particle Velocity:` names
the channels and, for a microphone, ends with `Air Overpressure`. `N/A` is kept as not available; a row with fewer values
than geophone positions is not assigned to any channel. Dates use Spanish month abbreviations, day first.

<!-- example: nomis_report_page_1 -->
```text
Nomis Seismographs
Evento # 12
Event Date And Time: 05-ene.-2027 02:41:25 p. m. (15 seconds)
Serial Number: 99001
Samples Per Second: 2048
Radial Transverse Vertical Air Overpressure
Peak Particle Velocity: 0.011 in/s 0.022 in/s 0.033 in/s 101.1 dB(L) / 0.000555 psi
```

NOMIS channel names are never assumed equivalent to Instantel channel names. (R4) A report without an `Evento #` /
recording reference yields a REPORT-LOCAL maximum when its component set is complete, labelled, unit-compatible, finite and
non-negative: no recording group, no acquisition key, no merge with any other document and never promoted to an
event-receiver observation (`primary_event_receiver_ppv` of such a deployment stays ineligible: `no_recording_for_deployment`).

### 3.5 Engineering blast report (PDF, Spanish)

Recognised by `REPORTE DE VOLADURA`. Values are **transcriptions** (documentary assertions), never instrument
measurements. A serial number is a mention that links to a deployment only when exactly one deployment of the event has
that serial.

<!-- example: blast_report_page_1 -->
```text
REPORTE DE VOLADURA
5/01/2027
Zona: Sector Ficticio
Fase: 1
Modelo Minimate Pro 4
Numero de Serie SY90001
Vibracion del sismografo 0.34 in/s
Frecuencia de sismografo 7.8 Hz
Distancia del sismografo 250 m
Sobrepresion del aire 0.0005 psi
Hora Detonacion 14:41
Operador Persona Ficticia
Elaboro: Persona Ficticia
```

Labels read: `Ejecutor`, `Zona`, `Fase`, `Modelo`, `Numero de Serie`, `Ubicación del sismógrafo` (decimal degrees),
`Vibración del sismógrafo`, `Sample Rate`, `Frecuencia de sismógrafo`, `Operador`, `Distancia del sismógrafo`,
`Calibración`, `Sobrepresión del aire`, `Barrenos`, `Hora Detonación`, `Sistema Iniciación`, weather labels,
`Observaciones:`, `Elaboró:`. Labels are accepted with or without accents.

### 3.6 Word event document (.docx)

Body paragraphs and table cells with `Label: value`. Labels: `Fecha`, `Tipo de material a extraer`,
`Metros cubicos del area de voladura`, `Metros cuadrados del area a estabilizar`, `Coordenadas` (`lat°, lon°`
pairs after the label, on the same line or on further lines of the **same** paragraph or cell, are polygon vertices),
`Coordenada de barreno para muestra`. A blank label is a placeholder. Every embedded
image (body, header, footer) is preserved byte for byte as an engineering asset. The document needs at least one
recognised field or one image.

<!-- example: docx_paragraphs -->
```json
["FORMATO DE EVENTO FICTICIO", "Fecha: 05/01/2027", "Tipo de material a extraer: material inerte ficticio",
 "Coordenadas: 10.000000°, -70.000000°"]
```

### 3.7 Excel event workbook (.xlsx)

A workbook **without** a register table. Every sheet is read; a value is in the same cell (`Label: value`) or in the next
cell to the right (times: below). Labels include `Fecha`, `Banco`, `Fase`, `Zona`, `Supervisor`, `Barrenos`, `Bordo`,
`Espaciamiento`, `Prof. promedio`, `Taco`, `Lectura sismografo` (`0.34 in/s 7.8 Hz (Vert)`), `Ubicacion sismografo`,
`Produccion (m3)`, `Hora detonacion`, `dB`. Explosive quantity tables are not extracted. Embedded images and shapes are
preserved with their sheet and cell anchor.

<!-- example: xlsx_cells -->
```json
{"sheet": "Evento", "cells": {"A1": "Fecha:", "B1": "05/01/2027", "A2": "Banco", "B2": "FICT-1",
 "A3": "Lectura sismografo", "B3": "0.34 in/s 7.8 Hz (Vert)"}}
```

### 3.8 Engineering assets and native files

DWG (`AC10..`), DXF, KML, KMZ and Shapefile are preserved as original assets and never interpreted. Use inert
placeholders (for example a DXF holding only the section header).

<!-- example: dxf_placeholder -->
```text
0
SECTION
2
ENTITIES
0
ENDSEC
0
EOF
```

### 3.9 Historical vibration register (.xlsx, in `registers/`)

Recognised by a worksheet whose header row (within the first 20 rows) has bank, date and vibration columns: `BANCO`,
`FECHA`, a header starting `VIBRACION` or containing `PPV`/`PVS`. Other columns: `TIPO`, `HORARIO`, `BARRENOS`,
`BORDO(m)`, `ESPACIAMIENTO(m)`, `DESPLAZAMIENTO`, `M3`, `FRECUENCIA (Hz)`, `EJE`, `dB`, `SD`, and a prediction column
(header containing `DYNO` or `PRED`). Rules:

* a unit is the one in the header of its own column, for example `(IN/S)`; without it the unit is not established;
* `max ... component` in the header defines maximum component PPV; `PVS`/`vector` defines vector sum; anything else is a
  vibration velocity of undocumented definition;
* `0` is a placeholder, `-` a marker, `>100` a qualified value, negative and text entries are kept as written; dates are
  day first; a sheet that pastes other sheets together yields no records;
* a register row is a documentary transcription: no event, instrument or receiver.

<!-- example: register_rows -->
```json
{"sheet": "VC2027",
 "header": ["TIPO", "BANCO", "FECHA", "HORARIO DET", "BARRENOS", "PPV MAX COMPONENTE (IN/S)", "VIBRACION DYNO (PRED)"],
 "rows": [["S", "FICT-A", "05/01/2027", "14:41", 10, 0.34, 0.30],
          ["S", "FICT-B", "06/01/2027", "15:00", 12, 0, null],
          ["S", "FICT-C", "07/01/2027", "15:00", 12, "-", null]]}
```

The header is row 3 and data start at row 4 in the usual synthetic layout; any row up to 20 works.

### 3.10 Transcription of supplier predictions printed as images (`registers/`, JSON)

A person transcribes; the file names the source document by SHA-256 (the document must itself be a registered source),
and every value by page and image. `value` is the text as printed. The file cannot declare itself verified, name a
vocabulary quantity, an event or a pairing: every transcribed prediction stays `unverified`, `not_documented`
independence and unpaired.

<!-- example: transcription -->
```json
{"abc_prediction_transcription": 1,
 "document_sha256": "0000000000000000000000000000000000000000000000000000000000000000",
 "provider_label": "FICT-SUPPLIER", "transcribed_by": "fictional.person", "transcribed_on": "2027-01-10",
 "values": [{"page": 2, "image": "table picture 1", "value": "0.42", "unit": "in/s", "quantity_label": "PPV",
             "component_label": "Vert", "location_label": "temporary station A", "note": null}]}
```

The supplier document itself may be any PDF; images are not read.

## 4. Associations and what stays unresolved

* Event association: by folder only until corroborated by content or a human decision.
* Deployment: `<event_id>__<vendor>:<serial>`; one receiver per instrument and event.
* Recording: grouped by instrument and recording reference; identity is established by agreeing acquisition metadata
  (and waveform agreement) or a human decision. See `IDENTITY.md`.
* Several recordings of one deployment, several distinct values, direct against derived disagreement, several distance
  definitions, differing document versions: **nothing is selected**; the target is unresolved.
* Without verified units, physical validity and associations, `primary_event_receiver_ppv` stays unresolved. See
  `ELIGIBILITY.md` and `RESEARCH_ELIGIBILITY.md`.
* (R4) A waveform CSV that carries no metadata (stripped) takes its instrument, rate and units from the report through an
  amplitude match. That association is circular: under `er5` its `waveform_sampled` and `waveform_physical` results are
  **unresolved** (`waveform_association_not_established`) until an authorised verification of dimension
  `deployment_identity` on the waveform exists. A waveform with its own header is unaffected.
* (R4) Historical workbooks: sheets without a record table keep every cell (`register.sheet_cell`), the formula text, whether
  a cached value exists, header and unit context, and a documentary relationship only for a formula that is exactly one
  direct single-cell reference. Formulas are never evaluated; nothing is associated by position or numerical agreement; such
  cells add no physical observation.

## 5. Synthetic governance

The ledger is set up through the Python API (the command line only reads it). Every person must be `synthetic: true`;
those records can never enter a production database.

<!-- example: governance_setup -->
```python
import datetime as dt
from pathlib import Path

from abc_pipeline.governance import NEW_SYSTEM_CONFIRMATION, GovernanceStore

ROOT = Path(ACCEPT) / "governance"
store = GovernanceStore(ROOT / "decisions", ROOT / "governance")
since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
evidence = [{"evidence_type": "appointment_record", "source_id": None, "locator": None,
             "external_reference": "SYNTHETIC-REF", "description": "fictional appointment"}]
policy = """policy_format = 1
policy_id = "synthetic-acceptance-1"
fingerprint_version = "fp4"
lifecycle_version = "lc1"
authority_matrix_version = "am1"
description = "SYNTHETIC policy for the acceptance exercise"
"""
store.initialize(
    bootstrap={"person": {"person_id": "fictional.owner", "display_name": "Fictional Owner",
                          "organisation": "FICTIONAL ORG", "contact_ref": None, "synthetic": True},
               "roles": ["research_administrator"], "scope": {"dimensions": ["*"], "events": None},
               "valid_from_utc": since, "valid_to_utc": None, "external_approval_ref": "SYNTHETIC-0001",
               "grant_evidence": evidence, "reasoning": "fictional bootstrap"},
    policy_text=policy, adoption_reasoning="fictional initial policy", confirm=NEW_SYSTEM_CONFIRMATION)
store.append_registry("register_person", {
    "person": {"person_id": "fictional.engineer", "display_name": "Fictional Engineer",
               "organisation": "FICTIONAL ORG", "contact_ref": None, "synthetic": True},
    "registered_by": "fictional.owner", "reasoning": "fictional registration"})
store.append_registry("grant", {
    "person_id": "fictional.engineer", "roles": ["engineering_authority"],
    "scope": {"dimensions": ["*"], "events": None}, "valid_from_utc": since, "valid_to_utc": None,
    "granted_by": "fictional.owner", "external_approval_ref": "SYNTHETIC-0002", "grant_evidence": evidence,
    "reasoning": "fictional grant"})
```

Verification decisions are appended with `store.append_decision(body, context=EvidenceContext(tables))`;
`tests/m4e_fixtures.py` (`body`, `put`) and `tests/test_m6_eligibility.py` (`verify`) are working examples, and
`GOVERNANCE.md` defines the record fields. Validated research access additionally needs the analysis specification
approved in the adopted policy (see `M7_GOVERNANCE_GUIDE.md`, section on approval):

<!-- example: approve_analysis -->
```python
from abc_pipeline import research
from abc_pipeline.eligibility import rules

spec = research.SPECS["primary_ppv"]
store.adopt_policy(
    policy.replace("synthetic-acceptance-1", "synthetic-acceptance-2")
    + f'\n[[approved_analyses]]\nname = "{spec.name}"\nspec_sha256 = "{spec.sha256}"\n'
      f'rules_sha256 = "{rules.rules_sha256(spec.rule_set)}"\napproved_by = "fictional.engineer"\n'
      'approval_ref = "SYNTHETIC-APPROVAL"\n',
    adopted_by="fictional.owner", reasoning="fictional approval")
```

A snapshot records the governance state it was published with: **run `ingest` again after governance changes**.

## 6. Validated dataset access

```python
from abc_pipeline import research

ds = research.validated("ACCEPT/dev", "primary_ppv", governance=store)   # fails closed
ds.status, ds.rows, ds.excluded, ds.metadata
con = ds.duckdb()                                                          # tables dataset, excluded, metadata
con_all = research.explore("ACCEPT/dev")                                   # labelled exploratory, never validated
```

Specifications: `documentary_vibration`, `physical_vibration`, `primary_ppv`, `distance_vibration`, `waveform_content`,
`waveform_sampled`, `waveform_physical`, `supplier_benchmark`. Details: `M7_RESEARCH_ACCESS.md`.

| Situation | Behaviour |
|---|---|
| no eligible observation | dataset with `rows == []` and status `empty_population`, `missing_required_evidence` or `no_candidate_qualified` |
| specification not approved by an authorised person | `ApprovalMissing` |
| governance changed since the snapshot, or a referenced file damaged | `IntegrityError` |
| schema 3 database | `UnsupportedRequest` |
| unknown or altered specification, or a quantity the profile does not serve | `SpecificationError` / `UnsupportedRequest` |
| an extra verification with no defined evidence scope for the profile | `UnsupportedRequest` |

## 7. Expected-results manifest

`{"abc_acceptance_manifest": 1, "checks": [...]}`. An optional `description` is allowed at the top and in any check;
no other field is. Every check has a unique, non-blank `id` and a `check` kind:

| kind | required | optional | passes when |
|---|---|---|---|
| `count` | `table`, `count` | `where` (column: value) | exactly that many rows match (0 is a valid expectation) |
| `values` | `table`, `expect` (column: value) | `where` | at least one row matches and every match has the values |
| `eligibility` | `rule_id`, and at least one of `statuses`, `reasons_include`, `reasons_exclude` | `where` | status counts and reason codes agree |
| `dataset` | `spec`, and at least one of `status`, `rows` (column: value), `excluded_reasons` (code: count), `refused` (error name, alone) | | the dataset, or the refusal, is as stated; `rows` lists every row |
| `changes` | `table`, `key` (columns), and at least one of `added`, `removed`, `changed` | `ignore` | the difference from the previous snapshot agrees |

**The whole manifest is validated before any check runs**, against the frozen schema of the snapshot and its
eligibility rule set, whether or not any row matches. A manifest is refused (exit 2) when it names an unknown table,
column, rule id, reason code, status, specification or error; compares a column with a value it cannot hold; lacks a
field or has one of the kind it does not use; states no expectation; repeats an `id`; or gives a `changes` key that
does not identify one row in both snapshots.

* `statuses` is exact: `{"eligible": 1}` means one eligible result and no other; `{}` asserts that no result matches.
  A status is never listed with 0.
* A check with only `reasons_include` / `reasons_exclude` **fails** when no result matches: nothing was evaluated.
* `refused` is one of `ApprovalMissing`, `IntegrityError`, `SpecificationError`, `UnsupportedRequest`.
* Dataset exclusion codes are the eligibility reason codes, and `not_current:<currency>`,
  `required_verification_missing:<dimension>`, `blocking_review_flag:<code>`, `missing_required_variable:<name>`,
  `conflicting_required_variable:<name>`, `invalid_required_variable:<name>`,
  `required_variable_not_current:<name>`, `required_variable_blocked:<name>`.

Numbers compare with a relative tolerance of 1e-9; text, booleans and null compare exactly; dates and timestamps are
written in ISO form. The schema-3 table and column reference is printed by `python -m abc_pipeline schema` (generated
from `abc_pipeline/schemas.py`). The tables of a development or governed schema
are in its frozen definition (`abc_pipeline/schema_history/dev/4.dev-m7.3.json`, `abc_pipeline/schema_history/v6.json`)
and in `docs/SCHEMA_HISTORY.md`; `python -m abc_pipeline status` lists the tables of the current snapshot. Eligibility rule ids and reason codes are in `RESEARCH_ELIGIBILITY.md`,
`M7_SCIENTIFIC_ELIGIBILITY.md` and the `eligibility_reasons` table.
<!-- example: manifest -->
```json
{"abc_acceptance_manifest": 1, "checks": [
  {"id": "events", "check": "count", "table": "events", "count": 1},
  {"id": "instrument-value", "check": "values", "table": "measurement_characteristics",
   "where": {"quantity_id": "max_component_ppv", "item_kind": "derived"},
   "expect": {"value_canonical": 0.34, "canonical_unit": "in/s"}},
  {"id": "not-qualified-without-verification", "check": "eligibility", "rule_id": "primary_event_receiver_ppv",
   "statuses": {"unresolved": 1}},
  {"id": "no-validated-data-without-approval", "check": "dataset", "spec": "primary_ppv", "refused": "ApprovalMissing"}
]}
```

The reviewer writes expectations from the documents they created, not from the pipeline's output.

## 8. Revision R4 (schema `4.dev-m7.3`, rule set `er5`)

* Frozen references: `python -m abc_pipeline schema` prints the live definition; frozen definitions are
  `schema_history/dev/4.dev-m7.3.json` and `v6.json` (hashes in `schema_history/HASHES.json`); reason codes of `er5` are the
  `er4` codes plus `waveform_association_*` (`..._not_established`, `..._human_verified`, `..._rejected`, `..._disputed`,
  `..._verification_stale`, `..._review_required`, `..._marked_not_applicable`).
* The independent reviewer corrections F-03 (`unverified-primary-population` expects 10 unresolved Instantel + 10 ineligible
  NOMIS deployments) and F-04 (`verify_pack.py` path separators on Windows) are corrections to the reviewer's artifacts;
  the original corpus and manifests are not modified. Pipeline output is never used to rewrite an expectation.
* A manifest written for `4.dev-m7.2` / `er4` is checked against the frozen definition of the snapshot it is run against;
  a manifest that names `er4` cannot be run against an `er5` snapshot without a new, separately versioned manifest.
* Supplemental fixtures (positive control, transcription C11/C12, `changes`, incremental runs) are separate versioned
  test cases (`tests/test_m7_r4_*.py`); a smoke manifest alone is not a claim of full acceptance.
