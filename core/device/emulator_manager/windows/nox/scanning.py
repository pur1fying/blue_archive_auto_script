"""Nox scanning placeholder.

The legacy backend listed nox.exe among known process names but never had a
usable Nox ADB address handler. This package intentionally performs no process
inspection and never guesses an address.
"""

from __future__ import annotations

from typing import Any, List


def scan_running() -> List[Any]:
    """Return an empty list; Nox running-instance scanning is not implemented."""
    return []
