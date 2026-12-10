"""Exclusive single-writer lock for the governance directories.

The lock file is created with ``O_CREAT | O_EXCL`` (atomic on local file systems). It is never broken automatically:
a stale lock (after a crash) must be released explicitly with :func:`force_unlock`, which preserves the old lock
content in the quarantine folder.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import socket
import time
import uuid
from pathlib import Path

from .. import __version__

LOCK_NAME = ".lock"
FORCE_CONFIRMATION = "NO_GOVERNANCE_WRITER_IS_ACTIVE"


class LockHeldError(RuntimeError):
    pass


class GovernanceLock:
    def __init__(self, governance_dir: Path, timeout: float = 0.0, poll: float = 0.05, purpose: str = "write"):
        self.path = Path(governance_dir) / LOCK_NAME
        self.timeout, self.poll, self.purpose = timeout, poll, purpose
        self.token = uuid.uuid4().hex
        self.held = False

    def acquire(self) -> "GovernanceLock":
        deadline = time.monotonic() + self.timeout
        info = json.dumps({"token": self.token, "pid": os.getpid(), "host": socket.gethostname(),
                           "tool": f"abc_pipeline {__version__}", "purpose": self.purpose,
                           "acquired_utc": dt.datetime.now(dt.timezone.utc).isoformat()})
        while True:
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except (FileExistsError, PermissionError) as exc:
                # On Windows, creating a file whose previous instance is still being deleted (the releasing writer
                # unlinked it while a handle was open) raises PermissionError (access denied) instead of
                # FileExistsError: it is contention, not a fault. Any other OS raises it only for a real permission
                # problem, which is re-raised.
                if isinstance(exc, PermissionError) and os.name != "nt":
                    raise
                if time.monotonic() >= deadline:
                    try:
                        holder = self.path.read_text(encoding="utf-8")
                    except OSError:
                        holder = "(unreadable)"
                    raise LockHeldError(
                        f"governance lock is held ({self.path}): {holder}. Another writer is active, or a previous "
                        "writer crashed. It is never broken automatically; if no writer is active use "
                        "governance.lock.force_unlock().") from None
                time.sleep(self.poll)
                continue
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(info)
                fh.flush()
                os.fsync(fh.fileno())
            self.held = True
            return self

    def release(self) -> None:
        if not self.held:
            return
        try:
            if json.loads(self.path.read_text(encoding="utf-8")).get("token") == self.token:
                self.path.unlink()
        except (OSError, ValueError):
            pass
        self.held = False

    def __enter__(self) -> "GovernanceLock":
        return self.acquire()

    def __exit__(self, *exc: object) -> None:
        self.release()


def force_unlock(governance_dir: Path, confirm: str, reason: str) -> Path:
    """Explicitly remove a stale lock. The old lock content is preserved in quarantine/ with the reason."""
    if confirm != FORCE_CONFIRMATION:
        raise PermissionError(f"pass confirm={FORCE_CONFIRMATION!r} to state that no writer is active")
    path = Path(governance_dir) / LOCK_NAME
    q = Path(governance_dir) / "quarantine"
    q.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    kept = q / f"{stamp}-stale-lock.json"
    content = path.read_text(encoding="utf-8") if path.exists() else ""
    kept.write_text(json.dumps({"lock_content": content, "reason": reason}), encoding="utf-8")
    path.unlink(missing_ok=True)
    return kept
