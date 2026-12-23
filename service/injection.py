"""Compatibility no-op hooks retained for legacy Android bootstrap wrappers.

All headless logging, Main initialization, Android embedded device/OCR paths,
and duration-aware Nemu swipe behavior now live natively in `core/` and `main.py`.
"""

from __future__ import annotations

from core.exception import RuntimeInitializationError


def prepare_service_imports() -> None:
    """No-op kept for callers expecting the legacy pre-import hook."""


def apply_startup_injections() -> None:
    """No-op kept for callers expecting the legacy startup hook."""


def apply_service_injections() -> None:
    """No-op kept for legacy Android bootstrap runtime wrappers."""


__all__ = [
    "RuntimeInitializationError",
    "prepare_service_imports",
    "apply_startup_injections",
    "apply_service_injections",
]
