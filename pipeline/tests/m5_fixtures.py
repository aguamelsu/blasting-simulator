"""Shared synthetic fixtures for the M5 ingestion tests (invented documents only; nothing real).

``Env`` bundles an isolated raw directory, a development database directory and an isolated SYNTHETIC governance store;
``Env.ingest`` runs the real operational pipeline (``devingest.run``) end to end."""

from __future__ import annotations

import dataclasses
import shutil
from pathlib import Path

from abc_pipeline import devingest, devstore, syncplan
from abc_pipeline.config import Config
from conftest import make_pdf_bytes, write_file
from governance_fixtures import Clock, new_store
from synthetic import Recording

NOMIS_HEAD = ["Nomis Seismographs", "Evento # 12", "Event Date And Time: 05-mar.-2027 02:41:25 p. m. (15 seconds)",
              "Serial Number: 99001", "Samples Per Second: 2048"]


def nomis_pdf(ppv: str = "0.011 in/s 0.022 in/s 0.033 in/s", header: str = "Radial Transverse Vertical Air Overpressure",
              extra: tuple[str, ...] = (), event_no: int = 12) -> bytes:
    head = [l.replace("Evento # 12", f"Evento # {event_no}") for l in NOMIS_HEAD]
    return make_pdf_bytes(pages=[head + [header, f"Peak Particle Velocity: {ppv} 101.1 dB(L) / 0.000555 psi", *extra]])


class Env:
    def __init__(self, tmp_path: Path, raw: Path, gov=None):
        self.tmp, self.raw = tmp_path, raw
        self.gov = gov or new_store(tmp_path, Clock())
        base = Config(raw_dir=raw, output_dir=tmp_path / "out", settle_seconds=0.0)
        self.cfg = dataclasses.replace(base, dev_dir=tmp_path / "dev", decisions_dir=self.gov.decisions_dir,
                                       governance_dir=self.gov.governance_dir)
        self.dev = self.cfg.dev_dir

    def put(self, rel: str, data: bytes | str) -> Path:
        return write_file(self.raw / rel, data)

    def remove(self, rel: str) -> None:
        (self.raw / rel).unlink()

    def move(self, src: str, dst: str) -> None:
        (self.raw / dst).parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(self.raw / src), str(self.raw / dst))

    def ingest(self, *, dry_run=False, reprocess=syncplan.Selection()) -> devingest.IngestReport:
        return devingest.run(self.cfg, dev_dir=self.dev, dry_run=dry_run, selection=reprocess,
                             governance_store=self.gov)

    def state(self) -> dict:
        """All tables of the current development snapshot (verified)."""
        return devstore.inspect(self.dev)["tables"]

    def pointer(self) -> dict:
        return devstore.read_pointer(self.dev)


def standard_event(env: Env, event: str = "EV1") -> Recording:
    """An Instantel report + full-header export + stripped copy of one recording."""
    rec = Recording()
    env.put(f"{event}/report.pdf", rec.pdf())
    env.put(f"{event}/full.csv", rec.csv_full())
    env.put(f"{event}/copy/stripped.csv", rec.csv_stripped())
    return rec


def legacy_nomis(path, classified):
    """The behaviour of nomis_pdf-1 (the M3 defect), reproduced from the current extractor's output: the values that
    carry a unit are assigned to the leading channel names in order, and the scheme shrinks to that many names."""
    from abc_pipeline.extractors import nomis_pdf
    ex = nomis_pdf.extract(path, classified.pages)
    ex.extractor = "nomis_pdf-1"
    names = ex.acquisition["component_scheme"].split("|")
    ppv = [m for m in ex.measurements if m.metric == "ppv"]
    for m, channel in zip(ppv, names):
        m.channel_native = channel
    ex.acquisition["component_scheme"] = "|".join(names[:len(ppv)])
    ex.assertions = [a for a in ex.assertions if not a.field_name.startswith("not_available.ppv.")]
    return ex, None
