"""Operational run log (logs/runs.jsonl).

Run records legitimately differ on every execution (timestamps, attempt
counts). They are kept apart from the scientific dataset so that dataset
idempotency is not affected by them.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import uuid
from pathlib import Path
from typing import Any


def new_run_id(now: dt.datetime | None = None) -> str:
    now = now or dt.datetime.now(dt.timezone.utc)
    return now.strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]


def append_run(output_dir: Path, record: dict[str, Any]) -> None:
    log_dir = output_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    with open(log_dir / "runs.jsonl", "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")


class RunLock:
    """Exclusive lock so two manual runs cannot publish concurrently."""

    def __init__(self, output_dir: Path):
        self.path = output_dir / ".ingest.lock"

    def __enter__(self) -> "RunLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError as exc:
            raise RuntimeError(
                f"Another ingestion run appears to be active (lock file {self.path}). "
                "If no run is active (e.g. after a crash), delete that file and retry."
            ) from exc
        with os.fdopen(fd, "w") as handle:
            handle.write(f"pid={os.getpid()}\n")
        return self

    def __exit__(self, *exc: object) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass
