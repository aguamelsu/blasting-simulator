"""M7 R4 - a waveform association that rests on matching the waveform's own amplitudes does not qualify the waveform's
physical metadata (finding F-11). Synthetic only.

er4 (frozen) treated the circular association as a limitation; er5 leaves the metadata unqualified until an independent
documentary basis or an authorised human verification of the association exists. Content, the provisional association
and exploratory access are preserved, and the measured values of instrument reports are not touched."""

from __future__ import annotations

import pytest

from abc_pipeline.eligibility import evaluate as m4e
from abc_pipeline.eligibility import rules as R
from abc_pipeline.governance.engine import evaluate
from abc_pipeline.governance.fingerprint import EvidenceContext
from abc_pipeline.identity import recordings as idr
from abc_pipeline.measurement import compare
from governance_fixtures import Clock, new_store, with_engineer
from m4e_fixtures import DI, ledger, one_deployment, put
from test_m4e_eligibility import waveform

CONTENT, SAMPLED, PHYSICAL = ("waveform_signal/content", "waveform_signal/sampled_signal",
                              "waveform_signal/physical_amplitude")
OBSERVATION = "descriptive_vibration/physical_observation"


def run_as(d, rule_set, evaluation=None, records=()):
    m4c = compare.build(d)
    t4d = idr.build(d, m4c, evaluation, records)
    t4e = m4e.build({**d, **m4c}, m4c, {**t4d}, evaluation, rule_set)
    res = {(r["rule_id"], r["target_key"]): r for r in t4e["eligibility_results"]}
    why = {}
    for z in t4e["eligibility_reasons"]:
        why.setdefault(z["result_id"], []).append(z)
    return res, why


def status(res, rule, key):
    return res[(rule, key)]["status"]


def codes(res, why, rule, key, *roles):
    r = res[(rule, key)]
    return sorted({z["reason_code"] for z in why.get(r["result_id"], []) if not roles or z["reason_role"] in roles})


@pytest.fixture
def gov(tmp_path):
    s = new_store(tmp_path, Clock())
    with_engineer(s)
    return s


def inherited():
    b, dep = one_deployment()
    w = waveform(b, dep, 2, content="3" * 64, link="corroborated_by_report")      # tied to the report by amplitudes only
    own = waveform(b, dep, 3, content="4" * 64, link="documented_in_file")         # documents its own metadata
    return b, w, own


def test_er4_is_unchanged_and_er5_gates_only_the_inherited_metadata():
    b, w, own = inherited()
    res4, _ = run_as(b.d, "er4")
    assert [status(res4, p, w) for p in (CONTENT, SAMPLED, PHYSICAL)] == ["eligible"] * 3       # frozen behaviour
    res5, why5 = run_as(b.d, "er5")
    assert status(res5, CONTENT, w) == "eligible"                                 # content and exploration unchanged
    assert "waveform_association_circular_amplitude_match" in codes(res5, why5, CONTENT, w, "limitation")
    for profile in (SAMPLED, PHYSICAL):
        assert status(res5, profile, w) == "unresolved"
        assert codes(res5, why5, profile, w, "missing_evidence") == ["waveform_association_not_established"]
        assert status(res5, profile, own) == "eligible"                           # its own header qualifies it
    assert {r["rule_set"] for r in res5.values()} == {"er5"}


def test_the_circular_association_is_stated_not_hidden():
    b, w, _own = inherited()
    res, why = run_as(b.d, "er5")
    reason = next(z for z in why[res[(PHYSICAL, w)]["result_id"]] if z["reason_code"] == "waveform_association_not_established")
    assert reason["dimension"] == "deployment_identity" and reason["actual_state"] == "missing"
    assert "circular" in reason["detail"]


def test_physical_vibration_measured_values_do_not_depend_on_the_waveform_association():
    b, w, _own = inherited()
    res4, _ = run_as(b.d, "er4")
    res5, _ = run_as(b.d, "er5")
    observations = {k: v["status"] for k, v in res5.items() if k[0] == OBSERVATION}
    assert observations == {k: v["status"] for k, v in res4.items() if k[0] == OBSERVATION}


def test_an_authorised_verification_of_the_waveform_association_qualifies_the_metadata(gov):
    b, w, _own = inherited()
    put(gov, b.d, "waveform", w, DI)
    ev, records = ledger(gov, b.d)
    res, why = run_as(b.d, "er5", ev, records)
    for profile in (SAMPLED, PHYSICAL):
        assert status(res, profile, w) == "eligible"
        assert "waveform_association_human_verified" in codes(res, why, profile, w, "inclusion")
    assert "waveform_association_circular_amplitude_match" in codes(res, why, CONTENT, w, "limitation")  # still stated


@pytest.mark.parametrize("outcome,expected,code", [("reject", "ineligible", "waveform_association_rejected")])
def test_a_rejected_association_excludes_the_inherited_metadata(gov, outcome, expected, code):
    b, w, _own = inherited()
    put(gov, b.d, "waveform", w, DI, action="reject")
    ev, records = ledger(gov, b.d)
    res, why = run_as(b.d, "er5", ev, records)
    assert status(res, PHYSICAL, w) == expected and code in codes(res, why, PHYSICAL, w)
    assert status(res, CONTENT, w) == "eligible"                                  # content is never removed


def test_a_verification_goes_stale_when_the_association_evidence_changes(gov):
    b, w, _own = inherited()
    put(gov, b.d, "waveform", w, DI)
    row = next(x for x in b.d["waveform_registry"] if x["waveform_id"] == w)
    row["channel_units"] = "in/s|in/s|in/s|mbar"                                  # the inherited metadata changed
    ev, records = ledger(gov, b.d)
    res, why = run_as(b.d, "er5", ev, records)
    assert status(res, PHYSICAL, w) == "unresolved"
    assert "waveform_association_verification_stale" in codes(res, why, PHYSICAL, w, "missing_evidence")


def test_the_rule_set_definition_names_the_requirement_and_is_versioned():
    d5, d4 = R.definition("er5"), R.definition("er4")
    assert "waveform_association" in d5 and "waveform_association" not in d4
    assert R.rules_sha256("er5") != R.rules_sha256("er4") and R.CURRENT_RULE_SET == "er5"
    assert set(R.REASONS_4) < set(R.REASONS_5)
    assert R.rules_sha256("er4").startswith("dc8dfcaa")                            # er4 frozen
    assert R.RULES_5[PHYSICAL]["levels"]["association"] == "A"
