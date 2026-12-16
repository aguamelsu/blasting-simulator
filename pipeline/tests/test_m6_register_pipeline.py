"""M6 - a historical register through the operational DEVELOPMENT pipeline (synthetic registers and governance)."""

from __future__ import annotations

import dataclasses
import json
from collections import Counter

import pytest

from abc_pipeline import devingest, devstore, schema_history as sh, syncplan
from abc_pipeline.config import ConfigError, load_config
from abc_pipeline.ingest import IngestError, run_ingest
from m5_fixtures import standard_event
from m6_fixtures import RegisterEnv, ROWS_2023, ROWS_2025, register_bytes

M6 = "4.dev-m6.2"                 # the M6 R2 schema (publish() now writes M7)
M6_R1 = "4.dev-m6.1"
M4E = "4.dev-m4e.1"
CM3 = "86a4e0c0f8bb2f087e1315acb7a1e9f1948488131df0c98cb1bb2c7a6967b008"   # recorded before M6 changed any code
ER1 = "4700c966dd5564da941f77df85d835cbff7edf2e30b5a3cd0e93d336ad58353d"
RECORD_ROWS = len(ROWS_2023) + len(ROWS_2025)


def ingested(tmp_path):
    env = RegisterEnv(tmp_path)
    env.put_register()
    env.report = env.ingest()
    env.tables = env.state()
    return env


def register_items(t, quantity: str | None = None):
    return [i for i in t["measurement_characteristics"] if i["evidence_role"] == "historical_register_transcription"
            and (quantity is None or i["quantity_id"] == quantity)]


def statuses(t, rule, keys) -> Counter:
    return Counter(r["status"] for r in t["eligibility_results"] if r["rule_id"] == rule and r["target_key"] in keys)


# --------------------------------------------------------------------------- configuration
def test_register_directory_is_configurable_and_off_by_default(tmp_path):
    assert load_config(env={}, config_file=None).register_dir is None
    cfg = load_config(env={"ABC_PIPELINE_REGISTER_DIR": str(tmp_path / "r")})
    assert cfg.register_dir == tmp_path / "r"


@pytest.mark.parametrize("other", ["raw_dir", "output_dir", "dev_dir"])
def test_register_directory_must_be_separate(tmp_path, other):
    with pytest.raises(ConfigError, match="register_dir"):
        load_config(cli={other: tmp_path / "x", "register_dir": tmp_path / "x" / "r"}, env={})


# --------------------------------------------------------------------------- ingestion
def test_register_rows_are_stored_without_creating_events_or_identities(tmp_path):
    env = ingested(tmp_path)
    t = env.tables
    assert env.pointer()["schema_version"] == devstore.DEV_SCHEMA_ID
    assert len(t["historical_measurements"]) == RECORD_ROWS
    assert t["events"] == [] and t["source_event_associations"] == []
    assert t["deployments"] == [] and t["recordings"] == [] and t["receiver_deployments"] == []
    [path] = t["source_paths"]
    assert (path["event_id"], path["relative_path"], path["path_status"]) == (None, "@register/register.xlsx", "present")
    assert {r["doc_type"] for r in t["source_registry"]} == {"historical_register_xlsx"}


def test_row_columns_say_what_is_established_and_what_is_not(tmp_path):
    rows = {(r["sheet_name"], r["source_row"]): r for r in ingested(tmp_path).tables["historical_measurements"]}
    documented, undocumented = rows[("VC2023", 4)], rows[("VC2025", 4)]
    assert (documented["vibration_reported_value"], documented["vibration_unit_original"],
            documented["vibration_unit_status"]) == (0.111, "IN/S", "documented")
    assert (undocumented["vibration_reported_value"], undocumented["vibration_unit_original"],
            undocumented["vibration_unit_status"]) == (0.333, None, "unconfirmed")
    # a documented unit is not a documented quantity: nothing is called a PPV
    assert documented["ppv_standardized_in_s"] is None
    assert {r["association_status"] for r in rows.values()} == {"unverified"}
    assert {r["verified_event_id"] for r in rows.values()} == {None}


def test_every_value_is_traceable_to_its_cell_and_extraction_version(tmp_path):
    env = ingested(tmp_path)
    by_locator = {a["locator"]: a for a in env.tables["field_assertions"] if a["field_name"].startswith("register.vib")}
    a = by_locator["xlsx:'VC2023'!J4"]
    assert (a["value_original"], a["unit_original"], a["parser_version"]) == ("0.111", "IN/S", "register_xlsx-3")
    assert a["event_id"] is None and a["entity_type"] == "source" and a["entity_id"] == a["source_id"]
    row = next(r for r in env.tables["historical_measurements"] if (r["sheet_name"], r["source_row"]) == ("VC2023", 4))
    assert '"cell":"J4"' in row["original_values_json"]


