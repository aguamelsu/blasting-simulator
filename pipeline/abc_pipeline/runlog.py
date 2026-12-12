"""Operational run log (logs/runs.jsonl).

Run records legitimately differ on every execution (timestamps, attempt
counts). They are kept apart from the scientific dataset so that dataset
idempotency is not affected by them.
"""

from __future__ import annotations

import ctypes
import datetime as dt
import json
import logging
import os
import socket
import uuid
from pathlib import Path
from typing import Any, Callable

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


def _windows_process_state(pid: int, kernel32: Any, last_error: Callable[[], int]) -> str:
    handle = kernel32.OpenProcess(0x1000, False, pid)                # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        # 87 ERROR_INVALID_PARAMETER: there is no such process. 5 ERROR_ACCESS_DENIED: it exists. Else: nothing known.
        return {87: "absent", 5: "running"}.get(last_error(), "unknown")
    try:
        code = ctypes.c_ulong()
        if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
            return "unknown"
        return "running" if code.value == 259 else "absent"          # 259 STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


def process_state(pid: int) -> str:
    """``running``, ``absent`` (confirmed not to exist on this computer) or ``unknown`` (never treated as absent)."""
    if not 0 < pid <= 0xFFFFFFFF:
        return "unknown"
    if pid == os.getpid():
        return "running"
    if os.name == "nt":
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        return _windows_process_state(pid, kernel32, ctypes.get_last_error)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return "absent"
    except PermissionError:
        return "running"
    except (OSError, OverflowError):
        return "unknown"
    return "running"


_GUARD_OFFSET = 1 << 30      # the locked byte lies far past the (empty) content, so reading the file is not blocked


def _lock_guard(path: Path) -> int | None:
    """Take an exclusive operating-system lock on ``path``; None when another holder has it. The system releases it
    when the holding process ends, however it ends."""
    fd = os.open(path, os.O_RDWR | os.O_CREAT)
    try:
        os.lseek(fd, _GUARD_OFFSET, os.SEEK_SET)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return fd


def _unlock_guard(fd: int) -> None:
    try:
        if os.name == "nt":
            import msvcrt
            os.lseek(fd, _GUARD_OFFSET, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    finally:
        os.close(fd)


class RunLock:
    """Exclusive lock so two runs cannot write the same database concurrently.

    Two files. ``.ingest.lock.guard`` carries an operating-system lock held for the whole run: it is what excludes a
    second run on this computer, so a holder record is only ever examined, replaced or removed by one process at a time.
    It stays on disk (deleting it would reopen the race). ``.ingest.lock`` is the holder record (process id, host,
    ownership token). A record left by a process of THIS computer that is confirmed not to exist is stale (a crashed or
    killed run): it is moved aside and the lock is taken. A live or unclassifiable holder, a holder on another computer
    or an unreadable record is never broken automatically. This is not distributed locking."""

    def __init__(self, output_dir: Path):
        self.path = Path(output_dir) / ".ingest.lock"
        self.guard_path = Path(output_dir) / ".ingest.lock.guard"
        self._guard: int | None = None
        self._token: str | None = None

    def _create(self) -> int:
        return os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)

    def __enter__(self) -> "RunLock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        guard = _lock_guard(self.guard_path)
        if guard is None:
            raise RuntimeError(f"Another ingestion run appears to be active (a running process holds {self.guard_path}). "
                               "Nothing was changed.")
        try:
            self._write_record()
        except BaseException:
            _unlock_guard(guard)
            raise
        self._guard = guard
        return self

    def _write_record(self) -> None:
        try:
            fd = self._create()
        except FileExistsError as exc:
            pid, host = _holder(self.path)
            local = pid is not None and host in (None, socket.gethostname())
            state = process_state(pid) if local else "unknown"
            if state != "absent":
                raise RuntimeError(
                    f"Another ingestion run appears to be active (lock file {self.path}; holder pid={pid} on "
                    f"{host or 'this computer'}, which {'is running' if state == 'running' else 'cannot be checked'}). "
                    "If no run is active (for example after a crash on another computer), delete that file and retry."
                ) from exc
            aside = self.path.with_name(f".ingest.lock.stale-{uuid.uuid4().hex[:8]}")
            try:
                os.replace(self.path, aside)
            except FileNotFoundError:
                pass
            else:
                log.warning("Took over the lock of a crashed run (pid %s is not running); old lock kept as %s",
                            pid, aside.name)
            fd = self._create()
        token = uuid.uuid4().hex
        try:
            with os.fdopen(fd, "w") as handle:
                handle.write(json.dumps({"pid": os.getpid(), "host": socket.gethostname(), "token": token}))
        except BaseException:
            self.path.unlink(missing_ok=True)
            raise
        self._token = token

    def __exit__(self, *exc: object) -> None:
        try:
            try:
                owner = json.loads(self.path.read_text(encoding="utf-8")).get("token")
            except FileNotFoundError:
                return
            except (OSError, ValueError, AttributeError):
                owner = None
            if owner == self._token:
                self.path.unlink(missing_ok=True)
            else:
                log.warning("The lock record %s no longer belongs to this run; left in place", self.path)
        finally:
            if self._guard is not None:
                _unlock_guard(self._guard)
                self._guard = None
