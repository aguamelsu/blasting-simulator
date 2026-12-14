"""M6 - the population assessment generated from a development snapshot (synthetic registers, instruments, governance)."""

from __future__ import annotations

import json

import pytest

from abc_pipeline import assessment
from m6_fixtures import RegisterEnv, ROWS_2023, ROWS_2025, present, register_bytes
from test_m6_eligibility import direct_report, publish, verify
from governance_fixtures import Clock, new_store, with_engineer

RECORD_ROWS = len(ROWS_2023) + len(ROWS_2025)


def assessed(tmp_path, *names_and_data):
    env = RegisterEnv(tmp_path)
    for name, data in names_and_data or (("register.xlsx", None),):
        env.put_register(name, data)
    env.ingest()
    env.a = assessment.assess(env.state())
    return env


def population(a, rule):
    return next(p for p in a["populations"] if p["rule_id"] == rule)


def test_every_source_worksheet_and_row_is_accounted(tmp_path):
    inv = assessed(tmp_path).a["source_inventory"]
    assert inv["content_identities"] == 1
    assert inv["occurrences_by_path_status"] == {"present": 1}
    assert inv["sources_by_currency"] == {"current": 1}
    assert inv["worksheets_by_classification"] == {"derived_compilation": 1, "not_a_record_sheet": 1,
                                                   "record_sheet": 2}
    assert inv["register_rows_extracted"] == RECORD_ROWS
    assert inv["register_rows_excluded_by_reason"] == {"summary_row": 1}


def test_counts_by_worksheet_and_period(tmp_path):
    d = assessed(tmp_path).a["documentary_rows"]
    sheets = {s["sheet"]: s for s in d["by_source_and_worksheet"]}
    assert (sheets["VC2023"]["rows"], sheets["VC2023"]["numeric_vibration"], sheets["VC2023"]["unit_documented"],
            sheets["VC2023"]["unit_unconfirmed"]) == (3, 2, 2, 0)
    assert (sheets["VC2025"]["rows"], sheets["VC2025"]["numeric_vibration"], sheets["VC2025"]["unit_documented"],
            sheets["VC2025"]["unit_unconfirmed"]) == (4, 1, 0, 1)
    periods = {p["period"]: p["row_assertions"] for p in d["by_period"]}
    assert periods == {"2023": 2, "2025": 4, "undated": 1}


def test_every_population_states_its_grain_and_its_statuses_sum_to_its_denominator(tmp_path):
    a = assessed(tmp_path).a
    for rule in ("pop.sources", "pop.numerical_measurements", "pop.established_units", "pop.established_quantity",
                 "pop.event_association", "pop.deployment_association", "primary_event_receiver_ppv",
                 "supplier_benchmarking"):
        p = population(a, rule)
        assert p["grain"] and p["denominator"] == sum(n for s in p["by_currency"].values() for n in s.values()), rule
    units = population(a, "pop.established_units")
    # the grain also holds frequency and sound-level values, so vibration is stated on its own
    assert (units["grain"], units["denominator"]) == ("measurement_item", 12)
    assert units["current_by_quantity_family"]["vibration_velocity"] == {"eligible": 2, "unresolved": 1}
    assert set(units["current_by_quantity_family"]) == {"vibration_velocity", "frequency", "sound_level"}
    # reasons count distinct targets and may overlap; they are never added up
    assert all(0 < r["targets"] <= units["denominator"] for r in units["reasons"])


def test_the_funnel_states_its_grain_and_filter_order(tmp_path):
    f = assessed(tmp_path).a["measurement_funnel"]
    assert f["grain"] == "measurement_item of current sources, one funnel per quantity family"
    steps = f["families"]["vibration_velocity"]
    assert [s["count"] for s in steps] == [3, 3, 2, 0]
    assert [s["filter"] for s in steps] == ["all documentary measurement items", "numerical value",
                                                "and established unit", "and established quantity"]


def test_two_copies_of_a_register_do_not_double_the_documentary_rows(tmp_path):
    a = assessed(tmp_path, ("a.xlsx", register_bytes()), ("b.xlsx", register_bytes(with_compilation=False))).a
    d = a["documentary_rows"]
    assert d["row_assertions_by_currency"] == {"current": 2 * RECORD_ROWS}
    assert d["distinct_row_keys_current"] == RECORD_ROWS
    assert d["keys_asserted_by_several_current_sources"] == RECORD_ROWS
    assert d["keys_with_differing_values_between_current_sources"] == 0
    units = population(a, "pop.established_units")
    assert units["register_transcriptions_current"]["vibration_velocity"] == {
        "eligible_assertions": 4, "eligible_distinct_row_keys": 2}
    assert a["physical"]["qualified_primary_observations"]["current"] == 0


def test_a_disagreement_between_two_current_sources_is_competing_evidence(tmp_path):
    changed = [ROWS_2023[0][:9] + (0.999,) + ROWS_2023[0][10:], *ROWS_2023[1:]]
    a = assessed(tmp_path, ("a.xlsx", register_bytes()),
                 ("b.xlsx", register_bytes(rows_2023=changed, with_compilation=False))).a
    d = a["documentary_rows"]
    assert d["distinct_row_keys_current"] == RECORD_ROWS
    assert d["keys_with_differing_values_between_current_sources"] == 1
    assert any("differ" in c["item"] and c["count"] == 1 for c in a["to_confirm"])


