"""PRIVATE real-data acceptance for Milestone 3 (skipped, with an explicit reason, without the raw data or the private
fixture; see ``private_fixture.py``).

Expected values live in the git-ignored ``tests/private/real_expectations.json`` (facts printed in the source documents
or byte-level properties of the original workbook); production code and the repository contain none of them. Every
assertion that existed before the values were moved is retained. Writes only to tmp_path.
"""

import hashlib
import zipfile

import pytest

from abc_pipeline import store
from abc_pipeline.config import DEFAULT_RAW_DIR, Config
from abc_pipeline.ingest import run_ingest
from abc_pipeline.query import connect
from abc_pipeline.schemas import validate_dataset

from conftest import tree_state
from private_fixture import EXPECT, requires_private_real_data

pytestmark = [pytest.mark.integration, requires_private_real_data]
EVENT = DEFAULT_RAW_DIR / EXPECT["event_id"] if EXPECT else DEFAULT_RAW_DIR / "_missing_"


@pytest.fixture(scope="module")
def ingested(tmp_path_factory):
    out = tmp_path_factory.mktemp("m3real") / "out"
    cfg = Config(raw_dir=DEFAULT_RAW_DIR, output_dir=out, settle_seconds=0)
    before = tree_state(DEFAULT_RAW_DIR)
    first = run_ingest(cfg)
    second = run_ingest(cfg)
    return cfg, first, second, before


def test_all_six_documents_are_parsed_and_originals_unchanged(ingested):
    cfg, first, second, before = ingested
    data = store.load_current(cfg.output_dir)
    assert validate_dataset(data) == []
    assert tree_state(DEFAULT_RAW_DIR) == before
    assert not second.changed and second.snapshot_id == first.snapshot_id
    types = {s["doc_type"] for s in data["source_registry"]}
    assert {"nomis_event_report_pdf", "blast_report_pdf", "spreadsheet_xlsx", "word_docx",
            "instantel_event_report_pdf", "instantel_csv_stripped"} <= types
    assert all(s["parse_status"] == "parsed" for s in data["source_registry"])
    assert not [f for f in data["ingestion_failures"] if f["status"] == "open"]


def test_second_worksheet_images_are_preserved_byte_for_byte(ingested):
    cfg, *_ = ingested
    data = store.load_current(cfg.output_dir)
    xlsx = next(EVENT.glob("*.xlsx"))
    with zipfile.ZipFile(xlsx) as z:
        original = {p: z.read(p) for p in ("xl/media/image6.png", "xl/media/image7.png")}
    assets = {a["asset_id"]: a for a in data["engineering_assets"]}
    templates = [o for o in data["engineering_asset_occurrences"]
                 if o["worksheet_index"] == 2 and o["classification"] == "engineering_template"]
    assert {o["package_part"] for o in templates} == set(original)
    for o in templates:
        a = assets[o["asset_id"]]
        assert a["asset_id"] == hashlib.sha256(original[o["package_part"]]).hexdigest()
        assert (cfg.output_dir / a["storage_path"]).read_bytes() == original[o["package_part"]]
        assert o["documentation_stage"] is None and o["template_revision_label"] is None
    con = connect(cfg.output_dir)
    assert con.execute("select count(*) from engineering_templates").fetchone()[0] == EXPECT["n_engineering_templates_second_worksheet"]


def test_logo_shared_between_worksheets_is_one_asset_unclassified(ingested):
    cfg, *_ = ingested
    data = store.load_current(cfg.output_dir)
    shared = [a for a in data["engineering_assets"]
              if sum(o["asset_id"] == a["asset_id"] for o in data["engineering_asset_occurrences"]) == 2
              and a["size_bytes"] == EXPECT["shared_logo_size_bytes"]]
    assert len(shared) == 1
    occ = [o for o in data["engineering_asset_occurrences"] if o["asset_id"] == shared[0]["asset_id"]]
    assert {o["worksheet_index"] for o in occ} == {1, 2} and all(o["classification"] == "unclassified" for o in occ)


def test_event_curation_flags_and_provisional_nomis_association(ingested):
    cfg, *_ = ingested
    data = store.load_current(cfg.output_dir)
    ev = data["events"][0]
    assert str(ev["event_date"]) == EXPECT["event_date"]                    # independently corroborated calendar date
    # two distinct instruments give the candidate time, but the Instantel file-name stamp differs: provisional
    assert ev["detonation_time_local"] is None and ev["detonation_time_status"] == "provisional_disputed"
    assert EXPECT["candidate_time"] in ev["detonation_time_basis"] and EXPECT["dissenting_time"] in ev["detonation_time_basis"]
    assert "NOT counted as independent" in ev["detonation_time_basis"]       # report/workbook transcriptions
    assert ev["event_time_zone"] is None and ev["event_time_utc"] is None   # no time zone is documented
    codes = {f["code"] for f in data["review_flags"] if f["status"] == "open"}
    assert {"INSTRUMENT_TIMESTAMP_CONFLICT", "REPORT_COMPONENT_LABEL_MISMATCH", "ENGINEERING_MIC_FREQUENCY_DISCREPANCY",
            "REPORTED_DISTANCE_UNVERIFIED", "INSTRUMENT_DISTANCE_UNVERIFIED",
            "GEOGRAPHIC_INFO_MISSING_OR_PLACEHOLDER"} <= codes
    nomis = next(s for s in data["source_registry"] if s["doc_type"] == "nomis_event_report_pdf")
    assoc = next(a for a in data["source_event_associations"] if a["source_id"] == nomis["source_id"])
    assert assoc["corroboration_status"] == "uncorroborated"                # provisional: no location/serial link
    assert {g["vertex_seq"] for g in data["event_geometry"]} == {1, 2, 3, 4}


def test_instrument_measurements_are_not_overwritten_by_report_values(ingested):
    cfg, *_ = ingested
    data = store.load_current(cfg.output_dir)
    long_ppv = [m for m in data["deployment_measurements"]
                if m["deployment_id"].endswith("instantel:" + EXPECT["instantel_serial"])
                and m["channel_native"] == "Long" and m["metric"] == "ppv" and m["origin"] == "instrument_reported"]
    # the instrument value differs from the figure transcribed in the workbook and is never replaced by it
    assert long_ppv and long_ppv[0]["value"] == pytest.approx(EXPECT["ppv_waveform_derived"]["Long"])
    assert str(long_ppv[0]["value"]) != EXPECT["transcribed_long_ppv_text"]
    native = {m["channel_native"] for m in data["deployment_measurements"]
              if m["deployment_id"].endswith("nomis:" + EXPECT["nomis_serial"])}
    assert {"Radial", "Transverse", "Vertical", "Air Overpressure"} <= native
