"""M4C - fingerprint fp2, governance integration and development schema 4.dev-m4c.1 (synthetic data only)."""

from __future__ import annotations

import json

import pyarrow.parquet as pq
import pytest

from abc_pipeline import SCHEMA_VERSION, devstore, schema_history as sh
from abc_pipeline.governance import GovernanceError
from abc_pipeline.governance.definitions import definition_hashes, parse_policy
from abc_pipeline.governance.fingerprint import EvidenceContext, UnsupportedTarget
from abc_pipeline.governance.tables import DEV_SCHEMA_ID as M4B
from abc_pipeline.measurement import compare
from abc_pipeline.measurement.tables import M4C_DEV_SCHEMA_ID as M4C, M4C_TABLE_NAMES, definition_m4c
from abc_pipeline.schema_history import freeze
from abc_pipeline.schema_history.migrate import migrate
from abc_pipeline.store import SnapshotIntegrityError, validate_current
from governance_fixtures import OWNER, POLICY, Clock, keys, new_store
from m4c_fixtures import S_BLAST, S_CSV, deep, decision_fp, standard

POLICY_FP2 = POLICY.replace("policy-1", "policy-fp2").replace('fingerprint_version = "fp1"', 'fingerprint_version = "fp2"')
NUM = "measurement_validity_numerical"

# Golden fp1 vectors computed from the M4B code (commit ec90172) BEFORE any M4C change, on governance_fixtures.dataset().
FP1_GOLDEN = {
    ("measurement_validity_numerical", "measurement", "reported"):
        "fp1:2911542dbe2b1464e13cf0d9094e3dddfd226b784034eed55a64ecf35e3ef648",
    ("measurement_validity_numerical", "reconciliation", "recon"):
        "fp1:bf29f60b2618ad95e120e19f67125a2dbddbfaccd2201571e45640b379b0fbe5",
    ("unit_verification", "measurement", "reported"):
        "fp1:f9a8e79e25cacb13a5d6b57caee74bb1ba8b78d4fd2537e6a1232309c8d8e362",
    ("measurement_validity_physical", "measurement", "derived"):
        "fp1:86f77cd766df0a2870cfe9233ba49c56d29bffab192c4fe06764d10384d8d980",
}
FP1_DEFINITION_SHA256 = "883f94212489bdc2bb0335160a597c0a0b0bd6847aee3b869a185806dc4288da"
FROZEN_HASHES = {"1": "88ad304175cd105e9e48833736f47f9ebff1f815fec9b2d16c383f3975cdc4db",
                 "2": "877082ec9599b784970528c7ae38ba6fa7504e8c80b9c5b2dc10dbb3c12a139e",
                 "3": "8fe5d8bd64f47694113112e0ef052230c3b1699b90c4b5eb33c86ac52d16ee8f",
                 "4.dev-m4b.1": "d8d916fd3ac270f652b9cc997584e023dadcc5a9ffbe3b24a16dd5d8d4a20853"}


def comparison_key(d, **match):
    t = compare.build(d)
    items = {i["item_id"]: i for i in t["measurement_characteristics"]}
    for c in t["comparisons"]:
        a, b = items[c["item_a_id"]], items[c["item_b_id"]]
        if all((a if k.startswith("a_") else b if k.startswith("b_") else c)[k[2:] if k[:2] in ("a_", "b_") else k] == v
               for k, v in match.items()):
            return c["comparison_id"]
    raise AssertionError("no such comparison")


def fp2(d, kind, key, dim=NUM):
    return EvidenceContext(d).fingerprint("fp2", dim, kind, key).fingerprint


# ---------------- fp1 interpretation preserved ----------------
def test_fp1_golden_vectors_and_definition_are_unchanged():
    from governance_fixtures import dataset
    from abc_pipeline.governance import canonical
    from abc_pipeline.governance.fingerprint import FP1_DEFINITION
    d = dataset()
    k = keys(d)
    ctx = EvidenceContext(d)
    for (dim, kind, which), expected in FP1_GOLDEN.items():
        assert ctx.fingerprint("fp1", dim, kind, k[which]).fingerprint == expected
    assert canonical.sha256_hex(canonical.dumps(FP1_DEFINITION)) == FP1_DEFINITION_SHA256
    assert definition_hashes()["fp1"] == FP1_DEFINITION_SHA256


def test_fp1_cannot_select_comparisons_and_ignores_m4c_evidence():
    d = standard()
    cid = comparison_key(d, a_channel_native="Vert", b_channel_native="Vert", relationship="same_acquisition_repeated_report")
    ctx = EvidenceContext(d)
    with pytest.raises(UnsupportedTarget):
        ctx.fingerprint("fp1", NUM, "comparison", cid)
    rep = next(m for m in d["deployment_measurements"] if m["channel_native"] == "Vert" and m["source_id"] != S_CSV)
    from abc_pipeline.governance.fingerprint import measurement_key
    k = measurement_key(rep)
    changed = deep(d)
    other = next(m for m in changed["deployment_measurements"] if m["channel_native"] == "Vert" and m["source_id"] == S_CSV)
    other.update(value=0.27, value_standardized=0.27)
    next(a for a in changed["field_assertions"] if a["source_id"] == S_CSV and a["field_name"] == "reported.ppv.Vert"
         ).update(value_original="0.270 in/s", value_normalized="0.270")
    assert EvidenceContext(changed).fingerprint("fp1", NUM, "measurement", k).fingerprint == \
        ctx.fingerprint("fp1", NUM, "measurement", k).fingerprint          # fp1 unchanged by design
    assert fp2(changed, "measurement", k) != fp2(d, "measurement", k)          # fp2 sees the repeated report


# ---------------- fp2 sensitivity ----------------
def _blast(d):
    return next(a for a in d["field_assertions"] if a["source_id"] == S_BLAST and a["field_name"] == "report.vibration_reading")


@pytest.mark.parametrize("change", ["printed_precision", "value", "unit", "quantity_qualifier"])
def test_fp2_detects_relevant_scientific_changes(change):
    d = standard()
    cid = comparison_key(d, a_source_id=S_BLAST, b_channel_native="Vert")
    before = fp2(d, "comparison", cid)
    x = deep(d)
    a = _blast(x)
    if change == "printed_precision":
        a.update(value_original="0.2500 in/s", value_normalized="0.2500")
    elif change == "value":
        a.update(value_original="0.260 in/s", value_normalized="0.260")
    elif change == "unit":
        a.update(value_original="6.35 mm/s", value_normalized="6.35", unit_original="mm/s")
    else:
        from m4c_fixtures import transcription
        x["field_assertions"].append(transcription("report.vibration_axis_label", "(Vert)", None))
    assert fp2(x, "comparison", cid) != before


def test_fp2_detects_a_changed_comparison_rule(monkeypatch):
    d = standard()
    cid = comparison_key(d, a_channel_native="Vert", b_channel_native="Vert", relationship="same_acquisition_repeated_report")
    before = fp2(d, "comparison", cid)
    monkeypatch.setitem(compare.PP_METHOD["definition"], "tolerance", "a different tolerance rule")
    assert fp2(d, "comparison", cid) != before


def test_fp2_detects_changed_derived_results():
    d = standard()
    cid = comparison_key(d, method_id="m2_reported_vs_waveform")
    before = fp2(d, "comparison", cid)
    x = deep(d)
    w = next(m for m in x["deployment_measurements"] if m["origin"] == "waveform_derived")
    w.update(value=0.1252, value_standardized=0.1252)
    x["measurement_reconciliation"][0].update(waveform_value=0.1252, difference=0.125 - 0.1252)
    assert fp2(x, "comparison", cid) != before


def test_fp2_is_stable_under_administrative_changes():
    d = standard()
    cids = [comparison_key(d, a_source_id=S_BLAST, b_channel_native="Vert"),
            comparison_key(d, method_id="m2_reported_vs_waveform")]
    before = [fp2(d, "comparison", c) for c in cids]
    x = deep(d)
    for s in x["source_registry"]:
        s.update(first_file_name="renamed.bin", parser_version="syn-99", first_run_id="r9")
    for a in x["field_assertions"]:
        a.update(parser_version="syn-99", extracted_run_id="r9")
    for w in x["waveform_registry"]:
        w.update(waveform_path="moved/elsewhere.parquet", deployment_link_evidence="reworded explanation")
    x["source_paths"] = [{"relative_path": "new/place.pdf", "source_id": S_BLAST, "event_id": x["events"][0]["event_id"],
                          "file_name": "place.pdf", "path_status": "present", "first_run_id": "r9"}]
    x = {n: list(reversed(rows)) for n, rows in x.items()}
    assert [fp2(x, "comparison", c) for c in cids] == before


def test_fp2_uses_the_dataset_tables_when_present_and_recomputes_otherwise():
    d = standard()
    cid = comparison_key(d, method_id="m2_reported_vs_waveform")
    assert fp2({**d, **compare.build(d)}, "comparison", cid) == fp2(d, "comparison", cid)


# ---------------- governance ----------------
@pytest.fixture
def gov(tmp_path):
    store = new_store(tmp_path, Clock())
    store.adopt_policy(POLICY_FP2, adopted_by=OWNER, reasoning="synthetic fp2 policy")
    return store


def test_policy_may_name_fp2():
    assert parse_policy(POLICY_FP2)["fingerprint_version"] == "fp2"


