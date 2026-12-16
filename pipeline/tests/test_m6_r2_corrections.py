"""M6 R2 - corrections after the independent review (synthetic data and governance only).

M6-01 current research qualification, M6-02 canonical PPV, M6-03 compilation sheets, M6-04 repeated columns,
M6-05 unidentified predictions, and the accounting of vibration entries."""

from __future__ import annotations

import json

import pytest

from abc_pipeline import assessment, devstore, historical
from abc_pipeline.extractors import register_xlsx
from abc_pipeline.governance.fingerprint import EvidenceContext
from governance_fixtures import Clock, new_store, with_engineer
from m4d_fixtures import EV1, sid
from m4e_fixtures import PAIR, PHYS, T1, body, one_deployment, pairing, prediction, put, verify_primary
from m6_fixtures import DOCUMENTED, ROWS_2023, ROWS_2025, RegisterEnv, compilation, present, register_bytes, sheet
from office_builder import xlsx
from test_m6_eligibility import direct_report, result, verify


@pytest.fixture
def store(tmp_path):
    s = new_store(tmp_path, Clock())
    with_engineer(s)
    return s


def publish(tmp_path, store, d, schema_id=None):
    dev = devstore.init_dev_database(tmp_path / "dev")
    extra = {"schema_id": schema_id} if schema_id else {}
    devstore.publish(dev, d, store.read_state(), "syn-run", **extra)
    return devstore.inspect(dev)["tables"]


def codes(r):
    return json.loads(r["reason_codes_json"])


def current(r):
    return r.get("current_research_status"), r.get("evidence_currency")


# =========================================================================== M6-01 current research qualification
def test_fully_current_primary_evidence_is_qualified_for_current_research(tmp_path, store):
    b, dep = direct_report()
    present(b.d)
    verify(store, b.d, dep)
    r = result(publish(tmp_path, store, b.d), dep)
    assert r["status"] == "eligible"
    assert current(r) == ("eligible", "current")


@pytest.mark.parametrize("status, currency", [("superseded", "superseded"), ("missing", "retained_missing")])
def test_replaced_or_removed_primary_evidence_keeps_its_history_and_is_not_currently_qualified(tmp_path, store,
                                                                                               status, currency):
    b, dep = direct_report()
    present(b.d, by_source={sid(1): [status]})
    verify(store, b.d, dep)
    r = result(publish(tmp_path, store, b.d), dep)
    assert r["status"] == "eligible"                                   # the historical judgment is preserved
    assert current(r) == ("unresolved", currency)


def test_identical_content_still_present_at_another_occurrence_is_current(tmp_path, store):
    b, dep = direct_report()
    present(b.d, by_source={sid(1): ["missing", "present"]})
    verify(store, b.d, dep)
    assert current(result(publish(tmp_path, store, b.d), dep)) == ("eligible", "current")


def with_supporting_source(b, dep):
    """A second document that states the same recording (a peak vector sum): it supports, it is not the target."""
    other = b.source(sid(2), "pdf_other", EV1)
    row = dict(b.d["deployment_measurements"][0], source_id=other, metric="vector_sum", channel_native="PVS",
               value=0.25, value_standardized=0.25, locator="syn:pvs")
    b.d["deployment_measurements"].append(row)
    b.assertion(EV1, "deployment", dep, "reported.vector_sum.PVS", "0.250 in/s", other, "syn:pvs", "in/s",
                normalized="0.250")
    b.assertion(EV1, "deployment", dep, "instrument_event_datetime", T1, other, "syn:time2")
    return other


@pytest.mark.parametrize("target, support, currency", [("present", "superseded", "mixed"),
                                                       ("superseded", "present", "superseded"),
                                                       ("missing", "present", "retained_missing")])
def test_current_supporting_evidence_never_makes_a_replaced_measurement_current(tmp_path, store, target, support,
                                                                                currency):
    b, dep = direct_report()
    other = with_supporting_source(b, dep)
    present(b.d, by_source={sid(1): [target], other: [support]})
    verify(store, b.d, dep)
    r = result(publish(tmp_path, store, b.d), dep)
    assert r["status"] == "eligible", codes(r)
    assert current(r) == ("unresolved", currency)


