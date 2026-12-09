"""Unit labels and documented conversions.

Project standards: velocity in/s, frequency Hz, time s, distance m, pressure psi,
coordinates decimal degrees. Original values/units are always preserved next to
the standardised ones. Nothing here guesses a unit: an unknown unit label is
passed through unchanged with ``unit_standard = None`` and no numeric conversion.

Every entry documents its factor, so every conversion is auditable:

=========  ========  =========  ==========================================
original   standard  factor     note
=========  ========  =========  ==========================================
in/s       in/s      1          identity (project velocity standard)
mm/s       in/s      1/25.4     exact definition of the inch
Hz         Hz        1          identity
sps        Hz        1          samples per second = sampling frequency
sec / s    s         1          label normalisation only
f / ft     m         0.3048     exact definition of the foot (Instantel 'f')
m          m         1          identity
psi        psi       1          identity (project pressure standard)
=========  ========  =========  ==========================================

Units that are not on the project list but are preserved as documented
(g, in, volts, mv, dB(L), ratio) have no standardisation.
"""

from __future__ import annotations

# original label (lower-case) -> (standard label, factor, note)
CONVERSIONS: dict[str, tuple[str, float, str]] = {
    "in/s": ("in/s", 1.0, "none (identity)"),
    "mm/s": ("in/s", 1 / 25.4, "mm/s -> in/s, divide by 25.4"),
    "hz": ("Hz", 1.0, "none (identity)"),
    "sps": ("Hz", 1.0, "label only: samples per second = sampling frequency in Hz"),
    "sec": ("s", 1.0, "label only: 'sec' -> 's'"),
    "s": ("s", 1.0, "none (identity)"),
    "f": ("m", 0.3048, "feet -> metres, multiply by 0.3048"),
    "ft": ("m", 0.3048, "feet -> metres, multiply by 0.3048"),
    "m": ("m", 1.0, "none (identity)"),
    "psi": ("psi", 1.0, "none (identity)"),
    # Milestone 3 (document extractors) - labels as written in the Instantel/NOMIS/engineering documents
    "ms": ("s", 0.001, "milliseconds -> seconds, multiply by 0.001"),
    "milliseconds": ("s", 0.001, "milliseconds -> seconds, multiply by 0.001"),
    "pulg": ("in", 1.0, "label only: Spanish 'pulg' (pulgadas) -> 'in'"),
    "metros": ("m", 1.0, "label only: 'metros' -> 'm'"),
    "mts": ("m", 1.0, "label only: 'mts' -> 'm'"),
    "km/h": ("km/h", 1.0, "none (identity)"),
    "°c": ("degC", 1.0, "label only: degrees Celsius"),
    "hpa": ("hPa", 1.0, "none (identity)"),
    "%": ("%", 1.0, "none (identity)"),
    "ton/m3": ("t/m3", 1.0, "label only: tonnes per cubic metre (as documented 'Ton/m3')"),
    "m3": ("m3", 1.0, "none (identity)"),
    "m2": ("m2", 1.0, "none (identity)"),
    "kg": ("kg", 1.0, "none (identity)"),
    "cantidad": ("count", 1.0, "label only: Spanish 'cantidad' (count)"),
}

# Units kept as documented, without a project-standard counterpart.
PRESERVED = {"g", "in", "volts", "mv", "db(l)", "dbl", "db", "ratio", "v"}


def standardize(value: float | None, unit: str | None) -> tuple[float | None, str | None, str]:
    """Return (standardised value, standard unit, conversion note)."""
    if value is None or unit is None:
        return None, None, "not applicable"
    key = unit.strip().lower()
    if key in CONVERSIONS:
        std, factor, note = CONVERSIONS[key]
        return value * factor, std, note
    if key in PRESERVED:
        return value, unit.strip(), "none (unit preserved as documented; no project standard)"
    return None, None, f"unit {unit!r} not recognised; value preserved, not standardised"
