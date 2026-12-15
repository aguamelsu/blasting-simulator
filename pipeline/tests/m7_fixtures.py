"""Synthetic M7 fixtures: governed approval of analysis specifications and small published databases.

Nothing here describes a real person, approval, instrument, event or measurement."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from abc_pipeline import devstore
from abc_pipeline.eligibility import rules as R
from governance_fixtures import ENGINEER, OWNER, POLICY, Clock, new_store, with_engineer
from m6_fixtures import present
from test_m6_eligibility import direct_report, verify


def engineer_store(tmp_path: Path, name: str = "gov"):
    store = new_store(tmp_path, Clock(), name=name)
    with_engineer(store)
    return store


def approval_policy(*specs, by: str = ENGINEER, label: str = "synthetic-approved-1") -> str:
    text = POLICY.replace("synthetic-development-policy-1", label)
    for s in specs:
        text += (f'\n[[approved_analyses]]\nname = "{s.name}"\nspec_sha256 = "{s.sha256}"\n'
                 f'rules_sha256 = "{R.rules_sha256(s.rule_set)}"\napproved_by = "{by}"\n'
                 'approval_ref = "SYNTHETIC-APPROVAL-REF"\n')
    return text


def approve(store, *specs, by: str = ENGINEER, label: str = "synthetic-approved-1") -> None:
    store.adopt_policy(approval_policy(*specs, by=by, label=label), adopted_by=OWNER,
                       reasoning="synthetic approval for tests only")


def publish(tmp_path: Path, store, data: dict[str, Any], run: str = "syn", name: str = "db") -> Path:
    db = devstore.init_dev_database(tmp_path / name)
    devstore.publish(db, data, store.read_state(), run)
    return db


def qualified_database(tmp_path: Path, *specs, value: str = "0.200"):
    """(database, store, dataset builder, deployment) with one verified primary observation and approved specs."""
    store = engineer_store(tmp_path)
    b, dep = direct_report(value)
    present(b.d)
    verify(store, b.d, dep)
    if specs:
        approve(store, *specs)
    return publish(tmp_path, store, b.d), store, b, dep
