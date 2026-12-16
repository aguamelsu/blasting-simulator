"""Research access to a development or governed database (schema 4.dev-m7.3 / 6; reproduction also 4.dev-m7.2 / 5 and 4.dev-m7.1 / 4).

Two different things:

* :func:`explore` - everything in a verified snapshot, including invalid, unresolved and unapproved evidence, labelled
  as NOT validated. Unrestricted SQL over these views is not validated access.
* :func:`validated` - one dataset under one approved :class:`~.specs.AnalysisSpec`. It establishes snapshot, file and
  governance integrity and the approval before it serves a row, and raises instead of falling back to exploration.
  :func:`reproduce` rebuilds an earlier dataset from its own snapshot and embedded governance.

Nothing here writes to a database."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from .. import __version__, devstore
from ..config import load_config
from ..eligibility import currency as C
from ..eligibility import rules as R
from ..eligibility import validity as V
from ..filechecks import FileChecks, snapshot_references
from ..governance import GovernanceStore
from ..governance.authority import RegistryState
from ..governance.chainlog import parse_bytes
from ..governance.definitions import parse_policy
from ..governance.fingerprint import source_event_key
from ..governance.records import parse_utc
from ..measurement import quantities as Q
from ..store import CURRENT_FILE
from ..waveforms import verify_file
from .specs import SPEC_RULE_SETS, SPECS, AnalysisSpec

PRIMARY, DISTANCE = "primary_event_receiver_ppv", "distance_vibration/default"
BLOCKING_ROLES = ("exclusion", "missing_evidence", "conflicting_evidence")
BLOCKING_STATES = ("rejected", "disputed", "review_required", "not_applicable")
SUPERSEDED_RULE_NOTE = {"er4": "rule set er4 is superseded: it qualified a waveform's sampling and unit metadata that were inherited from an "
                               "instrument report through a match of the waveform's own amplitudes (a circular association)",
                       "er3": "rule set er3 is superseded: it did not check that a waveform channel's unit measures the "
                               "channel's quantity, and accepted numbers outside the range of the output type"}
FLOAT_COLUMNS = {"value_in_s", "value", "distance_m", "predicted_in_s", "measured_in_s", "sample_rate_hz"}
INT_COLUMNS = {"n_samples", "hole_count", "n_values"}
COLUMNS = {
    PRIMARY: ["key", "event_id", "deployment_id", "recording_ids_json", "item_ids_json", "quantity", "value_in_s",
              "value_text", "unit"],
    "descriptive_vibration/documentary_assertion": ["key", "event_id", "item_id", "recording_row", "quantity",
                                                    "value", "value_text", "unit", "source_id", "evidence_role"],
    "descriptive_vibration/physical_observation": ["key", "event_id", "recording_id", "deployment_id", "values_json",
                                                   "n_values"],
    "waveform_signal": ["key", "event_id", "deployment_id", "waveform_id", "waveform_path", "content_fingerprint",
                        "n_samples", "sample_rate_hz", "channel_names", "channel_units"],
    "supplier_benchmarking": ["key", "event_id", "deployment_id", "provider_label", "quantity", "predicted_in_s",
                              "measured_in_s", "unit"],
}
COLUMNS[DISTANCE] = COLUMNS[PRIMARY]
NOTICE = ("EXPLORATORY access: NOT validated. These views hold invalid, unresolved, conflicting and unapproved "
          "evidence. Do not use them as a research dataset; use research.validated().")


class ResearchError(RuntimeError):
    """Base of every refusal."""


class IntegrityError(ResearchError):
    """Snapshot, referenced files, governance state or currency cannot be established."""


class ApprovalMissing(ResearchError):
    """The analysis specification has no scientific approval that applies to it."""


class SpecificationError(ResearchError):
    """The analysis specification is not well formed."""


class UnsupportedRequest(ResearchError):
    """A well-formed request the pipeline cannot meet."""


@dataclass
class Snapshot:
    database: Path
    snapshot_id: str
    kind: str
    manifest: dict[str, Any]
    tables: dict[str, list[dict[str, Any]]]
    pointer: dict[str, Any]


def open_snapshot(database: Path | str, snapshot_id: str | None = None) -> Snapshot:
    database = Path(database)
    if not database.is_dir():
        raise IntegrityError(f"no database at {database}")
    try:
        kind = devstore.database_kind(database)
        if kind is None:
            if (database / CURRENT_FILE).exists():
                raise UnsupportedRequest(f"{database} is a schema 3 (or unmarked) database: it holds no eligibility "
                                         "evidence. Migrate a copy first (docs/M7_MIGRATION_PLAN.md).")
            raise IntegrityError(f"{database} is not a database")
        pointer = devstore.read_pointer(database)
        if pointer is None:
            raise IntegrityError(f"{database} has no published snapshot")
        sid = snapshot_id or pointer["snapshot_id"]
        if not re.fullmatch(r"[0-9a-f]{16}", sid):
            raise IntegrityError(f"{sid!r} is not a snapshot identifier")
        info = devstore.validate_snapshot(devstore.snapshot_path(database, sid), sid, deep=True)
    except ResearchError:
        raise
    except Exception as exc:  # noqa: BLE001 - whatever stops verification, nothing was established
        raise IntegrityError(f"snapshot verification failed: {exc}") from exc
    return Snapshot(database, sid, kind, info["manifest"], info["tables"], pointer)


def _file_problems(snap: Snapshot) -> str:
    ok, text = snapshot_references(devstore.snapshot_path(snap.database, snap.snapshot_id), FileChecks(snap.database))
    return "" if ok else text


def _resolve_spec(spec: AnalysisSpec | str) -> AnalysisSpec:
    if isinstance(spec, str):
        if spec not in SPECS:
            raise UnsupportedRequest(f"no analysis specification {spec!r} (available: {', '.join(sorted(SPECS))})")
        spec = SPECS[spec]
    if spec.invalid():
        raise SpecificationError("; ".join(spec.invalid()))
    if spec.unsupported():
        raise UnsupportedRequest("; ".join(spec.unsupported()))
    return spec


def _check_rule_set(snap: Snapshot, spec: AnalysisSpec) -> None:
    found = {r["rule_set"] for r in snap.tables.get("eligibility_rule_sets", [])}
    if found != {spec.rule_set}:
        raise UnsupportedRequest(f"snapshot {snap.snapshot_id} was evaluated under {sorted(found) or 'no rule set'}, "
                                 f"the specification needs {spec.rule_set}; ingest again to re-evaluate")


def _configured_store() -> GovernanceStore:
    cfg = load_config()
    return GovernanceStore(cfg.decisions_dir, cfg.governance_dir, witness_dirs=cfg.governance_witness_dirs)


def _current_governance(snap: Snapshot, store: GovernanceStore):
    """The operational governance state, only if the snapshot reflects all of it."""
    try:
        state = store.read_state()
        lag = devstore._lag(snap.manifest["governance"], store)
    except Exception as exc:  # noqa: BLE001
        raise IntegrityError(f"governance state cannot be established: {exc}") from exc
    if (lag["relation"] != "identical" or lag["decisions_not_reflected"] or lag["registry_entries_not_reflected"]
            or lag["policy_changed"]):
        raise IntegrityError(f"governance changed since snapshot {snap.snapshot_id} was built "
                             f"({lag['relation']}: {lag['decisions_not_reflected']} decision(s) and "
                             f"{lag['registry_entries_not_reflected']} registry entry(ies) not reflected). Ingest again, "
                             "or use reproduce() for the historical dataset.")
    return state


def _approval(spec: AnalysisSpec, records: list[dict[str, Any]], policy_text: str) -> dict[str, Any]:
    """The approval entry of the policy that applies to exactly this specification and these rules."""
    policy = parse_policy(policy_text)
    entry = next((a for a in policy.get("approved_analyses", []) if a["name"] == spec.name), None)
    if entry is None:
        raise ApprovalMissing(f"missing scientific approval: the adopted policy {policy['policy_id']!r} does not "
                              f"approve the analysis specification {spec.name!r} (spec hash {spec.sha256}, rules hash "
                              f"{R.rules_sha256(spec.rule_set)})")
    for key, expected in (("spec_sha256", spec.sha256), ("rules_sha256", R.rules_sha256(spec.rule_set))):
        if entry[key] != expected:
            raise ApprovalMissing(f"the approval of {spec.name!r} does not apply: {key} hash differs (approved "
                                  f"{entry[key][:12]}, current {expected[:12]})")
    sha = hashlib.sha256(policy_text.encode("utf-8")).hexdigest()
    adopted = [r for r in records if r["record_type"] == "adopt_policy" and r["body"]["policy_sha256"] == sha]
    if not adopted:
        raise IntegrityError("the policy in force has no adoption record")
    when = parse_utc(adopted[-1]["recorded_at_utc"])
    grants = RegistryState.build(records).grants_in_force(entry["approved_by"], when)
    if not any("engineering_authority" in g.roles and g.dimensions == ("*",) and g.events is None for g in grants):
        raise ApprovalMissing(f"the approval of {spec.name!r} names {entry['approved_by']!r}, who held no unrestricted "
                              "engineering_authority grant when the policy was adopted")
    return {**entry, "adopted_at_utc": adopted[-1]["recorded_at_utc"], "policy_id": policy["policy_id"]}


def _embedded_records(snap: Snapshot) -> list[dict[str, Any]]:
    lines = sorted((r for r in snap.tables["governance_log_lines"] if r["log_kind"] == "authorities"),
                   key=lambda r: r["seq"])
    records, _lines, problems = parse_bytes("authorities", "".join(r["line_text"] + "\n" for r in lines).encode())
    if problems:
        raise IntegrityError("embedded authority registry does not parse: " + "; ".join(problems))
    return records


# --------------------------------------------------------------------------- #
# Dataset construction
# --------------------------------------------------------------------------- #
class _Index:
    def __init__(self, t: dict[str, list[dict[str, Any]]]):
        self.t = t
        self.items = {i["item_id"]: i for i in t["measurement_characteristics"]}
        self.results = {(r["rule_id"], r["target_key"]): r for r in t["eligibility_results"]}
        self.reasons: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for z in t["eligibility_reasons"]:
            self.reasons[z["result_id"]].append(z)
        self.waveforms = {w["waveform_id"]: w for w in t["waveform_registry"]}
        self.predictions = {p["prediction_id"]: p for p in t["predictions"]}
        self.states = {(s["target_kind"], s["target_key"], s["dimension"]): s["human_status"]
                       for s in t["decision_dimension_states"]}
        self.recordings = {r["recording_id"]: r for r in t["recordings"]}
        self.effective = {e["recording_id"]: e for e in t["recording_deployment_effective"]}
        self.assertions = {a["assertion_id"]: a for a in t["field_assertions"]}
        self.currencies = C.source_currencies(t.get("source_paths", []))

    def usable(self, item_id: str) -> dict[str, Any]:
        i = self.items[item_id]
        if V.value_status(i) != V.VALID and V.value_status(i) != V.ZERO_UNCONFIRMED:
            raise IntegrityError(f"a qualified result uses an invalid value (item {item_id})")
        return i

    def primary(self, did: str) -> dict[str, Any]:
        res = self.results[(PRIMARY, did)]
        ids = sorted(json.loads(res["characteristics_json"])["max_component_ppv_items"])
        items = [self.usable(i) for i in ids]
        values = {Decimal(i["value_canonical_text"]) for i in items}
        if len(values) != 1 or any(i["canonical_unit"] != "in/s" or V.value_status(i) != V.VALID for i in items):
            raise IntegrityError(f"deployment {did} is qualified without exactly one valid value in in/s")
        value = values.pop()
        recordings = sorted(c["recording"] for c in json.loads(res["identity_json"]).get("candidates", []))
        return {"deployment_id": did, "recording_ids_json": json.dumps(recordings),
                "item_ids_json": json.dumps(ids), "quantity": "max_component_ppv", "value_in_s": float(value),
                "value_text": items[0]["value_canonical_text"], "unit": "in/s"}

    def values(self, spec: AnalysisSpec, r: dict[str, Any]) -> dict[str, Any]:
        key, chars = r["target_key"], json.loads(r["characteristics_json"])
        rule = spec.rule_id
        if rule == PRIMARY:
            return self.primary(key)
        if rule == DISTANCE:
            distances = {v for d in chars["definitions"].values() for v in d["values_m"]}
            if len(distances) != 1:
                raise IntegrityError(f"deployment {key} is qualified without exactly one distance")
            return {**self.primary(key), "distance_m": float(Decimal(distances.pop()))}
        if rule == "descriptive_vibration/documentary_assertion":
            i = self.usable(key)
            return {"item_id": key, "recording_row": r["physical_observation_key"], "quantity": i["quantity_id"],
                    "value": i["value_canonical"], "value_text": i["value_canonical_text"],
                    "unit": i["canonical_unit"], "source_id": i["source_id"], "evidence_role": i["evidence_role"]}
        if rule == "descriptive_vibration/physical_observation":
            items = [self.usable(i) for i in sorted(chars["qualifying_items"])]
            return {"recording_id": key,
                    "deployment_id": json.loads(r["identity_json"]).get("effective_deployment_id"),
                    "values_json": json.dumps([[i["item_id"], i["quantity_id"], i["value_canonical_text"],
                                                i["canonical_unit"]] for i in items]),
                    "n_values": len(items)}
        if rule.startswith("waveform_signal"):
            w = self.waveforms[key]
            out = {"waveform_id": key, **{c: w.get(c) for c in COLUMNS["waveform_signal"][4:]},
                   "deployment_id": w["deployment_id"]}
            rate = out["sample_rate_hz"]
            if rate is not None and not (math.isfinite(rate) and rate > 0):
                out["sample_rate_hz"] = None                  # not a sampling rate; the stored value stays in evidence
            return out
        p, did = self.predictions[key], chars["deployment_id"]
        unit = Q.unit_rule(p["unit_original"])
        try:
            stated = Decimal(p["value_text"]) if p["value_text"] is not None else Decimal(repr(p["value_original_f64"]))
        except InvalidOperation:
            stated = Decimal(repr(p["value_original_f64"]))
        if unit is None or unit[1] != "velocity" or not stated.is_finite() or stated < 0:
            raise IntegrityError(f"prediction {key} is qualified without a valid velocity")
        return {"deployment_id": did, "provider_label": p["provider_label"], "quantity": p["quantity_id"],
                "predicted_in_s": float(Q.to_canonical(stated, unit[2], unit[3])),
                "measured_in_s": self.primary(did)["value_in_s"], "unit": "in/s"}

    # ------------------------------------------------------------------ the evidence behind one row
    def leaves(self, item_ids: list[str]) -> list[dict[str, Any]]:
        """The items a value rests on: a derived value rests on its components, never on itself."""
        out: dict[str, dict[str, Any]] = {}
        for iid in item_ids:
            item = self.items[iid]
            parts = json.loads(item["derived_from_json"]) if item["derived_from_json"] else [iid]
            for part in parts:
                if part not in self.items:
                    raise IntegrityError(f"item {iid} names a component that the snapshot does not hold")
                out[part] = self.items[part]
        return [out[k] for k in sorted(out)]

    def support(self, rule: str, row: dict[str, Any]) -> dict[str, Any]:
        """Value items, recordings, receiver, waveform and pairing claims that support exactly this row."""
        items, recordings, claims, predicted, sources = [], [], [], [], set()
        did = row.get("deployment_id")
        if rule in (PRIMARY, DISTANCE):
            items = json.loads(row["item_ids_json"])
            recordings = json.loads(row["recording_ids_json"])
        elif rule == "descriptive_vibration/documentary_assertion":
            items, recordings = [row["item_id"]], [row["recording_row"]] if row["recording_row"] else []
            sources.add(row["source_id"])
        elif rule == "descriptive_vibration/physical_observation":
            items = [v[0] for v in json.loads(row["values_json"])]
            recordings = [row["recording_id"]]
        elif rule == "supplier_benchmarking":
            primary = self.primary(did)
            items = json.loads(primary["item_ids_json"])
            recordings = json.loads(primary["recording_ids_json"])
            claims = [p["pairing_id"] for p in self.t["prediction_pairings"]
                      if p["prediction_id"] == row["key"] and p["deployment_id"] == did]
            predicted = [self.predictions[row["key"]]["source_id"]]     # the document that states the prediction
            sources |= set(predicted)
        leaves = self.leaves(items)
        wave = self.waveforms.get(row.get("waveform_id") or "")
        sources |= {x["source_id"] for x in leaves}
        for rid in recordings:
            sources |= set(json.loads(self.recordings[rid]["source_ids_json"])) if rid in self.recordings else set()
        if wave is not None:
            sources.add(wave["source_id"])
        return {"leaves": leaves, "recordings": recordings, "deployment": did, "waveform": wave, "claims": claims,
                "predicted_sources": [p for p in predicted if p],
                "event": row.get("event_id"), "sources": sources - {None}}

    @staticmethod
    def targets(item: dict[str, Any]) -> list[tuple[str, str]]:
        if item["item_kind"] == "measurement" and item["measurement_key"]:
            return [("measurement", item["measurement_key"])]
        return [("assertion", item["assertion_id"])] if item["assertion_id"] else []

    def verified(self, dim: str, s: dict[str, Any]) -> bool:
        """Every piece of supporting evidence holds a verification of ``dim`` and none is blocked. Decisions on
        anything else (another receiver, the event's geometry, a value that is not used) never count."""
        did, wave, eid = s["deployment"], s["waveform"], s["event"]
        if wave is None and dim in ("event_association", "deployment_identity"):
            # recorded per recording, by the same scope the eligibility rules use
            if not s["recordings"]:
                return False
            for rid in s["recordings"]:
                e = self.effective.get(rid)
                if e is None:
                    return False
                if dim == "event_association":
                    found = {b["human_status"] for b in json.loads(e["blocking_decisions_json"])}
                else:
                    found = {e["human_status"]}
                if "verified" not in found or found & set(BLOCKING_STATES):
                    return False
            return True
        units: list[list[tuple[str, str]]] = []                  # one list of alternative targets per piece of evidence
        if dim in ("unit_verification", "measurement_validity_numerical"):
            units = [self.targets(x) for x in s["leaves"]]
        elif dim == "measurement_validity_physical":
            if wave is not None:
                linked = wave["deployment_link_status"] != "unresolved" and did
                units = [[("deployment", did)] if linked else []]
            else:
                units = [self.targets(x) + ([("deployment", did)] if did and x["deployment_id"] == did else [])
                         for x in s["leaves"]]
        elif dim == "source_provenance":
            units = ([[("source", wave["source_id"])]] if wave is not None else
                     [[("source", x["source_id"])] + self.targets(x) for x in s["leaves"]])
            units += [[("source", p)] for p in s["predicted_sources"]]
        elif dim == "geographic_verification":
            units = [[("deployment", did)]] if did else []
        elif dim == "timestamp_verification":
            units = [[("event", eid)] + ([("waveform", wave["waveform_id"])] if wave is not None else [])] if eid else []
        elif dim == "prediction_pairing":
            units = [[("prediction_pair", c)] for c in s["claims"]]
        elif wave is not None:                                   # waveform association and integrity
            units = [[("waveform", wave["waveform_id"])]]
        if not units:
            return False
        for alternatives in units:
            found = {self.states.get((kind, key, dim)) for kind, key in alternatives}
            if "verified" not in found or found & set(BLOCKING_STATES):
                return False
        return True

    # ------------------------------------------------------------------ additional requirements
    def variable(self, name: str, row: dict[str, Any]) -> tuple[Any, str | None]:
        """(value, None) or (None, reason). Competing values are never chosen from; a value counts only while the
        evidence that states it is current and no decision rejects or disputes that evidence."""
        if name == "distance_m":
            r = self.results.get((DISTANCE, row.get("deployment_id") or ""))
            if r is None or r["current_research_status"] != "eligible":
                return None, "missing_required_variable:distance_m"
            values = {v for d in json.loads(r["characteristics_json"])["definitions"].values() for v in d["values_m"]}
            return ((float(Decimal(values.pop())), None) if len(values) == 1
                    else (None, "conflicting_required_variable:distance_m"))
        eid = row["event_id"]
        found = [a for a in self.t["field_assertions"] if a["field_name"] == name and a["entity_type"] == "event"
                 and a["event_id"] == eid and a["value_normalized"] is not None]
        if not found:
            return None, f"missing_required_variable:{name}"
        numbers = set()
        for a in found:
            try:
                number = Decimal(a["value_normalized"])
            except InvalidOperation:
                return None, f"invalid_required_variable:{name}"
            if not number.is_finite() or not 0 <= number < 2 ** 63 or number != number.to_integral_value():
                return None, f"invalid_required_variable:{name}"
            numbers.add(number)
        if len(numbers) != 1:
            return None, f"conflicting_required_variable:{name}"
        for a in found:
            targets = [("assertion", a["assertion_id"]), ("source", a["source_id"]),
                       ("source_event", source_event_key(eid, a["source_id"]))]
            if any(status in BLOCKING_STATES for (kind, key, _dim), status in self.states.items()
                   if (kind, key) in targets):
                return None, f"required_variable_blocked:{name}"
        if C.combine([a["source_id"] for a in found], [], self.currencies) != C.CURRENT:
            return None, f"required_variable_not_current:{name}"
        return int(numbers.pop()), None

    def unmet(self, spec: AnalysisSpec, row: dict[str, Any]) -> list[str]:
        """Extra requirements of the specification that the qualified row does not meet."""
        support = self.support(spec.rule_id, row)
        out = [f"required_verification_missing:{dim}" for dim in spec.required_verifications
               if not self.verified(dim, support)]
        for f in self.t["review_flags"]:
            if f["status"] == "open" and f["code"] in spec.blocking_flags and (
                    (f["event_id"] is not None and f["event_id"] == row.get("event_id"))
                    or f["subject"] in support["sources"]):
                out.append(f"blocking_review_flag:{f['code']}")
        return out

def _columns(spec: AnalysisSpec) -> list[str]:
    key = "waveform_signal" if spec.rule_id.startswith("waveform_signal") else spec.rule_id
    return COLUMNS[key] + [v for v in spec.required_variables if v not in COLUMNS[key]]


def content_sha256(columns: list[str], rows: list[dict[str, Any]]) -> str:
    text = json.dumps({"columns": columns, "rows": rows}, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def arrow(columns: list[str], rows: list[dict[str, Any]]) -> pa.Table:
    types = {c: pa.float64() if c in FLOAT_COLUMNS else pa.int64() if c in INT_COLUMNS else pa.string()
             for c in columns}
    return pa.table({c: pa.array([r.get(c) for r in rows], type=types[c]) for c in columns})


@dataclass
class ValidatedDataset:
    """One validated (or historically reproduced) dataset. ``status`` says why ``rows`` may be empty:
    ``empty_population`` (nothing to qualify), ``missing_required_evidence`` (candidates wait for evidence),
    ``no_candidate_qualified`` (every candidate is excluded)."""

    spec: AnalysisSpec
    database: Path
    columns: list[str]
    rows: list[dict[str, Any]]
    excluded: list[dict[str, Any]]                # {"key", "reasons"}
    metadata: dict[str, Any]

    @property
    def status(self) -> str:
        return self.metadata["status"]

    def to_pandas(self):
        return arrow(self.columns, self.rows).to_pandas()

    def duckdb(self) -> duckdb.DuckDBPyConnection:
        con = duckdb.connect()
        con.register("dataset", arrow(self.columns, self.rows))
        con.register("excluded", pa.table({
            "key": pa.array([e["key"] for e in self.excluded], pa.string()),
            "reasons_json": pa.array([json.dumps(e["reasons"]) for e in self.excluded], pa.string())}))
        con.register("metadata", pa.table({
            "name": pa.array(list(self.metadata), pa.string()),
            "value_json": pa.array([json.dumps(v, default=str) for v in self.metadata.values()], pa.string())}))
        return con

    def load_waveform(self, waveform_id: str):
        """Samples of a waveform that is a row of THIS dataset, verified against its registered content."""
        row = next((r for r in self.rows if r.get("waveform_id") == waveform_id), None)
        if row is None:
            raise UnsupportedRequest(f"waveform {waveform_id!r} is not part of this dataset")
        problem = verify_file(self.database, row["waveform_path"], row["content_fingerprint"], row["n_samples"],
                              deep=True)
        if problem:
            raise IntegrityError(f"waveform {waveform_id}: {problem}")
        return pq.read_table(self.database / row["waveform_path"]).to_pandas()

    def export(self, directory: Path | str) -> Path:
        from .export import write
        return write(self, Path(directory))


def _build(snap: Snapshot, spec: AnalysisSpec, mode: str, approval: dict[str, Any]) -> ValidatedDataset:
    ix = _Index(snap.tables)
    rows, excluded, skipped, waiting = [], [], 0, 0
    for r in sorted((r for r in snap.tables["eligibility_results"] if r["rule_id"] == spec.rule_id),
                    key=lambda r: r["target_key"]):
        if r["status"] == "not_applicable":
            skipped += 1
            continue
        key = r["target_key"]
        if r["current_research_status"] != "eligible":
            why = sorted({z["reason_code"] for z in ix.reasons[r["result_id"]] if z["reason_role"] in BLOCKING_ROLES})
            if r["status"] == "eligible":
                why.append(f"not_current:{r['evidence_currency']}")
            excluded.append({"key": key, "reasons": why})
            waiting += r["current_research_status"] == "unresolved"
            continue
        row = {"key": key, "event_id": r["event_id"], **ix.values(spec, r)}
        unmet = ix.unmet(spec, row)
        for name in spec.required_variables:
            row[name], problem = ix.variable(name, row)
            if problem:
                unmet.append(problem)
        if unmet:
            excluded.append({"key": key, "reasons": sorted(set(unmet))})
            waiting += 1
            continue
        if spec.quantity and (row.get("quantity"), row.get("unit")) != (spec.quantity, spec.canonical_unit):
            raise IntegrityError(f"{spec.name}: a row of {key} is not the approved quantity {spec.quantity} in "
                                 f"{spec.canonical_unit}")
        rows.append(row)
    if len({r["key"] for r in rows}) != len(rows):
        raise IntegrityError(f"{spec.rule_id}: the grain {spec.grain} is not unique")
    columns = _columns(spec)
    rows = [{c: row.get(c) for c in columns} for row in rows]
    status = ("ok" if rows else "empty_population" if not excluded else
              "missing_required_evidence" if waiting else "no_candidate_qualified")
    reasons = []
    if mode == "historical_reproduction":
        operational = "historical_reproduction: not a present operational qualification"
    else:
        reasons = [] if snap.kind == "production" else [f"{snap.kind} database"]
        if any(p.synthetic for p in RegistryState.build(_embedded_records(snap)).persons.values()):
            reasons.append("synthetic identities")
        if any(devstore.SYNTHETIC_PATH_MARK in r["relative_path"].casefold()
               for r in snap.tables.get("source_paths", [])):
            reasons.append("synthetic source paths")
        operational = "operational" if not reasons else "non_operational: " + ", ".join(reasons)
    governance = snap.manifest["governance"]
    [state] = snap.tables["governance_state"]
    metadata = {
        "mode": mode, "operational_status": operational, "non_operational_reasons": reasons,
        "database_kind": snap.kind, "status": status,
        "snapshot_id": snap.snapshot_id, "schema_version": snap.manifest["schema_version"], "rule_set": spec.rule_set,
        "rules_sha256": R.rules_sha256(spec.rule_set), "spec": spec.to_dict(), "spec_sha256": spec.sha256,
        "grain": spec.grain, "canonical_units": {spec.quantity: spec.canonical_unit} if spec.quantity else {},
        "evidence_fingerprint": hashlib.sha256(json.dumps(snap.manifest["table_hashes"], sort_keys=True).encode()
                                               ).hexdigest(),
        "governance": {"state_hash": governance["state_hash"], "policy_sha256": governance["policy_sha256"],
                       "decisions_seq": governance["decisions"]["seq"],
                       "authorities_seq": governance["authorities"]["seq"]},
        "disclosures": json.loads(state["disclosures_json"]), "approval": approval,
        "parameters": {"selection": "current_research_status = eligible, then the specification's own requirements",
                       "required_variables": list(spec.required_variables),
                       "required_verifications": list(spec.required_verifications),
                       "blocking_flags": list(spec.blocking_flags)},
        "n_included": len(rows), "n_excluded": len(excluded), "n_not_applicable": skipped,
        "reason_code_counts": dict(sorted(Counter(c for e in excluded for c in e["reasons"]).items())),
        "columns": columns, "dataset_sha256": content_sha256(columns, rows),
        "pipeline_version": __version__, "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat()}
    if spec.rule_set in SUPERSEDED_RULE_NOTE:
        metadata["rule_set_note"] = SUPERSEDED_RULE_NOTE[spec.rule_set]
    return ValidatedDataset(spec, snap.database, columns, rows, excluded, metadata)


# --------------------------------------------------------------------------- #
# Public operations
# --------------------------------------------------------------------------- #
def validated(database: Path | str, spec: AnalysisSpec | str, *,
              governance: GovernanceStore | None = None) -> ValidatedDataset:
    """The dataset of ``spec`` over the CURRENT snapshot, under the CURRENT governance. Fails closed."""
    spec = _resolve_spec(spec)
    if spec.rule_set != R.CURRENT_RULE_SET:
        raise UnsupportedRequest(f"rule set {spec.rule_set} is superseded by {R.CURRENT_RULE_SET}: it establishes no "
                                 "current qualification (use reproduce() for its history)")
    snap = open_snapshot(database)
    _check_rule_set(snap, spec)
    problems = _file_problems(snap)
    if problems:
        raise IntegrityError(problems)
    if snap.pointer["pinned"]:
        raise IntegrityError(f"the database is pinned to {snap.snapshot_id} by a rollback: current qualification "
                             "cannot be established (use reproduce(), or publish with unpin)")
    state = _current_governance(snap, governance or _configured_store())
    approval = _approval(spec, state.authorities.records, state.policy_text)
    return _build(snap, spec, "validated", approval)


def reproduce(database: Path | str, spec: AnalysisSpec | str, snapshot_id: str) -> ValidatedDataset:
    """The dataset as it was under snapshot ``snapshot_id``, its own rules and its embedded governance. It says
    nothing about present qualification. A specification given by name takes the rule set of that snapshot."""
    snap = open_snapshot(database, snapshot_id)
    found = {r["rule_set"] for r in snap.tables.get("eligibility_rule_sets", [])}
    if isinstance(spec, str) and spec in SPECS and len(found) == 1 and found <= set(SPEC_RULE_SETS):
        spec = replace(SPECS[spec], rule_set=found.pop())
    spec = _resolve_spec(spec)
    _check_rule_set(snap, spec)
    problems = _file_problems(snap)
    if problems:
        raise IntegrityError(problems)
    [state] = snap.tables["governance_state"]
    approval = _approval(spec, _embedded_records(snap), state["policy_text"])
    return _build(snap, spec, "historical_reproduction", approval)


def explore(database: Path | str, *, snapshot_id: str | None = None) -> duckdb.DuckDBPyConnection:
    """Every table of a verified snapshot as a DuckDB view, plus ``exploratory_observations`` (each measurement item
    with its statuses) and ``exploratory_notice``. NOT validated access."""
    snap = open_snapshot(database, snapshot_id)
    con = duckdb.connect()
    base = devstore.snapshot_path(snap.database, snap.snapshot_id)
    for name in snap.tables:
        con.register(name, pq.read_table(base / f"{name}.parquet"))
    warnings = [NOTICE] + ([_file_problems(snap)] if _file_problems(snap) else [])
    con.register("exploratory_notice", pa.table({"notice": pa.array(warnings, pa.string())}))
    con.execute("""CREATE VIEW exploratory_observations AS
        SELECT 'exploratory_not_validated' AS access, i.*,
               n.status AS numerical_status, n.reason_codes_json AS numerical_reasons_json,
               d.status AS descriptive_status, d.reason_codes_json AS descriptive_reasons_json
        FROM measurement_characteristics i
        LEFT JOIN eligibility_results n ON n.target_key = i.item_id AND n.rule_id = 'pop.numerical_measurements'
        LEFT JOIN eligibility_results d ON d.target_key = i.item_id
             AND d.rule_id = 'descriptive_vibration/documentary_assertion'""")
    return con
