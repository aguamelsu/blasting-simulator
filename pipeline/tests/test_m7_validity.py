"""M7 §5 - numerical and physical validity of values (rule set er3).

Everything is synthetic: datasets built with the M4D ``Builder``, evaluated against a synthetic governance ledger."""

from __future__ import annotations

import pytest

from abc_pipeline.eligibility import evaluate as m4e
from abc_pipeline.eligibility import rules as R
from abc_pipeline.eligibility import validity as V
from abc_pipeline.governance.fingerprint import UnsupportedTarget
from abc_pipeline.identity import recordings as idr
from abc_pipeline.measurement import compare
from abc_pipeline.measurement import quantities as Q
from governance_fixtures import Clock, new_store, with_engineer
from m4d_fixtures import EV1, PDF, Builder, sid
from m4e_fixtures import PHYS, ledger, one_deployment, put
from test_m6_eligibility import direct_report, verify

NUM, UNITS, QTY = "pop.numerical_measurements", "pop.established_units", "pop.established_quantity"
ASSERTIONS = "pop.value_assertions"
DOC, OBS = "descriptive_vibration/documentary_assertion", "descriptive_vibration/physical_observation"
PRIMARY = "primary_event_receiver_ppv"


@pytest.fixture
def store(tmp_path):
    s = new_store(tmp_path, Clock())
    with_engineer(s)
    return s


def evaluate(d, store, rule_set="er3", method_set=None):
    ev, records = ledger(store, d)
    m4c = compare.build(d, method_set)
    t4d = idr.build(d, m4c, ev, records)
    out = m4e.build({**d, **m4c}, m4c, {**t4d}, ev, rule_set)
    reasons: dict[str, set[str]] = {}
    for z in out["eligibility_reasons"]:
        reasons.setdefault(z["result_id"], set()).add(z["reason_code"])
    res = {(r["rule_id"], r["target_key"]): (r["status"], reasons.get(r["result_id"], set()))
           for r in out["eligibility_results"]}
    return res, m4c["measurement_characteristics"]


def item(items, quantity="max_component_ppv", kind=None):
    [i] = [i for i in items if i["quantity_id"] == quantity and (kind is None or i["item_kind"] == kind)]
    return i["item_id"]


def register_value(value: str, field: str = "register.max_component_ppv", unit: str = "in/s"):
    """One historical-register cell: a documentary transcription that names no instrument."""
    b = Builder()
    b.event(EV1)
    s = b.source(sid(7), "vibration_register_xlsx", EV1)
    a = b.assertion(EV1, "source", s, field, value, s, "xlsx:'VC'!J4", unit)
    return b, a["assertion_id"]


def test_er1_er2_and_the_reviewed_er3_definitions_are_unchanged():
    assert R.rules_sha256("er1") == "4700c966dd5564da941f77df85d835cbff7edf2e30b5a3cd0e93d336ad58353d"
    assert R.rules_sha256("er2") == "9d34afdda049c2725838b7caf4ae526ddb464a7cfd62e509a167b78a97e92251"
    assert R.rules_sha256("er3") == "4e03cf5b4f8383db9136648135b102dc9acabff1e2fd03a2167583cf6929f552"


def test_every_quantity_has_exactly_one_sign_rule():
    groups = (V.NONNEGATIVE, V.UNDOCUMENTED_SIGN, V.SIGNED)
    assert set().union(*groups) == set(Q.QUANTITIES)
    assert sum(len(g) for g in groups) == len(Q.QUANTITIES)


@pytest.mark.parametrize("quantity, value, role, expected", [
    ("max_component_ppv", -0.2, "instrument_report", V.NEGATIVE),
    ("component_ppv", float("nan"), "instrument_report", V.NON_FINITE),
    ("peak_vector_sum", float("inf"), "instrument_report", V.NON_FINITE),
    ("sound_level_unspecified", float("-inf"), "instrument_report", V.NON_FINITE),
    ("vibration_velocity_unspecified", -0.2, "engineering_transcription", V.NEGATIVE_UNDOCUMENTED),
    ("peak_sound_level", -3.0, "instrument_report", V.VALID),
    ("time_of_peak", -0.1, "instrument_report", V.VALID),
    ("time_of_peak", 0.0, "engineering_transcription", V.VALID),
    ("max_component_ppv", 0.0, "instrument_report", V.VALID),
    ("max_component_ppv", 0.0, "historical_register_transcription", V.ZERO_UNCONFIRMED),
    ("max_component_ppv", None, "instrument_report", V.NO_VALUE),
])
def test_value_status(quantity, value, role, expected):
    i = {"quantity_id": quantity, "evidence_role": role, "value_original_f64": value, "value_canonical": None,
         "value_canonical_text": None, "value_text": None}
    assert V.value_status(i) == expected


