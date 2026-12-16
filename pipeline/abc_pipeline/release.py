"""M7 schemas: the development schema and the PROPOSED production schema, in their reviewed and corrected forms.

* ``4.dev-m7.1`` = ``4.dev-m6.2`` with rule set er3 result identifiers and one table for manually transcribed supplier
  predictions. ``4`` is its governed form. Both are frozen and stay readable; neither is written to a new database.
* ``4.dev-m7.2`` = ``4.dev-m7.1`` with rule set er4 (the corrections of the independent M7 review). Used in isolated
  development databases.
* ``5`` = exactly the same tables, for a *governed* database (``devstore``). It is the production schema PROPOSED for
  acceptance. It is not released: nothing has been migrated to it outside isolated rehearsals, and ``store.py``
  (schema 3) refuses it."""

from __future__ import annotations

import copy

from .schemas import C, NN, ForeignKey, TableSchema

M7_DEV_SCHEMA_ID = "4.dev-m7.1"
M7_PROPOSED_SCHEMA_ID = "4"                   # the reviewed candidate, superseded by 5
M7_R3_DEV_SCHEMA_ID = "4.dev-m7.2"
M7_R4_DEV_SCHEMA_ID = "4.dev-m7.3"
M7_R3_PROPOSED_SCHEMA_ID = "5"                # the R3 candidate, superseded by 6
PRODUCTION_SCHEMA_ID = "6"
GOVERNED_SCHEMA_IDS = (M7_PROPOSED_SCHEMA_ID, M7_R3_PROPOSED_SCHEMA_ID, PRODUCTION_SCHEMA_ID)   # readable (governed)
TRANSCRIPTION_STATUS = ("unverified",)

PREDICTION_TRANSCRIPTIONS = TableSchema(
    name="prediction_transcriptions",
    purpose="A prediction value copied by a person from an image of a document, with where it is and who copied it. "
            "It is never a measurement, never verified by being transcribed and never paired automatically. EVIDENCE "
            "INPUT, rebuilt from the transcription files on every ingestion.",
    grain="1 row per transcribed value", primary_key=("transcription_id",), milestone=4,
    foreign_keys=(ForeignKey(("prediction_id",), "predictions", ("prediction_id",)),
                  ForeignKey(("document_source_id",), "source_registry", ("source_id",)),
                  ForeignKey(("transcription_source_id",), "source_registry", ("source_id",))),
    provenance="extractors.prediction_transcription.",
    columns=(
        NN("transcription_id", "string"), NN("prediction_id", "string"),
        NN("document_source_id", "string", desc="SHA-256 of the document that holds the image"),
        NN("transcription_source_id", "string", desc="SHA-256 of the transcription file"),
        NN("page", "int32", min=1), NN("image_locator", "string"),
        NN("value_original", "string", desc="exactly as written in the image"),
        C("unit_label", "string"), C("quantity_label", "string", desc="label as printed; not interpreted"),
        C("component_label", "string"), C("location_label", "string"),
        NN("transcribed_by", "string"), NN("transcribed_on", "string"),
        C("interpretation_note", "string", desc="what remains unresolved about the value"),
        NN("verification_status", "string", allowed=TRANSCRIPTION_STATUS),
    ),
)
M7_INPUT_TABLE_NAMES = (PREDICTION_TRANSCRIPTIONS.name,)


def definition_m7() -> dict:
    """The definition frozen as ``schema_history/dev/4.dev-m7.1.json``."""
    from .historical import M6_R2_DEV_SCHEMA_ID, definition_m6_2
    from .schema_history import freeze
    defn = copy.deepcopy(definition_m6_2())
    results = defn["tables"]["eligibility_results"]["columns"]
    next(c for c in results if c["name"] == "result_id")["pattern"] = r"er3_[0-9a-f]{32}"
    added = freeze.definition_from_schemas(M7_DEV_SCHEMA_ID, "development", [PREDICTION_TRANSCRIPTIONS],
                                           {PREDICTION_TRANSCRIPTIONS.name: M7_DEV_SCHEMA_ID}, {}, "sid-dev1")
    defn["tables"].update(added["tables"])
    defn["schema_id"] = M7_DEV_SCHEMA_ID
    defn["provenance"] = {
        "known": defn["provenance"]["known"], "method": "code", "unknown": [],
        "notes": f"DEVELOPMENT schema of M7 = {M6_R2_DEV_SCHEMA_ID} with: rule set er3 (result ids er3_) and the "
                 "evidence input table prediction_transcriptions.",
        "source": defn["provenance"]["source"] + " + abc_pipeline/release.py, eligibility/er3.py, validity.py"}
    return defn


def _proposed(dev: dict, schema_id: str, notes: str) -> dict:
    """The governed form of a development definition: the same tables."""
    defn = copy.deepcopy(dev)
    for t in defn["tables"].values():
        if t["introduced_in"] == dev["schema_id"]:
            t["introduced_in"] = schema_id
    defn["schema_id"] = schema_id
    defn["status"] = "proposed"
    defn["provenance"] = {"known": defn["provenance"]["known"], "method": "code", "unknown": [], "notes": notes,
                          "source": defn["provenance"]["source"]}
    return defn


