"""Mathematical and physical validity of one represented value (rule set ``er3``).

The function reads a measurement item and says what its number can be used for. It never changes, repairs or removes a
value: the original stays in the evidence tables whatever the verdict.

* documented magnitudes (peak particle velocity, vector sum, frequency, peak pressure / acceleration / displacement)
  are finite and non-negative;
* a velocity or pressure whose definition the source does not document cannot be assumed to be a magnitude, so a
  negative value is not established rather than invalid;
* logarithmic levels and times relative to the trigger are signed (so are waveform samples, which are not items);
* a zero transcribed from a document may be a placeholder. An instrument's or a derivation's zero is a magnitude."""

from __future__ import annotations

import math
from decimal import Decimal, InvalidOperation
from typing import Any

VALID = "valid"
NO_VALUE = "no_value"
UNPARSEABLE = "unparseable"
NON_FINITE = "non_finite"
NEGATIVE = "negative_magnitude"
NEGATIVE_UNDOCUMENTED = "negative_undocumented"
ZERO_UNCONFIRMED = "zero_unconfirmed"
INVALID = frozenset({UNPARSEABLE, NON_FINITE, NEGATIVE})

NONNEGATIVE = frozenset({
    "component_ppv", "max_component_ppv", "peak_vector_sum", "zero_crossing_frequency", "dominant_frequency",
    "frequency_unspecified", "peak_air_overpressure", "peak_acceleration", "peak_displacement"})
UNDOCUMENTED_SIGN = frozenset({"vibration_velocity_unspecified", "air_overpressure_unspecified"})
SIGNED = frozenset({"peak_sound_level", "sound_level_unspecified", "time_of_peak"})

# items transcribed from a document by a person or a report, as opposed to read from an instrument or computed
DOCUMENTARY_ROLES = frozenset({"engineering_transcription", "historical_register_transcription"})


def value_status(item: dict[str, Any]) -> str:
    """One of the status constants for the value of a measurement item (its own value only, not its components')."""
    numbers = [v for v in (item["value_original_f64"], item["value_canonical"]) if v is not None]
    text = item["value_canonical_text"] if item["value_canonical_text"] is not None else item["value_text"]
    if not numbers and text is None:
        return NO_VALUE
    if any(not math.isfinite(v) for v in numbers):
        return NON_FINITE
    if text is not None:
        try:
            parsed = Decimal(text)
        except InvalidOperation:
            return UNPARSEABLE
        if not parsed.is_finite():
            return NON_FINITE
        numbers = [*numbers, parsed]
    quantity = item["quantity_id"]
    if quantity not in SIGNED and any(v < 0 for v in numbers):
        return NEGATIVE if quantity in NONNEGATIVE else NEGATIVE_UNDOCUMENTED
    if quantity != "time_of_peak" and item["evidence_role"] in DOCUMENTARY_ROLES and all(v == 0 for v in numbers):
        return ZERO_UNCONFIRMED
    return VALID
