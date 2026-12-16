"""M4B.1 - frozen historical schema definitions, version-specific validation, deterministic migrations.

Synthetic only (temporary directories). The read-only check of the real production snapshots lives in
test_m4b_private_readonly.py and is skipped without local data."""

from __future__ import annotations

import copy
import hashlib
import json
import shutil

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from abc_pipeline import SCHEMA_VERSION, schema_history as sh, store
from abc_pipeline.schema_history import freeze
from abc_pipeline.schema_history.migrate import migrate, path as migration_path
from abc_pipeline.schemas import TABLES
from abc_pipeline.store import SnapshotIntegrityError

from schema_fixtures import file_state, rows_for, rows_v3_compatible, write_snapshot


# ---------------- frozen definitions ----------------
def test_every_definition_file_matches_its_recorded_hash():
    for sid, digest in sh.recorded_hashes().items():
        path = sh._file_for(sid)
        assert hashlib.sha256(path.read_bytes()).hexdigest() == digest, sid
        assert sh.definition(sid).schema_id == sid


def test_released_ids_are_exactly_1_2_3_and_dev_ids_are_never_integers():
    released = [s for s in sh.known_ids() if sh.definition(s).status == "released"]
    assert sorted(released) == ["1", "2", "3"]
    for s in sh.known_ids():
        d = sh.definition(s)
        assert d.is_development == sh.is_development_id(s)
        if d.is_development:
            assert not s.isdigit() and ".dev-" in s


def test_current_production_code_equals_the_frozen_schema_3_definition():
    """Production stays at schema 3: schemas.TABLES may not drift from v3.json."""
    assert SCHEMA_VERSION == "3"
    rendered = freeze.render(freeze.definition_from_schemas(
        "3", "released", TABLES.values(), store.TABLE_INTRODUCED_IN, sh.definition("3").provenance, "sid1"))
    assert rendered == sh._file_for("3").read_bytes()


def test_tampered_definition_is_refused(tmp_path, monkeypatch):
    bad = tmp_path / "v2.json"
    data = json.loads(sh._file_for("2").read_text(encoding="utf-8"))
    data["tables"]["events"]["columns"][0]["nullable"] = True
    bad.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(sh, "_file_for", lambda sid: bad)
    sh.definition.cache_clear()
    try:
        with pytest.raises(sh.SchemaDefinitionError, match="was modified"):
            sh.definition("2")
    finally:
        monkeypatch.undo()
        sh.definition.cache_clear()


def test_frozen_ids_cannot_be_rewritten(tmp_path):
    with pytest.raises(sh.SchemaDefinitionError, match="frozen"):
        freeze.write_definition("2", b"{}", tmp_path / "x.json")


def test_unknown_identifiers_are_refused():
    for bad in ("7", "99", "3.1", "4.dev-x", ""):
        with pytest.raises(sh.SchemaDefinitionError):
            sh.definition(bad)


def test_reconstruction_provenance_and_unknown_constraints_are_recorded():
    for v in ("1", "2"):
        d = sh.definition(v)
        assert d.provenance["method"] == "reconstructed_from_snapshots" and d.provenance["snapshots"]
        assert set(d.provenance["unknown"]) >= {"primary keys", "foreign keys", "allowed values"}
        assert all(t.primary_key is None and t.foreign_keys is None and not t.column_constraints_known
                   for t in d.tables.values())
        assert set(d.unknown_constraints()) == set(d.tables)
    v3 = sh.definition("3")
    assert v3.provenance["method"] == "code" and v3.unknown_constraints() == {}


def test_exact_historical_table_sets_and_known_structural_differences():
    v1, v2, v3 = (sh.definition(v) for v in ("1", "2", "3"))
    assert set(v1.tables) == set(v2.tables) == set(v3.tables) - {"engineering_assets", "engineering_asset_occurrences"}
    assert len(v3.tables) == 16
    assert "firmware_version" in v1.tables["deployments"].column_names
    assert "firmware_version" not in v2.tables["deployments"].column_names
    assert "precision" in v1.tables["measurement_reconciliation"].column_names
    for col in ("event_date_basis", "detonation_time_status", "event_time_utc"):
        assert col not in v2.tables["events"].column_names and col in v3.tables["events"].column_names
    nul = {c["name"]: c["nullable"] for c in v1.tables["waveform_registry"].columns}
    assert nul["deployment_id"] is False          # schema 1 declared it NOT NULL; schema 3 allows NULL
    assert {c["name"]: c["nullable"] for c in v3.tables["waveform_registry"].columns}["deployment_id"] is True


