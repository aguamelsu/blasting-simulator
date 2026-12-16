"""M7 R4 positive control (mandatory): the evidence-supported synthetic case reaches validated research, and loses it
again when a supporting item is removed or replaced. See ``m7_r4_positive_control.py`` for the scenario."""

from __future__ import annotations

import json

import pytest

import m7_r4_positive_control as pc


@pytest.fixture(scope="module")
def evidence(tmp_path_factory):
    return pc.run(tmp_path_factory.mktemp("positive_control"))


def test_every_derived_maximum_comes_from_documented_components_not_from_sensor_check(evidence):
    step = evidence["steps"][0]
    report_derived = [d for d in step["derived_maxima"] if d["method_set"] == "cm5"]
    assert {d["event"] for d in report_derived} == {"EV1", "EV2"}
    assert all("printed geophone section header" in d["basis"] for d in report_derived)


def test_the_independently_calculated_maximum_enters_validated_primary_ppv_with_its_provenance(evidence):
    rows = {r["event_id"]: r for r in evidence["primary_rows"]}
    assert set(rows) == {"EV1", "EV2"}
    for event, row in rows.items():
        assert row["value_in_s"] == pytest.approx(evidence["expected"][event], abs=1e-12)   # independent value
        assert row["unit"] == "in/s" and row["quantity"] == "max_component_ppv"
        assert row["deployment_id"] == evidence["deployments"][event]                       # event-receiver identity
        assert row["deployment_id"].startswith(event + "__")
        assert len(json.loads(row["recording_ids_json"])) == 1 and json.loads(row["item_ids_json"])
    meta = evidence["steps"][1]["metadata"]
    assert meta["schema_version"] == "4.dev-m7.3" and meta["rule_set"] == "er5" and meta["n_included"] == 2


def test_waveform_physical_does_not_qualify_a_circular_association_until_it_is_verified(evidence):
    before = evidence["waveform_before"]
    assert before["included_events"] == ["EV1"]                                  # its own header documents the metadata
    [excluded] = before["excluded"]
    assert excluded["reasons"] == ["waveform_association_not_established"]       # the inherited, circular one
    assert evidence["waveform_after"] == ["EV1", "EV2"]                          # an authorised verification qualifies it


def test_removing_replacing_and_restoring_a_supporting_item_is_followed_by_current_research(evidence):
    assert evidence["missing"] == ["EV2"]                                        # the evidence is no longer current
    assert evidence["restored"] == ["EV1", "EV2"]                                # same content: the decisions apply again
    assert evidence["replaced"] == ["EV2"]                                       # changed content: verifications are stale
    step = next(s for s in evidence["steps"] if s["step"] == "supporting_report_replaced")
    assert any("verification_stale" in r for reasons in step["excluded"] for r in reasons)


def test_reingestion_of_unchanged_evidence_publishes_nothing(evidence):
    assert evidence["idempotent"].startswith("unchanged")
