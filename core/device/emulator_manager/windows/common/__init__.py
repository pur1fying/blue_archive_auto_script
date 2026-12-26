"""Shared mechanical tools and pure contracts for Windows emulator packages.

This package contains only generic OS/process helpers, the shared instance-number
invariant, and minimal structural protocols. Emulator-specific commands, paths,
timeouts, and response interpretation live in each provider package.
"""

from .contracts import AdbAddressProvider
from .process import (
    PROCESS_SNAPSHOT_TTL,
    find_pids_by_cmdline,
    get_command_line_arguments_by_pid,
    get_command_line_by_pid,
    get_exe_path_by_pid,
    get_process_snapshot,
    invalidate_process_snapshot,
    iter_processes,
    normalize_command_line,
    prefetch_process_details,
    run_process,
    terminate_pid,
)
from .validation import coerce_instance_number

__all__ = [
    "AdbAddressProvider",
    "PROCESS_SNAPSHOT_TTL",
    "coerce_instance_number",
    "find_pids_by_cmdline",
    "get_command_line_arguments_by_pid",
    "get_command_line_by_pid",
    "get_exe_path_by_pid",
    "get_process_snapshot",
    "invalidate_process_snapshot",
    "iter_processes",
    "normalize_command_line",
    "prefetch_process_details",
    "run_process",
    "terminate_pid",
]
