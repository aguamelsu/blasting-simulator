# M7 R4 - what a result means (findings F-05, F-08, F-10, F-12, F-13, F-14, F-15)

Everything here is synthetic-evidence behaviour of the development pipeline. None of it is approved for production.

## 1. Four different "successes" (F-14)

A command that exits 0 says one thing only. The four statements below are independent, and no exit code was changed
in R4 (a change would break existing scripts; the distinction is documented and tested instead):

| statement | what establishes it | where it is stated |
|---|---|---|
| **command success** | the command did what it was asked and finished without an unexpected error. `ingest` exits 0 whenever it published or confirmed a snapshot, **including when some documents failed to extract** | exit code 0 |
| **database integrity** | CURRENT.json, the snapshots and their table hashes agree; `verify` exits 0 | `python -m abc_pipeline verify` |
| **open extraction failures** | documents that could not be read are listed with their code, retried on every run and kept visible; they never make the command fail and never make the database invalid | the ingest report (`N failed`, `[CODE] source ...`), `status`, the `source_registry` / flags of the snapshot |
| **acceptance success** | the database equals an independently written expected-results manifest; `accept` exits 3 when any check fails | `python -m abc_pipeline accept` |

Consequences: a script must read `status` (open failures, open flags) and run `accept` against an independent manifest;
neither `ingest` nor `verify` exiting 0 says that every document was read or that the evidence is scientifically
qualified. A recognisable document whose measurement rows are incomplete is now a **partial** extraction (a
`PARTIAL_EXTRACTION` review flag, structured diagnostics `PPV_UNIT_MISSING`, `PPV_UNIT_UNRECOGNISED`,
`PPV_ROW_INCOMPLETE`, `PPV_ROW_UNREADABLE`), distinct from an **unreadable** document (an open extraction failure
such as `PDF_NO_PPV` for a report that holds no PPV row at all). The test `test_a_successful_command_does_not_mean_there_are_no_open_extraction_failures`
exercises the distinction.

## 2. Policy adoption versus authorised validated access (F-13)

Adopting a governance policy **records** the policy (who may approve which specification) in the governance store.
Adoption does not prove, by itself, that the named approver currently holds the authority; that is checked every time a
validated dataset is requested and the request **fails closed**: a specification without an approval entry, an approval
whose approver lacks an unrestricted engineering authority at the time of the request, a changed specification (its
hash differs from the approved one), a retroactively revoked approver, or a database whose governance changed after
ingestion, are all refused or served as not validated. Adoption can therefore succeed while access is refused; that is
the designed order (policy first, authority checked at access). Tests: `test_approval_needs_an_engineering_authority`,
`test_a_changed_specification_is_not_covered_by_the_earlier_approval`,
`test_governance_changes_after_ingestion_make_current_access_fail_closed`,
`test_a_retroactive_revocation_of_the_approver_withdraws_the_approval` (`tests/test_m7_research.py`).

## 3. Why every recording's event association stayed unresolved in the ten-event exercise (F-15)

Cause (proven by `test_event_association_of_a_recording_needs_every_document_corroborated_not_only_the_report`, not
inferred): `recordings.event_association_status` is `corroborated` only when **every** document that belongs to the
recording is corroborated for the event by its own content. A stripped waveform export has no date, time or instrument
name, so its only evidence is the folder; a recording that contains it is `user_assigned_folder` and the population
`pop.event_association` is `event_association_not_established` (unresolved) until the export is corroborated or an
authorised person verifies the event association. The report of the same recording being corroborated does not lift
the group. A full-header export (it documents its own time) or removing the folder-only member flips the status. No
rule was changed.

## 4. Documentary value versus instrument value of an undocumented quantity (F-08)

A documentary reading ("vibration 0.7777 in/s") against an instrument value is compared only after the quantity is
established. While the documentary quantity is undocumented the comparison outcome is `quantity_definition_unresolved`
(review required, `automated_status` `not_assessed`, reason `quantity_undocumented:*`); numbers are set side by side
only as a numerical coincidence statement that is "NOT a conclusion that the two values denote the same quantity". The
words "conflict", "inconsistent" or "conflicting measurements" are never used for it; `inconsistent` is reserved for
quantities that are established as the same. The comparison row is the diagnostic; no second one was added.
(`test_a_documentary_value_against_an_instrument_value_of_undocumented_quantity_is_unresolved_not_a_conflict`.)

## 5. Deferred and corrected without scientific effect

* **F-10** (a generic and a more specific instrument model string, `Minimate Pro 4` vs `Minimate Pro 4 10.75`, raise
  `ACQUISITION_METADATA_CONFLICT`) is **deferred**: the conservative behaviour (a conflict is raised and both values are
  kept) is retained until a reviewed compatibility rule exists.
* **F-12**: a text location label (`SYN-001-RX-I`) no longer carries the unit `deg`; coordinates keep it
  (`blast_report_pdf-2`).
* **F-05**: the acceptance specification cited a document that does not exist; the schema-3 reference is printed by
  `python -m abc_pipeline schema` and the tables of development/governed schemas are in the frozen definitions
  (`abc_pipeline/schema_history/dev/4.dev-m7.3.json`, `abc_pipeline/schema_history/v6.json`).