def test_an_unparseable_stated_value_is_reported_as_such():
    i = {"quantity_id": "component_ppv", "evidence_role": "instrument_report", "value_original_f64": None,
         "value_canonical": None, "value_canonical_text": "0.1.2", "value_text": None}
    assert V.value_status(i) == V.UNPARSEABLE


@pytest.mark.parametrize("value, code", [("-0.200", "value_negative_magnitude"), ("nan", "value_non_finite"),
                                         ("inf", "value_non_finite")])
def test_an_invalid_direct_maximum_is_inventoried_but_qualifies_nowhere(store, value, code):
    b, dep = direct_report(value)
    res, items = evaluate(b.d, store)
    iid = item(items)
    for rule in (NUM, UNITS, DOC):
        status, codes = res[(rule, iid)]
        assert status == "ineligible" and code in codes, rule
    status, codes = res[(ASSERTIONS, iid)]
    assert status == "eligible" and code in codes                      # retained, with an explicit status
    assert [s for (rule, _k), (s, _c) in res.items() if rule == OBS] == ["unresolved"]
    assert res[(PRIMARY, dep)][0] == "ineligible"


def test_er2_results_for_an_invalid_value_are_reproduced_unchanged(store):
    b, _dep = direct_report("-0.200")
    res, items = evaluate(b.d, store, "er2")
    assert res[(NUM, item(items))][0] == "eligible"
    assert res[(DOC, item(items))][0] == "eligible"


def test_a_zero_reported_by_an_instrument_is_a_valid_magnitude(store):
    b, _dep = direct_report("0.000")
    res, items = evaluate(b.d, store)
    for rule in (NUM, UNITS, DOC):
        assert res[(rule, item(items))][0] == "eligible", rule


def test_a_documentary_zero_is_a_number_but_not_an_established_physical_measurement(store):
    b, aid = register_value("0")
    res, items = evaluate(b.d, store)
    iid = item(items)
    assert res[(NUM, iid)][0] == "eligible" and "value_zero_unconfirmed" in res[(NUM, iid)][1]
    status, codes = res[(DOC, iid)]
    assert status == "unresolved" and "value_zero_unconfirmed" in codes
    with pytest.raises(UnsupportedTarget):          # no human path: governance cannot verify a document assertion
        put(store, b.d, "assertion", aid, PHYS)


def test_human_verification_never_makes_a_negative_magnitude_valid(store):
    b, dep = direct_report("-0.400")
    verify(store, b.d, dep)
    res, items = evaluate(b.d, store)
    status, codes = res[(DOC, item(items))]
    assert status == "ineligible" and "value_negative_magnitude" in codes
    assert res[(PRIMARY, dep)][0] == "ineligible"


def test_a_negative_value_of_an_undocumented_velocity_is_unresolved_not_discarded(store):
    b, _aid = register_value("-0.4", "register.vibration_velocity")
    res, items = evaluate(b.d, store)
    status, codes = res[(NUM, item(items, "vibration_velocity_unspecified"))]
    assert status == "unresolved" and "value_sign_not_interpretable" in codes


def test_a_negative_decibel_level_stays_a_valid_number(store):
    b, _aid = register_value("-3", "register.sound_level_db", "db")
    res, items = evaluate(b.d, store)
    assert res[(NUM, item(items, "sound_level_unspecified"))][0] == "eligible"


def test_a_maximum_derived_beside_an_invalid_component_is_excluded_from_value_populations(store):
    b, dep = one_deployment()
    row = next(m for m in b.d["deployment_measurements"] if m["channel_native"] == "Tran")
    row["value"] = row["value_standardized"] = -0.1
    a = next(x for x in b.d["field_assertions"] if x["field_name"] == "reported.ppv.Tran")
    a["value_original"], a["value_normalized"] = "-0.100 in/s", "-0.100"
    res, items = evaluate(b.d, store, method_set="cm4")          # the frozen method set derives it; eligibility rejects it
    derived = item(items, kind="derived")
    for rule in (NUM, UNITS):
        status, codes = res[(rule, derived)]
        assert status == "ineligible" and "component_value_invalid" in codes, rule
    [(status, codes)] = [v for (rule, _k), v in res.items() if rule == OBS]
    assert "recording_has_invalid_value" in codes
    assert res[(PRIMARY, dep)][0] != "eligible"
    # cm5 (M7 R4 addendum) never derives a maximum from a negative component: the evidence stays, the maximum does not
    res5, items5 = evaluate(b.d, store)
    assert not [i for i in items5 if i["quantity_id"] == "max_component_ppv" and i["item_kind"] == "derived"]
    assert res5[(PRIMARY, dep)][0] != "eligible"


def test_the_source_inventory_states_that_a_document_holds_an_invalid_value(store):
    b, _dep = direct_report("-0.200")
    res, _items = evaluate(b.d, store)
    status, codes = res[("source_inventory", sid(1))]
    assert status == "eligible" and "invalid_value_in_document" in codes