# ---------------- version-specific validation ----------------
def fixture(tmp_path, version, n=2):
    data = {name: rows_for(t, n) for name, t in sh.definition(version).tables.items()} if version != "3" else \
        {"events": rows_for(sh.definition("3").tables["events"], n)}
    out = tmp_path / f"out{version}"
    sid, snap = write_snapshot(out, version, data)
    return out, sid, snap, data


@pytest.mark.parametrize("version", ["1", "2", "3"])
def test_synthetic_snapshot_of_each_version_validates_against_its_own_definition(tmp_path, version):
    out, sid, snap, _ = fixture(tmp_path, version)
    before = file_state(out)
    info = store.validate_current(out, deep=True)
    assert info["schema_version"] == version and info["definition_sha256"] == sh.definition(version).sha256
    assert set(info["tables"]) == set(sh.definition(version).tables)
    store.load_current(out)
    assert file_state(out) == before                  # validation and loading are read-only


@pytest.mark.parametrize("version", ["1", "2"])
def test_historical_snapshot_with_current_columns_is_rejected(tmp_path, version):
    """The old 'compatible with the current schema' rule is gone: a v2 snapshot must have exactly the v2 columns."""
    out, sid, snap, data = fixture(tmp_path, version)
    v3 = sh.definition("3").tables["events"]
    pq.write_table(sh.to_arrow(v3, rows_for(v3, 2)), snap / "events.parquet")
    with pytest.raises(SnapshotIntegrityError, match=f"frozen schema-{version} definition"):
        store.validate_current(out, deep=False)


@pytest.mark.parametrize("change", ["drop_column", "extra_column", "type", "nullability", "order"])
def test_column_names_types_nullability_and_order_are_exact(tmp_path, change):
    out, sid, snap, _ = fixture(tmp_path, "2")
    table = pq.read_table(snap / "deployments.parquet")
    if change == "drop_column":
        table = table.drop_columns(["trigger_source"])
    elif change == "extra_column":
        table = table.append_column("firmware_version", pa.array([None, None], pa.string()))
    elif change == "type":
        i = table.schema.get_field_index("recording_count")
        table = table.set_column(i, pa.field("recording_count", pa.int64(), nullable=False),
                                 pa.array([1, 2], pa.int64()))
    elif change == "nullability":
        i = table.schema.get_field_index("recording_count")
        table = table.set_column(i, pa.field("recording_count", pa.int32(), nullable=True), table.column(i))
    else:
        names = table.schema.names
        table = table.select([names[1], names[0]] + names[2:])
    pq.write_table(table, snap / "deployments.parquet")
    with pytest.raises(SnapshotIntegrityError, match="deployments: columns/types do not match"):
        store.validate_current(out, deep=False)


@pytest.mark.parametrize("version", ["1", "2", "3"])
def test_missing_and_corrupted_tables(tmp_path, version):
    out, sid, snap, _ = fixture(tmp_path, version)
    (snap / "events.parquet").unlink()
    with pytest.raises(SnapshotIntegrityError, match="events: required table file is missing"):
        store.validate_current(out)
    out, sid, snap, _ = fixture(tmp_path / "b", version)
    (snap / "instruments.parquet").write_bytes(b"PAR1 garbage")
    with pytest.raises(SnapshotIntegrityError, match="instruments: Parquet file is unreadable"):
        store.validate_current(out, deep=False)


