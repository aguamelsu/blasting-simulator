"""M7 R3 - a backup verifies the scientific definitions it depends on and every part it records. Synthetic only."""

from __future__ import annotations

import json

import pytest

from abc_pipeline import dbbackup, devstore
from m6_fixtures import present
from m7_fixtures import engineer_store, qualified_database
from test_m6_eligibility import direct_report, verify

MANIFEST = dbbackup.MANIFEST


@pytest.fixture
def made(tmp_path):
    """A backup of a published database, an empty directory and one file."""
    db, _store, _b, _dep = qualified_database(tmp_path)
    (tmp_path / "empty").mkdir()
    (tmp_path / "settings.toml").write_text("x = 1\n", encoding="utf-8")
    backup = dbbackup.create({"database": db, "empty": tmp_path / "empty", "settings": tmp_path / "settings.toml"},
                             tmp_path / "backup")
    assert dbbackup.verify(backup) == []
    return backup


def edit(backup, change):
    data = json.loads((backup / MANIFEST).read_text(encoding="utf-8"))
    change(data)
    (backup / MANIFEST).write_text(json.dumps(data), encoding="utf-8")


def refused(backup, tmp_path, word):
    problems = dbbackup.verify(backup)
    assert any(word in p for p in problems), problems
    with pytest.raises(dbbackup.BackupError):
        dbbackup.restore(backup, tmp_path / "restored")
    assert not (tmp_path / "restored").exists()


# --------------------------------------------------------------------------- #
# M7-05: scientific definitions
# --------------------------------------------------------------------------- #
def test_an_altered_rule_hash_is_reported(tmp_path, made):
    edit(made, lambda m: m["rule_sets"].update(er3="0" * 64))
    refused(made, tmp_path, "rule set er3")


def test_an_unknown_rule_version_is_reported(tmp_path, made):
    edit(made, lambda m: m["rule_sets"].update(er99="0" * 64))
    refused(made, tmp_path, "rule set er99")


def test_an_altered_schema_hash_is_reported(tmp_path, made):
    edit(made, lambda m: m["schema_definitions"].update({"4.dev-m6.2": "0" * 64}))
    refused(made, tmp_path, "schema 4.dev-m6.2")


def test_a_backup_made_before_a_definition_existed_still_verifies_and_restores(tmp_path):
    """A database written under 4.dev-m7.1 / er3, backed up by code that did not know the later definitions."""
    store = engineer_store(tmp_path)
    b, dep = direct_report()
    present(b.d)
    verify(store, b.d, dep)
    db = devstore.init_dev_database(tmp_path / "old_db")
    devstore.publish(db, b.d, store.read_state(), "syn", schema_id="4.dev-m7.1")
    old = dbbackup.create({"database": db}, tmp_path / "old_backup")
    edit(old, lambda m: (m["rule_sets"].pop("er4"), m["schema_definitions"].pop("4.dev-m7.2"),
                         m["schema_definitions"].pop("5")))
    assert dbbackup.verify(old) == []
    restored = dbbackup.restore(old, tmp_path / "restored_old")["database"]
    assert devstore.inspect(restored)["manifest"]["schema_version"] == "4.dev-m7.1"


def test_a_restore_destination_inside_the_backup_is_refused(tmp_path, made):
    with pytest.raises(dbbackup.BackupError, match="separate"):
        dbbackup.restore(made, made / "database" / "again")

@pytest.mark.parametrize("field", ["rule_sets", "schema_definitions"])
def test_a_definition_the_stored_snapshots_need_cannot_be_left_out(tmp_path, made, field):
    edit(made, lambda m: m.update({field: {}}))
    refused(made, tmp_path, "snapshot")


def test_a_snapshot_evaluated_under_a_definition_this_code_does_not_hold_is_reported(tmp_path, made, monkeypatch):
    from abc_pipeline.eligibility import rules as R
    real = R.rules_sha256
    monkeypatch.setattr(R, "rules_sha256", lambda rule_set: "0" * 64 if rule_set != "er1" else real(rule_set))
    refused(made, tmp_path, "rule set")


# --------------------------------------------------------------------------- #
# M7-06: every recorded part
# --------------------------------------------------------------------------- #
def test_an_empty_directory_is_preserved_and_restored(tmp_path, made):
    out = dbbackup.restore(made, tmp_path / "restored")
    assert out["empty"].is_dir() and not any(out["empty"].iterdir())
    assert out["settings"].read_text(encoding="utf-8") == "x = 1\n"


def test_a_missing_empty_directory_is_reported(tmp_path, made):
    (made / "empty").rmdir()
    refused(made, tmp_path, "empty")


def test_a_missing_part_with_content_is_reported(tmp_path, made):
    (made / "settings" / "settings.toml").unlink()
    (made / "settings").rmdir()
    refused(made, tmp_path, "settings")


@pytest.mark.parametrize("change, word", [
    (lambda m: m["parts"].update(database="file"), "database"),
    (lambda m: m["parts"].update(empty="file"), "empty"),
    (lambda m: m["parts"].update(empty="symlink"), "empty"),
    (lambda m: m["parts"].update(empty=None), "empty"),
    (lambda m: m.update(parts=["database"]), "parts"),
    (lambda m: m.update(parts={}), "parts"),
    (lambda m: m.update(files=[]), "files"),
    (lambda m: m["files"].update({"../escape": "0" * 64}), "escape"),
    (lambda m: m["files"].update({"other/x": "0" * 64}), "other"),
    (lambda m: m.update(format=99), "format"),
], ids=["file-for-directory", "empty-as-file", "unknown-type", "null-type", "parts-list", "no-parts", "files-list",
        "traversal", "undeclared-part", "format"])
def test_a_wrong_or_malformed_part_definition_is_reported(tmp_path, made, change, word):
    edit(made, change)
    refused(made, tmp_path, word)


@pytest.mark.parametrize("extra", ["stray.txt", "stray_dir"])
def test_content_outside_the_declared_parts_is_reported(tmp_path, made, extra):
    if extra.endswith("txt"):
        (made / extra).write_text("x", encoding="utf-8")
    else:
        (made / extra).mkdir()
    refused(made, tmp_path, "stray")
