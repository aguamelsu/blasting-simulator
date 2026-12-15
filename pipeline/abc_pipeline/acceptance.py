"""Compare a development or governed database with an expected-results manifest written by an independent reviewer.

The harness knows nothing about any event: a manifest is a list of generic checks against the published tables and the
research datasets. Format 1 is documented in docs/M7_SYNTHETIC_ACCEPTANCE_SPEC.md.

Check kinds: ``count`` (rows matching), ``values`` (every matching row has these values), ``eligibility`` (statuses
and reasons of one rule), ``dataset`` (a validated or exploratory-labelled research dataset) and ``changes`` (rows added,
removed or changed since the previous snapshot).

The whole manifest is validated before any check runs, against the frozen definition of the snapshot's schema and its
eligibility rule set - never against whatever rows happen to exist. A check that names something unknown, is incomplete
or could not fail is an error (``ManifestError``), not a success."""

from __future__ import annotations

import datetime as dt
import json
import math
from collections import Counter
from pathlib import Path
from typing import Any

from . import devstore, research
from . import schema_history as sh
from .eligibility import currency as C
from .eligibility import rules as R
from .eligibility.tables import STATUSES
from .governance import GovernanceStore
from .governance.definitions import DIMENSIONS
from .research.database import FLOAT_COLUMNS, INT_COLUMNS, _columns
from .research.specs import SPECS, VARIABLES

FORMAT_KEY = "abc_acceptance_manifest"
TOP_FIELDS = {FORMAT_KEY, "checks", "description"}
# kind -> (required fields, optional fields, fields of which at least one must be present)
FIELDS = {
    "count": (("table", "count"), ("where",), ()),
    "values": (("table", "expect"), ("where",), ()),
    "eligibility": (("rule_id",), ("where",), ("statuses", "reasons_include", "reasons_exclude")),
    "dataset": (("spec",), (), ("status", "rows", "excluded_reasons", "refused")),
    "changes": (("table", "key"), ("ignore",), ("added", "removed", "changed")),
}
KINDS = tuple(FIELDS)
DATASET_STATUSES = ("ok", "empty_population", "missing_required_evidence", "no_candidate_qualified")
REFUSALS = tuple(c.__name__ for c in (research.IntegrityError, research.ApprovalMissing, research.SpecificationError,
                                      research.UnsupportedRequest))
# dataset-level exclusion codes written as "<code>:<detail>" (besides the reason codes of the eligibility rules)
DATASET_CODES = {"not_current": C.CURRENCIES, "required_verification_missing": DIMENSIONS,
                 "blocking_review_flag": None, "missing_required_variable": VARIABLES,
                 "conflicting_required_variable": VARIABLES, "invalid_required_variable": VARIABLES,
                 "required_variable_not_current": VARIABLES, "required_variable_blocked": VARIABLES}


class ManifestError(ValueError):
    pass


