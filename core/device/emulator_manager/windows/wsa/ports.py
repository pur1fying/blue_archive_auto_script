"""WSA ADB port rule copied from the legacy address helper."""

from __future__ import annotations

from typing import Any

PORT = 58526
LOOPBACK_HOST = "127.0.0.1"


def adb_address(multi_instance: Any = None) -> str:
    """Return the WSA ADB address using the exact legacy truthiness rule.

    A non-None, non-empty value is kept verbatim as the host prefix
    (``f"{multi_instance}:58526"``), so ``0`` yields ``0:58526`` and whitespace is
    preserved. ``None`` or ``""`` yields ``127.0.0.1:58526``.
    """
    if multi_instance is not None and multi_instance != "":
        return f"{multi_instance}:{PORT}"
    return f"{LOOPBACK_HOST}:{PORT}"


get_adb_address = adb_address