def test_measurement_items_and_the_populations(tmp_path):
    t = ingested(tmp_path).tables
    items = register_items(t, "vibration_velocity_unspecified")
    assert Counter(i["unit_status"] for i in items) == Counter(documented=2, absent=1)
    keys = {i["item_id"] for i in items}
    assert statuses(t, "pop.numerical_measurements", keys) == Counter(eligible=3)
    assert statuses(t, "pop.established_units", keys) == Counter(eligible=2, unresolved=1)
    assert statuses(t, "pop.established_quantity", keys) == Counter(unresolved=3)
    assert statuses(t, "descriptive_vibration/documentary_assertion", keys) == Counter(unresolved=3)
    assert not [r for r in t["eligibility_results"] if r["rule_id"].startswith(("primary_", "distance_"))]


def test_supplier_predictions_are_kept_apart_and_unpaired(tmp_path):
    t = ingested(tmp_path).tables
    assert len(t["predictions"]) == 2 and t["prediction_pairings"] == []
    for p in t["predictions"]:
        assert (p["provider_label"], p["independence_status"], p["quantity_id"], p["unit_original"],
                p["event_id"]) == ("DYNO", "not_documented", None, None, None)
    assert not [a for a in t["field_assertions"] if a["locator"].startswith("xlsx:'VC2025'!K")]
    bench = [r for r in t["eligibility_results"] if r["rule_id"] == "supplier_benchmarking"]
    assert [r["status"] for r in bench] == ["unresolved", "unresolved"]


def test_reingestion_of_unchanged_registers_publishes_nothing(tmp_path):
    env = ingested(tmp_path)
    first = env.pointer()
    report = env.ingest()
    assert report.publication["outcome"].startswith("unchanged") and env.pointer() == first
    assert report.execution["from_cache"] == 1


def test_a_full_rebuild_equals_the_incremental_result(tmp_path):
    env = ingested(tmp_path / "a")
    env.put_register("second.xlsx", register_bytes(with_compilation=False))
    env.ingest()
    other = RegisterEnv(tmp_path / "b")
    other.put_register()
    other.put_register("second.xlsx", register_bytes(with_compilation=False))
    other.ingest()
    volatile = {"first_run_id", "first_seen_utc", "extracted_run_id"}
    strip = lambda rows: sorted(str({k: v for k, v in r.items() if k not in volatile}) for r in rows)  # noqa: E731
    a, b = env.state(), other.state()
    for name in ("historical_measurements", "field_assertions", "predictions", "measurement_characteristics",
                 "eligibility_results", "source_paths"):
        assert strip(a[name]) == strip(b[name]), name


def test_a_corrected_register_keeps_the_superseded_evidence_without_replacing_it(tmp_path):
    env = ingested(tmp_path)
    corrected = [ROWS_2023[0][:9] + (0.999,) + ROWS_2023[0][10:], *ROWS_2023[1:]]
    env.put_register(data=register_bytes(rows_2023=corrected))
    env.ingest()
    t = env.state()
    paths = {p["source_id"]: p["path_status"] for p in t["source_paths"]}
    assert Counter(paths.values()) == Counter(superseded=1, present=1)
    values = {paths[r["source_id"]]: r["vibration_reported_value"] for r in t["historical_measurements"]
              if (r["sheet_name"], r["source_row"]) == ("VC2023", 4)}
    assert values == {"superseded": 0.111, "present": 0.999}


def test_a_failed_reprocessing_keeps_the_earlier_register_evidence(tmp_path, monkeypatch):
    from abc_pipeline.extractors import EXTRACTORS
    env = ingested(tmp_path)
    before = env.state()["historical_measurements"]

    def broken(path, classified):
        raise RuntimeError("synthetic extractor failure")

    monkeypatch.setitem(EXTRACTORS, "historical_register_xlsx", (EXTRACTORS["historical_register_xlsx"][0], broken))
    report = env.ingest(reprocess=syncplan.Selection(everything=True))
    assert [f["code"] for f in report.failures] == ["REPROCESS_FAILED"]
    assert len(env.state()["historical_measurements"]) == len(before) == RECORD_ROWS


def test_a_new_version_that_cannot_be_read_does_not_replace_earlier_evidence(tmp_path):
    env = ingested(tmp_path)
    env.put_register(data=register_bytes()[:-200])           # truncated: deferred or failed, never "empty register"
    env.ingest()
    assert len(env.state()["historical_measurements"]) == RECORD_ROWS


