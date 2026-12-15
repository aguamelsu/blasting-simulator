"""M7 R3 - the acceptance harness refuses a manifest it cannot evaluate instead of passing it. Synthetic only."""

from __future__ import annotations

import json

import pytest

from abc_pipeline import acceptance, devstore, research
from governance_fixtures import with_engineer
from m5_fixtures import Env, standard_event
from m7_fixtures import qualified_database

PRIMARY = research.SPECS["primary_ppv"]
C = "primary_event_receiver_ppv"


@pytest.fixture(scope="module")
def database(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("acceptance")
    db, store, _b, dep = qualified_database(tmp, PRIMARY)
    return db, store, dep


def run(tmp_path, database, *checks, **top):
    db, store, _dep = database
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps({"abc_acceptance_manifest": 1, "checks": list(checks), **top}), encoding="utf-8")
    return acceptance.run(path, db, governance=store)


def count(**kw):
    return {"id": "c", "check": "count", "table": "predictions", "count": 0, **kw}


def values(**kw):
    return {"id": "v", "check": "values", "table": "source_registry", "expect": {"parse_status": "parsed"}, **kw}


def eligibility(**kw):
    return {"id": "e", "check": "eligibility", "rule_id": C, "statuses": {"eligible": 1}, **kw}


def dataset(**kw):
    return {"id": "d", "check": "dataset", "spec": "primary_ppv", "status": "ok", **kw}


def changes(**kw):
    return {"id": "g", "check": "changes", "table": "events", "key": ["event_id"], "added": 0, **kw}


MALFORMED = {
    # case A and case B of the independent review
    "unknown-rule-reason-only": {"id": "a", "check": "eligibility", "rule_id": "no_such_rule",
                                 "reasons_exclude": ["value_non_finite"]},
    "unknown-column-empty-table": count(where={"no_such_column": 1}),
    "unknown-rule-with-empty-statuses": eligibility(rule_id="no_such_rule", statuses={}),
    "unknown-table": count(table="no_such_table"),
    "unknown-filter-column": values(where={"nope": "x"}),
    "unknown-expected-column": values(expect={"nope": "x"}),
    "unknown-eligibility-column": eligibility(where={"nope": "x"}),
    "filter-of-the-wrong-type": count(where={"value_original_f64": "0.3"}),
    "filter-value-not-allowed": count(table="eligibility_results", where={"status": "Eligible"}),
    "filter-on-unknown-rule": count(table="eligibility_results", where={"rule_id": "no_such_rule"}),
    "filter-on-unknown-reason": count(table="eligibility_reasons", where={"reason_code": "no_such_reason"}),
    "filter-not-an-object": count(where=["event_id"]),
    "filter-value-not-scalar": count(where={"event_id": ["EV1"]}),
    "count-missing": {"id": "c", "check": "count", "table": "predictions"},
    "count-negative": count(count=-1),
    "count-text": count(count="0"),
    "count-bool": count(count=False),
    "misspelt-field": count(were={"event_id": "EV1"}),
    "values-without-expect": {"id": "v", "check": "values", "table": "source_registry"},
    "values-empty-expect": values(expect={}),
    "eligibility-without-expectation": {"id": "e", "check": "eligibility", "rule_id": C},
    "eligibility-empty-reasons": {"id": "e", "check": "eligibility", "rule_id": C, "reasons_exclude": []},
    "eligibility-unknown-status": eligibility(statuses={"accepted": 1}),
    "eligibility-zero-status": eligibility(statuses={"eligible": 0}),
    "eligibility-unknown-reason": eligibility(reasons_exclude=["no_such_reason"]),
    "eligibility-reasons-text": eligibility(reasons_include="value_non_finite"),
    "eligibility-misspelt": eligibility(reason_include=["value_non_finite"]),
    "dataset-unknown-spec": dataset(spec="nope"),
    "dataset-no-expectation": {"id": "d", "check": "dataset", "spec": "primary_ppv"},
    "dataset-unknown-status": dataset(status="fine"),
    "dataset-unknown-column": dataset(rows=[{"nope": 1}]),
    "dataset-empty-row": dataset(rows=[{}]),
    "dataset-unknown-refusal": {"id": "d", "check": "dataset", "spec": "primary_ppv", "refused": "Nope"},
    "dataset-refusal-and-rows": {"id": "d", "check": "dataset", "spec": "primary_ppv", "refused": "ApprovalMissing",
                                 "rows": []},
    "dataset-unknown-reason": dataset(excluded_reasons={"no_such_reason": 0}),
    "changes-unknown-table": changes(table="nope"),
    "changes-unknown-key": changes(key=["nope"]),
    "changes-key-not-unique": changes(table="eligibility_results", key=["rule_set"]),
    "changes-empty-key": changes(key=[]),
    "changes-no-expectation": {"id": "g", "check": "changes", "table": "events", "key": ["event_id"]},
    "changes-unknown-ignored": changes(ignore=["nope"]),
    "unknown-kind": {"id": "x", "check": "nope"},
    "blank-id": count(id="  "),
}


