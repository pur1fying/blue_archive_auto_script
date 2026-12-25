"""Shared input invariants for emulator instance numbers."""

from __future__ import annotations

from typing import Any


def coerce_instance_number(value: Any, label: str = "MuMu instance number") -> int:
    """Coerce an instance number using the MuMu blueprint rules.

    ``None`` selects instance ``0``. Booleans are rejected. Integers are accepted
    as-is. Strings are stripped and parsed as base-10 integers; empty strings and
    other types are rejected. Negative numbers are rejected. Error messages start
    with ``Invalid <label>:`` so each provider can supply its own label while the
    default stays compatible with the MuMu blueprint.
    """
    if value is None:
        return 0
    if isinstance(value, bool):
        raise ValueError(f"Invalid {label}: bool is not accepted")
    if isinstance(value, int):
        number = value
    elif isinstance(value, str):
        text = value.strip()
        if not text:
            raise ValueError(f"Invalid {label}: empty string")
        try:
            number = int(text, 10)
        except ValueError:
            raise ValueError(f"Invalid {label}: {value!r}") from None
    else:
        raise ValueError(f"Invalid {label}: {value!r}")
    if number < 0:
        raise ValueError(f"Invalid {label}: {value!r} (must be non-negative)")
    return number
