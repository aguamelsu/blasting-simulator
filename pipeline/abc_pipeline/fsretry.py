"""Bounded retry of atomic file publication (``os.replace``) after transient Windows file-sharing failures (D08).

Background. During M4B verification ``os.replace`` intermittently failed with ``WinError 32`` (the process cannot access
the file because it is being used by another process) while a content-addressed waveform was moved into place. The
holder of the file was never identified, so nothing here names a cause: the policy only absorbs the failure class.

Policy
* Only errors classified as transient are retried: ``WinError 32`` (sharing violation) and ``WinError 33`` (lock
  violation), and ``EBUSY`` / ``ETXTBSY`` on other systems. Every other error (missing file, ``WinError 5`` access denied,
  disk full, ...) is raised at once, unchanged.
* The retry is bounded twice: by a number of attempts and by a total time budget. There is no unbounded wait.
* When the bounds are exhausted a :class:`PublicationError` is raised. It carries every attempt (operation, paths, error
  class, ``winerror`` / ``errno``, message, elapsed seconds) and is chained (``__cause__``) to the last original
  exception, so no original information is lost. Persistent failures are also appended to
  ``<diagnostics_dir>/publication_failures.jsonl`` when a diagnostics directory is given.
* ``os.replace`` is atomic: a failed attempt leaves the destination exactly as it was. Retrying therefore cannot
  produce a partial file; callers publish a pointer (``CURRENT.json``) only after the replace they depend on returned.
* Nothing here disables, bypasses or configures antivirus / endpoint protection.
"""

from __future__ import annotations

import datetime as dt
import errno
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

TRANSIENT_WINERRORS = frozenset({32, 33})
TRANSIENT_ERRNOS = frozenset({errno.EBUSY, getattr(errno, "ETXTBSY", errno.EBUSY)})
DIAGNOSTICS_FILE = "publication_failures.jsonl"


@dataclass(frozen=True)
class RetryPolicy:
    attempts: int = 6              # total tries (first try included)
    base_delay_s: float = 0.05     # delay before the second try; doubles each time
    max_delay_s: float = 1.0
    budget_s: float = 5.0          # total time after which no further retry is started

    def delay(self, attempt: int) -> float:
        return min(self.max_delay_s, self.base_delay_s * (2 ** (attempt - 1)))


DEFAULT_POLICY = RetryPolicy()


class PublicationError(OSError):
    """A transient file-sharing failure persisted after the bounded retries. ``attempts`` lists every try."""

    def __init__(self, operation: str, source: Path, destination: Path, attempts: list[dict[str, Any]]):
        self.operation, self.source, self.destination, self.attempts = operation, Path(source), Path(destination), attempts
        last = attempts[-1]
        super().__init__(
            f"{operation}: could not move {Path(source).name} into place at {destination} after {len(attempts)} "
            f"attempt(s) in {last['elapsed_s']:.2f} s; last error: {last['error_class']} "
            f"(winerror={last['winerror']}, errno={last['errno']}): {last['message']}. The destination was not "
            "changed. Another process (for example a file indexer, synchronisation client or scanner) may be holding "
            "the file; retry the operation later. No snapshot pointer was advanced.")


class Counters:
    """Process-wide tallies reported by an ingestion run (operational, never scientific data)."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.operations_retried = 0
        self.retries = 0
        self.exhausted = 0

    def snapshot(self) -> dict[str, int]:
        return {"operations_retried": self.operations_retried, "retries": self.retries, "exhausted": self.exhausted}


COUNTERS = Counters()


def is_transient(exc: BaseException) -> bool:
    """True only for the classified transient file-sharing failures."""
    if not isinstance(exc, OSError):
        return False
    winerror = getattr(exc, "winerror", None)
    if winerror is not None:
        return winerror in TRANSIENT_WINERRORS
    return exc.errno in TRANSIENT_ERRNOS


def _record(exc: OSError, attempt: int, started: float, now: Callable[[], float]) -> dict[str, Any]:
    return {"attempt": attempt, "error_class": type(exc).__name__, "winerror": getattr(exc, "winerror", None),
            "errno": exc.errno, "message": str(exc), "elapsed_s": round(now() - started, 4)}


def _write_diagnostics(diagnostics_dir: Path | None, err: PublicationError) -> None:
    if diagnostics_dir is None:
        return
    try:
        Path(diagnostics_dir).mkdir(parents=True, exist_ok=True)
        entry = {"utc": dt.datetime.now(dt.timezone.utc).isoformat(), "operation": err.operation,
                 "source": str(err.source), "destination": str(err.destination), "attempts": err.attempts}
        with open(Path(diagnostics_dir) / DIAGNOSTICS_FILE, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass  # diagnostics are best effort; the PublicationError itself carries the same information


def replace_with_retry(src: os.PathLike | str, dst: os.PathLike | str, *, operation: str = "publish",
                       policy: RetryPolicy = DEFAULT_POLICY, diagnostics_dir: Path | None = None,
                       replace: Callable[[Any, Any], None] | None = None,
                       sleep: Callable[[float], None] | None = None,
                       clock: Callable[[], float] | None = None) -> None:
    """``os.replace(src, dst)`` with the bounded retry policy above. ``replace``/``sleep``/``clock`` are injectable."""
    sleep, clock = sleep or time.sleep, clock or time.monotonic
    started = clock()
    replace = replace or os.replace                      # resolved at call time (a patched os.replace is honoured)
    attempts: list[dict[str, Any]] = []
    for attempt in range(1, policy.attempts + 1):
        try:
            replace(src, dst)
            if attempts:
                COUNTERS.operations_retried += 1
                COUNTERS.retries += len(attempts)
            return
        except OSError as exc:
            if not is_transient(exc):
                raise                                     # not a classified transient failure: unchanged
            attempts.append(_record(exc, attempt, started, clock))
            last = exc
            if attempt >= policy.attempts or (clock() - started) + policy.delay(attempt) > policy.budget_s:
                break
            sleep(policy.delay(attempt))
    COUNTERS.exhausted += 1
    COUNTERS.retries += len(attempts)
    err = PublicationError(operation, Path(src), Path(dst), attempts)
    _write_diagnostics(diagnostics_dir, err)
    raise err from last
