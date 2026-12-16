"""M7 - successor schemas, the proposed production schema and governed databases (synthetic only)."""

from __future__ import annotations

import pytest

from abc_pipeline import devstore, release, store
from abc_pipeline import schema_history as sh
from abc_pipeline.governance.fingerprint import EvidenceContext
from abc_pipeline.schema_history import freeze
from governance_fixtures import Clock, new_store, with_engineer
from test_m6_eligibility import direct_report

M7, V4 = "4.dev-m7.1", "4"           # the reviewed candidates: frozen, readable, no longer written
M7R3, V5 = "4.dev-m7.2", "5"        # their successors (rule set er4): frozen, readable, no longer written
M7R4, V6 = "4.dev-m7.3", "6"        # the R4 successors (rule set er5, comparison method set cm5)


@pytest.fixture
def gov(tmp_path):
    s = new_store(tmp_path, Clock())
    with_engineer(s)
    return s


def test_the_frozen_m7_definitions_equal_the_code():
    assert freeze.render(release.definition_m7()) == (sh.HERE / "dev" / f"{M7}.json").read_bytes()
    assert freeze.render(release.definition_v4()) == (sh.HERE / f"v{V4}.json").read_bytes()
    m7, v4 = sh.definition(M7), sh.definition(V4)
    assert set(m7.tables) == set(v4.tables) and v4.status == "proposed" and m7.status == "development"
    assert freeze.render(release.definition_m7_2()) == (sh.HERE / "dev" / f"{M7R3}.json").read_bytes()
    assert freeze.render(release.definition_v5()) == (sh.HERE / f"v{V5}.json").read_bytes()
    r3, v5 = sh.definition(M7R3), sh.definition(V5)
    assert set(r3.tables) == set(v5.tables) == set(m7.tables) and (r3.status, v5.status) == ("development", "proposed")
    differing = {n for n in m7.tables if m7.tables[n].columns != r3.tables[n].columns}
    assert differing == {"eligibility_results"}                  # only the result identifiers of the new rule set
    assert freeze.render(release.definition_m7_3()) == (sh.HERE / "dev" / f"{M7R4}.json").read_bytes()
    assert freeze.render(release.definition_v6()) == (sh.HERE / f"v{V6}.json").read_bytes()
    r4, v6 = sh.definition(M7R4), sh.definition(V6)
    assert set(r4.tables) == set(v6.tables) == set(r3.tables) and (r4.status, v6.status) == ("development", "proposed")
    assert {n for n in r3.tables if r3.tables[n].columns != r4.tables[n].columns} == {"eligibility_results"}   # no table or column is added


def test_new_snapshots_use_er5_and_earlier_ones_stay_verifiable_under_their_own_rules(tmp_path, gov):
    b, _dep = direct_report()
    dev = devstore.init_dev_database(tmp_path / "dev")
    old = devstore.publish(dev, b.d, gov.read_state(), "syn-1", schema_id="4.dev-m6.2")
    er3 = devstore.publish(dev, b.d, gov.read_state(), "syn-1b", schema_id=M7)
    er4 = devstore.publish(dev, b.d, gov.read_state(), "syn-1c", schema_id=M7R3)
    new = devstore.publish(dev, b.d, gov.read_state(), "syn-2")
    assert devstore.DEV_SCHEMA_ID == M7R4 and len({new.snapshot_id, er4.snapshot_id, er3.snapshot_id, old.snapshot_id}) == 4
    assert {r["rule_set"] for r in new.tables["eligibility_results"]} == {"er5"}
    assert {r["rule_set"] for r in devstore.inspect(dev, er4.snapshot_id)["tables"]["eligibility_results"]} == {"er4"}
    assert {i["method_set"] for i in devstore.inspect(dev, er4.snapshot_id)["tables"]["measurement_characteristics"]} <= {"cm3", "cm4"}
    assert {r["rule_set"] for r in devstore.inspect(dev, er3.snapshot_id)["tables"]["eligibility_results"]} == {"er3"}
    again = devstore.inspect(dev, old.snapshot_id)
    assert again["manifest"]["schema_version"] == "4.dev-m6.2"
    assert {r["rule_set"] for r in again["tables"]["eligibility_results"]} == {"er2"}


def test_a_governed_database_is_written_with_the_current_proposed_schema_only(tmp_path, gov):
    b, _dep = direct_report()
    db = devstore.init_governed_database(tmp_path / "governed", "rehearsal")
    r = devstore.publish(db, b.d, gov.read_state(), "syn-1")
    assert devstore.database_kind(db) == "rehearsal"
    assert devstore.inspect(db)["manifest"]["schema_version"] == V6 and r.changed
    for refused in (M7, M7R3, M7R4, V4, V5):
        with pytest.raises(devstore.DevStoreError, match="schema"):
            devstore.publish(db, b.d, gov.read_state(), "syn-2", schema_id=refused)
    dev = devstore.init_dev_database(tmp_path / "dev")
    for refused in (V4, V5, V6):
        with pytest.raises(devstore.DevStoreError, match="schema"):
            devstore.publish(dev, b.d, gov.read_state(), "syn-3", schema_id=refused)


def test_the_schema_3_store_refuses_a_governed_database(tmp_path, gov):
    b, _dep = direct_report()
    db = devstore.init_governed_database(tmp_path / "governed", "rehearsal")
    devstore.publish(db, b.d, gov.read_state(), "syn-1")
    with pytest.raises(store.SnapshotIntegrityError, match="GOVERNED|governed"):
        store.load_current(db)


def test_a_production_database_refuses_synthetic_governance(tmp_path, gov):
    b, _dep = direct_report()
    db = devstore.init_governed_database(tmp_path / "prod", "production")
    with pytest.raises(devstore.DevStoreError, match="synthetic"):
        devstore.publish(db, b.d, gov.read_state(), "syn-1")
    assert devstore.read_pointer(db) is None and not list((db / "snapshots").glob("*"))


def test_a_database_cannot_change_kind(tmp_path):
    db = devstore.init_governed_database(tmp_path / "db", "rehearsal")
    with pytest.raises(devstore.DevStoreError):
        devstore.init_governed_database(db, "production")
    with pytest.raises(devstore.DevStoreError):
        devstore.init_dev_database(db)


def test_a_governed_database_is_never_placed_in_the_production_schema_3_directory(tmp_path):
    with pytest.raises(devstore.DevStoreError, match="production output"):
        devstore.init_governed_database(tmp_path / "prod3" / "inside", "rehearsal",
                                        production_output_dir=tmp_path / "prod3")
