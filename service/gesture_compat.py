"""Compatibility no-op shim; `NemuControl.swipe` now honors durations natively."""

from __future__ import annotations


def install_gesture_compat() -> None:
    """No-op kept for callers expecting the legacy gesture patch entry point."""


__all__ = ["install_gesture_compat"]