def definition_v4() -> dict:
    """The definition frozen as ``schema_history/v4.json``: the tables of ``4.dev-m7.1``."""
    return _proposed(definition_m7(), M7_PROPOSED_SCHEMA_ID,
                     f"PROPOSED production schema 4 = the tables of {M7_DEV_SCHEMA_ID}. Written only to governed "
                     "databases. Proposed until independent acceptance and organisational authorisation.")


def definition_m7_2() -> dict:
    """The definition frozen as ``schema_history/dev/4.dev-m7.2.json``."""
    defn = definition_m7()
    results = defn["tables"]["eligibility_results"]["columns"]
    next(c for c in results if c["name"] == "result_id")["pattern"] = r"er4_[0-9a-f]{32}"
    defn["schema_id"] = M7_R3_DEV_SCHEMA_ID
    defn["provenance"] = {
        **defn["provenance"],
        "notes": f"DEVELOPMENT schema of M7 R3 = {M7_DEV_SCHEMA_ID} with rule set er4 (result ids er4_).",
        "source": defn["provenance"]["source"] + ", eligibility/er4.py"}
    return defn


def definition_v5() -> dict:
    """The definition frozen as ``schema_history/v5.json``: the tables of ``4.dev-m7.2``, proposed for production."""
    dev = definition_m7_2()
    for t in dev["tables"].values():                     # the table that M7 introduced is introduced here in this form
        if t["introduced_in"] == M7_DEV_SCHEMA_ID:
            t["introduced_in"] = M7_R3_DEV_SCHEMA_ID
    return _proposed(dev, M7_R3_PROPOSED_SCHEMA_ID,
                     f"PROPOSED production schema 5 = the tables of {M7_R3_DEV_SCHEMA_ID}; supersedes the candidate 4. "
                     "Written only to governed databases. Proposed until independent acceptance and organisational "
                     "authorisation.")


def freeze_m7_r3() -> None:
    """Developer tool: write the two R3 definitions (refused if a frozen identifier would change)."""
    from . import schema_history as sh
    from .schema_history import freeze
    freeze.write_definition(M7_R3_DEV_SCHEMA_ID, freeze.render(definition_m7_2()),
                            sh.HERE / "dev" / f"{M7_R3_DEV_SCHEMA_ID}.json")
    freeze.write_definition(M7_R3_PROPOSED_SCHEMA_ID, freeze.render(definition_v5()),
                            sh.HERE / f"v{M7_R3_PROPOSED_SCHEMA_ID}.json")


def definition_m7_3() -> dict:
    """The definition frozen as ``schema_history/dev/4.dev-m7.3.json``: the tables of ``4.dev-m7.2`` with rule set er5
    (result ids ``er5_``). No table or column is added: the R4 corrections are in evidence extraction, the comparison
    method set cm5 and the eligibility rules."""
    defn = copy.deepcopy(definition_m7_2())
    results = defn["tables"]["eligibility_results"]["columns"]
    next(c for c in results if c["name"] == "result_id")["pattern"] = r"er5_[0-9a-f]{32}"
    defn["schema_id"] = M7_R4_DEV_SCHEMA_ID
    defn["provenance"] = {
        **defn["provenance"],
        "notes": f"DEVELOPMENT schema of M7 R4 = {M7_R3_DEV_SCHEMA_ID} with rule set er5 (result ids er5_) and the "
                 "comparison method set cm5. Same tables.",
        "source": defn["provenance"]["source"] + ", eligibility/er5.py"}
    return defn


def definition_v6() -> dict:
    """The definition frozen as ``schema_history/v6.json``: the tables of ``4.dev-m7.3``, proposed for production."""
    dev = definition_m7_3()
    for t in dev["tables"].values():
        if t["introduced_in"] in (M7_DEV_SCHEMA_ID, M7_R3_DEV_SCHEMA_ID):
            t["introduced_in"] = M7_R4_DEV_SCHEMA_ID
    return _proposed(dev, PRODUCTION_SCHEMA_ID,
                     f"PROPOSED production schema 6 = the tables of {M7_R4_DEV_SCHEMA_ID}; supersedes the candidates 4 "
                     "and 5. Written only to governed databases. Proposed until independent acceptance and "
                     "organisational authorisation.")


def freeze_m7_r4() -> None:
    """Developer tool: write the two R4 definitions (refused if a frozen identifier would change)."""
    from . import schema_history as sh
    from .schema_history import freeze
    freeze.write_definition(M7_R4_DEV_SCHEMA_ID, freeze.render(definition_m7_3()),
                            sh.HERE / "dev" / f"{M7_R4_DEV_SCHEMA_ID}.json")
    freeze.write_definition(PRODUCTION_SCHEMA_ID, freeze.render(definition_v6()),
                            sh.HERE / f"v{PRODUCTION_SCHEMA_ID}.json")
