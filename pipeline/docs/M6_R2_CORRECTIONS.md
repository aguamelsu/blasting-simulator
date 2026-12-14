# M6 R2 - corrections from the independent technical review

**State: APPROVED by the independent review of this revision (recorded 2026-12-14); the five findings are closed
within the authorised M6 scope.** The approval is of the implementation only. No real governance was initialised,
`er2` is not approved for operational use, production is unchanged and M7 is not begun.

This document describes code and behaviour. Figures about the actual project data are confidential and are kept outside
Git; the reviewer receives them as an aggregate-only assessment inside the review archive.

## 1. Summary and versioning

| Finding | Nature | Where the change lives | Version |
|---|---|---|---|
| M6-01 currency of evidence | eligibility semantics | `eligibility/currency.py`, `er2.py`, `assessment.py` | `er2`, two result columns in `4.dev-m6.2` |
| M6-02 canonical PPV | implementation defect against `er1`'s own contract | `eligibility/er2.py`, `rules.py` | `er2` |
| M6-03 compilation sheets | extraction interpretation | `extractors/register_xlsx.py` | `register_xlsx-2` |
| M6-04 repeated columns | extraction defect | `extractors/register_xlsx.py` | `register_xlsx-2` |
| M6-05 predictions without a provider | extraction defect plus one vocabulary value | `register_xlsx.py`, `historical.py` | `register_xlsx-2`, `4.dev-m6.2` |
| Population accounting | assessment only | `assessment.py`, `cli.py` | none (derived report) |

* `er1`, `cm3`, `cm4`, `id2`, `fp4`, `am1`, `lc1` keep their definitions and meaning. No comparison, identity or
  fingerprint rule changed.
* The ten earlier schema definitions are byte-identical. `4.dev-m6.2` is one added definition; `HASHES.json` gained one
  entry. No production schema is published.
* An unchanged definition hash does not show unchanged behaviour, so the evaluator is dispatched by schema:
  `devstore.rule_set_of` gives `er1` to `4.dev-m4e.1` and `4.dev-m6.1` snapshots and `er2` to `4.dev-m6.2`. The `er1`
  path in `evaluate.py` gained four hooks; the target-selection logic moved into one of them without change. Tests
  publish and verify both older schemas and check that their results keep `er1`.
* The new extractor version changes the cache profile, so stored register extractions are redone once.

## 2. M6-01 - source currency and current research qualification

**Root cause.** `er1` never reads `source_paths`, so replaced or removed evidence kept its `status` with no marker. The
assessment separated benchmarks by the prediction's source alone, so a superseded or missing measured counterpart was
counted as current.

**Behaviour now.** Every `er2` result carries two further columns:
* `evidence_currency`: `current`, `superseded`, `retained_missing`, `mixed` or `unresolved`;
* `current_research_status`: equal to `status`, except that `eligible` becomes `unresolved` when the currency is not
  `current`.

`status` remains the historical scientific qualification and is not changed by currency. Each non-current result also
carries a `limitation` reason `evidence_*`.

Currency is computed from the sources of the selected evidence (targets) and of what it additionally relies on
(supporting):

| Result | Targets | Supporting |
|---|---|---|
| source, measurement item, waveform | its own source(s) | - |
| recording | its qualifying items | every source of the recording |
| primary PPV | the selected values | the deployment's recordings and items, compared items, sources cited by applied decisions |
| distance relationship | primary targets plus the distance documents | as primary |
| supplier benchmark | the prediction **and** the measured values | pairing claims, the measured side's supporting evidence, cited sources |

A target that is replaced stays replaced even when supporting content is present; current targets with replaced support
give `mixed`; a source with no occurrence record gives `unresolved`. Identical content still present at another path is
`current`. Corrected sources that assert different targets stay `unresolved`, both preserved. Nothing is invalidated,
retired, ranked or selected.

**Consumers.** `status` alone is not sufficient for current research; use `current_research_status`. The assessment
reports both, counts current-research figures from the second, and tables historical statuses by currency.

**Limitations.** The rule is conservative: a re-issued file with identical values leaves a result `mixed`. Whether a
later file is a correction, and any retirement or access policy, remain M7. The sources considered are those the result
names; evidence that influenced identity only indirectly is covered through the recording's source list.

## 3. M6-02 - finite, non-negative and unique canonical PPV

**Root cause.** The negative filter read `value_original_f64`, which is empty for derived values; non-finite values were
not filtered at all and produced an empty canonical set, which `er1` did not treat as missing.

**Behaviour now (`er2`, primary and everything that depends on it).** A target must:
* be finite and non-negative in its stated and canonical forms, and so must every item it was computed from;
* be an instrument-reported value or a derivation by rule with the corresponding evidence role and quantity status
  (the `max_component_ppv` label alone is not enough);
* be exactly one distinct canonical value (an empty set never qualifies).

No absolute value is taken, no invalid component is dropped to obtain a maximum and no other target is substituted. An
invalid value beside a valid one leaves the result `unresolved`; only invalid values make it `ineligible`. Reasons:
`target_value_invalid`, `component_value_invalid`, `competing_target_invalid`, `target_not_qualified`,
`no_canonical_target`. Zero is accepted, as the review required. Human verification does not override any of these.

Under the reviewed code, NaN and +infinity direct values and derived values with a negative component were `eligible`.
A negative or -infinity direct value, a non-finite component, and the competing, missing-canonical and unqualified-label
cases were already not `eligible`; for them the correction is the explicit reason.

