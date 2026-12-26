"""LDPlayer ADB port formula copied from the legacy control API.

The address is pure math over the instance index and is shared by LDPlayer 14
and LDPlayer 9: the same index therefore produces the same address for both
versions. Callers are responsible for knowing which installation the index
belongs to; this module never selects a version.
"""

from __future__ import annotations

from typing import Any

BASE_PORT = 5555


def resolve_index(multi_instance_number: Any) -> int:
    """Coerce an LDPlayer instance index with legacy-compatible conversions."""
    if multi_instance_number is None:
        return 0
    if multi_instance_number == 0:
        return 0
    try:
        return int(multi_instance_number)
    except (TypeError, ValueError):
        raise ValueError("INVALID_INPUT") from None


def adb_address(multi_instance_number: Any = 0) -> str:
    """Return ``127.0.0.1:5555`` for None/0, else ``127.0.0.1:{index*2+5555}``.

    The formula is version-agnostic; LDPlayer 14 and 9 share it.
    """
    index = resolve_index(multi_instance_number)
    return f"127.0.0.1:{index * 2 + BASE_PORT}"


get_adb_address = adb_address
