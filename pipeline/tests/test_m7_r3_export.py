"""M7 R3 - an export is checked in five separate respects: values, exclusions, scientific context, historical
reproduction and present qualification. Synthetic only, real Parquet files."""

from __future__ import annotations

import copy
import json

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from abc_pipeline import devstore, research
from m4d_fixtures import EV1, sid
from m4e_fixtures import PHYS, put
from m6_fixtures import present
from m7_fixtures import approve, engineer_store, publish, qualified_database
from test_m6_eligibility import direct_report, verify

PRIMARY = research.SPECS["primary_ppv"]


def exported(tmp_path):
    """An export holding one served row and one exclusion with its reasons."""
    store = engineer_store(tmp_path)
    b, dep = direct_report()
    second = b.deployment(EV1, "S2")
    present(b.d)
    verify(store, b.d, dep)
    approve(store, PRIMARY)
    db = publish(tmp_path, store, b.d)
    ds = research.validated(db, PRIMARY, governance=store)
    assert len(ds.rows) == 1 and ds.excluded, second
    out = tmp_path / "export"
    ds.export(out)
    return out, db, store, b, dep


def meta_of(out):
    return json.loads((out / "metadata.json").read_text(encoding="utf-8"))


def write_meta(out, meta):
    (out / "metadata.json").write_text(json.dumps(meta, indent=1, sort_keys=True), encoding="utf-8")


def check(out, db, store):
    return research.check_export(out, db, governance=store)


def test_an_intact_export_passes_every_check(tmp_path):
    out, db, store, _b, _dep = exported(tmp_path)
    r = check(out, db, store)
    assert (r["data_intact"], r["exclusions_intact"], r["metadata_intact"], r["content_intact"], r["reproducible"],
            r["current_status"], r["reason"]) == (True, True, True, True, True, "current", "")


def test_altered_numbers_are_detected(tmp_path):
    out, db, store, _b, _dep = exported(tmp_path)
    table = pq.read_table(out / "dataset.parquet")
    column = table.schema.get_field_index("value_in_s")
    pq.write_table(table.set_column(column, "value_in_s", pa.array([0.9], pa.float64())), out / "dataset.parquet")
    r = check(out, db, store)
    assert not r["content_intact"] and not r["data_intact"] and r["exclusions_intact"] and not r["reproducible"]


def _drop(path):
    path.unlink()


def _malform(path):
    path.write_text("{not json", encoding="utf-8")


def _reason(path):
    items = json.loads(path.read_text(encoding="utf-8"))
    items[0]["reasons"] = ["not_current:superseded"]
    path.write_text(json.dumps(items), encoding="utf-8")


def _empty(path):
    path.write_text("[]", encoding="utf-8")


def _wrong_shape(path):
    path.write_text('{"key": "x"}', encoding="utf-8")


@pytest.mark.parametrize("damage", [_drop, _malform, _reason, _empty, _wrong_shape],
                         ids=["missing", "malformed", "changed-reason", "emptied", "wrong-shape"])
def test_a_missing_or_changed_exclusion_report_is_detected(tmp_path, damage):
    out, db, store, _b, _dep = exported(tmp_path)
    damage(out / "excluded.json")
    r = check(out, db, store)
    assert not r["content_intact"] and not r["exclusions_intact"] and r["data_intact"]
    assert r["current_status"] == "not_established"


def _set(path, value):
    def change(meta):
        target = meta
        for key in path[:-1]:
            target = target[key]
        assert target[path[-1]] != value
        target[path[-1]] = value
    return change


ALTERATIONS = {
    "spec": _set(("spec", "purpose"), "something else"),
    "spec-hash": _set(("spec_sha256",), "0" * 64),
    "schema": _set(("schema_version",), "4.dev-m6.2"),
    "rule-set": _set(("rule_set",), "er2"),
    "rules-hash": _set(("rules_sha256",), "0" * 64),
    "governance": _set(("governance", "state_hash"), "0" * 64),
    "policy": _set(("governance", "policy_sha256"), "0" * 64),
    "approval": _set(("approval", "approved_by"), "somebody.else"),
    "fingerprint": _set(("evidence_fingerprint",), "0" * 64),
    "snapshot": _set(("snapshot_id",), "0123456789abcdef"),
    "grain": _set(("grain",), "recording"),
    "units": _set(("canonical_units",), {"peak_vector_sum": "in/s"}),
    "operational": _set(("operational_status",), "operational"),
    "mode": _set(("mode",), "historical_reproduction"),
    "disclosures": _set(("disclosures",), []),
    "counts": _set(("n_excluded",), 0),
    "parameters": _set(("parameters", "blocking_flags"), []),
}


