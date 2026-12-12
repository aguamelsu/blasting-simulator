# M5 status - incremental ingestion, controlled reprocessing and synchronization

**State: APPROVED by the independent reviewer at the development stage (Revision R3, 2026-12-12). Findings M5-01 to M5-06 are
closed within the approved implementation scope; the Instantel component correction and its cache compatibility mechanism
(a document-specific extraction profile setting) are accepted. M5 is closed; no R4 or further implementation substage is
authorized. M6 is not begun.** Approval is not final scientific approval for operational research (rule set `er1` stays
`development_unapproved`). Operational guide: `INGESTION.md`.

Git: R1 is commit `433958c` on `m5-review`; the R2/R3 corrections and this approval record form the corrective commit that
follows it. R1 and R2 were reviewed and not approved.

| Document | Content |
|---|---|
| `M5_IMPLEMENTATION_REPORT.md` | R1 design, behaviour and results |
| `M5_R2_CORRECTIONS.md` | M5-01 to M5-05, Instantel `components_observed`, updated timings |
| `M5_R3_CORRECTIONS.md` | M5-06 and the completion of M5-05, Instantel cache compatibility |

## 1. Final versions
| Item | Value |
|---|---|
| Development schema / tables | `4.dev-m4e.1` / 37 (unchanged from M4E; M5 needed no table) |
| Frozen schema definitions | nine, byte-identical |
| Eligibility rules | `er1`, development-only |
| Comparison / identity / authority / lifecycle / fingerprint | `cm3` / `id2` / `am1` / `lc1` / `fp4` |
| Extractors | `nomis_pdf-2`, `instantel_csv_full_header-2`; all others unchanged |
| Waveform numerical fingerprint | unchanged |
| Production | schema 3, snapshot `52afa2fb49728ad2`, 87 files; not reingested, not migrated; real governance not initialised |

## 2. What M5 added
* `devingest.py` - operational development ingestion (`run`, `status`, `verify`, `plan_preview`) and its report.
* `syncplan.py` - occurrence classification, per-content dispositions, `--reprocess` selection.
* `equivalence.py` - incremental-versus-rebuild comparison and row-level change summaries.
* `fsretry.py` - D08 bounded retry (WinError 32/33 only), diagnostics, counters.
* `extract.py` - verified reuse of stored extractions, extraction from a verified private copy, pending reprocessing,
  no replacement of an extraction by an empty entry. `ingest.build_dataset` is the single pipeline for production and
  development and refuses to publish when previously established evidence cannot be read.
* `filechecks.py`, `waveforms.py` - content verification of referenced files, including `sample_index`.
* `runlog.RunLock` - operating-system guard, holder record, takeover only of a confirmed-dead local holder.
* CLI: `ingest --dry-run`, `ingest --reprocess`, `status`, `verify --dev-dir`, `--dev-dir`/`dev_dir`/`ABC_PIPELINE_DEV_DIR`.
* NOMIS positional assignment and NOMIS / Instantel component schemes: `DOCUMENT_EXTRACTORS.md`.

## 3. Design decisions
1. Failed sources are retried on every run; there is no separate retry switch.
2. Reuse is conservative: a difference in extractor, classifier, relevant setting or parser dependency version, or an
   integrity problem, reprocesses. An unchanged interpretation publishes nothing and stales nothing.
3. Component-completeness assertions are emitted only when a component is missing or unreadable.
4. cm3 is unchanged: an explicit `N/A` in a NOMIS PPV row leaves that report's values `undocumented`; channel labels are
   correct and preserved.
5. Reconciliation, comparison, identity, eligibility and governance effects are rebuilt in full on every publication.
6. Equivalence with a rebuild is weaker (source-level tables only) after documents are modified or removed, because
   evidence is never deleted.

