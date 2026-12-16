# M7 production migration plan: schema 3 to schema 6 (rule set er5, comparison method set cm5)

> **Current operational instructions: schema 6, rule set `er5`, comparison method set `cm5` (corrected definition,
> hash prefix `d60017ceb9daf162`), `instantel_pdf-5` or later.** The independent reviewer approved these on 2026-12-15
> (M7 R4, its addendum and the D-1 correction). Schema 6 (`v6.json`, development id `4.dev-m7.3`) has the tables of schema 5; only the
> pattern of `eligibility_results.result_id` changes (`er5_...`). Schema 5 (`v5.json`) and `er4` are frozen unchanged and
> superseded; schema 4 likewise. Section 7 keeps the **schema 5 rehearsal of the R3 code as historical evidence**,
> unchanged. Section 8 holds the schema 3 -> 6 rehearsal on a backup copy of the production database.

**Not authorized and not executed on production.** This describes the procedure; production migration needs its own
written approval. It was rehearsed on a restored backup copy (sections 7 and 8).

## 1. Shape of the migration

Side by side. The schema-3 database is **only read**; a new governed database is built in another directory and appears
by one atomic rename after verification. Publication is one configuration setting (`database_dir`); rollback is removing
it. Schema 6 has the tables of `4.dev-m7.3`; its frozen definition is `abc_pipeline/schema_history/v6.json`
(`schema_definition_sha256` `e82136cb2c9ee877...eb16d`). It is the production schema approved for final acceptance.
The earlier candidates `4` (`v4.json`) and `5` (`v5.json`) are frozen unchanged and superseded: databases written with
them stay readable and reproducible, and no new database is written with them.

Carried unchanged: source identities, occurrences, assertions, original values and units, measurements, predictions,
waveform content, engineering assets, extraction cache. Every schema-3 table must hash exactly as in the source
manifest, or nothing is published. Added: derived tables (comparisons, identity, eligibility under `er5`, comparison methods `cm3`, `cm4` and `cm5`, governance),
`migration_provenance.json` (source and target snapshot ids, table hashes, schema hash, governance state hash, files
copied, code version, time). Historical schema-3 snapshots are **not** rewritten: they stay in the old directory, which
is kept. Nothing unresolved becomes qualified.

## 2. Preconditions and approvals (all required)