def test_evidence_without_an_occurrence_record_is_not_assumed_current(tmp_path, store):
    b, dep = direct_report()
    verify(store, b.d, dep)
    assert current(result(publish(tmp_path, store, b.d), dep)) == ("unresolved", "unresolved")


def benchmark(store, *, measured="present", predicted="present"):
    b, dep = direct_report()
    verify(store, b.d, dep)
    pid = prediction(b, EV1, "P1")
    pr = pairing(b, pid, dep)
    source = b.d["predictions"][0]["source_id"]
    present(b.d, by_source={sid(1): [measured], source: [predicted]})
    put(store, b.d, "prediction_pair", pr, PAIR, evidence_type="supplier_report")
    return b, dep, pid


@pytest.mark.parametrize("measured, predicted, currency", [
    ("present", "present", "current"), ("superseded", "present", "mixed"), ("missing", "present", "mixed"),
    ("present", "superseded", "mixed"), ("superseded", "superseded", "superseded")])
def test_a_benchmark_is_current_only_when_prediction_and_measured_counterpart_both_are(tmp_path, store, measured,
                                                                                       predicted, currency):
    b, dep, pid = benchmark(store, measured=measured, predicted=predicted)
    t = publish(tmp_path, store, b.d)
    r = result(t, pid, "supplier_benchmarking")
    assert r["status"] == "eligible", codes(r)                        # historical qualification preserved
    s = assessment.assess(t)["supplier"]
    assert s["eligible_benchmarks"] == {currency: 1}
    assert current(r) == ("eligible" if currency == "current" else "unresolved", currency)


def test_corrected_sources_asserting_different_targets_stay_unresolved_and_are_both_preserved(tmp_path, store):
    b, dep = direct_report()
    other = b.source(sid(2), "pdf_other", EV1)
    row = dict(b.d["deployment_measurements"][0], source_id=other, value=0.400, value_standardized=0.400,
               locator="syn:other")
    b.d["deployment_measurements"].append(row)
    b.assertion(EV1, "deployment", dep, "reported.max_component_ppv.Max", "0.400 in/s", other, "syn:other", "in/s",
                normalized="0.400")
    b.assertion(EV1, "deployment", dep, "instrument_event_datetime", T1, other, "syn:time2")
    present(b.d, by_source={sid(1): ["superseded"], other: ["present"]})
    verify(store, b.d, dep)
    t = publish(tmp_path, store, b.d)
    r = result(t, dep)
    assert r["status"] == "unresolved" and "multiple_distinct_numerical_values" in codes(r)
    assert current(r) == ("unresolved", "mixed")
    assert sorted(m["value"] for m in t["deployment_measurements"]) == [0.2, 0.4]


def test_the_assessment_separates_historical_from_current_qualification(tmp_path, store):
    b, dep = direct_report()
    present(b.d, by_source={sid(1): ["superseded"]})
    verify(store, b.d, dep)
    a = assessment.assess(publish(tmp_path, store, b.d))
    assert a["physical"]["qualified_primary_observations"]["superseded"] == 1
    assert a["physical"]["current_research_qualified_primary_observations"] == 0


def test_a_replaced_source_cited_by_a_human_decision_is_supporting_evidence(tmp_path, store):
    b, dep = direct_report()
    cited = b.source(sid(7), "pdf_other", EV1)
    present(b.d, by_source={cited: ["superseded"]})
    verify(store, b.d, dep, physical=False)
    ctx = EvidenceContext(b.d)
    decision = body(ctx, "deployment", dep, PHYS)
    decision["evidence"] = [{"evidence_type": "instrument_report", "source_id": cited, "locator": None,
                             "external_reference": None, "description": "synthetic"}]
    store.append_decision(decision, context=ctx)
    r = result(publish(tmp_path, store, b.d), dep)
    assert r["status"] == "eligible", codes(r)
    assert current(r) == ("unresolved", "mixed")


