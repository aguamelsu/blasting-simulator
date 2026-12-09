import hashlib
import os
import unicodedata
from dataclasses import replace
from types import SimpleNamespace

import pytest

from abc_pipeline import discovery
from abc_pipeline.discovery import is_cloud_placeholder, scan_raw_root

from conftest import make_pdf_bytes, make_zip_bytes, write_file


def by_path(event):
    return {Path_: f for Path_, f in ((f.relative_path, f) for f in event.files)}


def test_event_id_is_folder_name_verbatim(cfg, raw):
    write_file(raw / "VX9-01-11" / "a.txt", "x")
    write_file(raw / "Evento histórico 2019 (ñ)" / "b.txt", "y")
    scan = scan_raw_root(cfg)
    assert {e.event_id for e in scan.events} == {"VX9-01-11", "Evento histórico 2019 (ñ)"}


def test_files_checksummed_and_relative_paths_posix_nfc(cfg, raw):
    write_file(raw / "EV1" / "sub dir" / "Reporte ñ.txt", "hello")
    scan = scan_raw_root(cfg)
    (f,) = scan.events[0].files
    assert f.status == "ok"
    assert f.sha256 == hashlib.sha256(b"hello").hexdigest()
    assert f.relative_path == "EV1/sub dir/Reporte ñ.txt"
    assert f.size_bytes == 5


def test_nfd_folder_name_becomes_nfc_event_id(cfg, raw):
    nfd = unicodedata.normalize("NFD", "Evento é")
    write_file(raw / nfd / "a.txt", "x")
    (event,) = scan_raw_root(cfg).events
    assert event.event_id == unicodedata.normalize("NFC", "Evento é")


def test_two_folders_with_same_normalised_id_are_not_merged(cfg, raw):
    write_file(raw / unicodedata.normalize("NFC", "Evento é") / "a.txt", "x")
    write_file(raw / unicodedata.normalize("NFD", "Evento é") / "b.txt", "y")
    (event,) = scan_raw_root(cfg).events
    assert event.status == "id_collision" and event.files == []


def test_hidden_temp_and_system_files_ignored(cfg, raw):
    write_file(raw / "EV" / "good.pdf", make_pdf_bytes())
    for name in ("~$lock.docx", ".hidden", "Thumbs.db", "desktop.ini", "x.tmp", "y.crdownload", "z.partial"):
        write_file(raw / "EV" / name, "junk")
    write_file(raw / ".hidden_dir" / "a.txt", "x")
    scan = scan_raw_root(cfg)
    assert [e.event_id for e in scan.events] == ["EV"]
    status = {f.relative_path: f.status for f in scan.events[0].files}
    assert status["EV/good.pdf"] == "ok"
    assert all(v == "ignored" for k, v in status.items() if k != "EV/good.pdf")


def test_loose_files_in_root_are_not_events(cfg, raw):
    write_file(raw / "notes.txt", "x")
    assert scan_raw_root(cfg).events == []


def test_ready_marker_not_required_by_default_but_recorded(cfg, raw):
    write_file(raw / "EV" / "a.txt", "x")
    write_file(raw / "EV" / "ready.TXT", "")
    (event,) = scan_raw_root(cfg).events
    assert event.ready_marker_present and event.status == "scanned"
    assert {f.code for f in event.files if f.status == "ignored"} == {"READY_MARKER"}


def test_ready_marker_required(cfg, raw):
    cfg = replace(cfg, require_ready_marker=True)
    write_file(raw / "NotReady" / "a.txt", "x")
    write_file(raw / "Ready" / "a.txt", "x")
    write_file(raw / "Ready" / "READY.txt", "")
    events = {e.event_id: e for e in scan_raw_root(cfg).events}
    assert events["NotReady"].status == "awaiting_ready" and events["NotReady"].files == []
    assert events["Ready"].status == "scanned" and len(events["Ready"].files) == 2


def test_zero_byte_file_deferred(cfg, raw):
    write_file(raw / "EV" / "empty.csv", b"")
    (f,) = scan_raw_root(cfg).events[0].files
    assert (f.status, f.code) == ("deferred", "ZERO_BYTE_FILE")


