# M4C status - scientific measurement reconciliation

**State: APPROVED on 2026-12-11 (revision R3) by the independent reviewer. Findings C01-C05 closed.**
Development schema `4.dev-m4c.2`; comparison rule set `cm3`; evidence fingerprint `fp2`. Production: snapshot
`52afa2fb49728ad2`, schema 3. Real governance: not initialised. M4D not started (not authorised).

## Approval checkpoint (2026-12-11)
**Independently verified by the reviewer** (review environment without PyArrow, so the database-backed suite could not
be run there):
* 45 isolated regression tests passed;
* 5 synthetic extractor-to-comparison experiments succeeded, including reproduction of the original NOMIS
  incomplete-component defect, now handled correctly;
* all six frozen schema hashes verified; frozen schema definitions byte-identical to revision R2;
* the R2-to-R3 implementation differences inspected.

**Reported locally** (Windows, project venv; not re-executed by the reviewer):
* 464 synthetic tests passed (`-m "not integration"`), 0 failed, 0 skipped, 1 warning: the pre-existing openpyxl
  `UserWarning` ("image xl/media/image1.png will be removed because it cannot be read") raised by the deliberately
  unreadable synthetic image in `test_m3_documents`; expected, not a defect;
* 11 private read-only integration tests passed (`-m integration`); 475 test cases in total;
* 114 targeted M4C tests passed (a subset of the 464);
* all six frozen schema definitions (1, 2, 3, `4.dev-m4b.1`, `4.dev-m4c.1`, `4.dev-m4c.2`) match `HASHES.json`;
* `verify --all-snapshots`: all four production snapshots OK; the 87 production files byte-identical (SHA-256, size,
  mtime) to the baseline; real governance uninitialised.

## Conditions for downstream use
* Downstream research must respect the M4C measurement qualification: unresolved, provisional, `not_assessed` and
  `quantity_definition_unresolved` results (including NOMIS values whose channel assignment is unreliable) are not
  verified measurements and must not be used as such.
* Actual M4C scientific decisions require an adopted governance policy naming `fp2`.

## Delivered
* `abc_pipeline/measurement/` - quantity and unit vocabulary (`quantities.py`), rule set `cm3` (`compare.py`), table
  definitions and development schema identity (`tables.py`). Rules: `MEASUREMENT_COMPARISON.md`.
* Development schema `4.dev-m4c.2` (26 tables; frozen, sealed in `HASHES.json`). `4.dev-m4c.1` (first candidate) stays
  frozen and superseded; `4.dev-m4b.1` and 1-3 unchanged.
* `devstore`: publishes `4.dev-m4c.2` by default (or `4.dev-m4b.1`); M4C tables are computed from the stored evidence
  and recomputed during deep validation (caller-supplied or tampered rows are rejected).
* Governance: fingerprint `fp2` (successor of the unchanged `fp1`, static definition), target kind `comparison`, and an
  append-time guard for new decisions. Lifecycle `lc1`, authority `am1`, recovery and storage format unchanged.
* Fix: `freeze.write_definition` wrote `HASHES.json` with CRLF on Windows; it now writes LF bytes.

## Review R1 corrections
| Item | Resolution |
|---|---|
| C01 component completeness | R2: complete set, one source, one stated recording reference, every component with value, printed precision and documented unit. **R3:** the expected set comes from the source's own evidence independent of PPV availability (NOMIS printed channel header, Instantel waveform columns, Instantel PDF Sensor Check channels); `deployments.component_scheme` (built from available values by some extractors) is no longer used; conflicting source sets block the maximum; NOMIS values whose positional channel labels may be shifted lose their channel identity (quantity undocumented). Rule set `cm3`; schema unchanged |
| C02 derived precision | bound max(u_i) over all components (`derived_precision_bound`), proof in `MEASUREMENT_COMPARISON.md`; rounding diagnostic `not_applicable` for derived items |
| C03 truncation at zero | `(−u, u)` for a printed zero; signed values, no domain restriction; tie boundaries documented as conservative |
| C04 provisional associations | `provisional_reference`, `provisional_recording_reference`, `provisional_amplitude_match`; no status claims verified identity or eligibility |
| C05 circularity | every metric of an amplitude-matched waveform: `provisional_amplitude_match`, `not_assessed`, review required; M2 rows unchanged |
| Q1 quantity definitions | kept unresolved; outcome decisions refused on comparisons that are quantity/unit/association-unresolved; dedicated dimension deferred |
| Q2 fingerprint bypass | a new decision may not use a fingerprint version older than the adopted policy's (not waivable); comparison targets need fp2; recorded fp1 decisions unaffected |
| Q3 single-recording rule | retained as a provisional association (C04) |

## Notes
* Actual M4C scientific decisions must be taken under an adopted policy naming `fp2` (under an `fp1` policy, new
  `fp1` decisions omit the M4C evidence). Historical `fp1` behaviour is unchanged.
* **Extractor technical debt (deferred to M5, not implemented):** the NOMIS extractor may shift positional channel
  assignments when a PPV value is missing (`N/A`); the NOMIS and Instantel CSV extractors may build
  `deployments.component_scheme` from the measurements that are available. M4C establishes expected component
  completeness from independent source-specific evidence and does not use those schemes; affected NOMIS measurements
  are retained but qualified as scientifically unresolved. Correcting the extraction and a controlled reingestion
  belong to M5.
* The Q2 guard protects once a policy naming `fp2` is adopted; under an `fp1` policy, `fp1` decisions on measurements
  remain legitimate (the policy defines the evidence required). Real governance initialisation should adopt fp2.
* The guards are applied when a decision is appended with the evidence context; a comparison outcome decision without
  context is refused.

## Limitations / technical debt
* See `MEASUREMENT_COMPARISON.md` (Limitations). D08 remains deferred to M5.
* No historical-workbook comparisons (table empty until M5/M6); no `recording_id` until M4D.
