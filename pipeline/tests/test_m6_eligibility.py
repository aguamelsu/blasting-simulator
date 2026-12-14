"""M6 - a directly reported maximum component PPV, documentary register values and predictions in eligibility.

Everything is synthetic: datasets built with the M4D ``Builder``, published to an isolated development database against
a synthetic governance ledger."""

from __future__ import annotations

import pytest

from abc_pipeline import devstore
from abc_pipeline.governance.fingerprint import EvidenceContext, measurement_key
from abc_pipeline.identity import recordings as idr
from abc_pipeline.measurement import compare
from governance_fixtures import Clock, new_store, with_engineer
from m4d_fixtures import EV1, PDF, Builder, sid
from m4e_fixtures import C, DI, EA, PHYS, T1, UNIT, one_deployment, put

M6 = devstore.DEV_SCHEMA_ID


def direct_report(value: str = "0.200", unit: str | None = "in/s", metric: str = "max_component_ppv"):
    """One instrument, one report that prints the maximum component PPV itself (no waveform, no component values)."""
    b = Builder()
    dep = b.deployment(EV1, "S1")
    source = b.source(sid(1), PDF, EV1)
    locator = "syn:max:ppv"
    std = float(value) if unit == "in/s" else None
    b.d["deployment_measurements"].append({
        "deployment_id": dep, "recording_ref": "R1", "origin": "instrument_reported", "channel_native": "Max",
        "metric": metric, "source_id": source, "waveform_id": None, "value": float(value), "unit": unit,
        "value_standardized": std, "unit_standardized": "in/s" if std is not None else None,
        "conversion_note": "synthetic", "sample_index": None, "locator": locator})
    b.assertion(EV1, "deployment", dep, f"reported.{metric}.Max", f"{value} {unit or ''}".strip(), source, locator, unit,
                normalized=value)
    b.assertion(EV1, "deployment", dep, "instrument_event_datetime", T1, source, "syn:time")
    return b, dep


def publish(tmp_path, store, d):
    dev = devstore.init_dev_database(tmp_path / "dev")
    devstore.publish(dev, d, store.read_state(), "syn-run", schema_id=M6)
    return devstore.inspect(dev)["tables"]


def verify(store, d, dep, *, unit=True, physical=True, event=True, deployment=True):
    items = compare.characteristics(d)
    rid = next(r["recording_id"] for r in idr.evidence(d, items)["recordings"]
               if r["legacy_deployment_id"] == dep and r["record_scope"] == "candidate_group")
    if event:
        put(store, d, "recording", rid, EA)
    if unit:
        for m in d["deployment_measurements"]:
            put(store, d, "measurement", measurement_key(m), UNIT, evidence_type="instrument_report")
    if physical:
        put(store, d, "deployment", dep, PHYS)
    if deployment:
        put(store, d, "recording", rid, DI)
    return rid


def result(t, key, rule=C):
    return next(r for r in t["eligibility_results"] if r["rule_id"] == rule and r["target_key"] == key)


@pytest.fixture
def store(tmp_path):
    s = new_store(tmp_path, Clock())
    with_engineer(s)
    return s


def test_a_verified_direct_maximum_ppv_is_eligible_without_waveform_or_components(tmp_path, store):
    b, dep = direct_report()
    verify(store, b.d, dep)
    t = publish(tmp_path, store, b.d)
    r = result(t, dep)
    assert r["status"] == "eligible", r["reason_codes_json"]
    assert t["waveform_registry"] == []
    assert [m["metric"] for m in t["deployment_measurements"]] == ["max_component_ppv"]
    [item] = [i for i in t["measurement_characteristics"] if i["quantity_id"] == "max_component_ppv"]
    assert (item["item_kind"], item["evidence_role"], item["method_set"]) == ("measurement", "instrument_report", "cm4")


@pytest.mark.parametrize("missing", ["unit", "physical", "event", "deployment"])
def test_a_direct_maximum_ppv_still_needs_every_human_verification(tmp_path, store, missing):
    b, dep = direct_report()
    verify(store, b.d, dep, **{missing: False})
    t = publish(tmp_path, store, b.d)
    assert result(t, dep)["status"] == "unresolved"