def test_manifest_declaring_a_table_the_schema_does_not_define_is_rejected(tmp_path):
    out, sid, snap, _ = fixture(tmp_path, "2")
    man = json.loads((snap / "manifest.json").read_text())
    man["row_counts"]["engineering_assets"] = 0
    (snap / "manifest.json").write_text(json.dumps(man))
    with pytest.raises(SnapshotIntegrityError, match="schema 2 does not define"):
        store.validate_current(out, deep=False)


def test_v2_snapshot_requires_its_own_tables_but_not_later_ones(tmp_path):
    out, sid, snap, _ = fixture(tmp_path, "2")
    assert not (snap / "engineering_assets.parquet").exists()
    store.validate_current(out)


def _rewrite_consistently(snap, out, version, table, rows):
    """Write altered rows AND a consistent manifest/id/pointer, so only constraint checks can catch the change."""
    defn = sh.definition(version)
    pq.write_table(sh.to_arrow(defn.tables[table], rows), snap / f"{table}.parquet")
    man = json.loads((snap / "manifest.json").read_text())
    man["table_hashes"][table] = sh.table_hash(defn, table, rows)
    new_id = sh.snapshot_id_sid1(version, man["table_hashes"])
    man["snapshot_id"] = new_id
    (snap / "manifest.json").write_text(json.dumps(man))
    new = snap.parent / new_id
    snap.rename(new)
    (out / "CURRENT.json").write_text(json.dumps({"snapshot_id": new_id, "schema_version": version}))
    return new


def test_known_v3_constraints_are_enforced_on_deep_validation(tmp_path):
    out, sid, snap, data = fixture(tmp_path, "3")
    rows = copy.deepcopy(data["events"])
    rows[0]["review_status"] = "approved_by_magic"                 # not an allowed value
    _rewrite_consistently(snap, out, "3", "events", rows)
    store.validate_current(out, deep=False)                        # structure cannot see values
    with pytest.raises(SnapshotIntegrityError, match="not in"):
        store.validate_current(out, deep=True)


def test_v3_primary_key_uniqueness_is_enforced(tmp_path):
    out, sid, snap, data = fixture(tmp_path, "3")
    rows = copy.deepcopy(data["events"])
    rows[1]["event_id"] = rows[0]["event_id"]
    _rewrite_consistently(snap, out, "3", "events", rows)
    with pytest.raises(SnapshotIntegrityError, match="duplicate primary key"):
        store.validate_current(out)


def test_unknown_historical_constraints_are_not_invented(tmp_path):
    """Schema 1 never documented allowed values: a value schema 3 would reject is accepted for schema 1."""
    out, sid, snap, data = fixture(tmp_path, "1")
    rows = copy.deepcopy(data["events"])
    rows[0]["review_status"] = "approved_by_magic"
    _rewrite_consistently(snap, out, "1", "events", rows)
    info = store.validate_current(out)
    assert "events" in info["unenforced_constraints"]


def test_historical_declared_nullability_is_enforced(tmp_path):
    """Schema 1 declared waveform_registry.deployment_id NOT NULL. Parquet cannot store a NULL in a required field,
    so the only way to smuggle one in is to declare the field nullable - which the exact structure check rejects."""
    out, sid, snap, data = fixture(tmp_path, "1")
    t = sh.definition("1").tables["waveform_registry"]
    rows = copy.deepcopy(data["waveform_registry"])
    rows[0]["deployment_id"] = None
    loose = pa.schema([pa.field(f.name, f.type, nullable=True) for f in t.arrow_schema()])
    pq.write_table(pa.Table.from_pylist(sh.sort_rows(t, rows), schema=loose), snap / "waveform_registry.parquet")
    with pytest.raises(SnapshotIntegrityError, match="waveform_registry: columns/types do not match"):
        store.validate_current(out, deep=False)
    assert sh.validate_rows(t, rows) == ["waveform_registry[0].deployment_id: NULL in non-nullable column"]


@pytest.mark.parametrize("bad", ["4", "99", "4.dev-m4b.1"])
def test_unsupported_and_development_versions_are_refused_by_production(tmp_path, bad):
    out, sid, snap, _ = fixture(tmp_path, "3")
    man = json.loads((snap / "manifest.json").read_text())
    man["schema_version"] = bad
    (snap / "manifest.json").write_text(json.dumps(man))
    (out / "CURRENT.json").write_text(json.dumps({"snapshot_id": sid, "schema_version": bad}))
    with pytest.raises(SnapshotIntegrityError, match="unsupported schema version"):
        store.validate_current(out)


