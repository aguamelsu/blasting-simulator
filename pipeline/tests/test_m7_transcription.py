"""M7 §8 - manual transcription of supplier predictions that exist only as images (synthetic only)."""

from __future__ import annotations

import hashlib
import json

import pytest

from abc_pipeline.errors import ExtractionError
from abc_pipeline.extractors import prediction_transcription as PT
from m6_fixtures import RegisterEnv
from synthetic import make_pdf_bytes

MEMO = make_pdf_bytes(pages=[["SYNTHETIC SUPPLIER MEMO"], ["SYNTHETIC PAGE WITH A PICTURE OF A TABLE"]])


def transcription(document: bytes = MEMO, **changes) -> str:
    body = {"abc_prediction_transcription": 1, "document_sha256": hashlib.sha256(document).hexdigest(),
            "provider_label": "SYN-SUPPLIER", "transcribed_by": "synthetic.person", "transcribed_on": "2026-12-14",
            "values": [{"page": 2, "image": "table picture 1", "value": "0.42", "unit": "in/s", "quantity_label": "PPV",
                        "component_label": "Vert", "location_label": "temporary station A",
                        "note": "hypothetical shot; quantity not defined by the memo"},
                       {"page": 2, "image": "table picture 1", "value": "10,5", "unit": "mm/s", "quantity_label": "PPV",
                        "component_label": "Long", "location_label": "temporary station A", "note": None}]}
    body.update(changes)
    return json.dumps(body)


def ingest(tmp_path, text: str, with_memo: bool = True) -> dict:
    env = RegisterEnv(tmp_path)
    if with_memo:
        (env.registers / "memo.pdf").write_bytes(MEMO)
    (env.registers / "memo.transcription.json").write_text(text, encoding="utf-8")
    env.ingest()
    return env.state()


def test_transcribed_values_keep_their_image_location_and_stay_unverified_and_unpaired(tmp_path):
    t = ingest(tmp_path, transcription())
    rows = sorted(t["prediction_transcriptions"], key=lambda r: r["value_original"])
    assert [r["value_original"] for r in rows] == ["0.42", "10,5"]
    assert {(r["page"], r["image_locator"], r["verification_status"]) for r in rows} == {(2, "table picture 1", "unverified")}
    assert {r["document_source_id"] for r in rows} == {hashlib.sha256(MEMO).hexdigest()}
    predictions = {p["prediction_id"]: p for p in t["predictions"]}
    first = predictions[rows[0]["prediction_id"]]
    assert (first["value_text"], first["value_original_f64"], first["unit_original"]) == ("0.42", 0.42, "in/s")
    assert (first["quantity_id"], first["independence_status"], first["event_id"]) == (None, "not_documented", None)
    assert first["source_id"] == hashlib.sha256(MEMO).hexdigest() and first["locator"] == "pdf:p2:table picture 1"
    assert t["prediction_pairings"] == []
    results = [r for r in t["eligibility_results"] if r["rule_id"] == "supplier_benchmarking"
               and r["target_kind"] == "prediction"]
    assert len(results) == 2 and {r["status"] for r in results} == {"unresolved"}


def test_reingesting_does_not_duplicate_transcribed_values(tmp_path):
    env = RegisterEnv(tmp_path)
    (env.registers / "memo.pdf").write_bytes(MEMO)
    (env.registers / "memo.transcription.json").write_text(transcription(), encoding="utf-8")
    env.ingest()
    first = env.pointer()["snapshot_id"]
    env.ingest()
    assert env.pointer()["snapshot_id"] == first and len(env.state()["prediction_transcriptions"]) == 2


def test_a_transcription_of_a_document_that_is_not_registered_yields_no_values_and_is_flagged(tmp_path):
    t = ingest(tmp_path, transcription(), with_memo=False)
    assert t["prediction_transcriptions"] == [] and t["predictions"] == []
    assert [f["code"] for f in t["review_flags"]] == ["TRANSCRIPTION_DOCUMENT_NOT_REGISTERED"]


@pytest.mark.parametrize("text", [
    transcription(verification_status="verified"),                  # a file can never declare itself verified
    transcription(document_sha256="abc"),
    transcription(transcribed_by=""),
    transcription(values=[]),
    transcription(values=[{"page": 0, "image": "x", "value": "1", "unit": None, "quantity_label": None,
                           "component_label": None, "location_label": None, "note": None}]),
    '{"abc_prediction_transcription": 1',
])
def test_a_malformed_transcription_is_refused(tmp_path, text):
    path = tmp_path / "t.transcription.json"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ExtractionError):
        PT.extract(path)
