import datetime as dt
import json

import pyarrow.parquet as pq
import pytest

from abc_pipeline import schemas, store
from abc_pipeline.schemas import TABLES, empty_dataset, schema_markdown, validate_dataset, validate_rows

NOW = dt.datetime(2026, 12, 9, 12, 0, tzinfo=dt.timezone.utc)


def event(event_id="E1", **kw):
    row = {"event_id": event_id, "event_id_origin": "user_assigned_folder_name",
           "raw_folder_status": "present", "ready_marker_present": False,
           "review_status": "unreviewed", "first_run_id": "r1"}
    row.update(kw)
    return row


# ---------------- schemas ----------------
def test_every_table_is_documented_and_consistent():
    assert set(TABLES) == {
        "events", "event_geometry", "instruments", "deployments", "deployment_measurements",
        "measurement_reconciliation", "waveform_registry", "source_registry", "source_paths",
        "source_event_associations", "field_assertions", "review_flags", "ingestion_failures",
        "historical_measurements", "engineering_assets", "engineering_asset_occurrences"}
    for t in TABLES.values():
        assert t.purpose and t.grain and t.provenance
        names = t.column_names
        assert len(set(names)) == len(names)
        assert set(t.primary_key) <= set(names)
        for pk in t.primary_key:
            assert not t.column(pk).nullable, f"{t.name}.{pk} must be NOT NULL"
        for fk in t.foreign_keys:
            assert set(fk.columns) <= set(names)
            assert set(fk.ref_columns) <= set(TABLES[fk.ref_table].column_names)
        t.arrow_schema()  # builds


def test_events_has_no_ppv_column_primary_target_belongs_to_deployments():
    assert not [c for c in TABLES["events"].column_names if "ppv" in c]
    assert "max_component_ppv_reported_in_s" in TABLES["deployments"].column_names
    assert "max_component_ppv_waveform_in_s" in TABLES["deployments"].column_names
    # deployment-specific instrument history is never on the instrument row
    assert {"calibration_date", "instrument_version_text", "sample_rate_hz"} <= set(TABLES["deployments"].column_names)
    assert not {"calibration_date", "instrument_version_text", "sample_rate_hz"} & set(TABLES["instruments"].column_names)


def test_validation_catches_violations():
    assert validate_rows(TABLES["events"], [event()]) == []
    assert validate_rows(TABLES["events"], [event(), event()])  # duplicate pk
    assert validate_rows(TABLES["events"], [event(raw_folder_status="gone")])  # enum
    assert validate_rows(TABLES["events"], [event(first_run_id=None)])  # NOT NULL
    assert validate_rows(TABLES["events"], [event(hole_count="18")])  # type
    assert validate_rows(TABLES["events"], [event(hole_count=True)])  # bool is not int
    assert validate_rows(TABLES["events"], [event(weather_humidity_pct=120.0)])  # range
    assert validate_rows(TABLES["events"], [event(detonation_time_local="1:18pm")])  # pattern
    assert validate_rows(TABLES["events"], [event(surprise=1)])  # unknown column
    assert validate_rows(TABLES["events"], [event(event_date=dt.datetime(2026, 1, 1))])  # datetime != date


def test_foreign_keys_checked():
    data = empty_dataset()
    data["events"] = [event()]
    data["source_event_associations"] = [{
        "event_id": "NOPE", "source_id": "a" * 64, "association_basis": "user_assigned_folder",
        "corroboration_status": "not_assessed", "corroboration_evidence": None, "first_run_id": "r1"}]
    errs = validate_dataset(data)
    assert any("foreign key" in e and "events" in e for e in errs)


def test_schema_markdown_lists_all_tables():
    md = schema_markdown()
    for name in TABLES:
        assert f"## `{name}`" in md


# ---------------- store ----------------
def make_dataset():
    d = empty_dataset()
    d["events"] = [event("E1"), event("E2")]
    d["source_registry"] = [{"source_id": "a" * 64, "size_bytes": 3, "file_extension": ".pdf",
                             "first_file_name": "a.pdf", "doc_type": None, "parse_status": "registered",
                             "first_run_id": "r1", "first_seen_utc": NOW}]
    return d


