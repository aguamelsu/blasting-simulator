"""Physical quantities, documented unit rules and printed precision (M4C, rule set ``cm2``).

Quantities
----------
Every measurement item carries one quantity id. Quantities are never interchangeable: a comparison is numerical only
when both items carry the SAME documented quantity (and, for a component quantity, the same native component).
In particular ``max_component_ppv`` (largest of the component peaks) and ``peak_vector_sum`` (peak of the per-sample
vector magnitude) are different mathematical quantities: the vector-sum peak is >= every component peak and need not
occur at the same sample. A quantity whose definition the source does not document is ``*_unspecified`` with status
``undocumented``; such an item is never declared numerically equivalent to anything.

Units
-----
A unit is accepted only from the unit text documented with the value (``unit_original``). It is converted only by the
exact factors below (definitions, not measurements); anything else stays ``unrecognised`` and is never inferred from
neighbouring records, magnitude or instrument convention. The labels and factors agree with ``abc_pipeline.units``
(tested); this table adds the physical dimension and exact rational factors needed for exact decimal arithmetic.

Printed precision
-----------------
The printed resolution of a number is ``10**exponent`` of its decimal text ("0.0250" -> 1e-4, "12" -> 1,
"1.2e-3" -> 1e-4). It describes the rendering only - it is NOT instrument resolution and NOT physical uncertainty.
"""

from __future__ import annotations

import re
from decimal import Context, Decimal, InvalidOperation
from typing import Any

DEC = Context(prec=34)                    # exact for every factor used here (decimal128 precision)
NUMBER_TOKEN = re.compile(r"[-+]?\d+(?:[.,]\d+)?(?:[eE][-+]?\d+)?")
BARE_NUMBER = re.compile(r"\s*[-+]?\d+(?:[.,]\d+)?(?:[eE][-+]?\d+)?\s*")

# --------------------------------------------------------------------------- #
# Quantities
# --------------------------------------------------------------------------- #
# id -> (family, physical dimension, documented?, definition)
QUANTITIES: dict[str, tuple[str, str, bool, str]] = {
    "component_ppv": ("vibration_velocity", "velocity", True,
                      "peak particle velocity of ONE native geophone component: max |v(t)| on that channel"),
    "max_component_ppv": ("vibration_velocity", "velocity", True,
                          "largest of the component PPVs of one recording as reported by one source "
                          "(max over components of max |v_i(t)|); NOT the peak vector sum"),
    "peak_vector_sum": ("vibration_velocity", "velocity", True,
                        "peak of the per-sample vector magnitude max sqrt(sum_i v_i(t)^2); NOT the maximum "
                        "component PPV (it is >= every component peak and may occur at another sample)"),
    "vibration_velocity_unspecified": ("vibration_velocity", "velocity", False,
                                       "a vibration velocity whose definition (component, maximum component or "
                                       "vector sum) the source does not document"),
    "zero_crossing_frequency": ("frequency", "frequency", True, "zero-crossing frequency of one channel"),
    "dominant_frequency": ("frequency", "frequency", True, "dominant (FFT peak) frequency of one channel"),
    "frequency_unspecified": ("frequency", "frequency", False,
                              "a frequency whose definition (zero-crossing, FFT, other) the source does not document"),
    "peak_air_overpressure": ("air_overpressure", "pressure", True,
                              "peak air overpressure on a microphone channel (linear pressure)"),
    "air_overpressure_unspecified": ("air_overpressure", "pressure", False,
                                     "an air overpressure value whose definition the source does not document"),
    "peak_sound_level": ("sound_level", "sound_level", True, "peak sound level in decibels as labelled by the source"),
    "sound_level_unspecified": ("sound_level", "sound_level", False,
                                "a decibel value whose definition and weighting the source does not document"),
    "peak_acceleration": ("acceleration", "acceleration", True, "peak acceleration of one channel"),
    "peak_displacement": ("displacement", "displacement", True, "peak displacement of one channel"),
    "time_of_peak": ("time_of_peak", "time", True, "time of the peak of one channel relative to the trigger"),
}
COMPONENT_QUANTITIES = ("component_ppv", "zero_crossing_frequency", "dominant_frequency", "peak_acceleration",
                        "peak_displacement", "time_of_peak", "peak_air_overpressure", "peak_sound_level")

# instrument metric (deployment_measurements.metric) -> quantity; NOMIS 'Frequency' row does not state its definition
METRIC_QUANTITY = {
    "ppv": "component_ppv", "vector_sum": "peak_vector_sum", "zero_crossing_frequency": "zero_crossing_frequency",
    "dominant_frequency": "dominant_frequency", "reported_frequency": "frequency_unspecified",
    "peak_pressure": "peak_air_overpressure", "peak_sound_level": "peak_sound_level",
    "peak_acceleration": "peak_acceleration", "peak_displacement": "peak_displacement", "time_of_peak": "time_of_peak",
}
MICROPHONE_METRICS = ("peak_pressure", "peak_sound_level")

