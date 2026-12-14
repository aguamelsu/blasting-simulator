"""Currency of evidence: whether the content that supports a result is still present.

A source is one content identity. It is ``current`` while that content is at some path, ``superseded`` when the paths
that held it now hold other content and ``retained_missing`` when its files are gone. A newer file is not thereby a
correction, and nothing here invalidates, retires, ranks or selects evidence: it only says whether a result still rests
entirely on present content."""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Iterable

CURRENT, SUPERSEDED, RETAINED, MIXED, UNRESOLVED = ("current", "superseded", "retained_missing", "mixed", "unresolved")
CURRENCIES = (CURRENT, MIXED, SUPERSEDED, RETAINED, UNRESOLVED)


def source_currencies(source_paths: Iterable[dict[str, Any]]) -> dict[str, str]:
    statuses: dict[str, set[str]] = defaultdict(set)
    for p in source_paths:
        statuses[p["source_id"]].add(p["path_status"])
    return {s: CURRENT if "present" in v else SUPERSEDED if "superseded" in v else RETAINED
            for s, v in statuses.items()}


def combine(targets: Iterable[str], supporting: Iterable[str], currencies: dict[str, str]) -> str:
    """Currency of a result: ``targets`` are the sources of the selected evidence itself, ``supporting`` the sources it
    additionally relies on. Present supporting content never makes a replaced target current; a source without an
    occurrence record is not assumed to be current."""
    mine = {currencies.get(s, UNRESOLVED) for s in targets}
    other = {currencies.get(s, UNRESOLVED) for s in supporting}
    if not mine or UNRESOLVED in mine | other:
        return UNRESOLVED
    if len(mine) > 1:
        return MIXED
    only = next(iter(mine))
    if only != CURRENT:
        return only
    return CURRENT if other <= {CURRENT} else MIXED