def test_a_replaced_distance_document_does_not_change_the_ppv_but_the_distance_is_not_current(tmp_path, store):
    b, dep = direct_report()
    other = b.source(sid(8), "pdf_other", EV1)
    b.assertion(EV1, "deployment", dep, "report.seismograph_distance", "250 m", other, "syn:distance", "m",
                normalized="250")
    present(b.d, by_source={other: ["superseded"]})
    verify(store, b.d, dep)
    t = publish(tmp_path, store, b.d)
    assert current(result(t, dep)) == ("eligible", "current")
    assert current(result(t, dep, "distance_vibration/default")) == ("unresolved", "mixed")


# =========================================================================== M6-02 one finite nonnegative target
def primary_of(tmp_path, store, b, dep, verifier=verify):
    present(b.d)
    verifier(store, b.d, dep)
    return result(publish(tmp_path, store, b.d), dep)


@pytest.mark.parametrize("value", ["0.200", "0.000"])
def test_a_positive_or_zero_direct_maximum_can_qualify(tmp_path, store, value):
    b, dep = direct_report(value=value)
    r = primary_of(tmp_path, store, b, dep)
    assert r["status"] == "eligible", codes(r)
    assert len(json.loads(r["characteristics_json"])["values"]) == 1


@pytest.mark.parametrize("value", ["-0.200", "nan", "inf", "-inf"])
def test_a_negative_or_nonfinite_direct_maximum_never_qualifies(tmp_path, store, value):
    b, dep = direct_report(value=value)
    r = primary_of(tmp_path, store, b, dep)
    assert (r["status"], "target_value_invalid" in codes(r)) == ("ineligible", True), codes(r)


def set_component(b, channel, value):
    """Change one printed component value of the synthetic report (row and assertion)."""
    number = float(value)
    for m in b.d["deployment_measurements"]:
        if m["channel_native"] == channel:
            m["value"] = m["value_standardized"] = number
    for a in b.d["field_assertions"]:
        if a["field_name"] == f"reported.ppv.{channel}":
            a["value_original"], a["value_normalized"] = f"{value} in/s", value


def derived(values):
    b, dep = one_deployment()
    for channel, value in values.items():
        set_component(b, channel, value)
    return b, dep


def test_a_valid_derived_maximum_qualifies(tmp_path, store):
    b, dep = derived({})
    r = primary_of(tmp_path, store, b, dep, verify_primary)
    assert r["status"] == "eligible", codes(r)


@pytest.mark.parametrize("values", [
    {"Tran": "-0.100", "Vert": "-0.200", "Long": "-0.050"},           # entirely negative
    {"Long": "-0.050"},                                               # one negative component, positive maximum
])
def test_a_derived_maximum_with_a_negative_component_never_qualifies(tmp_path, store, values):
    b, dep = derived(values)
    r = primary_of(tmp_path, store, b, dep, verify_primary)
    # cm5 (M7 R4 addendum) withholds the derivation altogether: the invalid component is the reason; the frozen cm3/cm4
    # behaviour (a derived maximum that eligibility then rejects as target_value_invalid) is covered in test_m7_r4_addendum
    assert r["status"] == "ineligible" and {"target_value_invalid", "component_value_invalid"} & set(codes(r)), codes(r)


@pytest.mark.parametrize("value", ["nan", "inf"])
def test_a_nonfinite_component_is_never_dropped_to_obtain_a_maximum(tmp_path, store, value):
    b, dep = derived({"Long": value})
    r = primary_of(tmp_path, store, b, dep, verify_primary)
    assert r["status"] != "eligible" and "component_value_invalid" in codes(r), codes(r)


def test_an_invalid_candidate_beside_a_valid_one_is_not_discarded(tmp_path, store):
    b, dep = direct_report()
    other = b.source(sid(2), "pdf_other", EV1)
    row = dict(b.d["deployment_measurements"][0], source_id=other, value=-0.2, value_standardized=-0.2,
               locator="syn:other")
    b.d["deployment_measurements"].append(row)
    b.assertion(EV1, "deployment", dep, "reported.max_component_ppv.Max", "-0.200 in/s", other, "syn:other", "in/s",
                normalized="-0.200")
    b.assertion(EV1, "deployment", dep, "instrument_event_datetime", T1, other, "syn:time2")
    r = primary_of(tmp_path, store, b, dep)
    assert (r["status"], "competing_target_invalid" in codes(r)) == ("unresolved", True), codes(r)