def test_an_unverified_direct_maximum_ppv_is_not_eligible(tmp_path, store):
    b, dep = direct_report()
    t = publish(tmp_path, store, b.d)
    assert result(t, dep)["status"] == "unresolved"


def test_a_verification_cannot_supply_an_unrecognised_unit(tmp_path, store):
    b, dep = direct_report(unit="cm/x")
    verify(store, b.d, dep)
    t = publish(tmp_path, store, b.d)
    assert result(t, dep)["status"] == "unresolved" and "unit_unrecognised" in result(t, dep)["reason_codes_json"]


def test_a_second_different_maximum_for_the_recording_is_not_chosen_between(tmp_path, store):
    b, dep = direct_report()
    other = b.source(sid(2), PDF, EV1)
    row = dict(b.d["deployment_measurements"][0], source_id=other, value=0.400, value_standardized=0.400,
               locator="syn:other")
    b.d["deployment_measurements"].append(row)
    b.assertion(EV1, "deployment", dep, "reported.max_component_ppv.Max", "0.400 in/s", other, "syn:other", "in/s",
                normalized="0.400")
    b.assertion(EV1, "deployment", dep, "instrument_event_datetime", T1, other, "syn:time2")
    verify(store, b.d, dep)
    t = publish(tmp_path, store, b.d)
    assert result(t, dep)["status"] == "unresolved"
    assert "multiple_distinct_numerical_values" in result(t, dep)["reason_codes_json"]


def test_a_direct_and_a_derived_maximum_of_one_recording_are_not_reconciled_by_any_rule(tmp_path, store):
    """Characterisation of a limitation: no rule compares a printed maximum with the component set, so even equal
    values stay unresolved rather than being treated as one confirmed number."""
    b, dep = one_deployment()
    top = max((m for m in b.d["deployment_measurements"] if m["metric"] == "ppv"), key=lambda m: m["value"])
    other = b.source(sid(9), PDF, EV1)
    b.d["deployment_measurements"].append(dict(top, source_id=other, metric="max_component_ppv",
                                               channel_native="Max", locator="syn:max"))
    b.assertion(EV1, "deployment", dep, "reported.max_component_ppv.Max", f"{top['value']} in/s", other, "syn:max",
                "in/s", normalized=str(top["value"]))
    b.assertion(EV1, "deployment", dep, "instrument_event_datetime", T1, other, "syn:time9")
    verify(store, b.d, dep)
    r = result(publish(tmp_path, store, b.d), dep)
    assert r["status"] == "unresolved" and "repeated_assertions_unreconciled" in r["reason_codes_json"]


def test_a_register_transcription_of_a_maximum_never_qualifies_a_deployment(tmp_path, store):
    """A documented register value has no deployment: even verified, it creates no physical observation."""
    b = Builder()
    source = b.source(sid(3), "historical_register_xlsx")
    a = b.assertion(EV1, "source", source, "register.max_component_ppv", "0.3", source, "xlsx:'VC'!J4", "in/s")
    a["event_id"] = None
    b.d["events"].clear()
    ctx = EvidenceContext(b.d)
    put(store, b.d, "assertion", a["assertion_id"], UNIT, evidence_type="instrument_report")
    t = publish(tmp_path, store, b.d)
    [item] = t["measurement_characteristics"]
    assert (item["evidence_role"], item["deployment_id"], item["event_id"]) == ("historical_register_transcription",
                                                                               None, None)
    assert result(t, item["item_id"], "pop.established_units")["status"] == "eligible"
    assert "unit_human_verified" in result(t, item["item_id"], "pop.established_units")["reason_codes_json"]
    assert t["recordings"] == [] and t["receiver_deployments"] == []
    assert not [r for r in t["eligibility_results"] if r["rule_id"].startswith(("primary_", "distance_"))]
    assert ctx.target_event("assertion", a["assertion_id"]) is None