**Limitation.** The `pop.*` populations and the descriptive-vibration rules still accept a negative or non-finite value
as a stated assertion (`er2` did not change them), including their `current_research_status`. Statistics must apply
their own numerical checks. The reviewer accepts this as a development limitation; correcting it is a mandatory M7
acceptance requirement (`M6_STATUS.md` section 7).

## 4. M6-03 - compilation sheets

**Root cause.** A sheet was classified as redundant from date, time, bank and vibration alone and then not read, so any
other difference disappeared. A second defect found while writing the tests: two identical compilations made every
sheet, including the originals, look redundant, and nothing was read.

**Behaviour now.** A sheet is a compilation only when more than half of its rows reproduce date, time and bank of rows
of other sheets, drawn from at least two sheets that do not share those keys with each other. Each of its rows is then
either:
* **redundant**: one period-sheet row carries everything the row states (same column type and text; no conflicting unit,
  no more specific quantity, no formula that does more than repeat a cell). It is counted, not read again; or
* **unresolved**: kept as a `register.unresolved_compilation_row` assertion holding every cell, header and formula, with
  no unit and no numeric value, marked `differs_from_period_sheet_rows` or `no_matching_period_sheet_row`.

The compilation's units are never applied to period-sheet records, and equality of spreadsheet rows is not treated as
identity of a blast. On the actual register this is material: the reviewed code left rows with differing content
unread (counts in the private assessment).

**Limitation.** A sheet that copies only one other sheet is read as a record sheet; its rows appear as further
assertions under the same row keys. A compilation that reformats values (for example a different number format stored
as text) is reported as differing.

## 5. M6-04 - repeated recognised columns

**Root cause.** One dictionary entry per column type (`setdefault`) kept only the first column.

**Behaviour now.** All columns are kept, with their headers and cell locators. For repeated measured types the values
become `register.unresolved_<type>_column` assertions without a normalised value or unit, the row has no vibration
value, and the sheet records `register.repeated_column`. Descriptive types with different texts keep all of them;
typed columns are empty. Unrecognised headers are reported (`register.unrecognised_column`). No column is preferred and
equal-looking values are not merged. There is no general column-mapping facility.

**Limitation.** A repeated-column row contributes no measurement until the mapping is established from a primary record.

## 6. M6-05 - predictions without an identified provider

**Root cause.** A prediction record was created only for a header naming the provider.

**Behaviour now.** Every numeric cell of a prediction column yields a `predictions` row: source, sheet and cell, value,
stated unit, the column header as the quantity description, independence `not_documented`, no pairing. Without a named
provider, `provider_label` is empty and `prediction_origin` is `unidentified`; `er2` leaves it `unresolved`
(`prediction_origin_unidentified`), so it can never be a benchmark. The assessment counts identified and unidentified
providers apart.

**Limitation.** Non-numeric and negative prediction cells remain as cells and flags, not prediction rows.

## 7. Historical population accounting

`vibration_entries` in the assessment reports exclusive categories (numeric, zero placeholder, marker, missing,
malformed, qualified/censored, negative, formula error, formula without cached value, ambiguous columns, competing
assertions) at two stated grains: source-row assertions, and distinct row keys (worksheet, date, time, bank as written).
Each column adds to its total. A malformed **date** is not a vibration state; it is reported separately as the number
of row keys that have one, whatever their entry. Competing assertions of one key are counted as competing, not resolved.

Two further corrections of the report: a population that lists targets of more than one grain shows the denominator by
grain, and the aggregate lists each open-item category once. `assess` now also writes
`population_assessment_aggregate.json` / `.md`, which hold counts only.

## 8. Regression evidence

`tests/test_m6_r2_corrections.py` (54 synthetic tests). Run against the reviewed M6 code (with the current test fixtures)
48 fail and 6 pass; on the corrected code 54 pass.

| Group | Fail on reviewed code | Of which the reviewed behaviour itself was wrong | Others fail because |
|---|---|---|---|
| M6-01 | 17 | 3 (benchmarks counted with the wrong currency) | the current-research distinction did not exist |
| M6-02 | 11 | 4 (NaN, +inf, two derived-negative cases `eligible`) | the explicit reason codes did not exist |
| M6-03 | 4 | 4 | - |
| M6-04 | 7 | 7 | - |
| M6-05 | 5 | 3 (unidentified prediction not recorded) | a new assessment figure |
| accounting | 4 | - | the outputs did not exist |

The 6 that pass on both: positive and zero direct maximum, a valid derived maximum, a truly redundant compilation, and
verification of the two older development schemas.

The independent review's own checks are recorded separately in `M6_STATUS.md` section 4.1.

Other checks (2026-12-14, implementer only):

| Check | Result |
|---|---|
| `python -m pytest -m "not integration" -q -rfEs -p no:cacheprovider` | 958 passed, 0 failed, 0 skipped, 20 deselected, 1 third-party warning |
| `python -m pytest -m integration ...` with the private register directory | 21 passed, 0 failed, 0 skipped, 6 third-party warnings |
| M4E evaluator tests with `er2` forced as the default (throwaway plugin, before the last test additions) | 115 passed, 4 failed; the four failures are the added currency reason and the `er2` identifiers |
| Actual sources: unchanged re-run | publishes nothing |
| Actual sources: copy of the M6 development database upgraded by R2 compared with a fresh R2 build | 12 tables equal (run identifiers and times ignored) |
| Reviewed M6 development snapshot (`4.dev-m6.1`) under the R2 code | verifies |

The synthetic records use an isolated test ledger. No decision was recorded about real evidence.

## 9. Not changed

Register rows are still not associated with events or receivers, supplier memorandum predictions are not transcribed,
no OCR, model, design or simulation work was added, and the accepted M6 decisions stand.
