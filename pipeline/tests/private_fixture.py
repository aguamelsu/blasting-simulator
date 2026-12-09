"""Private real-data expectations (kept out of the repository).

Two kinds of tests exist:

* SYNTHETIC tests (everything except ``test_m3_real_data.py`` and ``test_real_data_integration.py``) build their own
  files in a temporary directory with invented values; they run anywhere.
* PRIVATE real-data integration tests need (a) the real event folder in ``pipeline/raw_data`` and (b) the
  git-ignored file ``pipeline/tests/private/real_expectations.json`` holding the values printed in the real
  documents (template: ``tests/real_expectations.example.json``). When either is missing the tests are SKIPPED with
  an explicit reason; they are never silently passed or weakened.
"""

import json
from pathlib import Path

import pytest

from abc_pipeline.config import DEFAULT_RAW_DIR

PRIVATE_FILE = Path(__file__).parent / "private" / "real_expectations.json"


def load() -> dict | None:
    if not PRIVATE_FILE.is_file():
        return None
    data = json.loads(PRIVATE_FILE.read_text(encoding="utf-8"))
    return {k: v for k, v in data.items() if not k.startswith("_")}


EXPECT = load()


def skip_reason() -> str | None:
    """Explicit reason why the private real-data tests cannot run here, or None when they can."""
    if EXPECT is None:
        return f"private fixture missing: {PRIVATE_FILE.relative_to(PRIVATE_FILE.parents[2]).as_posix()} (git-ignored; see tests/real_expectations.example.json)"
    event = DEFAULT_RAW_DIR / EXPECT["event_id"]
    if not event.is_dir():
        return "validation event folder not present in pipeline/raw_data (raw data are never committed)"
    return None


requires_private_real_data = pytest.mark.skipif(skip_reason() is not None, reason=skip_reason() or "")
