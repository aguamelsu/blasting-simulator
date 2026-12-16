# M7 release `m7-release-1` (2026-12-16)

Milestones M0 to M7 have completed technical implementation and acceptance (owner's declaration of 2026-12-16).
This is a **software release**. Production has not been migrated, no real governance exists, and no analysis of real evidence is approved.

## 1. Release identity

| Item | Value |
|---|---|
| tag | `m7-release-1` (annotated). The release commit is `git rev-parse "m7-release-1^{commit}"` |
| implementation commit | `d75fa53eca635f655fd3b9a48e4b27dcae05c858` (M7 R4, its addendum and D-1); the release commit adds only documentation |
| branches | `main` and `m7-r4-review` at the release commit |
| production schema | `6` (`e82136cb...eb16d`) |
| eligibility rule set | `er5` |
| comparison method set | `cm5` (corrected definition, `d60017ceb9daf162...`) |
| extractors | `instantel_pdf-5`, `nomis_pdf-2`, `blast_report_pdf-2`, `register_xlsx-3` |
| interpreter | CPython 3.15.1, packages pinned in `pipeline/requirements.txt` |

On 2026-12-16 the owner formally accepted schema 6, `er5`, corrected `cm5`, `instantel_pdf-5` and the previously approved governance and
research access methodology, and authorized commit, merge, tag and push. That authorization does **not** cover production deployment or
organisational scientific authorization.

## 2. Milestones

| Milestone | Recorded in |
|---|---|
| M0 | no separate record in this repository |
| M1 to M3 | `3408572` |
| M4 (A design, B to E) | `M4A_ARCHITECTURE.md`; `ec90172`, `8ef15d0`, `cc87720`, `5259dbd` |
| M5 | `433958c`, `180c909` |
| M6 | `ef5c74d` |
| M7 | `769c7ef` (R3), `d75fa53` (R4, addendum, D-1), this release |

## 3. Verification of the released implementation

| Check | Result |
|---|---|
| full suite on the tree committed as `d75fa53` (2026-12-16, private register copies read-only) | 1384 passed, 0 failed, 0 skipped |
| independent reviewer manifests (2026-12-15) | baseline 111/111; post-approval 5/5; original R3 manifest 29/30 (the reviewer's own F-03 hypothesis) |
| 24 challenge scenarios, C04/C17, supplemental C11/C12, positive controls (2026-12-15) | pass |
| production-backup rehearsal on a restored copy (2026-12-15) | 14/14 |
| migration procedure commands run as written, rehearsal kind (2026-12-16) | pass; same migration target as the rehearsal |
| fresh clone of the release branch, no private data, line-ending conversion on (2026-12-16) | 1363 passed, 0 failed, 20 skipped |

Reports: `M7_R4_*`, `M7_D1_CORRECTION.md`, `M7_MIGRATION_PLAN.md`. Confidential evidence, logs and archives stay on the owner's computer,
outside Git.

## 4. Policy after release

No further pipeline development is authorized unless an operational defect is demonstrated.

## 5. Obtaining the release on another computer

```powershell
git clone <origin URL> abc-pipeline          # private repository: sign in with an account that has access
cd abc-pipeline
git checkout m7-release-1                    # or stay on main
py -3.15 -m venv .venv
.venv\Scripts\python.exe -m pip install -r pipeline\requirements.txt
cd pipeline
..\.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider    # fresh clone: 1363 passed, 20 skipped
```

The 20 skips are the tests that need private data (production database, event folders, registers or private expectations).

Git carries code, tests, documentation and frozen schemas. It does **not** carry `pipeline/data`, `pipeline/raw_data`, the historical
registers, governance, decisions, `pipeline.toml`, private test expectations or the rehearsal evidence; move what is needed by private
means only, then run `verify --all-snapshots` and check that `CURRENT.json` names `52afa2fb49728ad2`. Keep the root `.gitattributes`.
Two CSV files under the root `data/` folder were committed before this pipeline existed and are still tracked; removing them is a separate
decision.

## 6. Remaining steps to production

1. Initialise the real governance ledger with real people (`M7_GOVERNANCE_GUIDE.md`); written appointments first.
2. Organisational acceptance of schema 6, `er5` and `cm5`.
3. Written authorization naming source, destination and backup locations.
4. No ingestion running; destination on a local disk outside cloud synchronisation.
5. From the tag: record the live state, back up, verify, trial-restore, then
   `migrate ... --kind production --confirm "MIGRATE PRODUCTION SCHEMA 3 TO 6"` (`M7_MIGRATION_PLAN.md`).
6. Set `database_dir`, ingest twice, and have an authorised person review `evidence changes`.

## 7. Starting scientific research

Exploratory research needs no production migration and no approvals:

```python
from abc_pipeline import research
con = research.explore(database)     # a development or governed database of schema 4.dev-m7.3 or 6
```

Every result is labelled `exploratory_not_validated`: the views contain invalid, unresolved, conflicting and unapproved evidence.
`database` is a rehearsal or development database. Creating a new one needs an initialised, **isolated development** ledger
(`INGESTION.md`), never the real one.

Confirmatory research uses `research.validated(...)` (`M7_RESEARCH_ACCESS.md`). It refuses until (a) the real ledger exists, (b) a person
with `engineering_authority` approves the analysis specification and rules, and (c) authorised people have recorded the verifications the
specification requires. Statistical thresholds, minimum sample sizes, outlier rules and models are not part of the pipeline; they are
research decisions to be made and recorded by the people who own the analysis.
