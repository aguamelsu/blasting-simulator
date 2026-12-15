"""M7 R3 - a physical amplitude needs a documented channel and a unit that measures its quantity. Synthetic only."""

from __future__ import annotations

import dataclasses

import pytest

from abc_pipeline import devstore, research
from m4d_fixtures import EV1, Builder, sid
from m4e_fixtures import PHYS, put
from m6_fixtures import present
from m5_fixtures import Env, standard_event
from governance_fixtures import with_engineer
from m7_fixtures import approve, engineer_store, publish

CONTENT, SAMPLED, PHYSICAL = ("waveform_signal/content", "waveform_signal/sampled_signal",
                              "waveform_signal/physical_amplitude")
FOUR = "Tran|Vert|Long|MicL"


def judged(tmp_path, units, channels=FOUR, rate=1024.0):
    """{rule: (status, reason codes)} of one synthetic waveform published to a development database."""
    b = Builder()
    dep = b.deployment(EV1, "S1")
    b.source(sid(1), "instantel_csv_full_header", EV1)
    wid = b.waveform(EV1, dep, sid(1), "R1", "ab" * 32, channels=channels)
    b.d["waveform_registry"][-1].update(sample_rate_hz=rate, channel_units=units)
    present(b.d)
    store = engineer_store(tmp_path)
    db = publish(tmp_path, store, b.d)
    return {r["rule_id"]: (r["status"], r["reason_codes_json"])
            for r in devstore.inspect(db)["tables"]["eligibility_results"] if r["target_key"] == wid}


@pytest.mark.parametrize("units", ["in/s|in/s|in/s|psi", "mm/s|mm/s|mm/s|psi"])
def test_compatible_documented_units_qualify_the_physical_amplitude(tmp_path, units):
    got = judged(tmp_path, units)
    assert got[PHYSICAL][0] == got[SAMPLED][0] == got[CONTENT][0] == "eligible"


@pytest.mark.parametrize("units", [
    "psi|psi|psi|in/s", "in/s|in/s|in/s|in/s", "psi|in/s|in/s|psi", "g|in/s|in/s|psi", "in/s|in/s|in/s|db(l)"])
def test_a_recognised_unit_of_the_wrong_dimension_does_not_qualify(tmp_path, units):
    got = judged(tmp_path, units)
    assert got[PHYSICAL][0] == "unresolved" and "amplitude_unit_incompatible" in got[PHYSICAL][1]
    assert got[CONTENT][0] == got[SAMPLED][0] == "eligible"


@pytest.mark.parametrize("channels", ["Ch1|Ch2|Ch3|Ch4", "Tran|Vert|Long|Aux", "Tran|Tran|Long|MicL"],
                         ids=["unknown", "one-unknown", "duplicated"])
def test_an_unknown_or_ambiguous_channel_definition_stays_unresolved(tmp_path, channels):
    got = judged(tmp_path, "in/s|in/s|in/s|psi", channels=channels)
    assert got[PHYSICAL][0] == "unresolved" and "channel_definition_unknown" in got[PHYSICAL][1]
    assert got[CONTENT][0] == "eligible"


@pytest.mark.parametrize("units", [None, "in/s|in/s|in/s|", "in/s|in/s|in/s", "in/s|in/s|in/s|psi|psi", "in/s|x|in/s|psi"],
                         ids=["none", "one-missing", "too-few", "too-many", "unrecognised"])
def test_missing_or_mismatched_units_keep_content_but_not_physical_amplitude(tmp_path, units):
    got = judged(tmp_path, units)
    assert got[PHYSICAL][0] == "unresolved" and "amplitude_unit_unknown" in got[PHYSICAL][1]
    assert got[CONTENT][0] == got[SAMPLED][0] == "eligible"


@pytest.mark.parametrize("rate, code", [(float("inf"), "sampling_rate_invalid"), (float("nan"), None),
                                        (0.0, "sampling_rate_unknown"), (None, "sampling_rate_unknown")],
                         ids=["infinite", "nan", "zero", "absent"])
def test_sampling_metadata_that_is_not_a_positive_finite_rate_is_refused(tmp_path, rate, code):
    got = judged(tmp_path, "in/s|in/s|in/s|psi", rate=rate)
    assert got[SAMPLED][0] == "unresolved" and (code is None or code in got[SAMPLED][1])
    assert got[CONTENT][0] == "eligible"


def test_signed_samples_are_kept_and_served(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    env = Env(tmp_path, raw)
    with_engineer(env.gov)
    spec = research.SPECS["waveform_physical"]
    approve(env.gov, spec)
    standard_event(env)
    env.ingest()
    ds = research.validated(env.dev, spec, governance=env.gov)
    [row] = ds.rows
    samples = ds.load_waveform(row["waveform_id"])
    assert (samples.select_dtypes("number") < 0).any().any()


def test_an_analysis_that_requires_a_human_verification_waits_for_it(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    env = Env(tmp_path, raw)
    with_engineer(env.gov)
    plain = research.SPECS["waveform_physical"]
    strict = dataclasses.replace(plain, name="waveform_verified", required_verifications=(PHYS,))
    approve(env.gov, plain, strict)
    standard_event(env)
    env.ingest()
    assert len(research.validated(env.dev, plain, governance=env.gov).rows) == 1
    waiting = research.validated(env.dev, strict, governance=env.gov)
    assert waiting.rows == [] and waiting.excluded[0]["reasons"] == [f"required_verification_missing:{PHYS}"]

    tables = devstore.inspect(env.dev)["tables"]
    [wave] = tables["waveform_registry"]
    put(env.gov, tables, "deployment", wave["deployment_id"], PHYS)
    env.ingest()
    assert [r["waveform_id"] for r in research.validated(env.dev, strict, governance=env.gov).rows] == [
        wave["waveform_id"]]
