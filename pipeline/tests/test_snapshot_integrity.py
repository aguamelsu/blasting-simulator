"""Snapshot integrity validation (store.validate_snapshot / load_current / publish, query.connect, CLI verify).

Every corruption below is applied to a temporary synthetic database; the project database is never touched.
"""

import datetime as dt
import hashlib
import json
import shutil

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from abc_pipeline import SCHEMA_VERSION, cli, query, store
from abc_pipeline.schemas import TABLES, empty_dataset, to_arrow
from abc_pipeline.store import SnapshotIntegrityError

NOW = dt.datetime(2026, 12, 9, 12, 0, tzinfo=dt.timezone.utc)


def event(event_id, **kw):
    row = {"event_id": event_id, "event_id_origin": "user_assigned_folder_name", "raw_folder_status": "present",
           "ready_marker_present": False, "review_status": "unreviewed", "first_run_id": "r1"}
    row.update(kw)
    return row


def dataset(*ids):
    d = empty_dataset()
    d["events"] = [event(i) for i in ids]
    d["source_registry"] = [{"source_id": "a" * 64, "size_bytes": 3, "file_extension": ".pdf", "first_file_name": "a.pdf",
                             "doc_type": None, "parse_status": "registered", "first_run_id": "r1", "first_seen_utc": NOW}]
    return d


@pytest.fixture
def db(tmp_path):
    out = tmp_path / "out"
    res = store.publish(out, dataset("E1", "E2"), "run1")
    return out, res.snapshot_id, out / "snapshots" / res.snapshot_id


def expect_error(out, *fragments, deep=True):
    with pytest.raises(SnapshotIntegrityError) as exc:
        store.validate_current(out, deep=deep)
    text = str(exc.value)
    for f in fragments:
        assert f in text, text
    return exc.value


def rewrite_manifest(snap, **changes):
    path = snap / "manifest.json"
    man = json.loads(path.read_text())
    man.update(changes)
    path.write_text(json.dumps(man))


# ---------------- pointer ----------------
def test_uninitialised_database_is_none_not_an_error(tmp_path):
    assert store.load_current(tmp_path / "nothing") is None
    assert store.validate_current(tmp_path / "nothing") is None
    with pytest.raises(FileNotFoundError):
        query.connect(tmp_path / "nothing")


def test_missing_pointer_with_existing_snapshots_is_corruption_not_empty(db):
    out, _, _ = db
    (out / "CURRENT.json").unlink()
    expect_error(out, "CURRENT.json is missing but snapshots exist")
    with pytest.raises(SnapshotIntegrityError):
        store.load_current(out)
    with pytest.raises(SnapshotIntegrityError):
        store.publish(out, dataset("E1"), "run2")


@pytest.mark.parametrize("content, fragment", [
    ("{not json", "not valid JSON"),
    ("[1, 2]", "must be a JSON object"),
    ('{"snapshot_id": "0123456789abcdef"}', "schema_version"),
    ('{"snapshot_id": "xyz", "schema_version": "3"}', "hexadecimal"),
])
def test_invalid_pointer(db, content, fragment):
    out, _, _ = db
    (out / "CURRENT.json").write_text(content)
    expect_error(out, fragment)
    with pytest.raises(SnapshotIntegrityError):
        store.load_current(out)


# ---------------- snapshot directory / manifest ----------------
def test_missing_snapshot_directory(db):
    out, _, snap = db
    shutil.rmtree(snap)
    expect_error(out, "snapshot directory is missing")


def test_missing_manifest(db):
    out, _, snap = db
    (snap / "manifest.json").unlink()
    expect_error(out, "manifest.json is missing")


@pytest.mark.parametrize("content, fragment", [("garbage", "not valid JSON"), ('{"snapshot_id": "x"}', "schema_version")])
def test_invalid_manifest(db, content, fragment):
    out, _, snap = db
    (snap / "manifest.json").write_text(content)
    expect_error(out, fragment)


# ---------------- tables ----------------
def test_missing_required_table_is_an_error_not_an_empty_table(db):
    out, _, snap = db
    (snap / "events.parquet").unlink()
    expect_error(out, "events: required table file is missing")
    with pytest.raises(SnapshotIntegrityError):
        store.load_current(out)
    with pytest.raises(SnapshotIntegrityError):
        query.connect(out)