@pytest.mark.parametrize("name", sorted(MALFORMED))
def test_a_check_that_cannot_be_evaluated_is_an_error_never_a_pass(tmp_path, database, name):
    with pytest.raises(acceptance.ManifestError):
        run(tmp_path, database, MALFORMED[name])


def test_duplicate_identifiers_are_refused(tmp_path, database):
    with pytest.raises(acceptance.ManifestError, match="more than once"):
        run(tmp_path, database, count(), count())


def test_one_malformed_check_stops_the_whole_manifest_before_anything_is_reported(tmp_path, database):
    with pytest.raises(acceptance.ManifestError):
        run(tmp_path, database, count(), MALFORMED["unknown-rule-reason-only"] | {"id": "later"})


def test_a_reason_only_assertion_fails_when_it_matches_no_result(tmp_path, database):
    report = run(tmp_path, database, {"id": "r", "check": "eligibility", "rule_id": C,
                                      "where": {"target_key": "nobody"},
                                      "reasons_exclude": ["value_non_finite"]})
    assert report["failed"] == 1 and "no result matches" in report["failures"][0]["problems"][0]


def test_explicitly_empty_populations_can_still_be_asserted(tmp_path, database):
    report = run(tmp_path, database, count(), count(id="f", where={"prediction_id": "none"}),
                 eligibility(id="z", where={"target_key": "nobody"}, statuses={}))
    assert report["failed"] == 0 and report["passed"] == 3


def test_valid_positive_and_negative_scenarios(tmp_path, database):
    _db, _store, dep = database
    good = [values(), eligibility(reasons_include=["unit_human_verified"], reasons_exclude=["value_non_finite"]),
            dataset(rows=[{"key": dep, "value_in_s": 0.2}]), count(id="s", table="source_registry", count=1)]
    assert run(tmp_path, database, *good, description="synthetic")["failed"] == 0
    bad = [values(expect={"parse_status": "parse_failed"}), eligibility(statuses={"ineligible": 1}),
           dataset(rows=[]), count(id="s", table="source_registry", count=2)]
    assert run(tmp_path, database, *bad)["failed"] == 4


def test_a_date_filter_finds_the_rows_that_hold_that_date(tmp_path):
    """In R2 a date written in a manifest never equalled a date column, so a count of 0 passed whatever was there."""
    raw = tmp_path / "raw"
    raw.mkdir()
    env = Env(tmp_path, raw)
    with_engineer(env.gov)
    standard_event(env)
    env.ingest()
    [event] = devstore.inspect(env.dev)["tables"]["events"]
    assert event["event_date"] is not None
    check = count(table="events", where={"event_date": event["event_date"].isoformat()}, count=1)
    assert run(tmp_path, (env.dev, env.gov, None), check)["failed"] == 0