# M7 governance readiness guide

**Nothing here has been done.** No real governance ledger is initialized, no authority is appointed, no verification
decision is recorded and no scientific rule is approved. This guide is what an organisation needs to do those things.
The mechanism itself is described in `GOVERNANCE.md`.

## 1. Proposed roles (for the organisation to decide)

| Role | Proposed holder | May | May not |
|---|---|---|---|
| `research_administrator` | project owner | register people, grant and revoke, adopt policy | verify anything physical |
| `data_reviewer` | project owner or a data person | verify units, numerical agreement, pairings | verify physical validity or associations |
| `engineering_authority` | the responsible engineer, **appointed in writing by the organisation** | verify physical validity, event and deployment association, geography, time; approve analyses | be assumed from job title, or be the owner by default |

A role is a scope, not a rank. Nobody grants to themselves. The software never holds a grant or authors a decision.
With a single administrator every grant needs an external approval reference and is disclosed in every snapshot.

## 2. Authorization needed before initialization

1. A written appointment naming each person, role, scope (dimensions, events) and validity dates, with a reference
   that can be quoted (`external_approval_ref`).
2. A named place for the ledger: local disk, outside the repository's data folders and outside synchronised folders.
3. A backup destination on a second device, listed as a witness (`governance_witness_dirs`).
4. A decision on who reviews the reviewer (with one engineer there is no independent review; this is disclosed).

Initialization (`GovernanceStore.initialize`, confirmation `THIS_IS_A_NEW_GOVERNANCE_SYSTEM`) happens **once**. People
are registered with `synthetic: false`. A ledger that was lost is restored from backup, never re-initialized.

## 3. Approval workflow for operational analyses

Passing tests show that the software does what it says. They are **not** approval.

1. Choose the specification (`M7_RESEARCH_ACCESS.md`) and read its eligibility profile (`M7_SCIENTIFIC_ELIGIBILITY.md`).
2. The engineering authority records, outside the software, what was reviewed and the approval reference.
3. The administrator adopts a new policy that keeps the current settings and adds:

   ```toml
   [[approved_analyses]]
   name = "primary_ppv"
   spec_sha256 = "<research.SPECS['primary_ppv'].sha256>"
   rules_sha256 = "<eligibility.rules.rules_sha256('er5')>"      # er5 since M7 R4 (er4 decisions stay reproducible, see M7_R4_IMPLEMENTATION_REPORT.md)
   approved_by = "<person id of the engineering authority>"
   approval_ref = "<reference of the written approval>"
   ```

4. Run `ingest` so that a snapshot reflects the new policy.

The approval is bound to the exact specification and rules: changing either removes it. It is accepted only if the named
person held an unrestricted `engineering_authority` grant when the policy was adopted. To withdraw an approval, adopt a
policy without the entry. Adoption also requires `fingerprint_version = "fp4"`.

## 4. Evidence review workflow

1. `assess` lists what is unresolved and which evidence each population needs.
2. The reviewer collects the evidence (types accepted per dimension are fixed in the authority matrix `am1`).
3. A decision (`verify`, `reject`, `mark_not_applicable`, `select_value`, `note`) is appended with the evidence
   fingerprint of what was actually reviewed. A decision without current evidence is refused.
4. Run `ingest`; check `status` and `assess`.

| Situation | What happens | How it is cleared |
|---|---|---|
| a later judgement | `supersedes` the earlier one | the new one applies |
| two that disagree | dimension `disputed`, target not qualified | a third superseding both |
| withdrawal | `no_human_decision`; a superseded decision is not revived | a new decision or `reaffirm` |
| evidence changed | decision `stale`, `review_required` | review again |
| grant revoked (not retroactive) | earlier decisions stand | nothing |
| grant revoked retroactively | `authority_retracted`, `review_required` | a decision by an authorised person |

Current validated access refuses as soon as the ledger holds something the current snapshot does not reflect. Earlier
datasets remain reproducible from their snapshot, labelled historical.

Documentary values (transcriptions, register rows, predictions transcribed from images) **cannot** be verified as
physical measurements: there is no governance target for that, by design. A documentary zero therefore stays unresolved.

## 5. What needs whom

| Item | Needs |
|---|---|
| Maximum component PPV as primary target, canonical unit in/s, finite and non-negative magnitudes, no automatic selection among competing values | follows from the physical definitions and the project standard; the organisation confirms by approving analyses |
| Analysis specifications, rule set `er5`, schema 6, governance policy, roles | **organisational approval** |
| Units and quantity of register columns, meaning of zeros and markers, the one-hour difference, supplier definitions | **engineering evidence** (a private request list exists) |
| Source priority, conflict thresholds, choosing among repeated recordings, merging distance definitions, a minimum sample size, any safety threshold | **stays restricted**: not defined, and nothing is selected automatically |

## 6. Backup and recovery

Back up the ledger with every database backup (`M7_MIGRATION_PLAN.md` section 3) and with
`governance.backup.create_backup`. Verify with `python -m abc_pipeline governance verify-backup --bundle <dir>`.
Recovery actions and their confirmation text are in `GOVERNANCE.md`; committed damage is never edited by hand.

## 7. Prohibited

* Appointing, registering or granting anyone without the written authorization.
* Recording a decision on someone's behalf, or copying a synthetic decision to real evidence.
* Editing ledger, registry, head or policy files by hand.
* Approving an analysis because its tests pass.
* Using synthetic identities in a production database (refused), or removing synthetic markers to get around it.
* Correcting a source value instead of recording evidence about it.
