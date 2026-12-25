"""Read-only liveness probe for a running Windows Subsystem for Android (WSA).

WSA exposes ADB over TCP on the fixed loopback endpoint ``127.0.0.1:58526``
while the subsystem is running with developer mode enabled. Unlike the other
Windows emulator providers there is no per-instance process or command line to
inspect, so liveness is a single short TCP connect to that fixed endpoint.

Before any socket connect, the probe runs the read-only installation detection
(``detect_installation(include_powershell=False)``). When WSA is definitively
not installed the probe is skipped and no connection is attempted; when WSA is
installed, or when installation detection is ``unknown`` or raises (absence
cannot be proven), the existing TCP connect probe runs unchanged. The probe
only connects and immediately closes the socket: it sends no data, runs no
``adb`` or shell command, and never starts, stops, or configures WSA.
"""

from __future__ import annotations

import socket
from dataclasses import dataclass
from typing import List

from . import ports
from .detection import STATUS_NOT_INSTALLED, detect_installation

PROBE_TIMEOUT = 0.5


@dataclass(frozen=True)
class RunningWSA:
    """One live WSA instance represented by its fixed default ADB endpoint."""

    adb_address: str
    host: str
    port: int


def _endpoint_accepts_connections(host: str, port: int, timeout: float) -> bool:
    """Return True when one read-only TCP connect to host:port succeeds."""
    connection = None
    try:
        connection = socket.create_connection((host, port), timeout=timeout)
        return True
    except OSError:
        return False
    except Exception:
        return False
    finally:
        if connection is not None:
            try:
                connection.close()
            except Exception:
                pass


def scan_running() -> List[RunningWSA]:
    """Probe the fixed WSA ADB endpoint and return a live instance entry.

    Installation detection runs first as a gate: a definitively
    ``not_installed`` result returns an empty list immediately without
    attempting a socket connect. An ``installed`` or ``unknown`` result, or a
    detection error (absence cannot be proven), falls through to the existing
    liveness probe: one short TCP connect to ``127.0.0.1:58526`` (see
    ``ports.py``). No data is sent, ``adb`` is not invoked, and the connection
    is closed immediately. Timeouts, refused connections, and any other error
    are treated as "not running", so the result is either one
    :class:`RunningWSA` for the fixed default address or an empty list. This
    function never raises.
    """
    try:
        installation = detect_installation(include_powershell=False)
    except Exception:
        installation = None
    if installation is not None and installation.status == STATUS_NOT_INSTALLED:
        return []
    try:
        host = ports.LOOPBACK_HOST
        port = ports.PORT
        address = ports.adb_address(None)
        if not _endpoint_accepts_connections(host, port, PROBE_TIMEOUT):
            return []
        return [RunningWSA(adb_address=address, host=host, port=port)]
    except Exception:
        return []
