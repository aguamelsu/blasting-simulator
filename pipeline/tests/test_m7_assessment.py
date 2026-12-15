"""M7 §12 - the population assessment separates representations, validity and qualification (synthetic only)."""

from __future__ import annotations

import json

from abc_pipeline import assessment, devstore, research
from m6_fixtures import present
from test_m7_validity import register_value
from m7_fixtures import engineer_store, publish, qualified_database

PRIMARY = research.SPECS["primary_ppv"]


def of(a, category):
    [row] = [r for r in a["summary"] if r["category"] == category]
    return row


def assessed(tmp_path, value: str):
    b, _assertion = register_value(value)
    present(b.d)
    store = engineer_store(tmp_path)
    db = publish(tmp_path, store, b.d)
    return assessment.assess(devstore.inspect(db)["tables"]), db, store


def test_an_invalid_representation_is_counted_as_a_representation_and_never_as_a_valid_measurement(tmp_path):
    a, _db, _store = assessed(tmp_path, "-0.3")
    assert a["rule_set"] == "er4"
    assert of(a, "documentary_assertions")["count"] == 1 and of(a, "numerical_representations")["count"] == 1
    assert of(a, "physically_valid_numbers")["count"] == 0
    assert a["value_validity"]["current_by_status"] == {"negative_magnitude": 1}


def test_a_documentary_zero_is_not_counted_as_a_physical_measurement(tmp_path):
    a, _db, _store = assessed(tmp_path, "0")
    assert a["value_validity"]["current_by_status"] == {"zero_unconfirmed": 1}
    assert of(a, "physically_valid_numbers")["count"] == 0


def test_every_summary_row_names_its_grain_and_each_unresolved_population_says_what_is_needed(tmp_path):
    a, _db, _store = assessed(tmp_path, "-0.3")
    assert all(row["grain"] for row in a["summary"])
    needed = {(r["population"], r["reason"]): r["needed"] for r in a["evidence_needed"]}
    assert needed and all(needed.values())
    assert any(reason == "value_negative_magnitude" for _population, reason in needed)


def test_operational_qualification_reports_the_refusal_or_the_dataset_of_every_specification(tmp_path):
    db, store, _b, _dep = qualified_database(tmp_path, PRIMARY)
    access = assessment.research_access(db, store)
    assert set(access) == set(research.SPECS)
    assert (access["primary_ppv"]["state"], access["primary_ppv"]["rows"]) == ("ok", 1)
    assert access["distance_vibration"] == {"state": "refused:ApprovalMissing", "rows": 0}
    a = assessment.assess(devstore.inspect(db)["tables"], operational=access)
    assert of(a, "operationally_validated_rows")["count"] == 1
    assert assessment.assess(devstore.inspect(db)["tables"])["operational"] == "not_evaluated"
    for text in (assessment.markdown(a), assessment.markdown_aggregate(a)):
        assert "Evidence needed" in text and "Research access" in text
    assert "summary" in json.loads(json.dumps(assessment.aggregate(a)))
