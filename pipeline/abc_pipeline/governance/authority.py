"""Authority registry state machine (am1).

``RegistryState.build(records, upto_seq)`` replays the authorities log up to a position. Every entry is validated
against the state *before* it (the actor's authority at the entry's own ``recorded_at_utc``); an invalid entry is
recorded in ``invalid_entries`` and has no effect (the append tool refuses invalid entries, so one can only appear
in an edited file - ``verify`` reports it).

Authority of a decision (``authorize``) is evaluated against the registry **prefix named by the decision**
(``registry_seq`` + ``registry_head_hash``), at the decision's ``recorded_at_utc``. Later registry entries cannot make an
earlier decision authorised, and an ordinary revocation recorded later never affects it. Only a revocation with
``retroactive = true`` reaches back: :func:`retracted_grants` lists, from the *current* registry, the grants that
were void at a given time; the lifecycle engine turns that into the explicit ``authority_retracted`` status.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any

from .definitions import AM1, DIMENSIONS, PolicyError, parse_policy
from .records import parse_utc


@dataclass
class Person:
    person_id: str
    display_name: str
    organisation: str | None
    contact_ref: str | None
    synthetic: bool
    seq: int


@dataclass
class Grant:
    grant_id: str
    person_id: str
    roles: tuple[str, ...]
    dimensions: tuple[str, ...]          # ("*",) = all
    events: tuple[str, ...] | None       # None = all events
    valid_from: dt.datetime
    valid_to: dt.datetime | None
    seq: int
    flags: tuple[str, ...]
    revocations: list[tuple[dt.datetime, bool, int, str]] = field(default_factory=list)  # (effective, retro, seq, id)

    def in_force(self, when: dt.datetime) -> bool:
        if when < self.valid_from or (self.valid_to is not None and when >= self.valid_to):
            return False
        return not any(eff <= when for eff, _r, _s, _i in self.revocations)

    def covers(self, role: str, dimension: str | None, event_id: str | None) -> bool:
        if role not in self.roles:
            return False
        if dimension is not None and self.dimensions != ("*",) and dimension not in self.dimensions:
            return False
        if self.events is not None and (event_id is None or event_id not in self.events):
            return False
        return True


@dataclass
class RegistryState:
    upto_seq: int = -1
    head_hash: str | None = None
    persons: dict[str, Person] = field(default_factory=dict)
    grants: dict[str, Grant] = field(default_factory=dict)
    policies: list[tuple[int, str, str]] = field(default_factory=list)   # (seq, sha256, text)
    invalid_entries: list[tuple[int, str, str]] = field(default_factory=list)
    hash_at_seq: dict[int, str] = field(default_factory=dict)
    recovery_by_non_admin: list[str] = field(default_factory=list)

    # ------------------------------------------------------------------ queries
    def grants_in_force(self, person_id: str, when: dt.datetime) -> list[Grant]:
        return [g for g in self.grants.values() if g.person_id == person_id and g.in_force(when)]

    def is_admin(self, person_id: str, when: dt.datetime) -> bool:
        return any("research_administrator" in g.roles for g in self.grants_in_force(person_id, when))

    def admins_at(self, when: dt.datetime) -> set[str]:
        return {g.person_id for g in self.grants.values() if "research_administrator" in g.roles and g.in_force(when)}

    def current_policy(self) -> tuple[int, str, str] | None:
        return self.policies[-1] if self.policies else None

    def policy_at(self, seq: int) -> tuple[int, str, str] | None:
        found = [p for p in self.policies if p[0] <= seq]
        return found[-1] if found else None

    def disclosures(self, when: dt.datetime) -> list[str]:
        out = []
        admins = self.admins_at(when)
        if len(admins) == 1:
            out.append("single_research_administrator: governance has one administrator; grants rely on external "
                       "approval references")
        for pid in sorted(admins):
            roles = {r for g in self.grants_in_force(pid, when) for r in g.roles}
            if "data_reviewer" in roles:
                out.append(f"no_independent_review: {pid} is both research_administrator and data_reviewer")
        reviewers = {g.person_id for g in self.grants.values() if "data_reviewer" in g.roles and g.in_force(when)}
        if len(reviewers) == 1:
            out.append("single_data_reviewer: documentary decisions have no second, independent reviewer")
        if not any("engineering_authority" in g.roles and g.in_force(when) for g in self.grants.values()):
            out.append("no_engineering_authority: physical dimensions cannot be verified (organisational approval "
                       "pending)")
        if any(p.synthetic for p in self.persons.values()):
            out.append("synthetic_identities_present: this registry contains synthetic development identities")
        if any("bootstrap" in g.flags and g.in_force(when) for g in self.grants.values()):
            out.append("bootstrap_authority_in_force")
        n = sum(1 for g in self.grants.values() if "single_administrator_grant" in g.flags)
        if n:
            out.append(f"single_administrator_grants: {n}")
        if self.recovery_by_non_admin:
            out.append(f"recovery_by_non_administrator: {len(self.recovery_by_non_admin)}")
        if self.invalid_entries:
            out.append(f"invalid_registry_entries: {len(self.invalid_entries)}")
        return out

    # ------------------------------------------------------------------ replay
    @classmethod
    def build(cls, records: list[dict[str, Any]], upto_seq: int | None = None, strict: bool = False) -> "RegistryState":
        st = cls()
        for r in records:
            if upto_seq is not None and r["seq"] > upto_seq:
                break
            problem = st.apply(r)
            if problem:
                if strict:
                    raise ValueError(f"registry entry seq {r['seq']} ({r['record_type']}): {problem}")
                st.invalid_entries.append((r["seq"], r["entry_id"], problem))
            st.upto_seq = r["seq"]
            st.head_hash = r["record_hash"]
            st.hash_at_seq[r["seq"]] = r["record_hash"]
        return st

    def apply(self, r: dict[str, Any]) -> str | None:
        """Apply one entry; return a reason string when it is invalid (no effect), else None."""
        rt, b, seq = r["record_type"], r["body"], r["seq"]
        when = parse_utc(r["recorded_at_utc"])
        if rt == "genesis":
            return None if seq == 0 else "genesis after seq 0"
        if seq == 1 and rt != "bootstrap":
            return "the first registry entry must be the bootstrap"
        if rt == "bootstrap":
            if seq != 1:
                return "bootstrap is only valid as the first entry"
            p = b["person"]
            self.persons[p["person_id"]] = Person(p["person_id"], p["display_name"], p["organisation"],
                                                  p["contact_ref"], p["synthetic"], seq)
            self._add_grant(r["entry_id"], p["person_id"], b, seq, ("bootstrap",))
            return None
        if rt == "register_person":
            if not self.is_admin(b["registered_by"], when):
                return "registered_by is not a research administrator at that time"
            p = b["person"]
            if p["person_id"] in self.persons:
                return "person_id already registered"
            self.persons[p["person_id"]] = Person(p["person_id"], p["display_name"], p["organisation"],
                                                  p["contact_ref"], p["synthetic"], seq)
            return None
        if rt == "correct_identity":
            if b["person_id"] not in self.persons:
                return "unknown person_id"
            if not self.is_admin(b["corrected_by"], when):
                return "corrected_by is not a research administrator at that time"
            p = self.persons[b["person_id"]]
            p.display_name, p.organisation, p.contact_ref = b["display_name"], b["organisation"], b["contact_ref"]
            return None
        if rt == "grant":
            if b["person_id"] not in self.persons:
                return "grantee is not registered"
            if b["granted_by"] == b["person_id"]:
                return "self-grant is not allowed"
            if not self.is_admin(b["granted_by"], when):
                return "granted_by is not a research administrator at that time"
            flags: tuple[str, ...] = ()
            if len(self.admins_at(when)) < 2:
                if not (b.get("external_approval_ref") or "").strip():
                    return "only one research administrator: external_approval_ref is required"
                flags = ("single_administrator_grant",)
            if b["valid_to_utc"] is not None and parse_utc(b["valid_to_utc"]) <= parse_utc(b["valid_from_utc"]):
                return "valid_to_utc must be after valid_from_utc"
            self._add_grant(r["entry_id"], b["person_id"], b, seq, flags)
            return None
        if rt == "revoke":
            g = self.grants.get(b["grant_id"])
            if g is None:
                return "unknown grant_id"
            if not self.is_admin(b["revoked_by"], when):
                return "revoked_by is not a research administrator at that time"
            if not b["retroactive"] and parse_utc(b["effective_from_utc"]) < when:
                return "a non-retroactive revocation cannot take effect before it is recorded"
            g.revocations.append((parse_utc(b["effective_from_utc"]), b["retroactive"], seq, r["entry_id"]))
            return None
        if rt == "adopt_policy":
            if not self.is_admin(b["adopted_by"], when):
                return "adopted_by is not a research administrator at that time"
            try:
                parse_policy(b["policy_text"])
            except PolicyError as exc:
                return str(exc)
            self.policies.append((seq, b["policy_sha256"], b["policy_text"]))
            return None
        if rt == "recovery":
            if not self.is_admin(b["performed_by"], when):
                self.recovery_by_non_admin.append(r["entry_id"])
            return None
        return f"unknown record type {rt!r}"

    def _add_grant(self, gid: str, person_id: str, b: dict[str, Any], seq: int, flags: tuple[str, ...]) -> None:
        scope = b["scope"]
        self.grants[gid] = Grant(gid, person_id, tuple(b["roles"]), tuple(scope["dimensions"]),
                                 None if scope["events"] is None else tuple(scope["events"]),
                                 parse_utc(b["valid_from_utc"]),
                                 None if b["valid_to_utc"] is None else parse_utc(b["valid_to_utc"]), seq, flags)


# --------------------------------------------------------------------------- #
# Decision authority
# --------------------------------------------------------------------------- #
@dataclass
class AuthorityResult:
    authorized: bool
    covering_grants: tuple[str, ...]
    reason: str


def authorize(state: RegistryState, body: dict[str, Any], recorded_at: dt.datetime,
              author_of: dict[str, str] | None = None, matrix: dict[str, Any] = AM1) -> AuthorityResult:
    """Authority of one decision against the registry prefix it names (``state`` must be built up to
    ``body['registry_seq']``). ``author_of`` maps earlier decision ids to their author (for withdrawals)."""
    pid, action, dim = body["person_id"], body["action"], body["dimension"]
    in_force = state.grants_in_force(pid, recorded_at)
    if pid not in state.persons:
        return AuthorityResult(False, (), "author is not a registered person at the registry position named")
    if not in_force:
        return AuthorityResult(False, (), "author holds no grant in force at recorded_at_utc in the named registry prefix")
    if action == "note":
        return AuthorityResult(True, tuple(g.grant_id for g in in_force), "note: any grant in force")
    if action == "withdraw":
        original = (author_of or {}).get(body["withdraws"])
        if original == pid:
            return AuthorityResult(True, tuple(g.grant_id for g in in_force), "withdrawal by the original author")
        admin = [g.grant_id for g in in_force if "research_administrator" in g.roles]
        if admin:
            return AuthorityResult(True, tuple(admin), "withdrawal for procedural error by a research administrator")
        return AuthorityResult(False, (), "only the original author or a research administrator may withdraw")
    allowed_roles = matrix["dimension_roles"][dim]
    covering = tuple(g.grant_id for g in in_force for role in allowed_roles
                     if g.covers(role, dim, body.get("target_event_id")))
    if not covering:
        return AuthorityResult(False, (), f"no grant in force covers dimension {dim!r} for this target with one of "
                                          f"the roles {allowed_roles or 'none (automated only)'}")
    allowed_ev = set(matrix["dimension_evidence"][dim])
    if not any(e["evidence_type"] in allowed_ev for e in body["evidence"]):
        return AuthorityResult(False, (), f"no evidence of a type allowed for {dim!r}: {sorted(allowed_ev)}")
    return AuthorityResult(True, tuple(dict.fromkeys(covering)), "authorized")


def retracted_grants(current: RegistryState, grant_ids: tuple[str, ...], recorded_at: dt.datetime) -> list[str]:
    """Grants (among ``grant_ids``) that the CURRENT registry voids retroactively for an act recorded at
    ``recorded_at``."""
    out = []
    for gid in grant_ids:
        g = current.grants.get(gid)
        if g and any(retro and eff <= recorded_at for eff, retro, _s, _i in g.revocations):
            out.append(gid)
    return out


ALL_DIMENSIONS = DIMENSIONS