def test_a_maximum_without_a_canonical_value_is_never_eligible(tmp_path, store):
    b, dep = direct_report(unit="cm/x")
    r = primary_of(tmp_path, store, b, dep)
    assert (r["status"], "no_canonical_target" in codes(r)) == ("unresolved", True), codes(r)


def test_a_maximum_that_is_not_an_instrument_report_value_is_not_assumed_to_be_one(tmp_path, store):
    b, dep = direct_report()
    wid = b.waveform(EV1, dep, sid(1), "R1", "a" * 64)
    b.d["deployment_measurements"].append(dict(b.d["deployment_measurements"][0], waveform_id=wid,
                                               origin="waveform_derived", locator="syn:wave-max"))
    r = primary_of(tmp_path, store, b, dep)
    assert (r["status"], "target_not_qualified" in codes(r)) == ("unresolved", True), codes(r)


@pytest.mark.parametrize("schema_id", ["4.dev-m4e.1", "4.dev-m6.1"])
def test_earlier_snapshots_keep_their_historical_evaluation_and_still_verify(tmp_path, store, schema_id):
    """er1 is what it was: a positive derived maximum with a negative component was eligible under it."""
    b, dep = derived({"Long": "-0.050"})
    present(b.d)
    verify_primary(store, b.d, dep)
    dev = devstore.init_dev_database(tmp_path / "dev")
    sn = devstore.publish(dev, b.d, store.read_state(), "syn-run", schema_id=schema_id)
    t = devstore.inspect(dev)["tables"]                               # deep verification recomputes er1
    r = result(t, dep)
    assert (r["status"], r["rule_set"]) == ("eligible", "er1")
    assert "current_research_status" not in r
    assert devstore.validate_snapshot(devstore.snapshot_path(dev, sn.snapshot_id), sn.snapshot_id)


# =========================================================================== M6-03 compilation sheets
def extract_bytes(tmp_path, data):
    path = tmp_path / "register.xlsx"
    path.write_bytes(data)
    return register_xlsx.extract(path)


def workbook(compiled_rows_2023, compiled_rows_2025=ROWS_2025, extra_sheets=()):
    from m6_fixtures import UNDOCUMENTED
    return xlsx([sheet("VC2023", DOCUMENTED, ROWS_2023), sheet("VC2025", UNDOCUMENTED, ROWS_2025),
                 compilation(compiled_rows_2023, compiled_rows_2025), *extra_sheets])


def changed(rows, column, *values):
    out = [list(r) for r in rows]
    for row, value in zip(out, values):
        row[column] = value
    return [tuple(r) for r in out]


def unresolved_rows(ex):
    return [a for a in ex.assertions if a.field_name == "register.unresolved_compilation_row"]


def from_sheet(ex, name):
    return [a for a in ex.assertions if a.locator.startswith(f"xlsx:'{name}'!")]


def test_a_truly_redundant_compilation_adds_no_rows_and_leaves_nothing_unresolved(tmp_path):
    ex = extract_bytes(tmp_path, workbook(ROWS_2023))
    assert {r["sheet"] for r in ex.records} == {"VC2023", "VC2025"}
    assert unresolved_rows(ex) == []


def test_a_compilation_with_different_frequencies_keeps_them_as_unresolved_evidence(tmp_path):
    ex = extract_bytes(tmp_path, workbook(changed(ROWS_2023, 10, 99, 98)))
    assert {r["sheet"] for r in ex.records} == {"VC2023", "VC2025"}   # not independent analytical rows
    kept = " ".join(a.value_original for a in unresolved_rows(ex))
    assert '"99"' in kept and '"98"' in kept
    assert not any(a.unit_original for a in from_sheet(ex, "Hoja2"))  # its labels are applied to nothing


@pytest.mark.parametrize("rows", [changed(ROWS_2023, 9, 0.999), ROWS_2023 + [
    ("S", "SYN-ONLY-HERE", "09/01/2023", "10:00", 9, 3, 3, "N-S", 90, 0.777, 12.5, "LONG", 100)]],
    ids=["different vibration value", "a row found nowhere else"])
