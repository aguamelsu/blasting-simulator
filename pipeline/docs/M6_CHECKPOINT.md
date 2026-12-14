# M6 checkpoint - continuation document

**Updated 2026-12-14. The M6 implementation is APPROVED by the independent review of revision R2; its five findings are
closed. The approval covers the implementation only: no historical measurement, operational rule or engineering safety.**
Read `M6_STATUS.md` first, then `M6_R2_CORRECTIONS.md`, `M6_IMPLEMENTATION_REPORT.md` (design) and `M6_OPERATOR_GUIDE.md`
(commands). No confidential value, identifier or data file is in the repository.

## 1. State
| Item | Value |
|---|---|
| Starting baseline | `180c909122abf5490290479926257ef0e177c6af` (M5 closed) |
| Acceptance checkpoint | one commit of the 48 M6 files on `m6-review`, fast-forwarded into `main` (owner authorised) |
| Versions | schema `4.dev-m6.2`, rules `er2` (unapproved for operational use), extractor `register_xlsx-2`, comparison set `cm4`; eleven frozen definitions |
| Production | schema `3`, snapshot `52afa2fb49728ad2`; unchanged; no migration authorised |
| Real scientific governance | not initialised |
| Accepted review archive | `ABC_Pipeline_M6_Review_R2.zip` (kept unchanged; the first M6 archive too) |

## 2. Next steps (all need the owner)
1. A separate authorisation before any M7 work.
2. M7 must meet the mandatory descriptive numerical validity requirement (`M6_STATUS.md` section 7).
3. Engineering evidence and decisions listed in `M6_STATUS.md` section 8.

## 3. Private resources (work computer, never through Git)
`ABC_M6_Local` on the desktop: private findings, production baseline and comparison script, pre-M6 snapshot,
regeneration script and the development databases with their assessments (`r2` is the current one, `final` is the
reviewed M6 run). Without the original sources and production data, the private integration tests skip and no production
comparison is possible.

## 4. Do not repeat
The source investigation (formats and grains: `M6_IMPLEMENTATION_REPORT.md` section 2; private file for names and
counts), the decisions of its section 3 and the accepted decisions of the review stand.