# engineering-document transcriptions (field_assertions) that state a measured value -> (quantity, sensor class)
TRANSCRIPTION_FIELDS = {
    "report.vibration_reading": ("vibration_velocity_unspecified", "geophone"),
    "report.vibration_frequency": ("frequency_unspecified", "geophone"),
    "report.air_overpressure": ("air_overpressure_unspecified", "microphone"),
    "report.air_overpressure_frequency": ("frequency_unspecified", "microphone"),
    "report.air_overpressure_db": ("sound_level_unspecified", "microphone"),
    "report.sound_level_db": ("sound_level_unspecified", "microphone"),
}
# M6 (method set cm4): values of a historical register. The field name carries what the column header defines.
REGISTER_FIELDS = {
    "register.vibration_velocity": ("vibration_velocity_unspecified", "geophone"),
    "register.max_component_ppv": ("max_component_ppv", "geophone"),
    "register.peak_vector_sum": ("peak_vector_sum", "geophone"),
    "register.frequency": ("frequency_unspecified", "geophone"),
    "register.sound_level_db": ("sound_level_unspecified", "microphone"),
}
# M6 (cm4): an instrument metric that states the maximum component PPV itself
DIRECT_METRICS = {"max_component_ppv": "max_component_ppv"}

# raw descriptive text kept next to a transcription (never interpreted)
QUALIFIER_FIELDS = {"report.vibration_reading": "report.vibration_axis_label"}


def family(quantity: str) -> str:
    return QUANTITIES[quantity][0]


def dimension(quantity: str) -> str:
    return QUANTITIES[quantity][1]


def documented(quantity: str) -> bool:
    return QUANTITIES[quantity][2]


def sensor_class(metric: str, channel: str) -> str:
    c = channel.lower()
    if metric in MICROPHONE_METRICS or c.startswith("mic") or "overpressure" in c:
        return "microphone"
    return "geophone"


# --------------------------------------------------------------------------- #
# Units (exact rational factors: canonical = value * num / den)
# --------------------------------------------------------------------------- #
# label (lower case) -> (canonical unit, dimension, num, den, note)
UNIT_RULES: dict[str, tuple[str, str, str, str, str]] = {
    "in/s": ("in/s", "velocity", "1", "1", "identity"),
    "mm/s": ("in/s", "velocity", "1", "25.4", "mm/s -> in/s: divide by 25.4 (exact definition of the inch)"),
    "hz": ("Hz", "frequency", "1", "1", "identity"),
    "s": ("s", "time", "1", "1", "identity"),
    "sec": ("s", "time", "1", "1", "label only: 'sec' -> 's'"),
    "ms": ("s", "time", "1", "1000", "milliseconds -> seconds: divide by 1000"),
    "milliseconds": ("s", "time", "1", "1000", "milliseconds -> seconds: divide by 1000"),
    "psi": ("psi", "pressure", "1", "1", "identity"),
    "g": ("g", "acceleration", "1", "1", "identity (g as labelled by the instrument)"),
    "in": ("in", "displacement", "1", "1", "identity"),
    "pulg": ("in", "displacement", "1", "1", "label only: Spanish 'pulg' -> 'in'"),
    "db(l)": ("dB(L)", "sound_level", "1", "1", "identity (linear weighting as labelled)"),
    "dbl": ("dB(L)", "sound_level", "1", "1", "label only: 'dBL' -> 'dB(L)'"),
    "db": ("dB[weighting undocumented]", "sound_level", "1", "1",
           "identity; frequency weighting not documented, so not interchangeable with dB(L)"),
}


def unit_rule(label: str | None) -> tuple[str, str, Decimal, Decimal, str] | None:
    """(canonical unit, dimension, num, den, note) for a documented unit label; None when not recognised."""
    if label is None or not label.strip():
        return None
    r = UNIT_RULES.get(label.strip().lower())
    if r is None:
        return None
    return r[0], r[1], Decimal(r[2]), Decimal(r[3]), r[4]


def to_canonical(value: Decimal, num: Decimal, den: Decimal) -> Decimal:
    if num == 1 and den == 1:
        return value
    return DEC.divide(DEC.multiply(value, num), den)


# --------------------------------------------------------------------------- #
# Printed numbers
# --------------------------------------------------------------------------- #
def printed_token(text: str | None) -> str | None:
    """First numeric token of a printed text (decimal comma accepted, as by the M3 extractors)."""
    if not text:
        return None
    m = NUMBER_TOKEN.search(text)
    return m.group(0).replace(",", ".") if m else None


def parse_decimal(token: str | None) -> Decimal | None:
    if token is None:
        return None
    try:
        d = Decimal(token)
    except InvalidOperation:
        return None
    return d if d.is_finite() else None


def resolution_exponent(d: Decimal) -> int:
    """Exponent e of the last printed digit: the printed resolution is 10**e ("0.0250" -> -4)."""
    return int(d.as_tuple().exponent)


def printed_resolution(d: Decimal) -> Decimal:
    return Decimal(1).scaleb(resolution_exponent(d))


def is_bare_number(text: str | None) -> bool:
    return bool(text) and bool(BARE_NUMBER.fullmatch(text))


def dec_text(d: Decimal | None) -> str | None:
    """Canonical text of a computed decimal (no exponent noise beyond what is needed)."""
    if d is None:
        return None
    return format(d.normalize(DEC), "f") if d != 0 else "0"


def definition() -> dict[str, Any]:
    return {"quantities": {k: {"family": v[0], "dimension": v[1], "documented": v[2], "definition": v[3]}
                           for k, v in QUANTITIES.items()},
            "component_quantities": list(COMPONENT_QUANTITIES), "metric_quantity": dict(METRIC_QUANTITY),
            "microphone_metrics": list(MICROPHONE_METRICS),
            "transcription_fields": {k: list(v) for k, v in TRANSCRIPTION_FIELDS.items()},
            "qualifier_fields": dict(QUALIFIER_FIELDS),
            "unit_rules": {k: list(v) for k, v in UNIT_RULES.items()},
            "printed_resolution": "10**exponent of the printed decimal text (Python decimal exponent)",
            "arithmetic": "exact decimal, context precision 34"}
