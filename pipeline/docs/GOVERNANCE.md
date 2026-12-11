# Governance layer (Milestone 4B, development)

Status: **development only**. Production ingestion (schema 3) does not use it. No real authority record, approval or
decision exists; all operational tests use synthetic identities in temporary directories. Proposed assignments (project
owner = research administrator + data reviewer; responsible engineer = engineering authority) are **pending
organisational approval**. Architecture: `M4A_ARCHITECTURE.md` rev 3 + Addendum A.

## Files (all Git-ignored)

| Path | Content |
|---|---|
| `pipeline/decisions/review_decisions.jsonl` | decision ledger (hash-chained, append-only) |
| `pipeline/governance/authorities.jsonl` | authority registry (persons, grants, revocations, policy adoptions, recoveries) |
| `pipeline/governance/HEAD.json` | the commit point: committed head of both logs + adopted policy hash, itself chained |
| `pipeline/governance/policy.toml` | working copy of the adopted policy (must equal the adopted text) |
| `pipeline/governance/.lock` | exclusive writer lock (never broken automatically) |
| `pipeline/governance/quarantine/` | byte-exact copies of anything a recovery replaced (nothing is deleted) |

Locations are configurable (`decisions_dir`, `governance_dir`) and refused inside the output/raw directory or a
synchronised cloud folder.

## Record format
Canonical JSON `cj1` (sorted keys, no whitespace, NFC strings, no floats: `int:N` / `f64:<hex>`), one record per line.
Envelope: `log, log_id, seq, prev_hash, record_type, entry_id, recorded_at_utc, body, record_hash`. `seq 0` is a genesis
record; `prev_hash` of genesis is `sha256("abc-governance-genesis|<kind>|<log_id>")`. `entry_id` = prefix + 32 hex of
`sha256(cj1({record_type, body}))`; `submission_id` in the body makes retries idempotent (a duplicate is refused).

## Write protocol
1. take the lock; 2. re-read HEAD, both logs (committed prefix) and the adopted policy; 3. validate the record
(schema, references, authority against the registry read under the lock, fingerprint against supplied evidence);
4. append the line + fsync; 5. publish a new `HEAD.json` atomically (temp file, fsync, replace); 6. re-read and verify.
A crash between 4 and 5 leaves an **uncommitted tail**: invisible to lock-free readers (warning), a hard error for
locked readers and writers until an explicit recovery.

## Recovery (explicit, confirmation `I_REVIEWED_THE_DAMAGE_AND_ACCEPT_THIS_RECOVERY`)
| Action | When |
|---|---|
| `discard_uncommitted_tail` | torn or unwanted tail: quarantined byte-exact, log rewritten to the committed prefix |
| `commit_uncommitted_tail` | tail of complete valid chained records (durable line, lost head) whose resulting state is semantically valid |
| `rebuild_head` | `HEAD.json` missing, both logs complete and valid |
| `restore_policy_file` | `policy.toml` edited without adoption. **Precondition (R3):** neither log has an uncommitted tail; otherwise it is refused with nothing changed — resolve the interrupted write first with `discard_uncommitted_tail` or `commit_uncommitted_tail` (each of which also restores and quarantines an edited policy file in the same audited operation) |
| `complete_interrupted_recovery` | a recovery/restoration was interrupted after its plan became durable |
| `backup.restore` | anything else (broken chain, altered record, divergence, total loss) — from a verified bundle |

Committed damage is never repaired in place.

### Recovery transaction (R2, applies to every action above and to `backup.restore`)
1. **Validate before anything persistent.** Recovery metadata (`performed_by` a valid, non-automated person id;
   non-blank reasoning) is checked first. Under the lock the complete candidate state — both logs *including the
   recovery audit record*, the policy text and the new `HEAD.json` — is built in memory and validated: chains, record
   schemas, HEAD consistency, full registry replay (every entry semantically valid: grants, revocations, policy
   adoptions), adopted policy text, performer registered. Any problem refuses the operation with no file changed.
