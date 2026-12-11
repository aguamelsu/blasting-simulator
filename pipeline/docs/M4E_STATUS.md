# M4E status - purpose-specific scientific research eligibility

**State: APPROVED by the independent reviewer at the development stage (Revision R2; findings E01-E06 closed). M4E and the whole of Milestone 4 are closed;
no M4F or further architecture milestone is planned. M5 is not begun.** Implementation approval is not final scientific approval for operational
research: rule set `er1` stays a development implementation (`approval_status = development_unapproved`); the decisions it still needs
are listed in section 4. Complete rule text, grains, reason codes and tables: `ELIGIBILITY.md`.

## 1. Versions
| Item | Value |
|---|---|
| Development schema / tables | `4.dev-m4e.1` / 37 (`4.dev-m4d.2` unchanged + 2 evidence input tables + 3 derived tables) |
| Eligibility rule set | `er1` (15 rule definitions, plain deterministic Python; `eligibility/rules.py`); retained (accepted by the reviewer) because the implementation is unreleased and no retained authoritative record or development snapshot depends on its earlier definition; its rule digest changed in R2 and again for one wording clarification in the benchmarking rule at the checkpoint (behaviour unchanged) |
| Evidence fingerprint | `fp4` (fp1-fp3 interpretations unchanged; fp4 adds the `prediction_pair` target kind; retained, accepted by the reviewer) |
| Identity / comparison / authority / lifecycle | `id2` / `cm3` / `am1` / `lc1` (unchanged) |
| Frozen earlier schemas | v1-v3, `4.dev-m4b.1`, `m4c.1`, `m4c.2`, `m4d.1` (`b69fb2cbf1a04816`), `m4d.2` (`b89717e4f649d7fd`) byte-identical |
| Production | schema 3, snapshot `52afa2fb49728ad2`, 87 files, unchanged; real governance not initialised; production schema 4 not published |

## 2. What was added
* `abc_pipeline/eligibility/` - `tables.py` (schema), `rules.py` (rule definitions and reason vocabulary), `evaluate.py`
  (the deterministic evaluator), `report.py` (Python and DuckDB population reporting).
* Governance: `fp4` in `governance/fingerprint.py` and `definitions.py` (decisions on `prediction_pairing` for the target kind
  `prediction_pair`). Justification: predictions did not exist as evidence before M4E, so no earlier fingerprint can bind a
  pairing decision to its evidence. `am1`, `lc1`, registry, ledger and recovery are untouched.
* Development store: publication copies the two evidence input tables, builds the three derived tables, and
  `validate_snapshot` rebuilds them from the stored evidence and ledger and compares hashes. `4.dev-m4b.1` to `4.dev-m4d.2` snapshots remain readable;
  the default publication schema is now `4.dev-m4e.1`.

## 3. Behaviour that matters for review
* One result per (rule, target); a result carries status, every reason (nothing discarded), characteristics, identity and
  decision context, and `inputs_sha256`. No universal flag, no manual override, no score.
* Primary event-receiver PPV (C) needs: a maximum component PPV in in/s (derived by rule from a complete, independently
  documented component set; a peak vector sum is never one), exactly one established recording, and human verification of the event association, of the deployment association
  (`automatic_single` is not enough), of the unit of every contributing component and of the physical validity of every
  contributing component (or of the effective deployment as a whole), no open numerical discrepancy, and exactly one
  distinct canonical numerical value. A raw waveform is not required. Several established recordings in one deployment, or
  several distinct values in one recording -> `unresolved`, all preserved, nothing selected, averaged or ranked.
* Documentary assertions are never counted as physical observations (`physical_observation_key`); a candidate group does
  not establish its provisional waveform members; amplitude-matched links stay circular; a numerically verified
  comparison counts only when the current identity supports a same-acquisition reading.
* Distance (D) needs C eligible plus a documented distance with an established unit at deployment level (each assertion read once
  from one consistent representation; definitions kept distinct; differing definitions unresolved); no coordinates are
  required, invented or computed. Waveform (E) is three profiles (content, sampled signal, physical amplitude) and works on
  unassociated waveforms. Benchmarking (F) needs an independent supplier prediction with compatible quantity, unit and a finite,
  non-negative, self-consistent value, a pairing verified by an authorised human (fp4; every claim examined), an eligible
  measured counterpart and no ambiguity; numerical similarity is never used.

