# M4D status - physical event, receiver deployment and recording identity

**State: APPROVED by the independent reviewer on 2026-12-11 (revision R3: R2 plus the localized D06 correction).
M4D is closed; no further corrective cycle is required.** Findings D01-D06 are closed or accepted within the limitations
documented below. M4E was authorised afterwards and approved (see `M4E_STATUS.md`).

## Final versions (preserve after the checkpoint)
| Item | Value |
|---|---|
| Development schema / tables | `4.dev-m4d.2` / 32 (`4.dev-m4c.2` unchanged + 6 identity tables) |
| Identity rule set | `id2` (recording id `rec1`, per-document id `rec1s`, deployment id `dep1`) |
| Evidence fingerprint | `fp3` (fp1 and fp2 preserved) |
| Comparison rules / authority / lifecycle | `cm3` / `am1` / `lc1` (unchanged) |
| Production | schema 3, snapshot `52afa2fb49728ad2`, 87 files, unchanged; real governance not initialised |

The reviewer accepts retaining `id2` and `fp3` (redefined during development) because no retained authoritative
governance record or development snapshot depends on the earlier development definitions.

## Verification record (kept separate)
**Independent (reviewer, 2026-12-11):** 36 identity and governance regression tests passed, including the four new D06
tests; all eight frozen schema hashes verified and all eight definitions byte-identical to Revision 2; R2-to-R3 source
differences inspected; sensitivity experiment: reverting the corrected condition made three of the four new tests fail
while the fourth (which confirms retained behaviour) kept passing. The reviewer used minimal substitutes for Arrow type
declarations and ran the actual identity and governance logic unchanged. The complete database-backed suite was **not**
independently executed (PyArrow and DuckDB unavailable in the review environment).

**Locally reported (implementer, not independently reproduced):** 556 synthetic + 13 private integration = 569 test
cases passed (82 targeted identity and governance/devstore tests among them); all four production snapshots verified;
87 of 87 production files unchanged; real governance uninitialised; one accepted existing openpyxl warning (an
unreadable synthetic image).

## Consumption rule for M4E and deferred work
M4E must consume the effective identity statuses (`recording_deployment_effective`), the individual evidence-link
statuses (`recording_evidence_links.link_status`) and `comparison_identity_applicability`, never merely numerical
verification decisions. Candidate recording counts are not counts of verified physical acquisitions. Not implemented and
not to be added now: partial regrouping or further identity resolution, geodetic comparison, clock reconciliation. The
deferred NOMIS/Instantel extractor corrections and D08 (Windows waveform publication retries) remain deferred to M5.

## Architecture clarification (the baseline is retained)
The approved architecture keys a recording by event, instrument and recording reference. That key is a **candidate
group**, not proof of one physical acquisition: a reused counter, a repeated export or a transcribed value can give two
acquisitions one reference, and the absence of contradicting evidence is not evidence of identity. A `recordings` row
is therefore a candidate group whose `identity_status` says what the evidence supports; only an explicit decision (or
agreeing independent statements) establishes more.

## Review findings D01-D05 and their resolution
| Finding | Resolution |
|---|---|
| D01 reference does not establish identity | `identity_status` of a group: `single_document`, `corroborated_by_acquisition_time` (two or more **stating** documents, each stating exactly one `instrument_event_datetime`, all equal), `unestablished_candidate_group` (**no** stating document, i.e. only provisional members such as an amplitude-matched waveform; or several stating documents without that agreement, e.g. no timestamps), `conflicting_evidence`. `single_document` means exactly one stating document (R3/D06: zero is not one). Every source keeps its basis (`source_basis_json`) and, for groups of two or more stating documents, its own `source_candidate` row (`rec1s`). An unestablished group gets **no** association (not even `automatic_single`). `same_instrument_candidate_groups_in_event` counts groups, never physical recordings. |
| D02 content fingerprint fallback | A waveform that names its instrument but no reference forms its own candidate group `wf:<waveform_id>` (not `wf:<content fingerprint>`); identical content under different waveform identities is flagged `waveform_content_shared_with_other_recording` on both groups. Schema-3 duplicate members (`duplicate_source_ids`) join as `content_duplicate_member` and amplitude matches as `amplitude_match_member`: never stating, never corroboration. No waveform is duplicated or modified. |
| D03 event-association decisions ignored | The upstream `event_association` states of the row (recording, its parent group, each document `source_event`, each waveform, the legacy deployment) gate the effective association: `rejected`, `disputed`, `review_required` (stale), `value_selected` block with `event_association_<status>`; `not_applicable` makes the association `not_applicable`; `verified` at recording level clears an automatic event conflict. Blocking decision ids and reasons are in `blocking_decisions_json`. A deployment decision cannot override them. |
| D04 resolving ambiguous identities | Existing mechanisms, one narrow addition: target kind `recording_identity` under the **existing** `deployment_identity` dimension (am1 unchanged: engineering authority, field/instrument/operator evidence). `verify` = the stating documents describe one acquisition (`confirmed_same_acquisition`; refused for conflicting evidence); `reject` = they do not (`superseded_by_split`; each stating document becomes its own `distinct_source_acquisition`, deployment-associable). Disputed or stale = unestablished. Corrections use supersession; the group, its evidence and every claim stay (`identity_history_json`). |
| D05 comparison applicability | New table `comparison_identity_applicability` (cm3 rows untouched): `same_document`, `same_acquisition_established` (supported) versus `provisional_link`, `same_candidate_group_unestablished`, `distinct_acquisitions`, `identity_conflicting`, `recording_unlinked`. With an fp3 policy a `verify`/`select_value` on a comparison that reads the items as one acquisition is refused unless supported (`reject` and `mark_not_applicable` stay possible); recorded decisions that rest on an unsupported reading are listed (`decisions_on_unsupported_json`), never rewritten. fp3 includes the identity evidence of both items, so identity changes make comparison decisions stale. |

