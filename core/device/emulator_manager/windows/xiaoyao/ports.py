"""Xiaoyao (MEmu) ADB port formula copied from the legacy address helper."""

from __future__ import annotations

from typing import Any, Optional

BASE_PORT = 21503
MULTIPLIER = 10
MIN_INSTANCE_INDEX = 0
MAX_INSTANCE_INDEX = 4404


def adb_address(multi_instance: Optional[Any] = None) -> str:
    """Return the Xiaoyao ADB address for an instance index.

    ``None`` selects the default port 21503. Any other value is coerced with
    ``int()`` and must satisfy ``0 <= index <= 4404``; the port is
    ``index * 10 + 21503``. The legacy 0..4404 limit is copied exactly (including
    index 4404 producing port 65543). Out-of-range or non-numeric input raises
    ``ValueError("INVALID_INPUT")``.
    """
    if multi_instance is None:
        return f"127.0.0.1:{BASE_PORT}"
    try:
        index = int(multi_instance)
    except (TypeError, ValueError):
        raise ValueError("INVALID_INPUT") from None
    if index < MIN_INSTANCE_INDEX or index > MAX_INSTANCE_INDEX:
        raise ValueError("INVALID_INPUT")
    return f"127.0.0.1:{index * MULTIPLIER + BASE_PORT}"


get_adb_address = adb_address