@pytest.mark.parametrize("name", sorted(ALTERATIONS))
def test_altered_scientific_metadata_is_detected(tmp_path, name):
    out, db, store, _b, _dep = exported(tmp_path)
    meta = meta_of(out)
    ALTERATIONS[name](meta)
    write_meta(out, meta)
    r = check(out, db, store)
    assert not r["content_intact"] and not r["metadata_intact"] and r["data_intact"]


def test_the_generation_time_is_information_not_scientific_identity(tmp_path):
    out, db, store, _b, _dep = exported(tmp_path)
    meta = meta_of(out)
    meta["generated_at_utc"] = "2000-01-01T00:00:00+00:00"
    write_meta(out, meta)
    assert check(out, db, store)["current_status"] == "current"


def test_a_consistently_rewritten_export_does_not_reproduce(tmp_path):
    from abc_pipeline.research import export as E
    out, db, store, _b, _dep = exported(tmp_path)
    meta = meta_of(out)
    meta["evidence_fingerprint"] = "0" * 64
    meta["integrity"]["metadata_sha256"] = E.metadata_sha256(meta)
    write_meta(out, meta)
    r = check(out, db, store)
    assert r["content_intact"] and not r["reproducible"] and "evidence_fingerprint" in r["reason"]


def test_identical_rows_under_changed_governance_are_not_the_current_export(tmp_path):
    out, db, store, b, dep = exported(tmp_path)
    put(store, b.d, "deployment", dep, PHYS, action="note")
    devstore.publish(db, b.d, store.read_state(), "syn-noted")
    r = check(out, db, store)
    assert r["content_intact"] and r["reproducible"] and r["current_status"] == "same_values_new_context"
    assert "governance" in r["reason"] and "snapshot_id" in r["reason"]


def test_identical_rows_from_another_snapshot_are_reported_as_such(tmp_path):
    out, db, store, b, _dep = exported(tmp_path)
    other = copy.deepcopy(b.d)
    other["source_registry"].append({**other["source_registry"][0], "source_id": sid(77)})
    other["source_paths"].append({**other["source_paths"][0], "source_id": sid(77), "relative_path": "EV1/new.bin"})
    devstore.publish(db, other, store.read_state(), "syn-more")
    r = check(out, db, store)
    assert r["current_status"] == "same_values_new_context" and "snapshot_id" in r["reason"]


def test_a_withdrawn_verification_supersedes_the_export(tmp_path):
    out, db, store, b, dep = exported(tmp_path)
    decision = next(r for r in store.read_state().decisions.records
                    if r.get("body", {}).get("dimension") == PHYS)
    put(store, b.d, "deployment", dep, PHYS, action="withdraw", withdraws=decision["entry_id"])
    devstore.publish(db, b.d, store.read_state(), "syn-withdrawn")
    r = check(out, db, store)
    assert r["content_intact"] and r["reproducible"] and r["current_status"] == "superseded"


def test_history_is_still_reproducible_when_current_approval_no_longer_applies(tmp_path):
    out, db, store, b, _dep = exported(tmp_path)
    approve(store, research.SPECS["distance_vibration"], label="synthetic-approved-2")   # primary no longer listed
    devstore.publish(db, b.d, store.read_state(), "syn-policy")
    r = check(out, db, store)
    assert r["content_intact"] and r["reproducible"] and r["current_status"] == "not_established"
    assert "ApprovalMissing" in r["reason"]


def test_an_export_of_a_historical_reproduction_checks_like_any_other(tmp_path):
    out, db, store, _b, _dep = exported(tmp_path)
    again = research.reproduce(db, PRIMARY, meta_of(out)["snapshot_id"])
    old = tmp_path / "old"
    again.export(old)
    r = check(old, db, store)
    assert r["content_intact"] and r["reproducible"]
    assert meta_of(old)["mode"] == "historical_reproduction"