## R3 correction (D06) and accepted limitations
**D06.** A group whose members are all provisional (no stating document: e.g. a report without a recording reference
plus a waveform tied to it only by matching peaks) was classified `single_document` and so obtained `automatic_single`.
It is now `unestablished_candidate_group`: unresolved, no established identity, no effective association, and neither a
deployment verification nor a verified event association can change that (an identity decision is not defined for it
either: nothing exists to verify or separate). Only independent evidence (a stating document) can establish it. Table
definitions are unchanged, so `4.dev-m4d.2` and its frozen hash are unchanged; the id2 rule digest changed, which fp3
detects. id2/fp3 were never used by a retained governance record or development snapshot (same treatment as R2).

**What the statuses do and do not mean (accepted limitations).**
* Candidate-group counts (`same_instrument_candidate_groups_in_event`) are not counts of verified physical acquisitions.
* `corroborated_by_acquisition_time` (agreeing acquisition time with the same instrument, event and reference) is
  corroboration by metadata. It is **not** equivalent to independent human verification (`confirmed_same_acquisition`),
  and values may still disagree (M4C reports that).
* A `recording_identity` **reject** asserts complete separation: every stating document is a distinct acquisition. For a
  group of three or more documents it therefore asserts more than "not all one acquisition", and the decision-maker must
  mean it. Rejecting a common identity does not in general establish pairwise-distinct identities.
* Cases that need partial regrouping (A and B are one acquisition, C is another) are **not** expressible and must stay
  unresolved (do not verify, do not reject) rather than be split incorrectly. Partial regrouping and flexible
  reassignment are deferred; no general resolution framework is planned in M4D.
* Identical waveform content alone neither proves that two documents describe one acquisition nor proves that they
  describe different ones: it proves identical numbers. It is reported (`waveform_content_shared_with_other_recording`)
  as a conflict to be resolved by a human, not as a finding about physical reality.
* Schema-3 content-duplicate members (`duplicate_source_ids`) and amplitude-matched members remain provisional unless
  independently associated; a group's `single_document` status concerns its stating document, never its members.
* **M4E** must consume the effective identity (`recording_deployment_effective`: `identity_established`, effective
  status) and `comparison_identity_applicability` (`same_acquisition_supported`), not merely the numerical verification
  decisions of a comparison.