def test_ingestion_refuses_when_the_register_directory_is_no_longer_configured(tmp_path):
    env = ingested(tmp_path)
    first = env.pointer()
    env.cfg = dataclasses.replace(env.cfg, register_dir=None)
    with pytest.raises(IngestError, match="register"):
        env.ingest()
    env.cfg = dataclasses.replace(env.cfg, register_dir=env.tmp / "gone")
    with pytest.raises(IngestError, match="register"):
        env.ingest()
    assert env.pointer() == first


def test_a_removed_register_file_is_marked_missing_and_its_evidence_kept(tmp_path):
    env = ingested(tmp_path)
    (env.registers / "register.xlsx").unlink()
    env.cfg = dataclasses.replace(env.cfg, allow_empty_root=True)      # the directory is now deliberately empty
    env.ingest()
    t = env.state()
    assert [p["path_status"] for p in t["source_paths"]] == ["missing"]
    assert len(t["historical_measurements"]) == RECORD_ROWS


def test_events_and_registers_together(tmp_path):
    env = RegisterEnv(tmp_path)
    standard_event(env)
    env.put_register()
    env.ingest()
    t = env.state()
    assert [e["event_id"] for e in t["events"]] == ["EV1"]
    assert len(t["historical_measurements"]) == RECORD_ROWS and len(t["deployments"]) == 1
    assert {p["event_id"] for p in t["source_paths"]} == {"EV1", None}
    assert devingest.verify(env.dev)[0]


def test_dry_run_reports_the_register_and_writes_nothing(tmp_path):
    env = RegisterEnv(tmp_path)
    env.put_register()
    report = env.ingest(dry_run=True)
    assert report.occurrences["new"] == 1 and not env.dev.exists()


def test_production_ingestion_never_reads_the_register_directory(tmp_path):
    env = RegisterEnv(tmp_path)
    standard_event(env)
    env.put_register()
    run_ingest(env.cfg)
    from abc_pipeline import store
    data = store.load_current(env.cfg.output_dir)
    assert data["historical_measurements"] == [] and {p["event_id"] for p in data["source_paths"]} == {"EV1"}


def test_a_register_dropped_into_an_event_folder_is_not_attributed_to_that_event(tmp_path):
    env = RegisterEnv(tmp_path)
    standard_event(env)
    env.put("EV1/register.xlsx", register_bytes())
    env.ingest()
    t = env.state()
    assert t["historical_measurements"] and not register_items(t, "max_component_ppv")
    assert not [i for i in register_items(t) if i["event_id"] is not None]
    assert "HISTORICAL_REGISTER_IN_EVENT_FOLDER" in {f["code"] for f in t["review_flags"]}


def test_a_register_prediction_is_never_an_eligible_benchmark_without_a_verified_pairing(tmp_path):
    env = ingested(tmp_path)
    bench = [r for r in env.tables["eligibility_results"] if r["rule_id"] == "supplier_benchmarking"]
    expected = {"independence_not_documented", "no_measured_counterpart", "prediction_quantity_undocumented",
                "prediction_unit_not_established"}
    assert bench and all(r["status"] == "unresolved" and expected == set(json.loads(r["reason_codes_json"]))
                         for r in bench)
    assert env.tables["prediction_pairings"] == []


# --------------------------------------------------------------------------- command line
def cli_args(env, *extra):
    return ["ingest", "--raw-dir", str(env.raw), "--output-dir", str(env.cfg.output_dir),
            "--register-dir", str(env.registers), "--settle-seconds", "0", *extra]


def test_cli_ingests_a_register_into_a_development_database(tmp_path, monkeypatch, capsys):
    from abc_pipeline.cli import main
    env = RegisterEnv(tmp_path)
    env.put_register()
    monkeypatch.setenv("ABC_PIPELINE_DECISIONS_DIR", str(env.gov.decisions_dir))
    monkeypatch.setenv("ABC_PIPELINE_GOVERNANCE_DIR", str(env.gov.governance_dir))
    assert main(cli_args(env, "--dev-dir", str(env.dev))) == 0, capsys.readouterr().err
    assert len(env.state()["historical_measurements"]) == RECORD_ROWS


def test_cli_refuses_a_register_directory_for_production_ingestion(tmp_path, capsys):
    from abc_pipeline.cli import main
    env = RegisterEnv(tmp_path)
    standard_event(env)
    env.put_register()
    assert main(cli_args(env)) != 0
    assert "--dev-dir" in capsys.readouterr().err and not env.cfg.output_dir.exists()