2. **Quarantine.** Every file to be replaced or removed is copied write-once into `quarantine/` and verified.
3. **Durable plan.** Candidate files are staged in `governance/.recovery/`; `PLAN.json` (sha256 and size of each
   staged file, files to remove, quarantine names, recovery entry id) is written atomically. From here the operation
   can only be rolled forward.
4. **Install and commit.** Staged files are installed, superseded extra files removed, and `HEAD.json` published:
   the state change and its audit record become committed by the same atomic HEAD replacement. The state is re-read
   and verified, then `.recovery/` is removed.

While `.recovery/PLAN.json` exists, every read and write is refused (`status()` → `recovery_incomplete`), so an
interrupted recovery never looks committed or audited, even if HEAD was already published. `recover(
"complete_interrupted_recovery")` re-verifies the staged bytes against the plan, re-validates them and finishes
step 4; a staged file that does not match the plan is refused (originals remain in quarantine; restore from a
backup). Staging debris without a plan (interruption before step 3 completed) is preserved in quarantine and the
committed state is unchanged.

### Restoration protection (R2)
`backup.restore` works only under the lock and:
* verifies the bundle and keeps the exact verified bytes in memory — those bytes, never a re-read, are installed;
* classifies the existing state as `absent` (no governance file: genuine total loss), `valid`, or `unverifiable`
  (damaged, partial, uncommitted tail, missing HEAD, incomplete recovery residue — never treated as absent);
* compares a valid state by log identity and record hashes: `identical` (no-op), `bundle_is_newer` (allowed),
  `bundle_is_prefix` / `diverged` (loss);
* requires the bundle to contain every head referenced by caller `required_heads` **and** by the snapshots and
  bundles found in the store's `witness_dirs` (configuration `governance_witness_dirs`): caller input can add
  protection but never remove it;
* refuses any loss unless `accept_loss=True`; an accepted loss is recorded in the audit record (lost sequence ranges,
  entry ids, record types and hashes per log, witness gaps, existing state) and every displaced file is preserved
  byte-exact in quarantine.

Historical inspection (`devstore.inspect`) never touches the operational state. A snapshot reaches the operational
state only through `devstore.export_governance_bundle` + `backup.restore`, with all protections above.

### Durability limits
Atomicity relies on `os.replace` and `fsync` of files. On Windows directory entries cannot be fsynced, so after a
power loss a completed rename may not be durable even though the file content is; the plan/quarantine/HEAD order
still guarantees that the state found afterwards is either the previous committed state, a refused-until-completed
`recovery_incomplete` state, or the new committed state. Network and synchronised drives give weaker guarantees and
are refused for the operational files. Initialisation needs
`THIS_IS_A_NEW_GOVERNANCE_SYSTEM`, is refused if any governance file exists, and is refused when backup targets or
development databases witness a previous governance state (restore instead).

## Authority (am1)
Roles: `research_administrator`, `data_reviewer`, `engineering_authority` (scopes, not ranks). Physical dimensions need
`engineering_authority`; `waveform_integrity` is automated-only. No self-grant; with one administrator every grant
needs an external approval reference and is flagged. A decision is authorised against the registry prefix it names
(`registry_seq` + hash) at its `recorded_at_utc`; a later retroactive revocation yields `authority_retracted`.
Disclosures (single administrator, no independent review, synthetic identities, ...) are computed from the registry and
embedded in every development snapshot.

## Lifecycle (lc1) and fingerprints (fp1, fp2)
See Addendum A.2 and A.4. `abc_pipeline.governance.engine.evaluate(ledger, registry, evidence)` is pure and
deterministic; it never modifies evidence and never creates a human decision.

**fp2 (M4C).** A versioned successor of fp1: fp1's evidence selection unchanged, plus the M4C measurement
characteristics and comparisons that involve the target, and the comparison-method hashes. It adds the target kind
`comparison` (dimension `measurement_validity_numerical`). fp1 is frozen: a decision is always re-evaluated under the
version it recorded (golden vectors in `tests/test_m4c_governance_devstore.py`). A policy selects fp2 with
`fingerprint_version = "fp2"`. Administrative columns (file names, paths, run ids, parser versions, explanatory texts)
are excluded. The fp2 definition is static (pinned hash); comparison-rule changes enter as evidence and make decisions
stale. See `MEASUREMENT_COMPARISON.md`.