def load_manifest(path: Path) -> dict[str, Any]:
    """The manifest, checked for what needs no database: format, kinds, fields and identifiers."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ManifestError(f"manifest is not readable JSON: {exc}") from exc
    if not isinstance(data, dict) or data.get(FORMAT_KEY) != 1 or not isinstance(data.get("checks"), list) \
            or not data["checks"]:
        raise ManifestError(f'a manifest needs "{FORMAT_KEY}": 1 and a non-empty "checks" list')
    if set(data) - TOP_FIELDS:
        raise ManifestError(f"unknown manifest field(s): {sorted(set(data) - TOP_FIELDS)}")
    seen: set[str] = set()
    for n, c in enumerate(data["checks"]):
        if not isinstance(c, dict) or c.get("check") not in KINDS or not isinstance(c.get("id"), str) \
                or not c["id"].strip():
            raise ManifestError(f"checks[{n}]: needs a non-blank text 'id' and 'check' one of {list(KINDS)}")
        if c["id"] in seen:
            raise ManifestError(f"{c['id']}: this id is used more than once")
        seen.add(c["id"])
        required, optional, some_of = FIELDS[c["check"]]
        unknown = sorted(set(c) - {"id", "check", "description", *required, *optional, *some_of})
        if unknown:
            raise ManifestError(f"{c['id']}: unknown field(s) {unknown} for a {c['check']} check")
        missing = sorted(set(required) - set(c))
        if missing:
            raise ManifestError(f"{c['id']}: missing field(s) {missing}")
        if some_of and not set(some_of) & set(c):
            raise ManifestError(f"{c['id']}: states no expectation (one of {list(some_of)})")
    return data


# --------------------------------------------------------------------------- #
# Validation against the frozen schema and rule definitions
# --------------------------------------------------------------------------- #
class _Vocabulary:
    def __init__(self, snap: Any):
        self.tables = sh.definition(snap.manifest["schema_version"]).tables
        rule_sets = {r["rule_set"] for r in snap.tables.get("eligibility_rule_sets", [])}
        definition = R.definition(rule_sets.pop()) if len(rule_sets) == 1 else {"rules": {}, "reason_codes": {}}
        self.rules, self.reasons = definition["rules"], definition["reason_codes"]


def _fail(check: dict[str, Any], message: str) -> None:
    raise ManifestError(f"{check['id']}: {message}")


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _count_value(check: dict[str, Any], label: str, value: Any, minimum: int = 0) -> None:
    if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
        _fail(check, f"{label} must be a whole number of at least {minimum}, not {value!r}")


def _fits(dtype: str, value: Any) -> bool:
    if dtype == "string":
        return isinstance(value, str)
    if dtype in ("int32", "int64"):
        return isinstance(value, int) and not isinstance(value, bool)
    if dtype == "float64":
        return _number(value)
    if dtype == "bool":
        return isinstance(value, bool)
    try:
        (dt.date if dtype == "date" else dt.datetime).fromisoformat(value)
    except (TypeError, ValueError):
        return False
    return True


def _known_reason(vocabulary: _Vocabulary, code: Any) -> bool:
    return isinstance(code, str) and code in vocabulary.reasons


def _filter(vocabulary: _Vocabulary, check: dict[str, Any], table: str, field: str) -> None:
    """``where`` / ``expect``: real columns of the frozen table and values that such a column can hold."""
    conditions = check.get(field, {})
    if not isinstance(conditions, dict) or (field == "expect" and not conditions):
        _fail(check, f"{field} must be an object of column values" + (" and not empty" if field == "expect" else ""))
    columns = {c["name"]: c for c in vocabulary.tables[table].columns}
    for name, value in conditions.items():
        column = columns.get(name)
        if column is None:
            _fail(check, f"{table} has no column {name!r}")
        if value is None:
            if not column["nullable"]:
                _fail(check, f"{table}.{name} is never empty")
            continue
        if not _fits(column["dtype"], value):
            _fail(check, f"{table}.{name} is a {column['dtype']} column and cannot equal {value!r}")
        if "allowed" in column and value not in column["allowed"]:
            _fail(check, f"{table}.{name} allows {column['allowed']}, not {value!r}")
        if table.startswith("eligibility_") and name == "rule_id" and value not in vocabulary.rules:
            _fail(check, f"unknown rule id {value!r}")
        if table == "eligibility_reasons" and name == "reason_code" and value not in vocabulary.reasons:
            _fail(check, f"unknown reason code {value!r}")


def _table_name(vocabulary: _Vocabulary, check: dict[str, Any]) -> str:
    name = check["table"]
    if not isinstance(name, str) or name not in vocabulary.tables:
        _fail(check, f"no table {name!r} in the schema of this snapshot")
    return name


def _validate_count(v: _Vocabulary, check: dict[str, Any], _snap: Any) -> None:
    name = _table_name(v, check)
    _filter(v, check, name, "where")
    _count_value(check, "count", check["count"])


def _validate_values(v: _Vocabulary, check: dict[str, Any], _snap: Any) -> None:
    name = _table_name(v, check)
    _filter(v, check, name, "where")
    _filter(v, check, name, "expect")


def _validate_eligibility(v: _Vocabulary, check: dict[str, Any], _snap: Any) -> None:
    if "eligibility_results" not in v.tables or not v.rules:
        _fail(check, "this snapshot holds no eligibility results")
    if not isinstance(check["rule_id"], str) or check["rule_id"] not in v.rules:
        _fail(check, f"unknown rule id {check['rule_id']!r}")
    _filter(v, check, "eligibility_results", "where")
    if "rule_id" in check.get("where", {}):
        _fail(check, "the rule is named by 'rule_id', not by a filter")
    if "statuses" in check:
        statuses = check["statuses"]
        if not isinstance(statuses, dict) or set(statuses) - set(STATUSES):
            _fail(check, f"statuses must map {list(STATUSES)} to counts")
        for status, n in statuses.items():
            _count_value(check, f"statuses.{status}", n, minimum=1)       # an absent status means none
    for field in ("reasons_include", "reasons_exclude"):
        if field in check:
            codes = check[field]
            if not isinstance(codes, list) or not codes:
                _fail(check, f"{field} must be a non-empty list of reason codes")
            unknown = [c for c in codes if not _known_reason(v, c)]
            if unknown:
                _fail(check, f"unknown reason code(s) {unknown}")


def _validate_dataset(v: _Vocabulary, check: dict[str, Any], _snap: Any) -> None:
    if not isinstance(check["spec"], str) or check["spec"] not in SPECS:
        _fail(check, f"unknown analysis specification {check['spec']!r}")
    if "refused" in check:
        if check["refused"] not in REFUSALS:
            _fail(check, f"refused must be one of {list(REFUSALS)}")
        if set(check) & {"status", "rows", "excluded_reasons"}:
            _fail(check, "a refused dataset has no status, rows or exclusions to expect")
        return
    if "status" in check and check["status"] not in DATASET_STATUSES:
        _fail(check, f"status must be one of {list(DATASET_STATUSES)}")
    if "rows" in check:
        columns = _columns(SPECS[check["spec"]])
        if not isinstance(check["rows"], list):
            _fail(check, "rows must be a list")
        for row in check["rows"]:
            if not isinstance(row, dict) or not row:
                _fail(check, "every expected row must be a non-empty object")
            for name, value in row.items():
                if name not in columns:
                    _fail(check, f"the dataset {check['spec']} has no column {name!r}")
                dtype = "float64" if name in FLOAT_COLUMNS else "int64" if name in INT_COLUMNS else "string"
                if value is not None and not _fits(dtype, value):
                    _fail(check, f"column {name} cannot equal {value!r}")
    if "excluded_reasons" in check:
        expected = check["excluded_reasons"]
        if not isinstance(expected, dict) or not expected:
            _fail(check, "excluded_reasons must map reason codes to counts and not be empty")
        for code, n in expected.items():
            _count_value(check, f"excluded_reasons.{code}", n)
            prefix, separator, detail = code.partition(":")
            known = (_known_reason(v, code) if not separator else
                     prefix in DATASET_CODES and bool(detail) and
                     (DATASET_CODES[prefix] is None or detail in DATASET_CODES[prefix]))
            if not known:
                _fail(check, f"unknown exclusion reason {code!r}")


def _validate_changes(v: _Vocabulary, check: dict[str, Any], snap: Any) -> None:
    name = _table_name(v, check)
    columns = set(v.tables[name].column_names)
    key, ignore = check["key"], check.get("ignore", [])
    if not isinstance(key, list) or not key or not isinstance(ignore, list):
        _fail(check, "key must be a non-empty list of columns and ignore a list of columns")
    unknown = [c for c in [*key, *ignore] if c not in columns]
    if unknown:
        _fail(check, f"{name} has no column(s) {unknown}")
    for field in ("added", "removed", "changed"):
        if field in check:
            _count_value(check, field, check[field])
    previous = devstore.read_pointer(snap.database)["previous_snapshot_id"]
    populations = [snap.tables.get(name, [])]
    if previous is not None:
        populations.append(devstore.inspect(snap.database, previous)["tables"].get(name, []))
    for rows in populations:
        if any(k not in row for row in rows for k in key):
            _fail(check, f"the previous snapshot of {name} does not have every key column")
        if len({tuple(row[k] for k in key) for row in rows}) != len(rows):
            _fail(check, f"{key} does not identify a row of {name}: rows would be merged and changes missed")


VALIDATORS = {"count": _validate_count, "values": _validate_values, "eligibility": _validate_eligibility,
              "dataset": _validate_dataset, "changes": _validate_changes}


# --------------------------------------------------------------------------- #
# Checks
# --------------------------------------------------------------------------- #
def _same(expected: Any, actual: Any) -> bool:
    if hasattr(actual, "isoformat"):
        actual = actual.isoformat()
    if isinstance(expected, float) or isinstance(actual, float):
        return (isinstance(expected, (int, float)) and isinstance(actual, (int, float))
                and not isinstance(expected, bool) and math.isclose(expected, actual, rel_tol=1e-9, abs_tol=1e-12))
    return type(expected) is type(actual) and expected == actual


def _matches(row: dict[str, Any], where: dict[str, Any]) -> bool:
    return all(column in row and _same(value, row[column]) for column, value in where.items())


def _table(tables: dict[str, list[dict[str, Any]]], check: dict[str, Any]) -> list[dict[str, Any]]:
    return [r for r in tables.get(check["table"], []) if _matches(r, check.get("where", {}))]


def _count(tables, check, _db, _gov) -> list[str]:
    found = len(_table(tables, check))
    return [] if found == check["count"] else [f"expected {check['count']} row(s), found {found}"]


def _values(tables, check, _db, _gov) -> list[str]:
    rows = _table(tables, check)
    if not rows:
        return ["no row matches"]
    return [f"{column}: expected {value!r}, found {row[column]!r}" for row in rows
            for column, value in check["expect"].items() if not _same(value, row[column])]


def _eligibility(tables, check, _db, _gov) -> list[str]:
    where = {"rule_id": check["rule_id"], **check.get("where", {})}
    rows = [r for r in tables["eligibility_results"] if _matches(r, where)]
    out = []
    found = dict(Counter(r["status"] for r in rows))
    if "statuses" in check:
        if found != check["statuses"]:
            out.append(f"statuses: expected {check['statuses']}, found {found}")
    elif not rows:                      # only reasons were asserted: with no result they were never evaluated
        return ["no result matches (an empty population is asserted with \"statuses\": {})"]
    reasons = {c for r in rows for c in json.loads(r["reason_codes_json"])}
    missing = sorted(set(check.get("reasons_include", ())) - reasons)
    if missing:
        out.append(f"reason(s) not reported: {missing} (reported: {sorted(reasons)})")
    present = sorted(set(check.get("reasons_exclude", ())) & reasons)
    if present:
        out.append(f"reason(s) that must not be reported: {present}")
    return out


def _dataset(_tables, check, database, governance) -> list[str]:
    try:
        ds = research.validated(database, check["spec"], governance=governance)
    except research.ResearchError as exc:
        kind = type(exc).__name__
        return [] if check.get("refused") == kind else [f"refused with {kind}: {exc}"]
    if "refused" in check:
        return [f"expected a refusal ({check['refused']}), the dataset was served"]
    out = []
    if "status" in check and ds.status != check["status"]:
        out.append(f"status: expected {check['status']}, found {ds.status}")
    if "rows" in check:
        unmatched = list(ds.rows)
        for expected in check["rows"]:
            hit = next((r for r in unmatched if _matches(r, expected)), None)
            if hit is None:
                out.append(f"no row matches {expected}")
            else:
                unmatched.remove(hit)
        if unmatched:
            out.append(f"{len(unmatched)} unexpected row(s), e.g. key {unmatched[0]['key']!r}")
    for code, n in check.get("excluded_reasons", {}).items():
        found = ds.metadata["reason_code_counts"].get(code, 0)
        if found != n:
            out.append(f"excluded for {code}: expected {n}, found {found}")
    return out


def _changes(tables, check, database, _gov) -> list[str]:
    pointer = devstore.read_pointer(database)
    if pointer["previous_snapshot_id"] is None:
        return ["there is no previous snapshot"]
    before = devstore.inspect(database, pointer["previous_snapshot_id"])["tables"].get(check["table"], [])
    key = check["key"]
    old = {tuple(r[k] for k in key): r for r in before}
    new = {tuple(r[k] for k in key): r for r in tables.get(check["table"], [])}
    ignored = set(check.get("ignore", ()))
    found = {"added": len(new.keys() - old.keys()), "removed": len(old.keys() - new.keys()),
             "changed": sum(1 for k in new.keys() & old.keys()
                            if {c: v for c, v in new[k].items() if c not in ignored}
                            != {c: v for c, v in old[k].items() if c not in ignored})}
    return [f"{what}: expected {check[what]}, found {n}" for what, n in found.items()
            if what in check and check[what] != n]


def run(manifest: Path, database: Path, *, governance: GovernanceStore | None = None) -> dict[str, Any]:
    """``{"snapshot_id", "passed", "failed", "failures": [{"id", "problems"}]}``."""
    data = load_manifest(manifest)
    snap = research.open_snapshot(database)
    vocabulary = _Vocabulary(snap)
    for check in data["checks"]:                                   # all of them, before the first result
        VALIDATORS[check["check"]](vocabulary, check, snap)
    handlers = {"count": _count, "values": _values, "eligibility": _eligibility, "dataset": _dataset,
                "changes": _changes}
    failures = []
    for check in data["checks"]:
        problems = handlers[check["check"]](snap.tables, check, Path(database), governance)
        if problems:
            failures.append({"id": check["id"], "problems": problems})
    return {"snapshot_id": snap.snapshot_id, "passed": len(data["checks"]) - len(failures), "failed": len(failures),
            "failures": failures}
