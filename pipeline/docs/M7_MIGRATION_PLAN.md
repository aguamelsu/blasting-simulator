# M7 production migration plan: schema 3 to proposed schema 5

**Not authorized and not executed.** This describes the procedure; production migration needs its own written approval.
It was rehearsed on a copy (section 7).

## 1. Shape of the migration

Side by side. The schema-3 database is **only read**; a new governed database is built in another directory and appears
by one atomic rename after verification. Publication is one configuration setting (`database_dir`); rollback is removing
it. Schema 5 has the tables of `4.dev-m7.2`; its frozen definition is `abc_pipeline/schema_history/v5.json` and it stays
*proposed* until approved. It is the production schema proposed for final acceptance. The reviewed candidate `4`
(`v4.json`) is frozen unchanged and superseded: rehearsal databases written with it stay readable and reproducible,
and no new database is written with it.

Carried unchanged: source identities, occurrences, assertions, original values and units, measurements, predictions,
waveform content, engineering assets, extraction cache. Every schema-3 table must hash exactly as in the source
manifest, or nothing is published. Added: derived tables (comparisons, identity, eligibility under `er4`, governance),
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
| P5 | Schema 5 and eligibility rules `er4` accepted for production use | organisation |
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
python -m abc_pipeline migrate --output-dir <SCHEMA3> --raw-dir <RAW> --database <NEW> --kind production --confirm "MIGRATE PRODUCTION SCHEMA 3 TO 5"
python -m abc_pipeline verify  --database <NEW>
python -m abc_pipeline assess  --database <NEW> --out <REPORTS>
```

Accept only if: `verify` reports `OK (schema 5, ...)` with all referenced files intact; the reported preserved table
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
   In the rehearsal all six event files were re-extracted: no value changed; extractor version labels changed, one
   reported as a changed interpretation (the M5 NOMIS extractor). Review the run report before accepting.
4. It then adds the historical sources if `register_dir` is configured.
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

## 7. Rehearsal of the final R3 code (2026-12-15, copy of production, synthetic ledger without engineer or decisions)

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
