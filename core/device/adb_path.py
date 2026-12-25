"""Fallback ADB executable discovery for macOS GUI launches.

When BAAS is launched from Finder/Dock or a bundled macOS app, ``PATH`` often
contains only ``/usr/bin:/bin:/usr/sbin:/sbin`` and ``adbutils`` ships no
bundled macOS ``adb`` binary. Probing standard macOS install locations and
populating ``ADBUTILS_ADB_PATH`` lets ``adbutils`` resolve ``adb`` without
overriding explicit user configuration or altering Windows/Linux behavior.
"""

import os
import posixpath
import shutil
import sys
from typing import List, Mapping, Optional

_MACOS_MUMU_ADB_RELPATHS = (
    posixpath.join(
        "MuMuPlayer.app",
        "Contents",
        "MacOS",
        "MuMuEmulator.app",
        "Contents",
        "MacOS",
        "tools",
        "adb",
    ),
    posixpath.join("MuMuPlayer.app", "Contents", "MacOS", "tools", "adb"),
    posixpath.join(
        "MuMuPlayerPro.app",
        "Contents",
        "MacOS",
        "MuMuEmulator.app",
        "Contents",
        "MacOS",
        "tools",
        "adb",
    ),
    posixpath.join("MuMuPlayerPro.app", "Contents", "MacOS", "tools", "adb"),
)


def _is_executable_file(path: str) -> bool:
    return bool(path) and os.path.isfile(path) and os.access(path, os.X_OK)


def _expand_macos_home(path: str, home: str) -> str:
    if not home:
        return path
    if path == "~":
        return home
    if path.startswith("~/"):
        return posixpath.join(home, path[2:])
    return path


def get_macos_adb_candidates(
    home: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
) -> List[str]:
    """Return ordered fallback ``adb`` candidate paths on macOS."""
    resolved_home = home if home is not None else os.path.expanduser("~")
    resolved_env = env if env is not None else os.environ

    candidates: List[str] = [
        "/opt/homebrew/bin/adb",
        "/usr/local/bin/adb",
    ]

    for sdk_var in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        sdk_root = resolved_env.get(sdk_var, "").strip()
        if sdk_root:
            expanded = _expand_macos_home(sdk_root, resolved_home)
            candidates.append(posixpath.join(expanded, "platform-tools", "adb"))

    if resolved_home:
        candidates.append(
            posixpath.join(resolved_home, "Library", "Android", "sdk", "platform-tools", "adb")
        )

    app_roots = ["/Applications"]
    if resolved_home:
        app_roots.append(posixpath.join(resolved_home, "Applications"))

    for app_root in app_roots:
        for relpath in _MACOS_MUMU_ADB_RELPATHS:
            candidates.append(posixpath.join(app_root, relpath))

    return list(dict.fromkeys(candidates))


def ensure_adb_path() -> Optional[str]:
    """Ensure ``ADBUTILS_ADB_PATH`` can resolve ``adb`` on macOS GUI launches.

    Never overrides an explicit ``ADBUTILS_ADB_PATH`` or an ``adb`` already
    present on ``PATH``, and never mutates the environment on Windows/Linux.
    """
    explicit = os.environ.get("ADBUTILS_ADB_PATH")
    if explicit:
        return explicit

    in_path = shutil.which("adb")
    if in_path and _is_executable_file(in_path):
        return in_path

    if sys.platform != "darwin":
        return None

    for candidate in get_macos_adb_candidates():
        if _is_executable_file(candidate):
            os.environ["ADBUTILS_ADB_PATH"] = candidate
            return candidate

    return None
