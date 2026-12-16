# M7 R4 corrective addendum: checkpoint and plan

Authorised: "M7 R4 - Independent Review Disposition and Final Corrective Addendum". Bounded corrective addendum on branch
`m7-r4-review` (based on `main` `769c7ef`); not a new milestone. Nothing is committed, merged, pushed or migrated; the
production database is not touched. State at the start: R4 working tree as delivered in `ABC_Pipeline_M7_Review_R4.zip`,
full suite 1324 passed / 2 skipped.

## Reviewer-approved
R4 architecture, `er5` scientific direction, F-13 fail-closed access, report-local maximum PPV for documentary and
explicitly scoped exploratory analysis, conservative exclusion of report-local results from qualified event-receiver
research, deferral of F-10. Schema `6` and `cm5` remain conditional on final verification and on the versioning
consequences of the corrections below.

## Plan
| Item | Correction | Versioning consequence (decided here, reported at the end) |
|---|---|---|
| IR4-01 extra measurement tokens | an extra velocity-valued token on the PPV row is ambiguous positional evidence: the row is preserved verbatim, a diagnostic is emitted and no measurement or derived maximum is produced; other extra text (not a velocity value) is preserved and flagged but does not block a complete row; known chart title text is not measurement evidence | `instantel_pdf-4` |
| IR4-02 repeated headers / PPV rows | every occurrence is preserved; identical repetition is harmless, contradictory repetition blocks the component derivation (header) or the row (PPV) with a diagnostic; tested through real PDFs | `instantel_pdf-4`, `cm5` definition text |
| IR4-03 Sensor Check slots | positional slots are preserved including N/A (Tran=N/A, Vert=Failed, Long=Passed); a malformed row is kept verbatim with a diagnostic and maps nothing | `instantel_pdf-4`; `cm5` accepts N/A slot names |
| IR4-04 dimensions and numbers | a PPV value whose unit is recognised but is not a velocity (pressure ...) is preserved as raw evidence with a dimension diagnostic and creates no velocity measurement; finite non-negative components are required in every `cm5` derivation path including the Sensor Check basis, while `cm3`/`cm4` rebuilds keep their frozen behaviour | `instantel_pdf-4`, `cm5` definition text |
| independent manifests | run the reviewer's baseline (fresh governance, no decisions/approvals) and post-approval manifests unmodified; expectations are never changed | blocked until their paths are supplied |
| acceptance | full corpus, C04/C17, positive controls, supporting-evidence removal/restoration/replacement, C11/C12, `changes`, full suite with exact counts | - |
| migration rehearsal | schema 3 -> 6 side by side on an isolated copy; the kind of source (synthetic or representative backup) is reported exactly | - |
| archive manifest | every deliverable file hashed or explicitly excluded (the nine supporting files that were not covered) | - |

`cm5` and `er5` have never been approved or released, so their definitions may still change within this addendum; the
changed `cm5` method-set hash and the `instantel_pdf-4` version are reported. The `er5` rule table is not changed by this
addendum. Frozen `cm3`/`cm4`, `er1`...`er4`, schemas `4.dev-m7.2` and `5` are not changed.
