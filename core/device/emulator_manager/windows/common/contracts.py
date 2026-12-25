"""Minimal structural contracts shared across emulator runtime packages."""

from __future__ import annotations

from typing import Optional, Protocol, runtime_checkable


@runtime_checkable
class AdbAddressProvider(Protocol):
    """An object that can report an ADB address for one emulator instance."""

    def adb_address(self) -> Optional[str]:
        """Return the instance ADB address, or None when it is unavailable."""
        ...