## Entities (never merged into one another)
| Entity | Identifier | Source |
|---|---|---|
| physical event | `events.event_id` (user-assigned folder; unchanged) | reused |
| source document | `source_registry.source_id`; `source_event_associations` | reused |
| physical instrument | `instruments.instrument_id` = `vendor:serial` printed by a document; never model, job number or counter | reused |
| receiver deployment | `deployments.deployment_id` (legacy) or `dep_...` minted by a decision | reused + `receiver_deployments` |
| candidate recording group | `rec_` + sha256(`rec1\|event\|instrument\|reference`)[:16] (reference = the instrument's own, or `wf:<waveform_id>`) | new: `recordings` |
| per-document candidate | `rec_` + sha256(`rec1s\|event\|instrument\|reference\|source`)[:16] | new: `recordings` |
| waveform content | `waveform_registry` (content fingerprint; unchanged) | reused |
| assertions / derived values | schema-3 rows + M4C items, tied by `recording_evidence_links` (group + document) | new link table |

The candidate-group id keeps the rec1 formula and inputs (ids of reference-based groups are unchanged from
`4.dev-m4d.1`); only the content-based fallback key changed.

## Effective identity and association (`recording_deployment_effective`, one row per `recordings` row)
Identity first: evidence status, then `recording_identity` decisions. Association then, in this order: row not in effect
(split) -> deployment `not_applicable` -> event association `not_applicable` -> event association rejected / disputed /
review_required / value_selected -> identity conflicting -> identity not established -> automatic event conflict (unless
the recording's event association is verified) -> deployment decision (`verify` -> legacy deployment, `select_value` ->
named or minted deployment of the same event and instrument, `reject`, disputed, stale) -> no decision: exactly one row
in effect for the instrument in the event -> `automatic_single` (provisional), several -> `unresolved`. A minted
deployment id is `dep_` + sha256(`dep1\|decision entry id\|0`)[:16]; it carries no coordinates.

## Governance and versioning
* `fp3` = fp2 (selection and hashes unchanged) + the identity evidence: candidate groups and their per-document rows,
  evidence links, evidence-origin (legacy) claims, the identity rule digest. New target kinds `recording` and
  `recording_identity`. Nothing derived from decisions is evidence (a decision must not make itself stale).
* **Versioning decision, for the reviewer.** `4.dev-m4d.1` (rule set id1) is frozen, unchanged and superseded
  (refused by the development store, like `4.dev-m4c.1`). `fp3` keeps its name but its definition changed (columns,
  selectors, evidence): it was a review candidate that no real policy or persisted snapshot ever used, so it is
  superseded in place exactly as `fp2` was across M4C R1-R3. If the reviewer regards `4.dev-m4d.1`/fp3 as released, a
  successor `fp4` is the alternative.
* fp1/fp2 golden vectors and definition hashes are unchanged (the fp2 vectors come from the committed M4C code).
  New decisions must not use a version older than the policy's; the identity guard (comparisons, `recording_identity`
  restrictions) applies when the policy names fp3 or later, so M4C behaviour under an fp2 policy is unchanged.
* am1, lc1, authority registration, recovery and cm3 are unchanged. Only synthetic identities in tests.

## Development schema `4.dev-m4d.2`
Tables added: `recordings`, `recording_evidence_links` (evidence; recomputed and verified at snapshot validation),
`recording_deployment_associations`, `recording_deployment_effective`, `receiver_deployments`,
`comparison_identity_applicability` (from evidence + the snapshot's governance lines; recomputed and verified). Frozen
file `schema_history/dev/4.dev-m4d.2.json` (LF; `.gitattributes` `-text` covers it). `4.dev-m4b.1` and `4.dev-m4c.2`
snapshots stay readable. No production schema 4.

## Deviations from the M4A architecture (reasoned)
* `same_deployment`, `distinct_deployments`, `reassign_recording` actions are not added: `verify`/`reject`/
  `select_value` (with `new_deployment[:label]`) plus `recording_identity` verify/reject express the same decisions.
* A separate links table instead of nullable `recording_id` columns on frozen schema-3 tables.
* No explicit merge status: recordings are never merged. The only identity "reassignment" is the split of a group into
  its documents.
* One new table over the five of the first candidate (`comparison_identity_applicability`), required because
  applicability depends on decisions and must not alter the cm3 tables.

## Limitations and technical debt
* A split separates **all** stating documents of a group; "A and B are one acquisition, C is another" and moving a
  document to a different existing group are not expressible: such cases stay unresolved (see above).
* Conflicting evidence (e.g. a clerical difference in a printed time) can only be resolved by separating the documents;
  correcting the source evidence is outside M4D.
* Agreeing acquisition times corroborate a group of same-instrument, same-reference documents; two documents can state
  one time and still disagree on values (M4C reports the disagreement; identity ignores values by design).
* Instrument times are compared textually after extractor normalisation (no clock or timezone model: M4E/TIME).
* A transcription is attributed only through the M4C provisional single-reference rule and is never an established
  link; an amplitude-matched waveform is lost to the document candidates after a split (it keeps its group link).
* Receiver position within an event is expressible only through decisions (`new_deployment`); geographic status is a
  consistency check on existing assertions, not a geodetic comparison.
* Extractor debt (NOMIS/Instantel) and D08 remain deferred. A minted deployment from a superseded decision stays listed
  (immutable history) with zero effective recordings.