def test_missing_table_introduced_in_current_schema_is_still_an_error_for_a_v3_snapshot(db):
    out, _, snap = db
    (snap / "engineering_assets.parquet").unlink()
    expect_error(out, "engineering_assets: required table file is missing")


def test_missing_manifest_entry_for_required_table(db):
    out, _, snap = db
    man = json.loads((snap / "manifest.json").read_text())
    del man["row_counts"]["events"]
    (snap / "manifest.json").write_text(json.dumps(man))
    expect_error(out, "events: required table is not declared")


def test_corrupted_parquet(db):
    out, _, snap = db
    (snap / "events.parquet").write_bytes(b"PAR1 this is not parquet")
    expect_error(out, "events: Parquet file is unreadable", deep=False)


def test_truncated_parquet(db):
    out, _, snap = db
    data = (snap / "source_registry.parquet").read_bytes()
    (snap / "source_registry.parquet").write_bytes(data[: len(data) // 2])
    expect_error(out, "source_registry: Parquet file is unreadable", deep=False)


def test_incorrect_table_schema(db):
    out, _, snap = db
    pq.write_table(pa.table({"event_id": ["E1", "E2"]}), snap / "events.parquet")
    expect_error(out, "events: columns/types do not match the schema", deep=False)


def test_incorrect_column_type(db):
    out, _, snap = db
    schema = TABLES["events"]
    good = pq.read_table(snap / "events.parquet")
    idx = good.schema.get_field_index("hole_count")
    bad = good.set_column(idx, "hole_count", pa.array([None, None], type=pa.string()))
    pq.write_table(bad, snap / "events.parquet")
    expect_error(out, "events: columns/types do not match the schema", deep=False)


def test_incorrect_manifest_row_count(db):
    out, _, snap = db
    man = json.loads((snap / "manifest.json").read_text())
    man["row_counts"]["events"] = 5
    (snap / "manifest.json").write_text(json.dumps(man))
    expect_error(out, "events: row count 2 differs from manifest 5", deep=False)


def test_incorrect_content_hash_in_manifest(db):
    out, _, snap = db
    man = json.loads((snap / "manifest.json").read_text())
    man["table_hashes"]["events"] = "0" * 64
    (snap / "manifest.json").write_text(json.dumps(man))
    err = expect_error(out, "events: content hash differs", "not the hash of the manifest")
    assert err.problems  # identifier recomputation catches it even without reading the data
    expect_error(out, "not the hash of the manifest", deep=False)


def test_altered_values_pass_structure_check_but_fail_full_check(db):
    """Documented distinction: the cheap check reads footers only; only the full check re-hashes the contents."""
    out, _, snap = db
    rows = pq.read_table(snap / "events.parquet").to_pylist()
    rows[0]["hole_count"] = 99                                   # same schema, same row count, different science
    pq.write_table(to_arrow(TABLES["events"], rows), snap / "events.parquet")
    assert store.validate_current(out, deep=False)["deep"] is False
    query.connect(out).close()                                   # default 'structure' does not notice
    expect_error(out, "events: content hash differs")
    with pytest.raises(SnapshotIntegrityError):
        query.connect(out, verify="full")


def test_snapshot_identifier_mismatch(db):
    out, sid, snap = db
    rewrite_manifest(snap, snapshot_id="f" * 16)
    expect_error(out, "snapshot identifier mismatch")


def test_pointer_and_manifest_schema_version_disagree(db):
    out, _, _ = db
    pointer = json.loads((out / "CURRENT.json").read_text())
    pointer["schema_version"] = "2"
    (out / "CURRENT.json").write_text(json.dumps(pointer))
    expect_error(out, "schema version mismatch")


def test_unsupported_schema_version_fails_safely(db):
    out, _, snap = db
    rewrite_manifest(snap, schema_version="99")
    pointer = json.loads((out / "CURRENT.json").read_text())
    pointer["schema_version"] = "99"
    (out / "CURRENT.json").write_text(json.dumps(pointer))
    expect_error(out, "unsupported schema version '99'")
    with pytest.raises(SnapshotIntegrityError):
        store.load_current(out)
    with pytest.raises(SnapshotIntegrityError):
        store.publish(out, dataset("E1"), "run2")
    assert (snap / "events.parquet").is_file()                   # nothing deleted


# ---------------- legitimate schema migration ----------------
def make_v2_snapshot(out):
    """A genuine older-schema snapshot, exactly as the frozen schema-2 definition describes it: no tables introduced in
    schema 3, the schema-2 column set of every table, manifest/pointer/id consistent with it."""
    from abc_pipeline import schema_history as sh
    v2 = sh.definition("2")
    res = store.publish(out, dataset("E1", "E2"), "seed")
    src = out / "snapshots" / res.snapshot_id
    man = json.loads((src / "manifest.json").read_text())
    for name in store.TABLE_INTRODUCED_IN:
        (src / f"{name}.parquet").unlink()
        del man["row_counts"][name], man["table_hashes"][name]
    for name, t in v2.tables.items():                             # rewrite each table with its schema-2 columns
        rows = pq.read_table(src / f"{name}.parquet").to_pylist()
        pq.write_table(sh.to_arrow(t, rows), src / f"{name}.parquet")
        man["table_hashes"][name] = sh.table_hash(v2, name, rows)
    man["schema_version"] = "2"
    new_id = hashlib.sha256(("2|" + "|".join(f"{n}:{h}" for n, h in sorted(man["table_hashes"].items()))).encode()).hexdigest()[:16]
    man["snapshot_id"] = new_id
    (src / "manifest.json").write_text(json.dumps(man))
    dst = out / "snapshots" / new_id
    src.rename(dst)
    (out / "CURRENT.json").write_text(json.dumps({"snapshot_id": new_id, "previous_snapshot_id": None,
                                                 "published_by_run_id": "seed", "schema_version": "2"}))
    return new_id, dst


def test_legitimate_migration_initialises_only_tables_introduced_later(tmp_path):
    out = tmp_path / "out"
    v2_id, v2_dir = make_v2_snapshot(out)
    info = store.validate_current(out)
    assert info["schema_version"] == "2" and "engineering_assets" not in info["tables"]
    data = store.load_current(out)
    assert data["engineering_assets"] == [] and data["engineering_asset_occurrences"] == []   # migration, not corruption
    assert {e["event_id"] for e in data["events"]} == {"E1", "E2"}
    before = (v2_dir / "manifest.json").read_bytes()
    with pytest.raises(SnapshotIntegrityError):                   # but a v2 snapshot still needs its older tables
        (v2_dir / "events.parquet").unlink()
        store.load_current(out)
    shutil.copy(out / "snapshots" / v2_id / "manifest.json", tmp_path / "m")
    assert (v2_dir / "manifest.json").read_bytes() == before


def test_migration_publishes_new_snapshot_and_keeps_the_old_one(tmp_path):
    out = tmp_path / "out"
    v2_id, v2_dir = make_v2_snapshot(out)
    files_before = sorted(p.name for p in v2_dir.iterdir())
    manifest_before = (v2_dir / "manifest.json").read_bytes()
    data = store.load_current(out)
    res = store.publish(out, data, "migrate")
    assert res.changed and res.previous_snapshot_id == v2_id and res.snapshot_id != v2_id
    assert store.validate_current(out)["schema_version"] == SCHEMA_VERSION
    assert sorted(p.name for p in v2_dir.iterdir()) == files_before
    assert (v2_dir / "manifest.json").read_bytes() == manifest_before
    store.validate_snapshot(v2_dir, v2_id)                        # the historical snapshot still validates


def test_old_schema_snapshot_is_refused_by_connect_until_migrated(tmp_path):
    out = tmp_path / "out"
    make_v2_snapshot(out)
    with pytest.raises(SnapshotIntegrityError, match="migrate"):
        query.connect(out)


# ---------------- publication safety ----------------
def test_unchanged_publication_against_corrupted_current_snapshot_fails(db):
    out, _, snap = db
    (snap / "events.parquet").write_bytes(b"corrupt")
    pointer_before = (out / "CURRENT.json").read_text()
    with pytest.raises(SnapshotIntegrityError):
        store.publish(out, dataset("E1", "E2"), "run2")           # identical content: must not report 'unchanged'
    assert (out / "CURRENT.json").read_text() == pointer_before
    assert (snap / "events.parquet").read_bytes() == b"corrupt"   # not repaired, overwritten or deleted


def test_unchanged_publication_with_altered_values_in_current_snapshot_fails(db):
    out, _, snap = db
    rows = pq.read_table(snap / "events.parquet").to_pylist()
    rows[0]["hole_count"] = 7
    pq.write_table(to_arrow(TABLES["events"], rows), snap / "events.parquet")
    with pytest.raises(SnapshotIntegrityError, match="content hash"):
        store.publish(out, dataset("E1", "E2"), "run2")


def test_reuse_of_a_corrupted_existing_snapshot_directory_is_refused(tmp_path):
    out = tmp_path / "out"
    a = store.publish(out, dataset("E1"), "r1")
    b = store.publish(out, dataset("E1", "E2"), "r2")
    snap_a = out / "snapshots" / a.snapshot_id
    (snap_a / "events.parquet").write_bytes(b"corrupt")
    pointer_before = (out / "CURRENT.json").read_text()
    with pytest.raises(SnapshotIntegrityError):                   # content equals A again -> would reuse A's directory
        store.publish(out, dataset("E1"), "r3")
    assert (out / "CURRENT.json").read_text() == pointer_before and json.loads(pointer_before)["snapshot_id"] == b.snapshot_id
    assert (snap_a / "events.parquet").read_bytes() == b"corrupt"
    assert len(store.load_current(out)["events"]) == 2


def test_new_snapshot_is_validated_and_failed_publication_preserves_previous_database(db, monkeypatch):
    out, sid, _ = db
    real = pq.write_table

    def faulty(table, where, *a, **kw):                           # silently writes different values (same shape)
        if str(where).endswith("events.parquet") and table.num_rows == 3:
            rows = table.to_pylist()
            rows[0]["hole_count"] = 1
            table = to_arrow(TABLES["events"], rows)
        return real(table, where, *a, **kw)

    pointer_before = (out / "CURRENT.json").read_text()
    snaps_before = sorted(p.name for p in (out / "snapshots").iterdir())
    monkeypatch.setattr(store.pq, "write_table", faulty)
    with pytest.raises(SnapshotIntegrityError, match="events: content hash differs"):
        store.publish(out, dataset("E1", "E2", "E3"), "run2")
    monkeypatch.undo()
    assert (out / "CURRENT.json").read_text() == pointer_before
    assert sorted(p.name for p in (out / "snapshots").iterdir()) == snaps_before   # temp dir removed, nothing new
    assert {e["event_id"] for e in store.load_current(out)["events"]} == {"E1", "E2"}
    assert store.validate_current(out)["snapshot_id"] == sid


# ---------------- access paths and CLI ----------------
def test_connect_levels_and_cli_verify(db, capsys, tmp_path):
    out, sid, snap = db
    assert query.connect(out).execute("SELECT count(*) FROM events").fetchone()[0] == 2
    assert query.connect(out, verify="full").execute("SELECT count(*) FROM events").fetchone()[0] == 2
    with pytest.raises(ValueError):
        query.connect(out, verify="maybe")
    cfg = tmp_path / "cfg.toml"
    cfg.write_text("")
    assert cli.main(["verify", "--output-dir", str(out), "--all-snapshots", "--config", str(cfg)]) == 0
    assert f"CURRENT {sid}: OK" in capsys.readouterr().out
    (snap / "events.parquet").write_bytes(b"corrupt")
    assert cli.main(["verify", "--output-dir", str(out), "--config", str(cfg)]) == 3
    assert "integrity check failed" in capsys.readouterr().err


def test_cli_verify_reports_a_damaged_historical_snapshot(tmp_path, capsys):
    out = tmp_path / "out"
    a = store.publish(out, dataset("E1"), "r1")
    store.publish(out, dataset("E1", "E2"), "r2")
    (out / "snapshots" / a.snapshot_id / "events.parquet").write_bytes(b"corrupt")
    cfg = tmp_path / "cfg.toml"
    cfg.write_text("")
    assert cli.main(["verify", "--output-dir", str(out), "--all-snapshots", "--config", str(cfg)]) == 3
    text = capsys.readouterr().out
    assert "CURRENT" in text and f"snapshot {a.snapshot_id}: FAILED" in text