def test_a_partially_matching_compilation_is_never_read_as_an_original_sheet(tmp_path, rows):
    ex = extract_bytes(tmp_path, workbook(rows))
    assert {r["sheet"] for r in ex.records} == {"VC2023", "VC2025"}
    assert len(unresolved_rows(ex)) == 1
    assert not any(a.unit_original for a in from_sheet(ex, "Hoja2"))


def test_two_identical_compilations_do_not_turn_the_original_sheets_into_compilations(tmp_path):
    second = dict(compilation(ROWS_2023, ROWS_2025), name="Hoja3")
    ex = extract_bytes(tmp_path, workbook(ROWS_2023, extra_sheets=[second]))
    assert {r["sheet"] for r in ex.records} == {"VC2023", "VC2025"}


# =========================================================================== M6-04 repeated recognised columns
def repeated(tmp_path, first, second, values):
    header = ("BANCO", "FECHA", first, second)
    ex = extract_bytes(tmp_path, xlsx([sheet("VC2023", header, [("SYN-A", "05/01/2023", *values)])]))
    rows, _ = historical.register_rows("s" * 64, ex)
    return ex, rows[0]


@pytest.mark.parametrize("first, second, values", [
    ("VIBRACIÓN (IN/S)", "VIBRACIÓN (mm/s)", (0.5, 12.9)),                       # different units and values
    ("VIBRACIÓN (IN/S)", "VIBRACIÓN (IN/S)", (0.5, 0.7)),                        # different values
    ("PPV MÁXIMO COMPONENTE (mm/s)", "PVS (mm/s)", (3.1, 4.2)),                  # different definitions
    ("VIBRACIÓN (IN/S)", "VIBRACIÓN (mm/s)", (0.5, 12.7)),                       # equivalent-looking
    ("VIBRACIÓN (IN/S)", "VIBRACIÓN (mm/s)", (0.5, None)),                       # one column missing
    ("VIBRACIÓN (IN/S)", "VIBRACIÓN (mm/s)", (None, 12.7)),
])
def test_no_repeated_vibration_value_is_chosen_or_lost(tmp_path, first, second, values):
    ex, row = repeated(tmp_path, first, second, values)
    assert row["vibration_reported_value"] is None and row["ppv_standardized_in_s"] is None
    assert "vibration_column_repeated" in row["quality_flags"].split("|")
    original = json.loads(row["original_values_json"])
    assert [original["headers"][c] for c in ("C", "D")] == [first, second]
    for letter, value in zip(("C", "D"), values):
        if value is not None:
            assert original["cells"][letter]["value"] == value
            [a] = [a for a in ex.assertions if a.locator == f"xlsx:'VC2023'!{letter}4"]
            assert (a.field_name, a.value_original) == ("register.unresolved_vibration_column", str(value))
    [mapping] = [a for a in ex.assertions if a.field_name == "register.repeated_column"]
    assert "C, D" in mapping.value_original


def test_a_repeated_descriptive_column_keeps_both_texts(tmp_path):
    header = ("BANCO", "BANCO", "FECHA", "VIBRACIÓN (IN/S)")
    ex = extract_bytes(tmp_path, xlsx([sheet("VC2023", header, [("SYN-A", "SYN-B", "05/01/2023", 0.5)])]))
    [row], _ = historical.register_rows("s" * 64, ex)
    assert "SYN-A" in row["bank_label"] and "SYN-B" in row["bank_label"]
    assert "bank_label_column_repeated" in row["quality_flags"].split("|")
    assert row["vibration_reported_value"] == 0.5


# =========================================================================== M6-05 predictions of unknown origin
def ingest_predictions(tmp_path, header, values=(("SYN-A", "05/01/2023", 0.5, 7.5),)):
    env = RegisterEnv(tmp_path)
    env.put_register(data=xlsx([sheet("VC2023", ("BANCO", "FECHA", "VIBRACIÓN (IN/S)", header), list(values))]))
    env.ingest()
    return env.state()


