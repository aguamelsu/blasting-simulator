# M7 R4 checkpoint and implementation plan

Status: **recorded before implementation** (branch `m7-r4-review`, created from `main` @ `769c7ef`, clean tree).
Authorization: the owner's "M7 R4 - Corrective Implementation Authorization", after the independent review of the R3
acceptance exercise (`ACCEPTANCE_REPORT.md`, findings F-01 to F-15). The authorization is bounded: no new milestone, no
production migration, no final M7 approval, no commit, merge or push, and the original acceptance artifacts stay immutable.

Baseline kept unchanged: `main` `769c7ef`, dev schema `4.dev-m7.2`, proposed production schema `5`, eligibility `er4`,
production snapshot `52afa2fb49728ad2` (schema 3; never touched).

## 1. What the evidence showed (inputs to this plan)

| Finding | Established cause (from the R3 evidence and the code) |
|---|---|
| F-01/F-02 | `compare._derived_max_items` needs independent component names. For an Instantel PDF `source_components` reads them **only** from Sensor Check rows; the extractor records only `Passed/Failed`/numeric Sensor Check rows, so `N/A N/A N/A` yields none although the printed `ISEE Triaxial Geophone Tran Vert Long` header is read (it only feeds `acquisition.component_scheme`, which is deliberately not used). NOMIS: the printed channel header **is** component evidence, but the derivation requires a stated recording reference, and a NOMIS report prints none (`recording_unidentified`). |
| F-11 | The ten stripped CSVs carry no units or sampling metadata. `derive.py` copies `sample_rate_hz`, pre-trigger, record time and channel units from the instrument report after matching the waveform peaks to the report (`deployment_link_status = corroborated_by_report`, `acquisition_metadata_source = instrument_report`; the evidence link depends on compared values). `er4` records this only as the *limitation* `waveform_association_circular_amplitude_match`, so `waveform_signal/sampled_signal` and `physical_amplitude` are eligible and the specifications `waveform_sampled` and `waveform_physical` serve them. `physical_vibration` rows qualify on **instrument-report** items (link `instrument_reference`, independent of the waveform); waveform-derived items are provisional and are not qualifying items. |
| F-07 | `instantel_pdf-2` reads value/unit pairs only; a PPV row without units gives no measurement, then `PDF_NO_PPV` raises and the **whole** report (serial, time, event file name, sample rate, header) is lost; the waveform then stays unlinked. |
| F-06 | `register_xlsx-2` handles only record sheets and compilations keyed by date/time/bank. A sheet of formulas without those keys is classified "header row None; record rows 0" and its cells are neither kept nor compared, so replacing `='VC2024'!J4` by `0.7777` leaves no trace. |
| F-08/09/12/13/14/15 | Diagnostics, one unit-on-label defect (`deg` on `report.seismograph_location`), documentation and an investigation (F-15, stripped CSV evidence in the recording group; to be confirmed by test before it is documented as cause). |

## 2. Plan, modules, rationale, versioning and risk

