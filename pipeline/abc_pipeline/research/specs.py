"""Analysis specifications: what a validated dataset requires, as a fixed set of fields (not a query language).

A specification names one eligibility profile and may only ADD requirements to it. Its identity is the hash of its
canonical content, so an organisational approval covers exactly one definition. A requirement the pipeline cannot
enforce is refused, never ignored."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from ..eligibility import rules as R
from ..governance import canonical
from ..governance.definitions import DIMENSIONS
from ..measurement import quantities as Q

VARIABLES = ("distance_m", "hole_count")          # what the pipeline can supply today
DEFAULT_BLOCKING_FLAGS = ("EVENT_ID_CASE_COLLISION", "SOURCE_SHARED_ACROSS_EVENTS")
NAME = re.compile(r"[a-z][a-z0-9_]{2,63}")
CANONICAL_UNIT = {"velocity": "in/s"}
# rule sets a specification can name: the current one for validated access, er3 for reproducing its snapshots
SPEC_RULE_SETS = (R.RULE_SET_3, R.RULE_SET_4, R.CURRENT_RULE_SET)

PRIMARY, DISTANCE = "primary_event_receiver_ppv", "distance_vibration/default"
DOCUMENTARY = "descriptive_vibration/documentary_assertion"
PHYSICAL_OBSERVATION = "descriptive_vibration/physical_observation"
BENCHMARK = "supplier_benchmarking"
WAVEFORMS = ("waveform_signal/content", "waveform_signal/sampled_signal", "waveform_signal/physical_amplitude")

# the only quantity each of these profiles serves; the other profiles hold several (or none) and take no restriction
FIXED_QUANTITY = {PRIMARY: "max_component_ppv", DISTANCE: "max_component_ppv", BENCHMARK: "max_component_ppv"}

# the extra verifications whose supporting evidence research access can identify, per profile (research.database)
_VALUE = ("unit_verification", "measurement_validity_numerical", "measurement_validity_physical",
          "source_provenance", "event_association", "deployment_identity", "timestamp_verification")
VERIFIABLE = {
    PRIMARY: _VALUE + ("geographic_verification",),
    DISTANCE: _VALUE + ("geographic_verification",),
    DOCUMENTARY: _VALUE,
    PHYSICAL_OBSERVATION: _VALUE + ("geographic_verification",),
    # no governance target can verify the unit of a predicted value, so a benchmark cannot require it
    BENCHMARK: tuple(d for d in _VALUE if d != "unit_verification") + ("geographic_verification", "prediction_pairing"),
    **{w: ("source_provenance", "event_association", "deployment_identity", "timestamp_verification",
           "measurement_validity_physical", "waveform_integrity") for w in WAVEFORMS},
}


@dataclass(frozen=True)
class AnalysisSpec:
    name: str
    purpose: str
    rule_id: str
    grain: str
    quantity: str | None = None                   # the numerical quantity the dataset serves; None: several or none
    canonical_unit: str | None = None
    required_variables: tuple[str, ...] = ()
    required_verifications: tuple[str, ...] = ()  # governance dimensions beyond those the profile already requires
    blocking_flags: tuple[str, ...] = DEFAULT_BLOCKING_FLAGS
    rule_set: str = R.CURRENT_RULE_SET
    version: int = 1

    def to_dict(self) -> dict:
        return {k: list(v) if isinstance(v, tuple) else v for k, v in asdict(self).items()}

    @property
    def sha256(self) -> str:
        return canonical.sha256_hex(canonical.dumps(self.to_dict()))

    def invalid(self) -> list[str]:
        """Why the specification is not well formed (empty: it is)."""
        problems = []
        if not NAME.fullmatch(self.name):
            problems.append(f"name {self.name!r} is not a lower-case identifier")
        if self.rule_set not in SPEC_RULE_SETS:
            problems.append(f"rule_set {self.rule_set!r}: specifications are defined for {', '.join(SPEC_RULE_SETS)}")
        rule = R.definition(self.rule_set if self.rule_set in SPEC_RULE_SETS else R.CURRENT_RULE_SET)["rules"].get(
            self.rule_id)
        if rule is None:
            problems.append(f"rule_id {self.rule_id!r} is not a profile of rule set {self.rule_set}")
        elif rule["grain"] != self.grain:
            problems.append(f"grain {self.grain!r} is not the grain of {self.rule_id} ({rule['grain']})")
        if self.quantity is not None:
            if self.quantity not in Q.QUANTITIES:
                problems.append(f"quantity {self.quantity!r} is not in the vocabulary")
            elif CANONICAL_UNIT.get(Q.dimension(self.quantity)) != self.canonical_unit:
                problems.append(f"canonical_unit {self.canonical_unit!r} is not the unit of {self.quantity}")
        elif self.canonical_unit is not None:
            problems.append("canonical_unit given without a quantity")
        fixed = FIXED_QUANTITY.get(self.rule_id)
        if fixed is not None and self.quantity != fixed:
            problems.append(f"quantity {self.quantity!r}: {self.rule_id} serves {fixed} and must declare it")
        problems += [f"unknown verification dimension {d!r}" for d in self.required_verifications
                     if d not in DIMENSIONS]
        return problems

    def unsupported(self) -> list[str]:
        """Well-formed requests the pipeline cannot meet."""
        out = [f"required variable {v!r} is not available (available: {', '.join(VARIABLES)})"
               for v in self.required_variables if v not in VARIABLES]
        if self.rule_id not in VERIFIABLE:
            out.append(f"{self.rule_id} is not served as a research dataset")
            return out
        if self.quantity is not None and self.rule_id not in FIXED_QUANTITY:
            out.append(f"a quantity restriction ({self.quantity!r}) is not supported by {self.rule_id}")
        out += [f"required verification {d!r} has no defined evidence scope for {self.rule_id}"
                for d in self.required_verifications if d not in VERIFIABLE[self.rule_id]]
        return out


def _spec(name: str, purpose: str, rule_id: str, **kw) -> AnalysisSpec:
    quantity = FIXED_QUANTITY.get(rule_id)
    return AnalysisSpec(name, purpose, rule_id, R.definition(R.CURRENT_RULE_SET)["rules"][rule_id]["grain"], quantity,
                        CANONICAL_UNIT.get(Q.dimension(quantity)) if quantity else None, **kw)


SPECS: dict[str, AnalysisSpec] = {s.name: s for s in (
    _spec("documentary_vibration", "Documented vibration-velocity assertions (not physical observations).",
          DOCUMENTARY),
    _spec("physical_vibration", "Established recordings with a physically valid documented vibration value.",
          PHYSICAL_OBSERVATION),
    _spec("primary_ppv", "One maximum component PPV per event-receiver deployment.", PRIMARY),
    _spec("distance_vibration", "Primary PPV with one defensible receiver distance.", DISTANCE,
          required_variables=("distance_m",)),
    _spec("waveform_content", "Stored waveforms with named channels.", "waveform_signal/content"),
    _spec("waveform_sampled", "Sampled waveforms with a documented sampling rate.", "waveform_signal/sampled_signal"),
    _spec("waveform_physical", "Waveforms with a recognised physical unit on every channel (not a human verification).", "waveform_signal/physical_amplitude"),
    _spec("supplier_benchmark", "Independent supplier predictions paired with a qualified measurement.", BENCHMARK),
)}
