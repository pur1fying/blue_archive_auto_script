"""Nox (yeshen) ADB port formula copied from the legacy address helper."""

from __future__ import annotations

from typing import Any, Optional

BASE_PORT = 62023
DEFAULT_PORT = 62001


def adb_address(multi_instance: Optional[Any] = None) -> str:
    """Return the Nox ADB address for an instance number.

    ``None`` and blank strings select the default instance 1, which uses port
    62001. Any other value is coerced with ``int()`` as in the legacy helper:
    instance 1 maps to 62001 and every other number maps to ``62023 + n``. The
    resulting port must be in 0..65535, otherwise ``ValueError("INVALID_INPUT")``
    is raised. Invalid non-numeric input also raises ``ValueError("INVALID_INPUT")``.
    """
    if multi_instance is None or (
        isinstance(multi_instance, str) and not multi_instance.strip()
    ):
        number = 1
    else:
        try:
            number = int(multi_instance)
        except (TypeError, ValueError):
            raise ValueError("INVALID_INPUT") from None
    port = DEFAULT_PORT if number == 1 else BASE_PORT + number
    if port < 0 or port > 65535:
        raise ValueError("INVALID_INPUT")
    return f"127.0.0.1:{port}"


get_adb_address = adb_address