| # | Change | Modules | Scientific rationale | Versioning | Regression risk |
|---|---|---|---|---|---|
| 1 | **Instantel component evidence**: record the printed geophone section header as an assertion `geophone_channel_header` (verbatim line, locator `pdf:p1:ISEE Triaxial Geophone`); component names for an Instantel PDF come from it when it is a single, unambiguous header of three distinct names; Sensor Check rows stay recorded as measurement-quality evidence and remain an *alternative* basis; if both exist and name different sets the mapping is contradictory and nothing is derived. Value-to-channel mapping stays positional **only** when the row has exactly one value with a documented unit per printed channel (no guessing from three numbers). | `extractors/instantel_pdf.py`, `measurement/compare.py` (`source_components`, `COMPONENT_EVIDENCE`) | Mathematical derivation (maximum of a documented complete set) is separated from scientific qualification (still needs unit, physical, event and deployment decisions). | `instantel_pdf-3`; method set `cm5`; extraction caches of Instantel PDFs are invalidated by the parser version (existing mechanism) | Existing tests that build Sensor Check fixtures keep working; derived items change only where the header exists. |
| 2 | **NOMIS report-local derivation**: derive `max_component_ppv` from a complete NOMIS component set documented by the printed channel header when the report states no recording reference. The item is `item_kind = derived`, `acquisition_status = recording_unidentified`, no `acquisition_key`, evidence link `recording_not_stated`, and its qualifier text states the scope "report-local; no recording identity". It is never attached to a recording, never merged with another report, and never an event-receiver observation (`no_recording_for_deployment`). A peak vector sum is never a maximum component. | `measurement/compare.py` | A documented complete component set supports a mathematical maximum without a physical recording identity; promotion needs identity evidence. | `cm5` | New derived items appear in `measurement_characteristics` (counts change); populations that count items must not treat them as independent observations (tested). |
| 3 | **Waveform provenance (er5)**: classify each waveform's acquisition metadata provenance (`own header`, `inherited through an amplitude-only association`, none). Sampling rate and channel units inherited through `corroborated_by_report` no longer qualify `sampled_signal` and `physical_amplitude`: they are unresolved with new reasons, unless an authorized human verification of the waveform's deployment association (`deployment_identity` on the waveform) is active. A file with its own header qualifies without any association. `content` is unchanged (no unit or association requirement). Numerical content and provisional links stay in the tables for exploratory use (`research.explore`). `physical_observation` keeps qualifying on independent instrument-report items; the qualifying evidence roles are now recorded in the result. | `eligibility/rules.py`, new `eligibility/er5.py`, `eligibility/evaluate.py` (dispatch), `assessment.py`, `research/specs.py`, `research/database.py` | Amplitude agreement can corroborate but cannot establish identity or physical units; it is circular by construction. | rule set `er5`, dev schema `4.dev-m7.3`, proposed production schema `6`; `er1`-`er4`, `4.dev-m7.2` and `5` stay frozen and readable | Specification hashes change (no approval exists to invalidate); `waveform_sampled`/`waveform_physical` return 0 rows for the stripped CSVs until a verification exists. |
| 4 | **Partial Instantel extraction**: keep every readable field of a recognizable report whose PPV row has no or unknown units; keep each raw number with its locator as an assertion (`reported_unverified.ppv.<channel>` or `unassigned_row.ppv`), record the missing/unknown unit explicitly, create **no** measurement, add structured extraction diagnostics, emit review flag `PARTIAL_EXTRACTION`. Unreadable documents (no text layer, no serial) stay failures; a report whose PPV row is entirely absent also stays `PDF_NO_PPV` (decision recorded in section 5). | `extractors/instantel_pdf.py`, `extractors/common.py` (diagnostics field), `derive.py` | Evidence must be preserved without manufacturing a canonical measurement. | `instantel_pdf-3` | Existing `PDF_NO_PPV` test stays valid for the header-only case. |
| 5 | **Register compilation evidence**: preserve every cell of sheets that are not record tables and not date/time/bank compilations as `register.sheet_cell` assertions: workbook (source) identity, sheet, cell, original value, formula text, cached-value availability, the header text above the column and its unit text, association status (`formula_reference_unambiguous` only for a literal single-cell reference to another sheet; never from position or numeric agreement), formula never evaluated. A column that is formulas except for some constants raises `REGISTER_FORMULA_COLUMN_HAS_CONSTANT`. No measurement item is created, so independent observations do not increase. | `extractors/register_xlsx.py`, `historical.py` | A replaced formula is changed documentary evidence; it must be visible without being turned into an observation. | `register_xlsx-3` | Register tests count assertions; new field names are not in `Q.REGISTER_FIELDS` so no items are created (tested). |
| 6 | Secondary: F-05 schema reference doc; F-08 diagnostic for unresolved documentary-vs-instrument comparisons (reuse comparison diagnostics, no "conflict" wording); F-09 flag for ambiguous recognized columns; F-10 deferred; F-12 no `deg` on text labels; F-13/F-14 documentation and tests (exit codes untouched); F-15 investigation. | `extractors/blast_report_pdf.py`/`docx_report.py` (as found), `flags`/`derive.py`, docs, tests | - | parser versions where extraction changes | Low. |
| 7 | **Positive control** and acceptance coverage (sections 8 and 9 of the authorization): synthetic fixtures, authorised decisions, approved specification, supersession, `waveform_physical` through its own header and through a human verification, C11/C12 with real transcription extraction, the `changes` manifest kind, incremental challenge runs, version-change consequences. | `tests/test_m7_r4_*.py`, separate fixtures (never the original corpus) | Demonstrates admission, not only exclusion. | - | Test-only. |

### Versioning review (authorization section 10)

| Item | Decision |
|---|---|
| Parser versions | `instantel_pdf-3`, `register_xlsx-3`; `nomis_pdf-2` unchanged (its header assertion already exists) |
| Comparison/derivation method set | `cm5` (extends `cm4`; labels only the items defined by the R4 additions); `cm3`/`cm4` unchanged |
| Eligibility rules | `er5` (extends `er4`); `er1`-`er4` unchanged and re-evaluated with their own definitions |
| Research specification hashes | change with the rule set; no approval exists to invalidate; synthetic approvals are re-adopted in tests |
| Schema | new dev schema `4.dev-m7.3`; proposed production `6`; **no table or column changes**: report-local derivations reuse `measurement_characteristics` rows whose `acquisition_status` is `recording_unidentified` and that have no acquisition key, so no recording-level representation is overloaded; the provenance of waveform metadata is stored in existing columns (`acquisition_metadata_source`, `deployment_link_status`) and in `characteristics_json` |
| Evidence fingerprints | `fp4` unchanged: the fingerprinted columns of existing evidence do not change, so earlier decisions keep their applicability; evidence that changes (for example a re-extracted Instantel report) makes decisions stale through the existing mechanism |
| Governance decisions | none are invalidated by version alone; governance staleness tests are added |
| Extraction caches | a parser version change reprocesses the affected documents (existing plan: "extractor changed: x-N -> x-N+1") and is tested |
| Snapshot migration compatibility | `4.dev-m7.2` and `5` stay readable; the production migration plan is updated to name `6` as the proposed target; nothing is migrated |

## 3. Out of scope and guards

No machine learning, propagation modelling, new simulation or unrelated infrastructure. No rule weakened: every R4
change either keeps or strengthens a requirement, except the two authorised extensions of what can be *derived*
(Instantel header evidence, report-local NOMIS derivation), which add items but qualify nothing by themselves.

## 4. Verification plan

Targeted tests per change first; then the full synthetic suite (single process, memory is limited); then the isolated
rehearsal procedures that exist; a re-run of the R3 acceptance corpus **from a copy** to produce before/after
comparisons (never editing the corpus); positive controls; before/after eligibility comparison; review ZIP.

## 5. Decisions taken while planning (for the reviewer)

1. A report whose PPV row is entirely absent remains the failure `PDF_NO_PPV` (genuinely no measurement evidence);
   partial extraction applies where the row is present but incomplete. The alternative (keep the header of such a
   report too) is easy to adopt later and is listed as an open decision.
2. The authorized human verification that can qualify a circular waveform is the existing governance dimension
   `deployment_identity` on target kind `waveform`; no new dimension is added.
3. Stripped CSVs therefore become unresolved for the sampled-signal and physical-amplitude profiles; this is the
   intended, reviewer-requested consequence and will appear in the before/after comparison.
