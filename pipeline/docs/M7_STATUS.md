# M7 status (2026-12-15, revision R3 independently accepted)

> **Current state (2026-12-16): released as `m7-release-1`, see `M7_RELEASE.md`. Production is not migrated.**
>
> **History, the state on 2026-12-15:** R4, its addendum and D-1 are implemented and verified on the branch `m7-r4-review` (uncommitted); target schema 6, rule set `er5`, comparison method set `cm5`, `instantel_pdf-5`; waiting for final operational authorization. The table below is the R3 status, kept as history.

| Item | State |
|---|---|
| Implementation | complete, including the R3 corrections of findings M7-01 to M7-06 (`M7_R3_CORRECTIONS.md`) |
| Implementer's local verification | complete: 1240 synthetic and 21 private tests passed (1261); the 169 R3 tests fail 130 times on the R2 code; migration, backup and recovery rehearsed on the final code (33 of 33) |
| Independent technical review | **R3 software implementation accepted** (2026-12-15). All six R2 findings closed; no R4 required. Scope and limits: `M7_R3_CORRECTIONS.md`, section 11 |
| Independent fictional-event acceptance (ten packages) | pending; corpus produced independently, not received; the gate is not complete |
| Organisational authorization (roles, ledger) | pending; nothing initialized |
| Operational scientific approval | pending; no analysis or rule (including `er4`) approved |
| Human verification decisions | none authorized |
| Production migration authorization | not given; production stays schema 3, snapshot `52afa2fb49728ad2` (proposed target: schema 5, rule set `er4`) |
| Git | committed on `m7-review` and integrated into `main` by fast-forward only after this acceptance (see the final checkpoint report for the hashes) |

**Final technical baseline.** Development schema `4.dev-m7.2`; proposed production schema `5`; scientific eligibility
`er4` (`er1`, `er2`, `er3` unchanged); measurement comparison `cm4`; physical identity `id2`; evidence fingerprint `fp4`;
authority model `am1`; lifecycle model `lc1`; historical register extractor `register_xlsx-2`; research export format 2;
synthetic acceptance manifest format 1; 15 frozen schema definitions.

**M7 software implementation and its independent technical acceptance are complete. This is not operational completion:**
the ten-event acceptance, organisational and scientific approval, real governance, human verification and production
migration remain separate, unauthorized gates. Outstanding engineering evidence (private request) and the previously
tracked confidential files are unchanged. Details: `M7_IMPLEMENTATION_REPORT.md`, `M7_R3_CORRECTIONS.md`.