## 4. Decisions settled by the reviewer in R2, and what is still outstanding
Settled: an `automatic_single` deployment association is **not** sufficient for strict primary PPV (level H); every supplier
pairing needs active human verification (level H; a pairing named in the prediction document is candidate evidence); a
disposition of a numerical discrepancy is not a target selection.

Still outstanding (not implemented, not invented):
1. A rule for selecting among several established recordings of one deployment, or among several distinct numerical
   values of one recording (none exists; they stay unresolved).
2. Which distance definitions are acceptable and how an analysis states its explicit choice among distinct definitions.
3. The complete provenance and independence verification procedure (organisational approval, M7).
4. Which quantity families beyond vibration velocity belong to descriptive statistics; no document completeness score.
5. Final scientific approval of the operational rule definitions, and the M4A operational acceptance requirements
   carried to M7: analysis-specific variable and feature requirements, applicable timestamp verification, open review
   flags affecting used variables, full snapshot integrity verification before validated dataset access (`ELIGIBILITY.md` section 10).
6. No thresholds exist for sample sizes, physical validity, prediction error, safety limits or uncertainty.

## 5. Verification record (kept separate)
**Independent (reviewer, Revision R2):** 119 targeted test cases collected; 114 selected eligibility and governance regression
tests executed and passed; five database/schema-dependent cases excluded; all nine frozen schema hashes verified and all nine
frozen definitions byte-identical to Revision 1; R1-to-R2 implementation differences inspected. The reviewer used minimal
substitutes for Arrow schema-type declarations and ran the actual eligibility, numerical comparison, identity and governance
logic unchanged. The complete database-backed suite was **not** independently executed (PyArrow and DuckDB unavailable in the
review environment).

**Locally reported (implementer, not independently reproduced):** 675 synthetic + 15 private integration = 690 test cases
passed, zero failures, zero skips, one accepted existing openpyxl warning (an unreadable synthetic image); all nine frozen schema
definitions verified (`4.dev-m4e.1` `1005b3ba628a2327`; no table changed in R2); all four production snapshots verified; 87 of 87
production files byte-identical; real governance uninitialised; previously tracked confidential CSVs unchanged. At the checkpoint
only the one wording clarification above was made; the 119 M4E targeted cases were re-run (all passed) and the frozen schema hashes
re-checked (unchanged); nothing else was repeated.

## 6. Limitations and technical debt
* The M4D limitations stand (no partial regrouping, general reassignment, geodetic comparison or clock reconciliation);
  affected observations stay unresolved.
* Supplier predictions exist only as evidence input tables (empty in production); no prediction extraction and no historical
  workbook integration (M6). Fixtures are synthetic.
* Distance units are handled locally (metres and feet, exact conversion to metres, in `evaluate.DISTANCE_UNITS`) because cm3 has no length
  units and must not change; a later milestone may centralise this. The representation tolerance (1e-9 relative) only absorbs float formatting.
* Reason counts overlap by design; consumers must not add them.
* Deferred extractor debt and the D08 Windows waveform publication retry are not addressed.

## 7. Deferred work (unchanged; not implemented now)
* **M5:** controlled reingestion; NOMIS positional channel-assignment correction; NOMIS and Instantel component-scheme extraction
  correction; D08 transient Windows waveform publication failures; incremental ingestion and synchronisation.
* **M6:** historical workbook integration; historical unit and physical-quantity qualification; actual measurement population
  assessment; supplier prediction document integration where the evidence supports it.
* **M7:** analysis-specific eligibility requirements; applicable timestamp verification; source provenance and independence
  validation; open review flags affecting research variables; full snapshot integrity verification before validated research
  dataset access; final scientific approval of operational eligibility definitions; production migration and final acceptance,
  subject to explicit authorisation.
* Organisational approval of real scientific authorities, and the unresolved confidentiality issues (the two previously tracked
  confidential CSVs), remain open.
