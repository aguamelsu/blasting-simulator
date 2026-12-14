# M6 guide - ingesting and qualifying historical evidence (development only)

Everything here runs against an isolated **development** database. Production ingestion does not read historical
registers. Run commands from `pipeline/` with the repository virtual environment (`..\.venv\Scripts\python.exe`).

## 1. Configure a development environment
Choose a folder **outside the repository** and keep these separate (none inside another):

| Setting | Option / variable | Content |
|---|---|---|
| raw root | `--raw-dir` / `ABC_PIPELINE_RAW_DIR` | one folder per event (use copies) |
| registers | `--register-dir` / `ABC_PIPELINE_REGISTER_DIR` | registers and documents belonging to no event |
| database | `--dev-dir` / `ABC_PIPELINE_DEV_DIR` | development snapshots |
| output | `--output-dir` / `ABC_PIPELINE_OUTPUT_DIR` | any unused folder, never the production data folder |
| governance | `ABC_PIPELINE_DECISIONS_DIR`, `ABC_PIPELINE_GOVERNANCE_DIR` | see below |

The same keys may be set in a TOML file passed with `--config`.

Development ingestion needs an initialised ledger. Until the organisation approves real governance, use only a
synthetic ledger with no engineer and no decision (all evidence stays unverified):

```powershell
$env:PYTHONPATH = ".;tests"
..\.venv\Scripts\python.exe -c "import sys, pathlib; from governance_fixtures import Clock, new_store; new_store(pathlib.Path(sys.argv[1]), Clock(), name='gov')" <env>
Remove-Item Env:PYTHONPATH
$env:ABC_PIPELINE_DECISIONS_DIR  = "<env>\gov\decisions"
$env:ABC_PIPELINE_GOVERNANCE_DIR = "<env>\gov\governance"
```

## 2. Ingest
```powershell
..\.venv\Scripts\python.exe -m abc_pipeline ingest --raw-dir <env>\raw --register-dir <env>\registers --dev-dir <env>\dev --output-dir <env>\unused --dry-run
..\.venv\Scripts\python.exe -m abc_pipeline ingest --raw-dir <env>\raw --register-dir <env>\registers --dev-dir <env>\dev --output-dir <env>\unused
```
Running it again on unchanged input publishes nothing. A file written within the last few seconds is reported as
`deferred` and is read by a later run (the settle window; `--settle-seconds`): check the `deferred` count before relying
on a snapshot. Once a database holds registers, keep giving the same register directory: ingestion refuses to run without
it, and refuses when the directory holds no file at all, so evidence cannot silently disappear. If every historical file
really was removed, add `--allow-empty-root`. Replacing a file keeps the earlier content as `superseded`; removing it
keeps it as `missing`.

What is read: register workbooks (recognised by a header row with bank, date and vibration columns, whatever the file
name) cell by cell; other files in the register directory are registered with provenance, and only those an existing
extractor reads yield assertions. Nothing is derived from an instrument export or report that belongs to no event.

## 3. Inspect and verify
```powershell
..\.venv\Scripts\python.exe -m abc_pipeline status --dev-dir <env>\dev
..\.venv\Scripts\python.exe -m abc_pipeline verify --dev-dir <env>\dev --all-snapshots
```
`verify` exits 0 when snapshots, derived tables and referenced files are intact.

## 4. Trace a value to its source
Tables are Parquet files under `<env>\dev\snapshots\<snapshot id>\`; `CURRENT.json` in `<env>\dev` names the current
one. In a Python session started from `pipeline/` (read-only, fully verified):

```python
from pathlib import Path
from abc_pipeline import devstore
t = devstore.inspect(Path(r"<env>\dev"))["tables"]
for a in t["field_assertions"]:
    if a["field_name"].startswith("register.vibration"):
        print(a["source_id"][:12], a["locator"], a["value_original"], a["unit_original"], a["parser_version"])
```
`locator` is the worksheet and cell; `source_registry` gives the file for `source_id`; `source_paths` says where that
content is now; `historical_measurements.original_values_json` holds every cell and header of the row.

## 5. Qualify units and quantities
* A unit is established when the source states it (or a documented rule supplies it). A header without a unit stays
  `unconfirmed`; do not edit the workbook to add one. Obtain the primary record.
* A quantity is established only when the source defines it. "Vibration" or "PPV" alone is not a component PPV, a
  maximum component PPV or a vector sum.
* Human verification (`unit_verification`, `measurement_validity_*`) is a governance decision; it cannot supply a unit
  that is absent. No decision may be recorded until real governance is approved.

## 6. Associations
Events come from event folders, deployments and recordings from M4D (`IDENTITY.md`, `GOVERNANCE.md`). Register rows are
not associated with any of them, and there is currently no operation that does so. An instrument export that belongs to
an event must be placed in that event folder, by someone who can state that it belongs there.

To see what each table says about one value: `measurement_characteristics` (`unit_status`, `quantity_id`,
`quantity_status`, `evidence_role`), `recordings` and `recording_deployment_effective` (identity and association) and
`eligibility_results` / `eligibility_reasons` (status and reason codes per target).

## 7. Unresolved and competing evidence
The assessment lists, under "To be confirmed by the responsible engineer", each open item with its grain and count.
Competing values between files are both kept. Nothing is averaged, ranked or replaced by the newest. A negative or
non-finite maximum component PPV, or one computed from such a component, is preserved but never becomes an observation.

Compilation rows that no year sheet reproduces are `register.unresolved_compilation_row` assertions; repeated or
unrecognised columns are `register.repeated_column`, `register.unresolved_*_column` and `register.unrecognised_column`.
Resolve them from a primary record, not by editing the workbook.

**Using results for current research.** `eligibility_results.status` is the historical scientific qualification. Filter
current research on `current_research_status` = `eligible`; `evidence_currency` says why a result differs. The `pop.*`
and descriptive populations accept negative and non-finite stated values: check numbers before computing statistics.

## 8. Supplier predictions
`predictions` holds what a document states: provider (only when named), value, unit and quantity when written, and the
row description. A prediction of unidentified origin stays unresolved and is never a benchmark.
`prediction_pairings` stays empty until an authorised person documents and verifies a pairing. A nearby or similar value
is not a pairing. Predictions are benchmarks, never measurements. A supplier document that no extractor reads (for
example predictions printed as images) appears only as a registered source; the assessment counts such documents under
`current_historical_documents_registered_only`.

## 9. Population assessment
```powershell
..\.venv\Scripts\python.exe -m abc_pipeline assess --dev-dir <env>\dev --out <env>\assessment
```
Writes `population_assessment.json` and `.md` (detailed: keep private, out of Git and out of review archives) and
`population_assessment_aggregate.json` and `.md` (counts only; still derived from real evidence, so keep them out of
Git and share them only with the reviewer). Every figure names its grain; do not add figures of different grains.

## 10. Private integration tests
```powershell
$env:ABC_PIPELINE_M6_REGISTER_DIR = "<env>\registers"
..\.venv\Scripts\python.exe -m pytest -m integration -rfEs --tb=no -p no:cacheprovider
```
`--tb=no` avoids printing real values when an assertion fails.

## 11. Prohibited until organisational approval or M7
Initialising real governance, registering engineers, recording verifications or pairings of real evidence, migrating or
publishing production, treating `er1` or `er2` results as approved research data, and fitting or evaluating prediction models.