def test_production_refuses_a_development_database_directory(tmp_path):
    out = tmp_path / "dev"
    out.mkdir()
    (out / store.DEV_MARKER).write_text("{}")
    with pytest.raises(SnapshotIntegrityError, match="DEVELOPMENT database"):
        store.publish(out, {n: [] for n in TABLES}, "r")
    assert not (out / "snapshots").exists() or not any((out / "snapshots").iterdir())


# ---------------- deterministic migrations ----------------
def v1_dataset(n=3):
    return {name: rows_v3_compatible("1", name, n) for name in sh.definition("1").tables}


def test_migration_path_is_explicit():
    assert migration_path("1", "3") == ["1", "2", "3"]
    assert migration_path("3", "3") == ["3"]
    with pytest.raises(sh.SchemaDefinitionError):
        migration_path("3", "1")


def test_v1_to_v3_migration_preserves_identifiers_and_original_values():
    src = v1_dataset()
    frozen = copy.deepcopy(src)
    out, report = migrate(src, "1", "3")
    assert src == frozen                                           # pure: input untouched
    v1, v3 = sh.definition("1"), sh.definition("3")
    for name, t in v1.tables.items():
        assert len(out[name]) == len(src[name])
        for old, new in zip(src[name], out[name]):
            for c in t.column_names:
                if c in v3.tables[name].column_names:
                    assert new[c] == old[c]                        # identifiers and values unchanged
            assert set(new) == set(v3.tables[name].column_names)
    assert report.retired_columns == {"deployments": ["firmware_version"], "measurement_reconciliation": ["precision"]}
    assert set(report.added_tables) == {"engineering_assets", "engineering_asset_occurrences"}
    assert all(r["event_time_utc"] is None for r in out["events"])
    assert report.steps == [("1", "2"), ("2", "3")]
    # Additive migration cannot invent values: NOT NULL columns introduced after schema 1 stay NULL and are reported
    # (they belong to derived tables that the next ingestion rebuilds). Every other known v3 rule holds.
    assert report.unfilled_required_columns == {"deployments": ["recording_count"],
                                                "deployment_measurements": ["recording_ref"],
                                                "measurement_reconciliation": ["recording_ref", "reported_source_id"],
                                                "waveform_registry": ["deployment_link_status", "time_reference_status"]}
    for name, t in v3.tables.items():
        unfilled = set(report.unfilled_required_columns.get(name, []))
        errs = [e for e in sh.validate_rows(t, out[name], limit=10_000)
                if not any(f".{c}: NULL in non-nullable" in e for c in unfilled)]
        assert errs == [], name


def test_migration_is_deterministic_and_idempotent():
    a, _ = migrate(v1_dataset(), "1", "3")
    b, _ = migrate(v1_dataset(), "1", "3")
    assert a == b
    c, rep = migrate(a, "3", "3")
    assert c == a and rep.steps == []


def test_migration_refuses_a_dataset_missing_required_tables():
    data = v1_dataset()
    del data["events"]
    with pytest.raises(sh.SchemaDefinitionError, match="lacks tables"):
        migrate(data, "1", "3")


def test_loading_and_republishing_a_v1_snapshot_preserves_its_files_byte_for_byte(tmp_path):
    out = tmp_path / "out"
    sid, snap = write_snapshot(out, "1", {"events": rows_v3_compatible("1", "events", 2),
                                          "source_registry": rows_v3_compatible("1", "source_registry", 1)})
    before = file_state(snap)
    data = store.load_current(out)
    assert {e["event_id"] for e in data["events"]} == {"event_id-0", "event_id-1"}
    res = store.publish(out, data, "migrate")
    assert res.changed and store.validate_current(out)["schema_version"] == "3"
    assert file_state(snap) == before
    store.validate_snapshot(snap, sid)