## 4. Verification record (kept separate)
**Independent (reviewer, Revision R3):** archive of 150 files, 615834 bytes, SHA-256
`2ea3e6552afa81c2a7a9cd77fde690733a96412763918e470ed6239ac3dcdb32` verified; R2-to-R3 differences inspected (nine modified
files, two new, none removed); all nine frozen schema hashes verified and all nine definitions byte-identical to R2; 33
selected earlier M5 regression cases and two new R3 evidence-preservation cases executed and passed (35 in total); 15
additional controlled waveform verification experiments passed; the M5-05 evidence-loss reproduction now preserves the
earlier extraction, keeps the reprocessing pending and recovers when the classifier is restored. The reviewer ran the
actual implementation without modification, with minimal Arrow type substitutes and, for the waveform experiments,
controlled Parquet reader substitutes. PyArrow and DuckDB are unavailable in the review environment, so the complete
database-backed suite was **not** independently executed.

**Locally reported (implementer, not independently reproduced):** 805 synthetic + 17 private integration = 822 test cases
passed, one accepted third-party `openpyxl` warning; 27 new R3 regression cases, of which 22 failed against R2 and five
covered behaviour that was already correct; all four production snapshots and their referenced files verified; all 87
production files unchanged; real governance uninitialised.

## 5. Accepted limitations (no further functionality implemented)
* A lost extraction is recovered only by restoring the source or the stored extraction.
* Concurrent ingestion from several computers sharing a database folder is unsupported.
* The persistent `.ingest.lock.guard` file must not be deleted.
* That an extraction exists does not establish that it is as complete as an earlier one.
* Retiring previously established evidence is outside M5: a software change that stops extracting a previously parsed
  document type leaves it pending, or stops the run if the stored extraction is also lost.
* Historical assertions (modified, removed or superseded documents) must not automatically enter current research
  populations.
* The real NOMIS missing-value path and the full-header Instantel correction path were validated on synthetic evidence
  only: the available private event does not contain those cases.
* Every file is hashed, and the current snapshot checked, on every run. Single discovery root; no upload, cloud transfer or
  distributed synchronization.
* The cause of the earlier WinError 32 was not established; D08 tolerates transient occurrences and reports persistent ones.

## 6. Outstanding requirements (unchanged; not implemented)
* **M6:** historical workbook integration; historical unit and physical-quantity qualification; actual measurement
  population assessment; supplier prediction document integration where the evidence supports it; research treatment of
  retained or superseded evidence (with M7).
* **M7:** analysis-specific eligibility requirements; timestamp verification; source provenance and independence
  validation; open review flags affecting research variables; full snapshot integrity verification before validated
  dataset access; final scientific approval of operational eligibility definitions; production migration and final
  acceptance, subject to explicit authorisation.
* The open scientific decisions listed in `M4E_STATUS.md` section 4.
* Organisational approval of real scientific authorities.
* Confidentiality: the two previously tracked confidential CSVs remain tracked and unresolved.

## 7. Measured performance (R1, this computer, one run each; no targets assumed)
Synthetic population, 31 events x 4 sources (124 documents; 1,426 measurements, 6,665 eligibility results). R2 measured
initial ingestion about 0.7 s slower and the other stages within run-to-run spread (`M5_R2_CORRECTIONS.md`).

| Stage | Wall | Extracted | Avoided | Reprocessed | Waveform files written / reused |
|---|---|---|---|---|---|
| Dry run (nothing written) | 0.5 s | - | - | - | - |
| Initial ingestion (120 sources) | 7.3 s | 120 | 0 | 0 | 30 / 30 |
| Unchanged re-run | 5.4 s | 0 | 120 | 0 | 0 / 0 |
| One new event (4 sources) | 7.1 s | 4 | 120 | 0 | 1 / 1 |
| Reprocess everything (124) | 7.8 s | 0 | 0 | 124 | 0 / 62 (verified reuse) |

Stage seconds, unchanged re-run: discovery 0.21, planning 0.60, extraction 0.58, derivation 0.10, validation 0.05,
publication 2.39. Real local documents (6 files, about 8.8 MB, one event): initial (5 files) 3.9 s, unchanged 0.6 s,
+1 source 0.9 s, reprocess all 3.3 s.