**New-decision guard (M4C, `engine.new_decision_guard`, applied by `append_decision`, not waivable by
`allow_inert`).** A new decision may not use a fingerprint version older than the adopted policy's; an outcome
decision on a `comparison` requires the evidence and is refused when the comparison is `quantity_definition_unresolved`,
`unit_unresolved` or `insufficient_association`. Recorded decisions are evaluated exactly as before.

**fp3 (M4D R2).** fp2 unchanged plus recording identity evidence (candidate groups and per-document candidates,
evidence links, legacy association claims, identity rule digest); adds target kinds `recording` (deployment identity,
event association) and `recording_identity` (deployment_identity dimension: verify = one acquisition, reject =
separate acquisitions; nothing else is defined). Decision-derived identity state is never evidence. fp1/fp2 decisions
keep their interpretation. A policy selects it with `fingerprint_version = "fp3"`. With an fp3 policy the guard also
requires a `select_value` on a recording's deployment identity to name `new_deployment[:label]` or a deployment of the
recording's own event and instrument, refuses `verify`/`select_value` on a comparison whose same-acquisition reading
the identity in effect does not support, and refuses `recording_identity` decisions that are undefined (conflicting
evidence cannot be verified). Upstream `event_association` decisions gate every effective deployment association. See
`M4D_STATUS.md`.

**fp4 (M4E).** fp3 unchanged plus prediction evidence (`predictions`, `prediction_pairings`); adds the target kind
`prediction_pair` for the existing `prediction_pairing` dimension (verify = this prediction is for this deployment, reject =
it is not; the evidence is the pairing, its prediction, the paired deployment and instrument, every recording of that
deployment with the identity rule set, and the other pairings of the prediction). A prediction is a benchmark, never a
measurement. Eligibility results are derived from decisions and are never evidence; there is no eligibility decision and no
manual override. fp1-fp3 decisions keep their interpretation. A policy selects fp4 with `fingerprint_version = "fp4"`.
See `ELIGIBILITY.md` and `M4E_STATUS.md`.

## Lifecycle matrix (tested in `tests/test_governance_engine.py`)
| Situation | Earlier decision | Dimension state | Cleared by |
|---|---|---|---|
| B supersedes A | superseded | B's outcome | — |
| A, B disagree, no supersession | conflicting | disputed | C superseding A and B |
| two decisions supersede A (fork) | conflicting | disputed | one superseding both |
| A withdrawn | withdrawn | no_human_decision | — |
| B superseded A, B withdrawn | A superseded (not reactivated), B blocker | review_required | C superseding B |
| evidence changed | stale, blocker | review_required | C or reaffirm superseding A |
| evidence reverted after supersession | stays superseded | per latest | — |
| target removed | stale (`target_missing`) | review_required | resolution |
| retroactive revocation | authority_retracted, blocker | review_required | resolution by an authorised person |
| non-retroactive revocation | unaffected | unchanged | — |
| withdrawal whose author is retracted | target stays withdrawn; withdrawal blocker | review_required | resolution |
| bad reference / wrong target / forged registry binding | invalid_reference (inert) | unaffected | — |
| author lacks role/scope/validity/evidence type | unauthorized (inert) | unaffected | — |

## Backups
`backup.create_backup(store, target)` → `govbundle-<state_seq>-<state_hash16>/` with `MANIFEST.json`, both logs,
`HEAD.json`, `policy.toml`, `definitions/{am1,lc1,fp1}.json`. `verify_bundle` is read-only. `restore` verifies first,
refuses bundles older than heads used by snapshots (unless the loss is explicitly accepted and recorded), quarantines
existing files, and appends a recovery record. No cloud connection is made.

## Development snapshots
`abc_pipeline.devstore` (see `SCHEMA_HISTORY.md`): schema `4.dev-m4b.1`, isolated databases only.
