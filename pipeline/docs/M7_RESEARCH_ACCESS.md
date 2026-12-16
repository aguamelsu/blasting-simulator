# M7 research access (Python and DuckDB)

For notebooks. You ask for a named analysis; the pipeline verifies the evidence and either serves a dataset that meets
it or refuses and says why. You never rebuild qualification in a notebook.

The examples below are executed by `tests/test_m7_research.py`. They use three variables:

```text
database     path of a development or governed database (schema 4.dev-m7.3 or 6; 4.dev-m7.2, 5, 4.dev-m7.1 and 4 for reproduction only)
governance   the GovernanceStore of the operational ledger (None: the one named by the configuration)
export_dir   a new directory outside the database
```

## Two kinds of access

| | `research.explore` | `research.validated` |
|---|---|---|
| Content | every table, including invalid, unresolved, conflicting and unapproved evidence | only rows that meet the analysis specification |
| Label | `exploratory_not_validated` | `operational`, or `non_operational: ...`, or historical |
| Approval needed | no | yes, in the adopted governance policy |
| SQL | unrestricted | over the served `dataset`, `excluded`, `metadata` |

Unrestricted SQL over exploratory views is **not** validated access. `validated` never falls back to it.

`validated` checks, in order: the specification is well formed and supported; the snapshot verifies; the rule set is
`er5`; referenced waveforms and assets are present and intact; the database is not pinned by a rollback; the snapshot
reflects the whole current governance state; the policy approves exactly this specification and these rules, by a person
who held an unrestricted `engineering_authority` grant; then, per row, current qualification, numerical validity, one
value per grain, required variables and verifications, and blocking review flags.

## Specifications

| name | grain | serves |
|---|---|---|
| `documentary_vibration` | measurement item | documented velocity assertions; **not** physical observations |
| `physical_vibration` | recording | established recordings with a physically valid documented value |
| `primary_ppv` | receiver deployment | one maximum component PPV in in/s |
| `distance_vibration` | receiver deployment | the same with one defensible distance in m |
| `waveform_content` | waveform | stored waveforms with named channels |
| `waveform_sampled` | waveform | with a documented sampling rate |
| `waveform_physical` | waveform | every channel has a documented definition and a unit of its quantity |
| `supplier_benchmark` | prediction | independent supplier predictions paired with a qualified measurement |

A specification may require more than its eligibility profile (variables, verification dimensions, blocking flags) and
never less. Changing any field changes its hash, and the approval no longer applies. **A requirement that cannot be
enforced is refused, never ignored.**

### Quantity and units

`primary_ppv`, `distance_vibration` and `supplier_benchmark` serve `max_component_ppv` in in/s and must declare exactly
that; any other declaration, or none, is a `SpecificationError`. The other profiles hold several quantities or none and
accept no quantity restriction (`UnsupportedRequest`). Every served row carries the declared quantity and unit, and
`metadata["canonical_units"]` states the same. There is no quantity filter or query language.

### Additional verifications: whose evidence counts

A required dimension is met only by verification decisions on the evidence that supports *that row*; every piece of it
must be verified and none may be rejected, disputed, under review or declared not applicable.

| dimension | evidence that must be verified |
|---|---|
| `unit_verification`, `measurement_validity_numerical` | every value item used (a derived value: every component) |
| `measurement_validity_physical` | every value item used, or the row's receiver deployment; for a waveform, its linked deployment |
| `source_provenance` | the source of every value item used (or the item itself); for a waveform, its source; a benchmark also needs the prediction's document |
| `event_association`, `deployment_identity` | every recording behind the row, as the eligibility rules read them; for a waveform, the waveform |
| `geographic_verification` | the row's receiver deployment (a verification of the event's geometry does not count) |
| `timestamp_verification` | the event; a waveform row may also use the waveform |
| `waveform_integrity` | the waveform (waveform profiles only) |
| `prediction_pairing` | the pairing claim of that prediction and deployment (`supplier_benchmark` only) |

A dimension that has no defined scope for a profile (for example `geographic_verification` on documentary assertions
or waveforms) is refused with `UnsupportedRequest`. So is `unit_verification` on `supplier_benchmark`: no governance
target can verify the unit of a predicted value. The `measurement_validity_*` dimensions of a benchmark concern its
measured value only.

### Required variables

`distance_m` comes from the distance profile's own current result. `hole_count` must be stated by evidence that is
*current* (not superseded, mixed, missing or unresolved), not rejected or disputed by a decision on the assertion, its
source or its event association, and a whole non-negative number. Otherwise the row is excluded with
`missing_…`, `conflicting_…`, `invalid_…`, `required_variable_blocked:` or `required_variable_not_current:`. Values are
never chosen between and never rounded.

Blocking review flags apply to the row's event and to **every** source that supports the row.
## Examples

Historical documentary exploration:

```python
from abc_pipeline import research

con = research.explore(database)
print(con.execute("SELECT notice FROM exploratory_notice").fetchall())
con.execute("""SELECT quantity_id, unit_status, numerical_status, count(*) AS items
               FROM exploratory_observations GROUP BY ALL ORDER BY ALL""").df()
con.execute("""SELECT sheet_name, measurement_date, vibration_reported_value, vibration_unit_status, quality_flags
               FROM historical_measurements ORDER BY ALL""").df()
```

Primary PPV, and why targets were excluded:

```python
primary = research.validated(database, "primary_ppv", governance=governance)
print(primary.status, primary.metadata["operational_status"], primary.metadata["n_included"])
frame = primary.to_pandas()
print(primary.metadata["reason_code_counts"])
primary.duckdb().execute("SELECT key, reasons_json FROM excluded ORDER BY key").df()
```

Distance and vibration (no curve is fitted and no scaled-distance law is assumed):

```python
pairs = research.validated(database, "distance_vibration", governance=governance)
pairs.duckdb().execute("SELECT distance_m, value_in_s FROM dataset ORDER BY distance_m").df()
```

Sampled and physically qualified waveforms:

```python
sampled = research.validated(database, "waveform_sampled", governance=governance)
for row in sampled.rows:
    samples = sampled.load_waveform(row["waveform_id"])      # verified against the registered content
physical = research.validated(database, "waveform_physical", governance=governance)
physical.to_pandas()
```

Retrospective supplier benchmark (predictions never replace measurements):

```python
benchmark = research.validated(database, "supplier_benchmark", governance=governance)
benchmark.duckdb().execute("SELECT provider_label, predicted_in_s, measured_in_s FROM dataset").df()
```

Export, then check later whether it is still what validated access serves, and reproduce it as it was:

```python
primary.export(export_dir)
check = research.check_export(export_dir, database, governance=governance)
print(check["data_intact"], check["exclusions_intact"], check["metadata_intact"])
print(check["content_intact"], check["reproducible"], check["current_status"], check["reason"])
earlier = research.reproduce(database, "primary_ppv", primary.metadata["snapshot_id"])
print(earlier.metadata["operational_status"])     # historical: not a present qualification
```

## An empty result, and refusals

An empty dataset is a valid answer:

| `status` | meaning |
|---|---|
| `ok` | rows are served |
| `empty_population` | there is nothing of this kind to qualify |
| `missing_required_evidence` | candidates exist and wait for evidence or a verification |
| `no_candidate_qualified` | every candidate is excluded |

| raised | meaning |
|---|---|
| `ApprovalMissing` | missing or inapplicable scientific approval |
| `IntegrityError` | snapshot, files, governance or currency cannot be established (including governance changed since the last ingestion: ingest again) |
| `SpecificationError` | the specification is not well formed |
| `UnsupportedRequest` | schema 3 database; unknown specification or variable; a quantity restriction or verification the profile cannot enforce; older rule set |

All derive from `research.ResearchError`.

## Metadata, exports and reproducibility

`metadata` holds: mode, operational status and the reasons it is non-operational, database kind, snapshot id, schema
version, rule set and rules hash, specification and its hash, grain, canonical units, evidence fingerprint (hash of the
snapshot's table hashes), governance state hash, policy hash and sequence numbers, authority disclosures, the approval
used, selection parameters, included, excluded and not-applicable counts, reason-code counts, columns,
`dataset_sha256` (content identity of the rows), pipeline version and generation time.

An export is `dataset.parquet`, `excluded.json` and `metadata.json`. The metadata carries an `integrity` block with the
hash of the exclusion report and the hash of the metadata itself. **Identity fields** are everything except the
generation time (not hashed) and, when datasets are compared, the pipeline version.

`check_export` answers five questions separately:

| field | question |
|---|---|
| `data_intact` | are the rows and columns those recorded? |
| `exclusions_intact` | is the exclusion report (observations and reasons) the one written? |
| `metadata_intact` | is the scientific metadata unaltered, and are its specification and rules hashes right? |
| `reproducible` | does the database still give the same rows, exclusions and scientific metadata for that snapshot? |
| `current_status` | `current`, `same_values_new_context`, `superseded` or `not_established` |

`content_intact` is the conjunction of the first three; if it is false nothing else is evaluated. `current` means
validated access gives this export today in **every** identity field. `same_values_new_context` means the included and
excluded observations are the same but something else moved (snapshot, governance, approval, evidence, rules, access
mode); `reason` names the fields. A historical reproduction can therefore never be `current`.

The hashes detect damage and partial edits. They are not signatures: an export rewritten consistently is only caught by
the comparison with the database (`reproducible`). An export written before this format has no `integrity` block and is
reported as not verifiable.

`reproduce` uses the rules and the embedded governance of the requested snapshot. For a snapshot evaluated under `er3`
it uses the `er3` form of the named specification and says so in `metadata["rule_set_note"]`: `er3` accepted waveform
units of the wrong quantity and numbers outside the range of the output type. An `er3` dataset is history; validated
access refuses `er3` specifications. Reproduction applies the current access checks, so a row that depended on a
requirement that was previously not enforced is excluded now and the difference is reported.

An export is a dated copy: after a retraction, revocation or new evidence it does not update itself, so check it before
reusing it. Everything runs locally; no external service is called.
## What has been verified (2026-12-14, local; not an independent review)

With synthetic evidence and a synthetic approval, each of the eight specifications serves its expected rows, and the
refusals above are tested (`tests/test_m7_research.py`), including a verification made stale by changed evidence. An
altered waveform file was refused in a separate synthetic check. On the actual evidence all eight are refused with
`ApprovalMissing`: no analysis is approved. No dataset has ever been served from real evidence.

After a rollback the database is pinned: validated access and command-line ingestion both refuse until it is published
again with `unpin` (`M7_MIGRATION_PLAN.md`, section 6).

## What is not here

No statistical acceptance threshold, minimum sample size, outlier rule, source priority or model. Those are research
decisions, made and recorded by the people who own the analysis.