# --------------------------------------------------------------------------- schema history and versions
def test_successor_schema_is_frozen_and_only_relaxes_or_extends(tmp_path):
    from abc_pipeline import historical
    from abc_pipeline.schema_history import freeze
    defn, old = sh.definition(M6_R1), sh.definition(M4E)
    assert freeze.render(historical.definition_m6()) == (sh.HERE / "dev" / f"{M6_R1}.json").read_bytes()
    assert set(defn.tables) == set(old.tables)
    nullable, extended = set(), set()
    for name, table in defn.tables.items():
        was = old.tables[name]
        assert table.column_names == was.column_names and table.primary_key == was.primary_key
        for new, prior in zip(table.columns, was.columns):
            if new == prior:
                continue
            assert new["dtype"] == prior["dtype"]
            if new["nullable"] and not prior["nullable"]:
                nullable.add((name, new["name"]))
            else:
                assert set(prior["allowed"]) < set(new["allowed"])
                extended.add((name, new["name"]))
    assert nullable == {(n, "event_id") for n in ("source_paths", "ingestion_failures", "field_assertions",
                                                   "measurement_characteristics", "recording_evidence_links",
                                                   "predictions")}
    assert extended == {("measurement_characteristics", "evidence_role"), ("deployment_measurements", "metric")}


def test_the_r2_schema_adds_only_the_current_qualification_and_one_prediction_origin():
    from abc_pipeline import historical
    from abc_pipeline.schema_history import freeze
    defn, old = sh.definition(M6), sh.definition(M6_R1)
    assert freeze.render(historical.definition_m6_2()) == (sh.HERE / "dev" / f"{M6}.json").read_bytes()
    assert set(defn.tables) == set(old.tables)
    added = {n: set(t.column_names) - set(old.tables[n].column_names) for n, t in defn.tables.items()}
    assert {n: v for n, v in added.items() if v} == {
        "eligibility_results": {"evidence_currency", "current_research_status"}}
    changed = {(n, c["name"]) for n, t in defn.tables.items() for c in t.columns
               if c["name"] in old.tables[n].column_names
               and c != old.tables[n].columns[old.tables[n].column_names.index(c["name"])]}
    assert changed == {("eligibility_results", "result_id"), ("predictions", "prediction_origin")}
    assert devstore.method_set_of(M6) == devstore.method_set_of(M6_R1) == "cm4"
    assert (devstore.rule_set_of(M4E), devstore.rule_set_of(M6_R1), devstore.rule_set_of(M6)) == ("er1", "er1", "er2")


def test_earlier_rule_sets_are_unchanged():
    from abc_pipeline.eligibility import rules
    from abc_pipeline.measurement import compare
    assert compare.method_set_sha256("cm3") == CM3
    assert compare.method_set_sha256("cm4") != CM3
    assert rules.rules_sha256() == ER1


def test_an_m4e_snapshot_is_still_published_and_read_as_before(tmp_path):
    env = RegisterEnv(tmp_path)
    standard_event(env)
    env.ingest()
    t = env.state()
    old = devstore.publish(env.dev, t, env.gov.read_state(lock=True), "syn-m4e", schema_id=M4E)
    info = devstore.inspect(env.dev, old.snapshot_id)
    assert info["manifest"]["schema_version"] == M4E
    assert {r["method_set"] for r in info["tables"]["measurement_characteristics"]} == {"cm3"}
    assert "cm4" not in {r["method_id"] for r in info["tables"]["comparison_methods"]}
    assert "cm4" in {r["method_id"] for r in t["comparison_methods"]}


def test_the_successor_schema_changes_nothing_about_existing_evidence(tmp_path):
    """Otherwise every earlier decision would go stale although no evidence changed."""
    from abc_pipeline.governance.fingerprint import EvidenceContext, measurement_key
    env = RegisterEnv(tmp_path)
    standard_event(env)
    env.ingest()
    now = env.state()
    old = devstore.publish(env.dev, now, env.gov.read_state(lock=True), "syn-m4e", schema_id=M4E)
    before = devstore.inspect(env.dev, old.snapshot_id)["tables"]
    for name in ("measurement_characteristics", "comparisons", "recordings", "recording_evidence_links"):
        assert sorted(map(str, now[name])) == sorted(map(str, before[name])), name
    # later rule sets rename results, add the current qualification and (er3) one inventory population; the historical
    # statuses of this evidence, which holds no invalid value, are the same
    verdict = lambda t: sorted((r["rule_id"], r["target_key"], r["status"])  # noqa: E731
                               for r in t["eligibility_results"] if r["rule_id"] != "pop.value_assertions")
    assert verdict(now) == verdict(before)
    key = measurement_key(now["deployment_measurements"][0])
    for dimension in ("unit_verification", "measurement_validity_numerical"):
        a, b = (EvidenceContext(t).fingerprint("fp4", dimension, "measurement", key) for t in (before, now))
        assert a.fingerprint == b.fingerprint
