"""Analytical population reporting over eligibility results (Python and DuckDB; no dashboard).

Every count names its analytical grain (``target_kind``). Counts of different grains are never interchangeable: a
document is not an assertion, an assertion is not a candidate recording group, a candidate group is not an established
recording, and a documentary assertion is not a physical observation. Reason counts overlap by design (one result may
carry several reasons) and are NOT mutually exclusive.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from . import rules as R

GRAINS = {
    "source_documents": "registered source documents (original evidence)",
    "measurement_assertions": "documentary measurement/transcription items (NOT physical observations)",
    "derived_values": "values derived by rule from components of one document",
    "candidate_recording_groups": "candidate groups: NOT verified physical acquisitions",
    "source_candidates": "per-document candidates below groups with several stating documents",
    "established_recordings": "recordings in effect with an established identity",
    "receiver_deployments": "event-receiver deployments",
    "waveforms": "waveform content records",
    "predictions": "documented predictions (benchmarks, never measurements)",
    "research_observations_primary_ppv": "event-receiver deployments eligible for primary PPV research",
}


def grain_counts(t: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    eff = {e["recording_id"]: e for e in t["recording_deployment_effective"]}
    items = t["measurement_characteristics"]
    counts = {
        "source_documents": len(t["source_registry"]),
        "measurement_assertions": sum(i["item_kind"] != "derived" for i in items),
        "derived_values": sum(i["item_kind"] == "derived" for i in items),
        "candidate_recording_groups": sum(r["record_scope"] == "candidate_group" for r in t["recordings"]),
        "source_candidates": sum(r["record_scope"] == "source_candidate" for r in t["recordings"]),
        "established_recordings": sum(e["identity_established"] and e["effective_status"] != "not_in_effect"
                                      for e in eff.values()),
        "receiver_deployments": len(t["receiver_deployments"]),
        "waveforms": len(t["waveform_registry"]),
        "predictions": len(t.get("predictions", [])),
        "research_observations_primary_ppv": sum(
            r["rule_id"] == "primary_event_receiver_ppv" and r["status"] == "eligible"
            for r in t["eligibility_results"]),
    }
    return [{"grain": k, "count": v, "meaning": GRAINS[k]} for k, v in counts.items()]


def population_summary(t: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Results per rule, grain and status (every rule, every status present)."""
    c = Counter((r["rule_id"], r["target_kind"], r["status"]) for r in t["eligibility_results"])
    rd = {r["rule_id"]: r for r in t["eligibility_rule_sets"]}
    return [{"rule_id": k[0], "rule_kind": rd[k[0]]["rule_kind"], "purpose": rd[k[0]]["purpose"],
             "profile": rd[k[0]]["profile"], "grain": k[1], "status": k[2], "n": n} for k, n in sorted(c.items())]


def reason_counts(t: dict[str, list[dict[str, Any]]], rule_id: str | None = None) -> list[dict[str, Any]]:
    """Results carrying each reason: a result counts ONCE per (reason, role) however many dimensions carry it
    (counts overlap across reasons: a result with several reasons appears under each)."""
    res = {r["result_id"]: r for r in t["eligibility_results"]}
    seen: dict[tuple, set[str]] = defaultdict(set)
    for z in t["eligibility_reasons"]:
        r = res[z["result_id"]]
        if rule_id is None or r["rule_id"] == rule_id:
            seen[(r["rule_id"], r["target_kind"], r["status"], z["reason_code"], z["reason_role"])].add(z["result_id"])
    return [{"rule_id": k[0], "grain": k[1], "status": k[2], "reason_code": k[3], "reason_role": k[4],
             "n_results": len(v)} for k, v in sorted(seen.items())]


def repeated_recording_cases(t: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Deployments with several candidate/established recordings (preserved; nothing selected or averaged)."""
    out = []
    for r in t["eligibility_results"]:
        if r["rule_id"] == "primary_event_receiver_ppv" and r["n_candidates"] > 1:
            out.append({"deployment_id": r["target_key"], "status": r["status"], "n_candidates": r["n_candidates"],
                        "reasons": json.loads(r["reason_codes_json"]),
                        "recordings": [c["recording"] for c in json.loads(r["identity_json"]).get("candidates", [])]})
    return sorted(out, key=lambda x: x["deployment_id"])


def population_differences(t: dict[str, list[dict[str, Any]]], rule_a: str, rule_b: str) -> list[dict[str, Any]]:
    """How the SAME targets are classified by two rules of one grain (e.g. a unit-established population versus a
    purpose): counts by (status under a, status under b)."""
    a = {r["target_key"]: r for r in t["eligibility_results"] if r["rule_id"] == rule_a}
    b = {r["target_key"]: r for r in t["eligibility_results"] if r["rule_id"] == rule_b}
    if {r["target_kind"] for r in a.values()} != {r["target_kind"] for r in b.values()}:
        raise ValueError("the two rules have different analytical grains; their populations are not comparable")
    c = Counter((a[k]["status"], b[k]["status"]) for k in sorted(set(a) & set(b)))
    return [{"status_a": k[0], "status_b": k[1], "n": n} for k, n in sorted(c.items())]


# --------------------------------------------------------------------------- #
# DuckDB access to a development snapshot
# --------------------------------------------------------------------------- #
VIEWS = {
    "eligibility_population_summary": """
        SELECT r.rule_id, s.rule_kind, s.purpose, s.profile, r.target_kind AS grain, r.status, count(*) AS n
        FROM eligibility_results r JOIN eligibility_rule_sets s USING (rule_id) GROUP BY ALL ORDER BY ALL""",
    "eligibility_reason_counts": """
        SELECT r.rule_id, r.target_kind AS grain, r.status, z.reason_code, z.reason_role, count(DISTINCT r.result_id) AS n_results
        FROM eligibility_reasons z JOIN eligibility_results r USING (result_id) GROUP BY ALL ORDER BY ALL""",
    "analytical_grain_counts": """
        SELECT 'source_documents' AS grain, count(*) AS n FROM source_registry
        UNION ALL SELECT 'measurement_assertions', count(*) FROM measurement_characteristics WHERE item_kind <> 'derived'
        UNION ALL SELECT 'candidate_recording_groups', count(*) FROM recordings WHERE record_scope = 'candidate_group'
        UNION ALL SELECT 'established_recordings', count(*) FROM recording_deployment_effective
                  WHERE identity_established AND effective_status <> 'not_in_effect'
        UNION ALL SELECT 'receiver_deployments', count(*) FROM receiver_deployments
        UNION ALL SELECT 'primary_ppv_eligible_deployments', count(*) FROM eligibility_results
                  WHERE rule_id = 'primary_event_receiver_ppv' AND status = 'eligible'""",
}


def connect(snapshot_dir: str | Path):
    """A DuckDB connection with one view per table of a development snapshot (read-only Parquet) plus the
    reporting views above. The caller is responsible for having verified the snapshot (devstore.validate_snapshot)."""
    import duckdb
    con = duckdb.connect(":memory:")
    for f in sorted(Path(snapshot_dir).glob("*.parquet")):
        con.execute(f"CREATE VIEW {f.stem} AS SELECT * FROM read_parquet('{f.as_posix()}')")
    for name, sql in VIEWS.items():
        con.execute(f"CREATE VIEW {name} AS {sql}")
    return con
