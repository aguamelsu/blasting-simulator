"""Operational run log (logs/runs.jsonl).

Run records legitimately differ on every execution (timestamps, attempt
counts). They are kept apart from the scientific dataset so that dataset
idempotency is not affected by them.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import socket
import uuid
from pathlib import Path
from typing import Any

log = logging.getLogger("abc_pipeline.runlog")


def new_run_id(now: dt.datetime | None = None) -> str:
    now = now or dt.datetime.now(dt.timezone.utc)
    return now.strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]


def append_run(output_dir: Path, record: dict[str, Any]) -> None:
    log_dir = output_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    with open(log_dir / "runs.jsonl", "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")


def _holder(path: Path) -> tuple[int | None, str | None]:
    """(pid, host) recorded in a lock file (``pid=N`` legacy text or JSON); (None, None) when unreadable."""
    try:
        text = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None, None
    try:
        data = json.loads(text)
        return int(data["pid"]), data.get("host")
    except (ValueError, KeyError, TypeError):
        if text.startswith("pid="):
            try:
                return int(text[4:].split()[0]), None
            except (ValueError, IndexError):
                pass
    return None, None


def process_is_running(pid: int) -> bool:
    """True when a process with this id exists on this computer (conservative: unknown counts as running)."""
    if pid == os.getpid():
        return True
    if os.name == "nt":
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)           # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5 or kernel32.GetLastError() == 5   # access denied: it exists
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return code.value == 259                                  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class RunLock:
    """Exclusive lock so two runs cannot write the same database concurrently.

    The lock file records the holder (process id, host). A lock whose holder is a process of THIS computer that no
    longer exists is stale (a crashed or killed run): it is moved aside (atomically; one contender wins) and the lock is
    taken. A live holder, a holder on another computer or an unreadable lock is never broken automatically."""

    def __init__(self, output_dir: Path):
        self.path = Path(output_dir) / ".ingest.lock"

    def _create(self) -> int:
        return os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)

    def __enter__(self) -> "RunLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = self._create()
        except FileExistsError as exc:
            pid, host = _holder(self.path)
            if pid is not None and host in (None, socket.gethostname()) and not process_is_running(pid):
                aside = self.path.with_name(f".ingest.lock.stale-{uuid.uuid4().hex[:8]}")
                try:
                    os.replace(self.path, aside)             # atomic: only one contender takes the stale lock over
                except FileNotFoundError:
                    pass
                else:
                    log.warning("Took over the lock of a crashed run (pid %s is not running); old lock kept as %s",
                                pid, aside.name)
                try:
                    fd = self._create()
                except FileExistsError:
                    raise RuntimeError(f"Another ingestion run took the lock first ({self.path}).") from None
            else:
                state = "is running" if pid is not None and host in (None, socket.gethostname()) else "cannot be checked"
                raise RuntimeError(
                    f"Another ingestion run appears to be active (lock file {self.path}; holder pid={pid} on "
                    f"{host or 'this computer'}, which {state}). If no run is active (for example after a crash on "
                    "another computer), delete that file and retry."
                ) from exc
        with os.fdopen(fd, "w") as handle:
            handle.write(json.dumps({"pid": os.getpid(), "host": socket.gethostname()}))
        return self

    def __exit__(self, *exc: object) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass
