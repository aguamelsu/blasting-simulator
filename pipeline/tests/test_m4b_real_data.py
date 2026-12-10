"""PRIVATE, read-only M4B checks against the local production database (skipped without it).

* every production snapshot validates against its frozen historical definition, byte-exact files untouched;
* the current production snapshot builds a development snapshot in tmp_path with a SYNTHETIC governance state
  (no real authority record, no real decision); production CURRENT.json and pipeline/data are never written.
"""

from __future__ import annotations

import hashlib
import json

import pyarrow.parquet as pq
import pytest

from abc_pipeline import devstore, schema_history as sh
from abc_pipeline.config import DEFAULT_OUTPUT_DIR
from abc_pipeline.store import CURRENT_FILE, SNAPSHOT_DIR, current_pointer, validate_snapshot
from governance_fixtures import Clock, new_store

pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(not (DEFAULT_OUTPUT_DIR / CURRENT_FILE).is_file(),
                                 reason="no local production database (pipeline/data/CURRENT.json)")]


def _digest_tree(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def test_all_production_snapshots_validate_read_only():
    before = _digest_tree(DEFAULT_OUTPUT_DIR)
    snaps = [p for p in (DEFAULT_OUTPUT_DIR / SNAPSHOT_DIR).iterdir() if p.is_dir() and not p.name.startswith(".")]
    assert snaps
    for s in snaps:
        info = validate_snapshot(s, s.name, deep=True)
        assert info["schema_version"] in sh.PRODUCTION_IDS
    assert _digest_tree(DEFAULT_OUTPUT_DIR) == before


def test_production_current_builds_isolated_dev_snapshot(tmp_path):
    before = _digest_tree(DEFAULT_OUTPUT_DIR)
    pointer = current_pointer(DEFAULT_OUTPUT_DIR)
    base = DEFAULT_OUTPUT_DIR / SNAPSHOT_DIR / pointer["snapshot_id"]
    man = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
    if str(man["schema_version"]) != "3":
        pytest.skip("current production snapshot is not schema 3")
    data = {n: pq.read_table(base / f"{n}.parquet").to_pylist() for n in sh.definition("3").tables}
    store = new_store(tmp_path, Clock())                                   # synthetic governance only
    dev = devstore.init_dev_database(tmp_path / "dev")
    r1 = devstore.publish(dev, data, store.read_state(), "private-check")
    r2 = devstore.publish(dev, data, store.read_state(), "private-check-2")
    assert r1.changed and not r2.changed
    t = devstore.inspect(dev)["tables"]
    assert t["review_decisions"] == [] and len(t["governance_state"]) == 1
    for n in sh.definition("3").tables:                                    # evidence copied unchanged
        assert sh.table_hash(sh.definition("3"), n, t[n]) == man["table_hashes"][n]
    assert _digest_tree(DEFAULT_OUTPUT_DIR) == before
    assert current_pointer(DEFAULT_OUTPUT_DIR) == pointer
