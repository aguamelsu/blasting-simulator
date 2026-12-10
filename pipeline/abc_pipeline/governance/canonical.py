"""Canonical serialisation (``cj1``) and canonical numbers - the basis of every hash in the governance layer.

* JSON, keys sorted, separators ``,`` and ``:`` without whitespace, UTF-8, no ASCII escaping;
* every string (keys included) Unicode NFC;
* allowed values: ``None``, ``bool``, ``int``, ``str``, lists, dicts with string keys. **Floats are refused**: a binary
  float must first be turned into text with :func:`num`, so a hash never depends on float formatting;
* dates/datetimes must be converted with :func:`iso` (datetimes must be timezone-aware and are rendered in UTC).

Canonical numbers (``num``):

* a ``float`` -> ``"f64:" + float.hex()`` (exact IEEE-754 binary64 value, platform independent); ``-0.0`` is
  normalised to ``0.0``; NaN -> ``"f64:nan"``, infinities -> ``"f64:inf"`` / ``"f64:-inf"``;
* an ``int`` (not bool) -> ``"int:<decimal>"``;
* a printed decimal stays text (it is evidence of precision: "2.50" and "2.5" differ) - pass it as a ``str``.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import unicodedata
from typing import Any

CANONICAL_VERSION = "cj1"


class CanonicalError(TypeError):
    """A value cannot be serialised canonically (e.g. a raw float)."""


def num(value: float | int | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise CanonicalError("a bool is not a number")
    if isinstance(value, int):
        return f"int:{value}"
    if isinstance(value, float):
        if math.isnan(value):
            return "f64:nan"
        if math.isinf(value):
            return "f64:inf" if value > 0 else "f64:-inf"
        if value == 0.0:
            value = 0.0                      # -0.0 -> 0.0
        return "f64:" + value.hex()
    raise CanonicalError(f"{type(value).__name__} is not a number")


def iso(value: dt.date | dt.datetime | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        if value.tzinfo is None:
            raise CanonicalError("naive datetime: canonical form needs a time zone")
        return value.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    if isinstance(value, dt.date):
        return value.isoformat()
    raise CanonicalError(f"{type(value).__name__} is not a date")


def _normalise(value: Any) -> Any:
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        raise CanonicalError("raw float in canonical data; convert it with canonical.num()")
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value)
    if isinstance(value, (list, tuple)):
        return [_normalise(v) for v in value]
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if not isinstance(k, str):
                raise CanonicalError(f"non-string key {k!r}")
            nk = unicodedata.normalize("NFC", k)
            if nk in out:
                raise CanonicalError(f"keys collide after NFC normalisation: {k!r}")
            out[nk] = _normalise(v)
        return out
    raise CanonicalError(f"{type(value).__name__} cannot be serialised canonically")


def dumps(value: Any) -> str:
    return json.dumps(_normalise(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def dumps_bytes(value: Any) -> bytes:
    return dumps(value).encode("utf-8")


def sha256_hex(data: bytes | str) -> str:
    return hashlib.sha256(data.encode("utf-8") if isinstance(data, str) else data).hexdigest()


def digest(value: Any) -> str:
    return sha256_hex(dumps_bytes(value))


def is_canonical_line(line: str) -> bool:
    """True when ``line`` is exactly the canonical serialisation of the JSON it contains."""
    try:
        return dumps(json.loads(line)) == line
    except (ValueError, CanonicalError):
        return False