def test_human_decision_on_a_comparison_and_staleness(gov):
    from abc_pipeline.governance.engine import evaluate
    d = standard()
    cid = comparison_key(d, a_channel_native="Vert", b_channel_native="Vert", relationship="same_acquisition_repeated_report")
    ctx = EvidenceContext(d)
    rec = gov.append_decision(decision_fp(ctx, version="fp2", kind="comparison", key=cid, dimension=NUM, person=OWNER,
                                          action="reject"), context=ctx)
    st = gov.read_state()
    ev = evaluate(st.decisions.records, st.authorities.records, ctx)
    assert ev.effects[rec["entry_id"]].effective_status == "active"
    # the comparison row stays inconsistent: a human decision never rewrites L3
    assert next(c for c in compare.build(d)["comparisons"] if c["comparison_id"] == cid)["outcome"] == "inconsistent"
    x = deep(d)
    next(a for a in x["field_assertions"] if a["source_id"] == S_CSV and a["field_name"] == "reported.ppv.Vert"
         ).update(value_original="0.2600 in/s", value_normalized="0.2600")
    ev2 = evaluate(st.decisions.records, st.authorities.records, EvidenceContext(x))
    assert ev2.effects[rec["entry_id"]].effective_status == "stale"


def test_comparison_target_requires_fp2(gov):
    d = standard()
    cid = comparison_key(d, method_id="m2_reported_vs_waveform")
    ctx = EvidenceContext(d)
    body = decision_fp(ctx, version="fp2", kind="comparison", key=cid, dimension=NUM, person=OWNER)
    body["fingerprint_version"] = "fp1"
    with pytest.raises(GovernanceError, match="older than fp2"):
        gov.append_decision(body, context=ctx)
    with pytest.raises(GovernanceError, match="older than fp2"):
        gov.append_decision(body, context=ctx, allow_inert=True)           # the guard is not waivable


def test_pipeline_can_never_decide_a_comparison(gov):
    d = standard()
    cid = comparison_key(d, method_id="m2_reported_vs_waveform")
    ctx = EvidenceContext(d)
    with pytest.raises(GovernanceError):
        gov.append_decision(decision_fp(ctx, version="fp2", kind="comparison", key=cid, dimension=NUM,
                                        person="automated_pipeline"), context=ctx)


# ---------------- development schema ----------------
def test_frozen_definitions_unchanged_and_m4c_definition_reproducible():
    for sid, digest in FROZEN_HASHES.items():
        assert sh.recorded_hashes()[sid] == digest and sh.definition(sid).sha256 == digest
    assert freeze.render(definition_m4c()) == sh._file_for(M4C).read_bytes()
    assert sh.definition(M4C).is_development and SCHEMA_VERSION == "3"
    m4b, m4c = sh.definition(M4B), sh.definition(M4C)
    assert set(m4c.tables) == set(m4b.tables) | set(M4C_TABLE_NAMES)
    for name, t in m4b.tables.items():                           # 4.dev-m4b.1 tables unchanged in 4.dev-m4c.1
        assert m4c.tables[name].arrow_schema().equals(t.arrow_schema()) and m4c.tables[name].columns == t.columns


def test_m4b_definition_is_not_redefined():
    with pytest.raises(sh.SchemaDefinitionError, match="frozen"):
        freeze.write_definition(M4B, freeze.render(definition_m4c()), sh._file_for(M4B))


def test_production_refuses_the_m4c_development_schema(tmp_path):
    from schema_fixtures import write_snapshot, rows_for
    out = tmp_path / "out"
    sid, snap = write_snapshot(out, "3", {"events": rows_for(sh.definition("3").tables["events"], 1)})
    man = json.loads((snap / "manifest.json").read_text())
    man["schema_version"] = M4C
    (snap / "manifest.json").write_text(json.dumps(man))
    (out / "CURRENT.json").write_text(json.dumps({"snapshot_id": sid, "schema_version": M4C}))
    with pytest.raises(SnapshotIntegrityError, match="unsupported schema version"):
        validate_current(out)


def test_migration_from_schema_3_to_m4c_preserves_evidence_and_adds_empty_tables():
    d = standard()
    out, rep = migrate(d, "3", M4C)
    for name in sh.definition("3").tables:
        assert out[name] == [{c: r.get(c) for c in sh.definition(M4C).tables[name].column_names} for r in d[name]]
    assert set(M4C_TABLE_NAMES) <= set(rep.added_tables) and all(out[n] == [] for n in M4C_TABLE_NAMES)


@pytest.fixture
def env(tmp_path):
    store = new_store(tmp_path, Clock())
    dev = devstore.init_dev_database(tmp_path / "devdb", production_output_dir=tmp_path / "prod")
    return store, standard(), dev


def pub(dev, d, store, run, **kw):
    kw.setdefault("schema_id", M4C)             # these tests concern the M4C schema (the default is now M4D)
    return devstore.publish(dev, d, store.read_state(), run, production_output_dir=dev.parent / "prod", **kw)