def test_recently_modified_file_deferred_until_settled(cfg, raw):
    write_file(raw / "EV" / "a.csv", "x", age_seconds=0)
    cfg = replace(cfg, settle_seconds=30)
    (f,) = scan_raw_root(cfg).events[0].files
    assert (f.status, f.code) == ("deferred", "RECENTLY_MODIFIED")
    # Later (simulated clock) the same file is accepted.
    (f,) = scan_raw_root(cfg, now=os.stat(raw / "EV" / "a.csv").st_mtime + 60).events[0].files
    assert f.status == "ok"


def test_truncated_pdf_and_corrupt_zip_deferred(cfg, raw):
    write_file(raw / "EV" / "cut.pdf", make_pdf_bytes()[:-30])
    write_file(raw / "EV" / "noheader.pdf", b"not a pdf at all")
    write_file(raw / "EV" / "cut.xlsx", make_zip_bytes()[:40])
    write_file(raw / "EV" / "ok.docx", make_zip_bytes())
    codes = {f.relative_path: (f.status, f.code) for f in scan_raw_root(cfg).events[0].files}
    assert codes["EV/cut.pdf"] == ("deferred", "PDF_MISSING_EOF")
    assert codes["EV/noheader.pdf"] == ("deferred", "PDF_BAD_HEADER")
    assert codes["EV/cut.xlsx"] == ("deferred", "ZIP_CONTAINER_INVALID")
    assert codes["EV/ok.docx"] == ("ok", None)


def test_cloud_placeholder_attribute_detected_and_not_read(cfg, raw, monkeypatch):
    write_file(raw / "EV" / "a.pdf", make_pdf_bytes())
    assert is_cloud_placeholder(SimpleNamespace(st_file_attributes=0x400000))
    assert is_cloud_placeholder(SimpleNamespace(st_file_attributes=0x1000))
    assert not is_cloud_placeholder(SimpleNamespace(st_file_attributes=0x20))

    real_stat = os.stat

    def fake_stat(path, *a, **k):
        st = real_stat(path, *a, **k)
        data = {n: getattr(st, n) for n in dir(st) if n.startswith("st_")}
        data["st_file_attributes"] = 0x400000
        return SimpleNamespace(**data)

    def explode(*a, **k):
        raise AssertionError("placeholder must not be hashed/read")

    monkeypatch.setattr(discovery.os, "stat", fake_stat)
    monkeypatch.setattr(discovery, "sha256_file", explode)
    (f,) = scan_raw_root(cfg).events[0].files
    assert (f.status, f.code) == ("deferred", "CLOUD_PLACEHOLDER")


def test_file_changing_while_hashing_is_deferred(cfg, raw, monkeypatch):
    p = write_file(raw / "EV" / "growing.csv", "abc")
    real = discovery.sha256_file

    def hash_then_grow(path):
        digest = real(path)
        with open(path, "ab") as h:
            h.write(b"more data arrives")
        return digest

    monkeypatch.setattr(discovery, "sha256_file", hash_then_grow)
    (f,) = scan_raw_root(cfg).events[0].files
    assert (f.status, f.code) == ("deferred", "CHANGED_DURING_READ")


def test_unreadable_file_deferred_not_fatal(cfg, raw, monkeypatch):
    write_file(raw / "EV" / "locked.csv", "abc")
    write_file(raw / "EV" / "fine.csv", "def")

    def locked(path):
        if path.name == "locked.csv":
            raise PermissionError("locked by sync client")
        return "0" * 64

    monkeypatch.setattr(discovery, "sha256_file", locked)
    st = {f.relative_path: f.code for f in scan_raw_root(cfg).events[0].files if f.status == "deferred"}
    assert st == {"EV/locked.csv": "READ_ERROR"}


def test_scan_never_modifies_raw_tree(cfg, raw):
    from conftest import tree_state
    write_file(raw / "EV" / "a.pdf", make_pdf_bytes())
    write_file(raw / "EV" / "b.docx", make_zip_bytes())
    before = tree_state(raw)
    scan_raw_root(cfg)
    assert tree_state(raw) == before
