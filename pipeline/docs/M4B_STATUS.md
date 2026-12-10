# Milestone 4B - status record

| | |
|---|---|
| Status | **Approved on 2026-12-10** by the independent technical reviewer, including revisions R2 and R3 and the final QA investigation. |
| Scope | M4B.1-M4B.4 as approved in `M4A_ARCHITECTURE.md` (revision 3 + Addendum A): frozen historical schemas, governance storage (decision ledger, authority registry, policy adoption), recovery and backup, development database. |
| Development schema | `4.dev-m4b.1` (development databases only; never published to `pipeline/data/`) |
| Production database | schema 3, `CURRENT.json` -> snapshot `52afa2fb49728ad2`; not migrated |
| Real governance | none initialised; no real authority record or decision exists |
| Next stage | M4C is **not** authorised; it needs separate approval |

## Review findings

| Id | Finding | Closed by | Status |
|---|---|---|---|
| B01 | Restoration could discard committed governance history | R2 (`backup.restore` history comparison, witness heads, explicit loss acceptance) | closed |
| B02 | Recovery published a new head before validating the full candidate | R2 (recovery transaction, `recovery_incomplete`, `complete_interrupted_recovery`) | closed |
| B03 | Policy-only recovery dropped uncommitted log tails without evidence | R3 (`restore_policy_file` refused while any log has an uncommitted tail) | closed |

Details: `M4A_ARCHITECTURE.md` Addendum A.8 and `GOVERNANCE.md`.

## Evidence

The two categories are kept apart on purpose.

**Independently inspected or reproduced (by the reviewer).**
* B01, B02 and B03 were found by the reviewer; B03 was demonstrated with the reviewer's own reproduction.
* The reviewer inspected the corrected source for R2 and R3 and the final QA report, and accepted them.

**Reported from local test execution (implementer's machine, Windows; not independently re-run).**
* Synthetic suite: 350 test cases (`python -m pytest -m "not integration"`).
* Private integration suite: 9 test cases against the local production database, read-only (`-m integration`).
* R3 regression tests: all 11 passed (`tests/test_governance_recovery_r3.py`).
* Final QA: 10 of 11 full synthetic suite runs passed (5 consecutive runs + 6 runs with a read-only rename probe).
  The one failure was an intermittent Windows file-sharing violation (WinError 32) in the earlier M2 test
  `tests/test_m2_pipeline.py::test_failure_while_writing_waveform_parquet_leaves_nothing_behind` (see D08).
* That test passed in 40 isolated runs; 400 synthetic write-verify-rename cycles of `waveforms.store_waveform`
  produced no sharing violation.
* `verify --all-snapshots`: all 4 production snapshots verified.
* Byte-level baseline (SHA-256, size, mtime) of the 87 production files under `pipeline/data` and
  `pipeline/raw_data`: unchanged.

The intermittent failure is **not** resolved; it was not reproduced in isolation and its file holder was not
identified. An on-access security scanner is active on the test machine and is a plausible, unconfirmed cause.

## Technical debt

| Id | Item | Deferred to |
|---|---|---|
| D08 | Transient Windows file-sharing violations during atomic waveform publication | M5 |

**D08 — Transient Windows file-sharing violations during atomic waveform publication.**
`waveforms.store_waveform` writes and verifies a temporary parquet file and then publishes it with `os.replace`. When an
external or otherwise unidentified holder keeps the new file open, the rename can fail with WinError 32. The pipeline
reportedly preserves transactional integrity in that case (nothing partial is published, an open parse failure is
recorded and the next run retries), but the waveform may temporarily not be published. Observed once in 11 full suite
runs during M4B final QA; not reproduced in 40 isolated runs. Not corrected in M4B.

Potential remediation (M5): narrowly scoped bounded retries of the rename, explicit logging of each retry, deterministic
fault-injection tests, and verification that permanent failures are still handled safely.

Earlier technical-debt items (D01-D07) are not reproduced in this document.