def test_m4c_snapshot_publication_is_reproducible_and_preserves_evidence(env, tmp_path):
    store, d, dev = env
    frozen = deep(d)
    a = pub(dev, d, store, "r1")
    assert d == frozen
    assert pub(dev, d, store, "r2").changed is False
    assert pub(dev, {n: list(reversed(r)) for n, r in d.items()}, store, "r3").snapshot_id == a.snapshot_id
    dev2 = devstore.init_dev_database(tmp_path / "devdb2", production_output_dir=tmp_path / "prod")
    assert pub(dev2, d, store, "x").snapshot_id == a.snapshot_id
    info = devstore.inspect(dev)
    assert info["manifest"]["schema_version"] == M4C
    t, defn = info["tables"], sh.definition(M4C)
    built = compare.build(d)
    for n in M4C_TABLE_NAMES:
        assert sh.table_hash(defn, n, t[n]) == sh.table_hash(defn, n, built[n])
    for n in sh.definition("3").tables:                         # evidence stored unchanged
        assert sh.table_hash(sh.definition("3"), n, t[n]) == sh.table_hash(sh.definition("3"), n, d[n])


def test_caller_supplied_m4c_rows_are_ignored(env):
    store, d, dev = env
    a = pub(dev, d, store, "r1")
    forged = {**d, **compare.build(d)}
    forged["comparisons"] = [dict(forged["comparisons"][0], outcome="consistent")]
    assert pub(dev, forged, store, "r2").snapshot_id == a.snapshot_id


@pytest.mark.parametrize("victim,col,value", [("comparisons", "outcome", "consistent"),
                                              ("measurement_characteristics", "value_text", "9.999"),
                                              ("comparison_methods", "description", "edited")])
def test_tampered_m4c_tables_are_detected_even_with_consistent_hashes(env, victim, col, value):
    store, d, dev = env
    sid = pub(dev, d, store, "r1").snapshot_id
    base = devstore.snapshot_path(dev, sid)
    defn = sh.definition(M4C)
    rows = pq.read_table(base / f"{victim}.parquet").to_pylist()
    target = next(r for r in rows if r[col] != value)
    target[col] = value
    pq.write_table(sh.to_arrow(defn.tables[victim], rows), base / f"{victim}.parquet")
    man = json.loads((base / "manifest.json").read_text())
    man["table_hashes"][victim] = sh.table_hash(defn, victim, rows)          # a careful forger updates the hash
    (base / "manifest.json").write_text(json.dumps(man))
    with pytest.raises(devstore.DevStoreError):
        devstore.inspect(dev, sid)


def test_m4b_snapshots_remain_readable_alongside_m4c(env):
    store, d, dev = env
    old = pub(dev, d, store, "r1", schema_id=M4B)
    new = pub(dev, d, store, "r2")
    assert old.snapshot_id != new.snapshot_id
    i_old, i_new = devstore.inspect(dev, old.snapshot_id), devstore.inspect(dev, new.snapshot_id)
    assert i_old["manifest"]["schema_version"] == M4B and not set(M4C_TABLE_NAMES) & set(i_old["tables"])
    assert i_new["manifest"]["schema_version"] == M4C
    for n in sh.definition(M4B).tables:                              # common tables identical
        assert i_old["tables"][n] == i_new["tables"][n]
    p = devstore.rollback(dev, old.snapshot_id, reason="synthetic rollback to M4B snapshot")
    assert p["schema_version"] == M4B and devstore.read_pointer(dev)["snapshot_id"] == old.snapshot_id
    assert pub(dev, d, store, "r3", unpin=True).snapshot_id == new.snapshot_id


def test_fp2_decision_is_materialised_against_the_snapshot_evidence(env):
    store, d, dev = env
    store.adopt_policy(POLICY_FP2, adopted_by=OWNER, reasoning="synthetic fp2 policy")
    cid = comparison_key(d, method_id="m2_reported_vs_waveform")
    ctx = EvidenceContext(d)
    store.append_decision(decision_fp(ctx, version="fp2", kind="comparison", key=cid, dimension=NUM, person=OWNER),
                          context=ctx)
    pub(dev, d, store, "r1")
    t = devstore.inspect(dev)["tables"]
    assert [e["effective_status"] for e in t["decision_effects"]] == ["active"]
    x = deep(d)
    next(m for m in x["deployment_measurements"] if m["origin"] == "waveform_derived").update(value=0.2,
                                                                                              value_standardized=0.2)
    pub(dev, x, store, "r2")
    t2 = devstore.inspect(dev)["tables"]
    assert [e["effective_status"] for e in t2["decision_effects"]] == ["stale"]
    assert [s["human_status"] for s in t2["decision_dimension_states"]] == ["review_required"]