def test_replaced_content_at_one_path_is_superseded_and_never_added_to_the_current_population(tmp_path):
    env = assessed(tmp_path)
    changed = [ROWS_2023[0][:9] + (0.999,) + ROWS_2023[0][10:], *ROWS_2023[1:]]
    env.put_register(data=register_bytes(rows_2023=changed))
    env.ingest()
    a = assessment.assess(env.state())
    assert a["source_inventory"]["sources_by_currency"] == {"current": 1, "superseded": 1}
    d = a["documentary_rows"]
    assert d["row_assertions_by_currency"] == {"current": RECORD_ROWS, "superseded": RECORD_ROWS}
    assert d["distinct_row_keys_current"] == RECORD_ROWS and d["distinct_row_keys_only_superseded"] == 0
    assert d["keys_whose_superseded_value_differs_from_current"] == 1
    units = population(a, "pop.established_units")
    assert units["current_by_quantity_family"]["vibration_velocity"] == {"eligible": 2, "unresolved": 1}
    assert units["by_currency"]["superseded"] == units["by_currency"]["current"]     # apart, never added
    assert [s["count"] for s in a["measurement_funnel"]["families"]["vibration_velocity"]] == [3, 3, 2, 0]


def test_a_removed_file_is_retained_evidence_not_a_current_or_an_additional_observation(tmp_path):
    env = assessed(tmp_path, ("a.xlsx", register_bytes()), ("b.xlsx", register_bytes(with_compilation=False)))
    (env.registers / "b.xlsx").unlink()
    env.ingest()
    a = assessment.assess(env.state())
    assert a["source_inventory"]["sources_by_currency"] == {"current": 1, "retained_missing": 1}
    d = a["documentary_rows"]
    assert d["distinct_row_keys_current"] == RECORD_ROWS and d["distinct_row_keys_only_retained"] == 0
    assert d["keys_asserted_by_several_current_sources"] == 0


def test_supplier_predictions_and_their_missing_evidence(tmp_path):
    s = assessed(tmp_path).a["supplier"]
    assert s["predictions_by_currency"] == {"current": 2}
    assert s["current_by_provider"] == {"DYNO": 2}
    assert (s["current_with_established_unit"], s["current_with_documented_quantity"]) == (0, 0)
    assert s["current_independence"] == {"not_documented": 2}
    assert s["current_same_row_measured_value_present"] == 1      # candidate counterpart only
    assert s["current_without_same_row_measured_value"] == 1
    assert (s["pairing_claims"], s["eligible_benchmarks"]) == (0, {})


def test_open_items_name_what_the_engineer_has_to_confirm(tmp_path):
    items = assessed(tmp_path).a["to_confirm"]
    unit = next(c for c in items if "VIBRACION SISMOGRAFO" in c["item"] and c["item"].startswith("unit"))
    assert unit["count"] == 1
    assert all(c["count"] > 0 and c["grain"] for c in items)


def test_reasons_carry_their_role_and_only_blocking_ones_are_open_items(tmp_path):
    store = new_store(tmp_path, Clock())
    with_engineer(store)
    b, dep = direct_report()
    verify(store, b.d, dep, unit=False)                    # everything but the unit
    a = assessment.assess(publish(tmp_path, store, b.d))
    roles = {(r["reason"], r["role"]) for r in population(a, "primary_event_receiver_ppv")["reasons"]}
    assert ("recording_identity_established", "inclusion") in roles
    assert ("unit_not_human_verified", "missing_evidence") in roles
    items = [c["item"] for c in a["to_confirm"] if c["grain"].startswith("receiver_deployment")]
    assert any("verification of the unit" in i for i in items)
    assert not [i for i in items if "recording identity is established" in i]


def test_the_assessment_is_deterministic_and_independent_of_row_order(tmp_path):
    env = assessed(tmp_path)
    t = env.state()
    again = assessment.assess({n: list(reversed(rows)) for n, rows in t.items()})
    assert json.dumps(again, sort_keys=True) == json.dumps(env.a, sort_keys=True)


def test_a_verified_direct_observation_is_counted_once_however_often_it_is_documented(tmp_path):
    store = new_store(tmp_path, Clock())
    with_engineer(store)
    b, dep = direct_report()
    present(b.d)
    verify(store, b.d, dep)
    a = assessment.assess(publish(tmp_path, store, b.d))
    assert a["physical"]["qualified_primary_observations"] == {
        "current": 1, "mixed": 0, "retained_missing": 0, "superseded": 0, "unresolved": 0}
    assert a["physical"]["current_research_qualified_primary_observations"] == 1
    assert a["measurement"]["current_max_component_ppv"] == {
        "direct_instrument_reported": 1, "derived_from_components": 0, "documentary_transcription": 0}


def test_markdown_states_grains_and_is_generated_from_the_same_figures(tmp_path):
    a = assessed(tmp_path).a
    text = assessment.markdown(a)
    for heading in ("Source inventory", "Documentary register rows", "Measurement evidence", "Physical evidence",
                    "Supplier predictions", "Populations", "To be confirmed"):
        assert f"## {heading}" in text
    assert "measurement_item" in text and "VIBRACION SISMOGRAFO" in text


def test_cli_writes_the_assessment_outside_the_database(tmp_path, capsys):
    from abc_pipeline.cli import main
    env = assessed(tmp_path)
    out = tmp_path / "report"
    assert main(["assess", "--dev-dir", str(env.dev), "--out", str(out)]) == 0, capsys.readouterr().err
    data = json.loads((out / "population_assessment.json").read_text(encoding="utf-8"))
    assert data["basis"]["snapshot_id"] == env.pointer()["snapshot_id"]
    assert data["populations"] == env.a["populations"]
    assert (out / "population_assessment.md").is_file()


def test_cli_refuses_to_write_inside_the_development_database(tmp_path, capsys):
    from abc_pipeline.cli import main
    env = assessed(tmp_path)
    assert main(["assess", "--dev-dir", str(env.dev), "--out", str(env.dev / "report")]) != 0
    assert not (env.dev / "report").exists()