def test_publish_and_load_roundtrip(tmp_path):
    res = store.publish(tmp_path, make_dataset(), "run1")
    assert res.changed and res.previous_snapshot_id is None
    loaded = store.load_current(tmp_path)
    assert {e["event_id"] for e in loaded["events"]} == {"E1", "E2"}
    assert loaded["source_registry"][0]["first_seen_utc"] == NOW
    assert set(loaded) == set(TABLES)  # every table exists, even when empty
    snap = tmp_path / "snapshots" / res.snapshot_id
    assert all((snap / f"{n}.parquet").is_file() for n in TABLES)
    assert pq.read_schema(snap / "events.parquet").field("event_id").nullable is False
    assert json.loads((snap / "manifest.json").read_text())["row_counts"]["events"] == 2


def test_republishing_identical_content_is_a_noop(tmp_path):
    first = store.publish(tmp_path, make_dataset(), "run1")
    pointer_before = (tmp_path / "CURRENT.json").read_text()
    second = store.publish(tmp_path, make_dataset(), "run2")  # different run id, same content
    assert not second.changed and second.snapshot_id == first.snapshot_id
    assert (tmp_path / "CURRENT.json").read_text() == pointer_before
    assert len(list((tmp_path / "snapshots").iterdir())) == 1


def test_row_order_does_not_change_snapshot_id(tmp_path):
    a = make_dataset()
    b = make_dataset()
    b["events"].reverse()
    assert store.compute_snapshot_id(a)[0] == store.compute_snapshot_id(b)[0]


def test_changed_content_creates_new_snapshot_and_keeps_old(tmp_path):
    first = store.publish(tmp_path, make_dataset(), "run1")
    d = make_dataset()
    d["events"].append(event("E3"))
    second = store.publish(tmp_path, d, "run2")
    assert second.changed and second.previous_snapshot_id == first.snapshot_id
    assert (tmp_path / "snapshots" / first.snapshot_id).is_dir()
    assert len(store.load_current(tmp_path)["events"]) == 3


def test_interrupted_write_leaves_published_dataset_untouched(tmp_path, monkeypatch):
    first = store.publish(tmp_path, make_dataset(), "run1")
    pointer_before = (tmp_path / "CURRENT.json").read_text()

    real = pq.write_table
    calls = {"n": 0}

    def crash_midway(table, where, **kw):
        calls["n"] += 1
        if calls["n"] == 5:  # some tables written, then the "power fails"
            raise OSError("disk unplugged")
        return real(table, where, **kw)

    monkeypatch.setattr(store.pq, "write_table", crash_midway)
    d = make_dataset()
    d["events"].append(event("E3"))
    with pytest.raises(OSError):
        store.publish(tmp_path, d, "run2")
    assert (tmp_path / "CURRENT.json").read_text() == pointer_before
    assert {e["event_id"] for e in store.load_current(tmp_path)["events"]} == {"E1", "E2"}
    leftovers = [p.name for p in (tmp_path / "snapshots").iterdir()]
    assert leftovers == [first.snapshot_id]  # temp dir cleaned, no half-written snapshot visible


def test_crash_after_snapshot_rename_before_pointer_swap_is_harmless(tmp_path, monkeypatch):
    first = store.publish(tmp_path, make_dataset(), "run1")
    d = make_dataset()
    d["events"].append(event("E3"))

    def crash_on_pointer(src, dst):
        if str(dst).endswith("CURRENT.json"):
            raise OSError("crash at commit point")
        return real_replace(src, dst)

    real_replace = store.os.replace
    monkeypatch.setattr(store.os, "replace", crash_on_pointer)
    with pytest.raises(OSError):
        store.publish(tmp_path, d, "run2")
    monkeypatch.undo()
    assert store.current_pointer(tmp_path)["snapshot_id"] == first.snapshot_id
    assert len(store.load_current(tmp_path)["events"]) == 2
    # The next run completes the publication using the already-written snapshot.
    again = store.publish(tmp_path, d, "run3")
    assert again.changed and len(store.load_current(tmp_path)["events"]) == 3
    assert not list(tmp_path.glob("CURRENT.json.*"))