| # | Precondition | Who |
|---|---|---|
| P1 | Independent technical acceptance of M7 | reviewer |
| P2 | Fictional-event acceptance exercise passed | reviewer |
| P3 | M7 committed and tagged; the run uses exactly that commit | owner |
| P4 | Real governance initialized with real people and grants (`M7_GOVERNANCE_GUIDE.md`); no `synthetic` identity | authorised organisation |
| P5 | Schema 6, eligibility rules `er5` and comparison method set `cm5` accepted for production use (reviewer approval 2026-12-15; the organisation's own acceptance is still needed) | organisation |
| P6 | Written production migration authorization naming source, destination and backup locations | owner |
| P7 | No ingestion running; synchronisation folders complete; destination on a local disk, outside any cloud-synced folder | operator |

Analysis specifications need **not** be approved to migrate: without approval validated access simply refuses.

## 3. Backup (before anything else)

Git is not a backup of this system: databases, originals, registers, governance records and configuration are not in it.

```
python -m abc_pipeline backup create --out <BACKUP> --part database=<schema-3 output dir> --part raw=<raw dir> --part registers=<register dir> --part decisions=<decisions dir> --part governance=<governance dir> --part config=<pipeline.toml>
python -m abc_pipeline backup verify --path <BACKUP>
python -m abc_pipeline backup restore --path <BACKUP> --out <TRIAL RESTORE>
python -m abc_pipeline verify --output-dir <TRIAL RESTORE>\database --raw-dir <TRIAL RESTORE>\raw
```

Omit a part that does not exist. The database part includes snapshots, `CURRENT.json`, waveforms, assets and the
extraction cache. The backup manifest records every file hash, the frozen schema hashes and the rule hashes of the code
that made it; rules and schemas themselves are restored from the tagged commit (P3). `backup verify` fails when a
recorded or stored definition is missing from or different in the running code (verify and restore such a backup with
the version that made it), when a part is missing or is not of its recorded type, and when anything else is in the
backup directory. A backup made before a later definition existed does not need it. Empty *parts* are preserved;
empty sub-directories inside a part are not recorded. The manifest is not signed. Copy the verified backup to a second
physical location. It holds confidential evidence.

## 4. Migration and validation

From `pipeline/`:

```
python -m abc_pipeline verify  --output-dir <SCHEMA3> --raw-dir <RAW>
python -m abc_pipeline migrate --output-dir <SCHEMA3> --raw-dir <RAW> --database <NEW> --kind production --confirm "MIGRATE PRODUCTION SCHEMA 3 TO 6"
python -m abc_pipeline verify  --database <NEW>
python -m abc_pipeline assess  --database <NEW> --out <REPORTS>
```

Accept only if: `verify` reports `OK (schema 6, ...)` with all referenced files intact; the reported preserved table
count matches the source manifest; the assessment's counts agree with the schema-3 counts; no observation is qualified
that no authorised person verified; a second migration into another empty directory gives the **same target snapshot
id**.

`migrate` refuses: a damaged source, a non-empty or overlapping destination, kind `production` without the confirmation
text, synthetic identities, synthetic-marked source paths, and `SYNTHETIC_DATA.txt` anywhere in the source database, raw
or register directory.

## 5. Expected state transitions

1. After `migrate`: the new database holds one snapshot; the old one is unchanged; nothing uses the new one yet.
2. Publication: set `database_dir = "<NEW>"` in `pipeline.toml`. `ingest`, `status`, `verify`, `assess` now use it; the
   schema-3 database receives no further updates. Existing readers of schema 3 (`abc_pipeline.query`, `access`) keep
   reading the frozen old data; research moves to `abc_pipeline.research`.
3. **First ingestion after publication** re-extracts sources whose cached extraction predates the M5 extraction profile.
   In the rehearsals all six event files were re-extracted under the final extractor versions (`instantel_pdf-5`,
   `nomis_pdf-2`, `blast_report_pdf-2`): no value changed; extractor version labels changed; a changed interpretation is
   reported per source. Review the run report (`evidence changes`, `eligibility` lines) before accepting: removed
   assertions must be zero unless explained.
4. It then adds the historical sources if `register_dir` is configured (new evidence: register rows and sheet cells,
   historical measurements and predictions; none is qualified without verification).
5. A second ingestion publishes nothing.

Dry run first: `python -m abc_pipeline ingest --dry-run`.

## 6. Rollback and recovery

Roll back (before or after publication) if verification fails, counts disagree, or evidence is missing: remove
`database_dir` from `pipeline.toml`. The schema-3 database is exactly as before. Keep the failed directory for
diagnosis. Decisions recorded in the governance ledger are independent of the database and are **not** rolled back.

| Failure | Recovery |
|---|---|
| `migrate` interrupted or killed | no destination appears; the next run removes the staging folder and starts again |
| ingestion interrupted | the previous snapshot stays current; run it again |
| a bad later snapshot | `devstore.rollback(<NEW>, <snapshot id>, reason=...)`: pins an earlier snapshot; validated access and command-line ingestion refuse while pinned |
| resuming after that rollback | there is **no command** for it: `devstore.rebuild(<NEW>, devstore.inspect(<NEW>, <snapshot id>)["tables"], <GovernanceStore>, <run id>, unpin=True)` republishes a chosen snapshot's evidence under the current ledger |
| lost or damaged database or sources | `backup restore` into a new directory, `verify`, then point `database_dir` at it |
| lost or damaged governance | restore the ledger from the backup; see `GOVERNANCE.md` (heads and witnesses). Never initialize a new ledger over a lost one |

Publication is final when: the operator records the snapshot id, the provenance file and the assessment with the
authorization, takes a new backup including `<NEW>`, and keeps the pre-migration backup and the schema-3 directory.

## 7. Historical evidence: rehearsal of the final R3 code against schema 5 (2026-12-15, copy of production, synthetic ledger without engineer or decisions)

*Kept unchanged as historical evidence. Its destination (schema 5, `er4`) is superseded by schema 6 / `er5`.*

Source: schema 3, snapshot `52afa2fb49728ad2`. Destination: **schema 5** (rule set `er4`), snapshot `859685c1e86bf93d`
(kind `rehearsal`). Production confirmation text: `MIGRATE PRODUCTION SCHEMA 3 TO 5`. The R2 rehearsal (schema 4, snapshot
`9a92bdacb39f9be0`) belongs to the reviewed archive and is superseded.

| Check | Result |
|---|---|
| migrate with the documented command | 16 schema-3 tables preserved; 1 waveform, 9 assets, 6 cache files |
| second migration | same target snapshot id `859685c1e86bf93d` |
| migrate onto an existing database; production kind without confirmation; with confirmation but a synthetic ledger | refused |
| source whose current snapshot is an actual schema-2 one | refused, no destination |
| damaged source | refused, no destination, no staging folder left |
| raw directory with `SYNTHETIC_DATA.txt` at its root, production kind with the correct confirmation (M7 R3 gap) | refused ("marked synthetic"), nothing written |
| verify, backup (five parts), backup verify, restore, verify of the restored database | passed |
| backup with a tampered part name or an altered file | verify/restore refused, nothing written |
| backup manifest with an altered `er4` hash (M7-05) | verify refused ("rule set er4"), restore refused, nothing written |
| backup whose empty directory part was removed (M7-06); the same backup before removal | verify refused ("part 'nothing': its directory is missing"); the intact one verified; restore refused, nothing written |
| restore destination inside the backup | refused |
| incremental ingestion with the historical sources, then again | published once (`344f5253d9e9c727`, schema 5), then nothing |
| `database_dir` set, then removed | `verify` reads schema 5, then schema 3 `52afa2fb49728ad2` again |
| rollback to the migrated snapshot, then unpin by rebuild | pinned database refused validated access and ingestion; rebuild returned to the previous snapshot |
| schema-3 rows and measurement values after ingestion | none lost, none changed |
| eligibility status counts against a fresh build of the same originals | identical |
| historical snapshots of the copy (schemas 1, 2, 3) | readable |
| schema-3 copy and live production directory | byte-identical |

The additional script reported 33 of 33 checks passed. A backup made by the reviewed R2 code (schema 4) still verifies and
restores with the R3 code (private check, 6 governed databases of R2 verified).

Not rehearsed: a `production`-kind migration (it needs real governance), restore on another computer, and future data
volume. An interrupted migration or backup is tested with synthetic data (`tests/test_m7_migration.py`), not by killing a
process.

## 8. Rehearsal on a restored backup of the production database: schema 3 to schema 6 (M7 final release candidate)

Authorised by the owner after the reviewer's approval of schema 6, `er5`, corrected `cm5` and `instantel_pdf-4`, then repeated with `instantel_pdf-5` (finding D-1, below). The live
production database, raw folder and registers were only read; the migration ran on a restored copy with `--kind
rehearsal`; the production confirmation text was never used. The detailed report, hashes and numbers are confidential
and kept **outside Git** (local rehearsal folder named in the release report).

| Check | Result |
|---|---|
| source snapshot / schema | `52afa2fb49728ad2`, schema 3 |
| backup (database, raw, registers), verify, restore into a separate directory | passed; restored copy byte-identical to the source |
| live production before and after (content hashes, sizes, modification times) | identical |
| migration `--kind rehearsal` of the restored copy | schema 6, rule set `er5`, method sets `cm3`/`cm4`/`cm5`, 16 tables preserved, waveform, asset and extraction-cache files preserved |
| second migration into another directory | same target snapshot id |
| `--kind production` without the confirmation text | refused |
| first incremental ingestion (final extractors, historical registers added) | published once; **no original assertion removed, no original measurement value changed, no eligibility status of a pre-existing result changed**; unchanged documents are extracted again because their extractor version changed, and the earlier version's evidence stays in its snapshot |
| second unchanged ingestion | nothing published |
| research | exploratory access works; validated access refused for all eight specifications (no approvals) |
| post-migration backup, restore; rollback pin, refusal, unpin; removing `database_dir` | passed; schema-3 database unchanged |

**Finding D-1 (resolved by `instantel_pdf-5`, see `M7_D1_CORRECTION.md`).** The first rehearsal (`instantel_pdf-4`) removed
three original assertions (`sensor_check_result.Tran/Vert/Long`) of the real Instantel report and raised `PARTIAL_EXTRACTION`,
because that report prints a check mark before each Sensor Check status and the strict positional rule counted the marks as
extra tokens. `instantel_pdf-5` treats a closed list of check and cross marks, directly before a status word and consistent
with it, as formatting; any other content stays verbatim evidence. **Repeat of the rehearsal from a fresh verified restore
(same procedure, `instantel_pdf-5`): 14 of 14 checks passed.** The three Sensor Check assertions are preserved with identical
field, value and locator; no original assertion was removed; no original measurement, derived maximum or eligibility outcome
changed; the first rehearsal's evidence is kept as historical evidence (it showed the defect).

### Production procedure (summary; exact commands in the release report)

1. Preconditions P1 to P7; branch merged and tagged; `main` equals the verified commit; full test run recorded.
2. Backup (section 3), verify, restore to a trial directory, verify the restored copy; record the hashes of the live
   database before anything else.
3. `migrate --kind production --confirm "MIGRATE PRODUCTION SCHEMA 3 TO 6"` into an empty local directory.
4. `verify --database <NEW>`; second migration into another directory must give the same snapshot id.
5. Set `database_dir`; `ingest --dry-run`; `ingest`; review `evidence changes`; a second `ingest` must publish nothing.
6. Record snapshot ids and provenance; new backup including `<NEW>`; keep the schema-3 directory and the pre-migration
   backup.
7. Roll back by removing `database_dir` (section 6) if any check fails.