@pytest.mark.parametrize("header, provider, origin, unit", [
    ("VIBRACION DYNO (PRED)", "DYNO", "supplier_independent", None),
    ("VIBRACION DYNO PRED (mm/s)", "DYNO", "supplier_independent", "mm/s"),
    ("PREDICCIÓN (mm/s)", None, "unidentified", "mm/s"),
    ("PREDICCIÓN", None, "unidentified", None),
])
def test_every_numerical_prediction_is_preserved_with_what_is_known_about_it(tmp_path, header, provider, origin, unit):
    t = ingest_predictions(tmp_path, header)
    [p] = t["predictions"]
    assert (p["provider_label"], p["prediction_origin"], p["unit_original"]) == (provider, origin, unit)
    assert (p["quantity_id"], p["independence_status"], p["value_original_f64"]) == (None, "not_documented", 7.5)
    assert p["locator"] == "xlsx:'VC2023'!D4"
    assert t["prediction_pairings"] == []
    r = result(t, p["prediction_id"], "supplier_benchmarking")
    assert r["status"] != "eligible" and current(r)[0] != "eligible"
    a = assessment.assess(t)["supplier"]
    assert a["current_by_origin"] == {origin: 1}


def test_an_unidentified_prediction_stays_unresolved_about_its_origin(tmp_path):
    t = ingest_predictions(tmp_path, "PREDICCIÓN (mm/s)")
    r = result(t, t["predictions"][0]["prediction_id"], "supplier_benchmarking")
    assert r["status"] == "unresolved" and "prediction_origin_unidentified" in codes(r)


# =========================================================================== accounting of vibration entries
def test_vibration_entry_categories_are_exclusive_and_add_up_at_each_grain(tmp_path):
    env = RegisterEnv(tmp_path)
    env.put_register("a.xlsx", register_bytes())
    env.put_register("b.xlsx", register_bytes(rows_2023=changed(ROWS_2023, 9, 0.999)))
    env.ingest()
    a = assessment.assess(env.state())
    v = a["vibration_entries"]
    for grain in ("row_assertions", "distinct_row_keys"):
        counts = dict(v[grain])
        total = counts.pop("total")
        assert total == sum(counts.values()), grain
        assert {"numeric", "zero_placeholder", "marker", "missing", "malformed", "qualified", "negative"} <= set(counts)
    assert v["row_assertions"]["total"] == 14 and v["distinct_row_keys"]["total"] == 7
    assert v["distinct_row_keys"]["competing_assertions"] == 1                # 0.111 in one file, 0.999 in the other
    assert v["distinct_row_keys_with_malformed_date"] == 1                    # not a vibration category


def test_the_aggregate_assessment_carries_counts_and_no_identifying_text(tmp_path):
    env = RegisterEnv(tmp_path)
    env.put_register()
    env.ingest()
    a = assessment.assess(env.state())
    text = json.dumps(assessment.aggregate(a), ensure_ascii=False) + assessment.markdown_aggregate(a)
    for private in ("SYN-", "register.xlsx", "VC2023", "VC2025", "Hoja2", "DYNO", "VIBRA", "0.111"):
        assert private not in text, private
    assert assessment.aggregate(a)["vibration_entries"] == a["vibration_entries"]

def test_a_population_never_reports_two_grains_as_one_count(tmp_path, store):
    b, dep = direct_report()                                  # a deployment without any prediction
    pid = prediction(b, EV1, "P1")
    present(b.d)
    a = assessment.assess(publish(tmp_path, store, b.d))
    p = next(x for x in a["populations"] if x["rule_id"] == "supplier_benchmarking")
    assert p["targets_by_grain"] == {"prediction": 1, "receiver_deployment": 1}, pid
    assert sum(p["targets_by_grain"].values()) == p["denominator"]


def test_the_aggregate_lists_each_open_item_once(tmp_path):
    env = RegisterEnv(tmp_path)
    env.put_register()
    env.ingest()
    a = assessment.assess(env.state())
    items = assessment.aggregate(a)["to_confirm"]
    assert len({(c["category"], c["grain"]) for c in items}) == len(items)
    for c in items:
        assert c["count"] == sum(x["count"] for x in a["to_confirm"]
                                 if (x["category"], x["grain"]) == (c["category"], c["grain"]))
