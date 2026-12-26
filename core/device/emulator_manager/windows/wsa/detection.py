"""Read-only detection of Windows Subsystem for Android (WSA) installations.

WSA is deprecated and this package keeps runtime support to ADB address
calculation only. Installation detection is pure-Python, read-only registry
probing plus ``AppxManifest.xml`` identity validation. The port 58526, process
names, and user-data directories are never treated as install proof.

Probe order:

1. HKLM ``SYSTEM\\CurrentControlSet\\Services\\WsaService`` value ``ImagePath``
   (REG_SZ / REG_EXPAND_SZ), unquoted and, only for REG_EXPAND_SZ, expanded,
   deriving the package root by taking ``dirname`` twice from
   ``<root>\\WsaService\\WsaService.exe``.
2. HKCU ``Software\\Microsoft\\Windows\\CurrentVersion\\App Paths\\WsaClient.exe``
   default value, deriving the package root from ``<root>\\WsaClient\\WsaClient.exe``.
3. HKCU ``Software\\Classes\\Local Settings\\Software\\Microsoft\\Windows\\
   CurrentVersion\\AppModel\\Repository\\Packages`` subkeys starting with
   ``MicrosoftCorporationII.WindowsSubsystemForAndroid_`` and their
   ``PackageRootFolder`` value (catches per-user Store installs and dev-mode
   loose registrations).
4. Optional PowerShell 5.1 (``powershell.exe``, not ``pwsh``)
   ``Get-AppxPackage -AllUsers`` fallback, disabled by default because it is
   unreliable and can fail with access denied in restricted environments. When
   enabled, any error or timeout yields ``unknown``, never ``not_installed``.

Every candidate root must contain a readable ``AppxManifest.xml`` whose
namespace-agnostic ``Identity`` element has
``Name == "MicrosoftCorporationII.WindowsSubsystemForAndroid"``. A validated
match yields ``installed``. A registry candidate whose derived root has no
``AppxManifest.xml`` is non-fatal stale evidence: the final status stays
``not_installed`` when nothing validates and the stale note is reported in
``warnings``. Probes that complete with no match and no errors yield
``not_installed``. Permission failures, unreadable/malformed manifests, or
other genuine read/parse errors that leave uncertainty yield ``unknown`` with
warnings.

This layout mirrors the integration practice of WSA Pacman / WSAPatch style
packaging (machine service image, per-user App Paths, and per-user AppModel
repository entries). All calls are read-only and safe; non-Windows hosts return
``unknown``.
"""

from __future__ import annotations

import errno
import json
import os
import platform
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, replace
from typing import Any, Dict, List, Optional, Tuple

from ..common import process as process_tools

try:
    import winreg
except ImportError:  # pragma: no cover - only reachable on non-Windows hosts
    winreg = None  # type: ignore[assignment]

WSA_PACKAGE_NAME = "MicrosoftCorporationII.WindowsSubsystemForAndroid"

STATUS_INSTALLED = "installed"
STATUS_NOT_INSTALLED = "not_installed"
STATUS_UNKNOWN = "unknown"

SOURCE_SERVICE_IMAGE_PATH = "service_image_path"
SOURCE_APP_PATHS = "app_paths"
SOURCE_APPX_REPOSITORY = "appx_repository"
SOURCE_POWERSHELL_GET_APPXPACKAGE = "powershell_get_appxpackage"

SCOPE_MACHINE = "machine"
SCOPE_USER = "user"
SCOPE_ALL_USERS = "all_users"

SERVICE_REGISTRY_KEY = r"SYSTEM\CurrentControlSet\Services\WsaService"
SERVICE_IMAGE_PATH_VALUE = "ImagePath"
APP_PATHS_REGISTRY_KEY = (
    r"Software\Microsoft\Windows\CurrentVersion\App Paths\WsaClient.exe"
)
APPX_REPOSITORY_REGISTRY_KEY = (
    r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion"
    r"\AppModel\Repository\Packages"
)
PACKAGE_ROOT_FOLDER_VALUE = "PackageRootFolder"
MANIFEST_FILE_NAME = "AppxManifest.xml"

POWERSHELL_EXECUTABLE = "powershell.exe"
POWERSHELL_TIMEOUT = 15.0
_MAX_SUBKEYS = 100000
_ERROR_FILE_NOT_FOUND = 2
_ERROR_NO_MORE_ITEMS = 259


@dataclass(frozen=True)
class WsaInstallation:
    """Tri-state WSA installation result with read-only evidence fields."""

    status: str
    source: Optional[str] = None
    scope: Optional[str] = None
    install_location: Optional[str] = None
    package_full_name: Optional[str] = None
    package_family_name: Optional[str] = None
    version: Optional[str] = None
    architecture: Optional[str] = None
    warnings: Tuple[str, ...] = ()

    @property
    def installed(self) -> Optional[bool]:
        """True for installed, False for not_installed, and None for unknown."""
        if self.status == STATUS_INSTALLED:
            return True
        if self.status == STATUS_NOT_INSTALLED:
            return False
        return None


@dataclass(frozen=True)
class _ManifestIdentity:
    """Identity fields read from a validated WSA AppxManifest.xml."""

    version: Optional[str]
    architecture: Optional[str]


@dataclass(frozen=True)
class _ManifestCheck:
    """Outcome of validating one candidate root's AppxManifest.xml."""

    identity: Optional[_ManifestIdentity] = None
    error: Optional[str] = None
    missing: bool = False


def _current_system() -> str:
    return platform.system()


def _optional_text(value: Any) -> Optional[str]:
    if isinstance(value, str):
        text = value.strip()
        return text or None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return None


def _is_missing_error(exc: BaseException) -> bool:
    """Return True for registry lookup misses, which are not probe errors."""
    if isinstance(exc, (FileNotFoundError, KeyError)):
        return True
    if getattr(exc, "winerror", None) == _ERROR_FILE_NOT_FOUND:
        return True
    return getattr(exc, "errno", None) == errno.ENOENT


def _is_enumeration_end(exc: BaseException) -> bool:
    """Return True when EnumKey reports that no more subkeys are available."""
    if isinstance(exc, (FileNotFoundError, StopIteration, IndexError)):
        return True
    winerror = getattr(exc, "winerror", None)
    if winerror == _ERROR_NO_MORE_ITEMS:
        return True
    if winerror is None and isinstance(exc, OSError) and not isinstance(exc, PermissionError):
        return True
    return False


def _open_key(module: Any, root_name: str, key_path: str) -> Any:
    hkey = getattr(module, root_name)
    open_key = module.OpenKey
    key_read = getattr(module, "KEY_READ", None)
    if key_read is None:
        return open_key(hkey, key_path)
    try:
        return open_key(hkey, key_path, 0, key_read)
    except TypeError:
        return open_key(hkey, key_path)


def _close_key(module: Any, key: Any) -> None:
    close_key = getattr(module, "CloseKey", None)
    if close_key is not None:
        try:
            close_key(key)
        except Exception:
            pass


def _string_value_types(module: Any) -> Optional[Tuple[int, ...]]:
    types: List[int] = []
    for name in ("REG_SZ", "REG_EXPAND_SZ"):
        value = getattr(module, name, None)
        if isinstance(value, int) and not isinstance(value, bool):
            types.append(value)
    return tuple(types) if types else None


def _read_string_value(
    root_name: str,
    key_path: str,
    value_name: str,
    allowed_types: Optional[Tuple[int, ...]],
    expand: bool,
    label: str,
) -> Tuple[Optional[str], Optional[str]]:
    """Read one registry string value.

    Returns ``(value, warning)``. A missing key or value is a clean miss
    ``(None, None)``. An access error, unexpected value type, or non-string value
    returns a warning so the final status becomes unknown unless another probe
    proves installation. Environment variables are expanded only when ``expand``
    is true and the returned registry value type equals the module's
    ``REG_EXPAND_SZ`` constant; REG_SZ values (and values without type
    information) are used literally.
    """
    module = winreg
    if module is None:
        return None, f"{label}: Windows registry module is unavailable"
    key = None
    try:
        try:
            key = _open_key(module, root_name, key_path)
        except Exception as exc:
            if _is_missing_error(exc):
                return None, None
            return None, f"{label}: cannot open registry key: {exc}"
        try:
            raw_result = module.QueryValueEx(key, value_name)
        except Exception as exc:
            if _is_missing_error(exc):
                return None, None
            return None, f"{label}: cannot read value {value_name!r}: {exc}"
    finally:
        if key is not None:
            _close_key(module, key)
    if isinstance(raw_result, tuple) and len(raw_result) >= 2:
        value, value_type = raw_result[0], raw_result[1]
    else:
        value, value_type = raw_result, None
    if allowed_types is not None and value_type is not None and value_type not in allowed_types:
        return None, f"{label}: unexpected registry value type {value_type!r}"
    if not isinstance(value, str):
        return None, f"{label}: expected string value, got {type(value).__name__}"
    if expand:
        expand_type = getattr(module, "REG_EXPAND_SZ", None)
        if (
            expand_type is not None
            and value_type is not None
            and value_type == expand_type
        ):
            try:
                value = os.path.expandvars(value)
            except Exception as exc:
                return None, f"{label}: cannot expand environment variables: {exc}"
    return value, None


def _enumerate_subkeys(
    root_name: str, key_path: str
) -> Tuple[List[str], Optional[str]]:
    """Enumerate direct subkey names of one key; return warnings on real errors."""
    module = winreg
    if module is None:
        return [], "Appx repository: Windows registry module is unavailable"
    enum_key = getattr(module, "EnumKey", None)
    if enum_key is None:
        return [], "Appx repository: registry EnumKey is unavailable"
    key = None
    names: List[str] = []
    try:
        try:
            key = _open_key(module, root_name, key_path)
        except Exception as exc:
            if _is_missing_error(exc):
                return [], None
            return [], f"Appx repository: cannot open registry key: {exc}"
        index = 0
        while index < _MAX_SUBKEYS:
            try:
                name = enum_key(key, index)
            except Exception as exc:
                if _is_enumeration_end(exc):
                    break
                return names, f"Appx repository: cannot enumerate subkeys: {exc}"
            index += 1
            if not isinstance(name, str):
                break
            if name:
                names.append(name)
        else:
            return names, "Appx repository: subkey enumeration exceeded safety limit"
        return names, None
    finally:
        if key is not None:
            _close_key(module, key)


def _extract_executable_path(raw: Any) -> Optional[str]:
    """Strip quotes and trailing arguments from a registry executable path."""
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    if text.startswith('"'):
        end = text.find('"', 1)
        if end != -1:
            text = text[1:end]
        else:
            text = text.strip('"')
    else:
        match = re.search(r"(?i)\.exe(?=\s|$)", text)
        if match is not None and match.end() < len(text):
            text = text[: match.end()]
    text = text.strip().strip('"').strip()
    if text.startswith("\\??\\"):
        text = text[4:]
    return text or None


def _derive_package_root(executable_path: Optional[str]) -> Optional[str]:
    """Derive the package root by taking dirname twice from a component exe."""
    if not executable_path:
        return None
    component_dir = os.path.dirname(executable_path)
    if not component_dir:
        return None
    package_root = os.path.dirname(component_dir)
    if not package_root:
        return None
    try:
        return os.path.normpath(package_root)
    except Exception:
        return package_root


def _normalize_directory_path(raw: Any) -> Optional[str]:
    """Normalize a registry or PowerShell directory path without env expansion."""
    if not isinstance(raw, str):
        return None
    text = raw.strip().strip('"').strip()
    if not text:
        return None
    if text.startswith("\\??\\"):
        text = text[4:]
    try:
        text = os.path.normpath(text)
    except Exception:
        pass
    return text or None


def _local_name(tag: Any) -> str:
    if not isinstance(tag, str):
        return ""
    if "}" in tag:
        return tag.rsplit("}", 1)[-1]
    return tag


def _find_identity(root: ET.Element) -> Optional[ET.Element]:
    """Find the ``Identity`` element regardless of XML namespace."""
    for child in list(root):
        if _local_name(child.tag) == "Identity":
            return child
    for element in root.iter():
        if element is not root and _local_name(element.tag) == "Identity":
            return element
    return None


def _read_wsa_manifest(
    package_root: str, label: str
) -> _ManifestCheck:
    """Validate ``<package_root>\\AppxManifest.xml`` for the WSA package identity.

    A missing manifest sets ``missing=True`` so callers can record a non-fatal
    stale-evidence note. A manifest whose Identity.Name differs from the WSA
    package name is a clean non-match with neither identity nor error. Read
    failures and XML parse errors set ``error``.
    """
    if not isinstance(package_root, str) or not package_root.strip():
        return _ManifestCheck(error=f"{label}: empty package root")
    manifest_path = os.path.join(package_root, MANIFEST_FILE_NAME)
    try:
        exists = os.path.isfile(manifest_path)
    except Exception as exc:
        return _ManifestCheck(error=f"{label}: cannot inspect AppxManifest.xml: {exc}")
    if not exists:
        return _ManifestCheck(missing=True)
    try:
        with open(manifest_path, "rb") as file:
            content = file.read()
    except FileNotFoundError:
        return _ManifestCheck(missing=True)
    except Exception as exc:
        return _ManifestCheck(error=f"{label}: cannot read AppxManifest.xml: {exc}")
    try:
        root = ET.fromstring(content)
    except Exception as exc:
        return _ManifestCheck(error=f"{label}: cannot parse AppxManifest.xml: {exc}")
    identity = _find_identity(root)
    if identity is None:
        return _ManifestCheck()
    name = identity.get("Name")
    if not isinstance(name, str) or name.strip() != WSA_PACKAGE_NAME:
        return _ManifestCheck()
    version = _optional_text(identity.get("Version"))
    architecture = _optional_text(identity.get("ProcessorArchitecture"))
    return _ManifestCheck(
        identity=_ManifestIdentity(version=version, architecture=architecture)
    )


def _family_from_package_full_name(package_full_name: Optional[str]) -> Optional[str]:
    if not isinstance(package_full_name, str):
        return None
    parts = package_full_name.split("_")
    if len(parts) >= 5 and parts[0] and parts[-1]:
        return f"{parts[0]}_{parts[-1]}"
    return None


def _version_arch_from_package_full_name(
    package_full_name: Optional[str],
) -> Tuple[Optional[str], Optional[str]]:
    if not isinstance(package_full_name, str):
        return None, None
    parts = package_full_name.split("_")
    if len(parts) >= 5:
        return parts[1] or None, parts[2] or None
    return None, None


def _probe_service_image_path(
) -> Tuple[Optional[WsaInstallation], List[str], List[str]]:
    """Probe the machine WsaService ImagePath registry value.

    Returns ``(installation, errors, stale_notes)``. A present value whose
    derived root lacks AppxManifest.xml yields a non-fatal stale note instead of
    an error.
    """
    errors: List[str] = []
    stale_notes: List[str] = []
    module = winreg
    if module is None:
        return (
            None,
            ["WsaService ImagePath: Windows registry module is unavailable"],
            stale_notes,
        )
    raw_value, error = _read_string_value(
        "HKEY_LOCAL_MACHINE",
        SERVICE_REGISTRY_KEY,
        SERVICE_IMAGE_PATH_VALUE,
        _string_value_types(module),
        True,
        "WsaService ImagePath",
    )
    if error is not None:
        errors.append(error)
    if raw_value is None:
        return None, errors, stale_notes
    executable_path = _extract_executable_path(raw_value)
    package_root = _derive_package_root(executable_path)
    if not package_root:
        stale_notes.append(
            f"Stale WsaService ImagePath evidence in HKLM\\{SERVICE_REGISTRY_KEY}: "
            f"ImagePath={raw_value!r} does not resolve to a package root"
        )
        return None, errors, stale_notes
    check = _read_wsa_manifest(package_root, "WsaService package root")
    if check.error is not None:
        errors.append(check.error)
    if check.identity is not None:
        installation = WsaInstallation(
            status=STATUS_INSTALLED,
            source=SOURCE_SERVICE_IMAGE_PATH,
            scope=SCOPE_MACHINE,
            install_location=package_root,
            version=check.identity.version,
            architecture=check.identity.architecture,
        )
        return installation, errors, stale_notes
    if check.missing:
        stale_notes.append(
            f"Stale WsaService ImagePath evidence in HKLM\\{SERVICE_REGISTRY_KEY}: "
            f"{os.path.join(package_root, MANIFEST_FILE_NAME)} is missing "
            f"(ImagePath={raw_value!r})"
        )
    return None, errors, stale_notes


def _probe_app_paths() -> Tuple[Optional[WsaInstallation], List[str], List[str]]:
    """Probe the per-user WsaClient.exe App Paths default value.

    Returns ``(installation, errors, stale_notes)``. A present value whose
    derived root lacks AppxManifest.xml yields a non-fatal stale note.
    """
    errors: List[str] = []
    stale_notes: List[str] = []
    module = winreg
    if module is None:
        return (
            None,
            ["WsaClient.exe App Paths: Windows registry module is unavailable"],
            stale_notes,
        )
    raw_value, error = _read_string_value(
        "HKEY_CURRENT_USER",
        APP_PATHS_REGISTRY_KEY,
        "",
        _string_value_types(module),
        True,
        "WsaClient.exe App Paths default value",
    )
    if error is not None:
        errors.append(error)
    if raw_value is None:
        return None, errors, stale_notes
    executable_path = _extract_executable_path(raw_value)
    package_root = _derive_package_root(executable_path)
    if not package_root:
        stale_notes.append(
            f"Stale WsaClient.exe App Paths evidence in HKCU\\{APP_PATHS_REGISTRY_KEY}: "
            f"default value {raw_value!r} does not resolve to a package root"
        )
        return None, errors, stale_notes
    check = _read_wsa_manifest(package_root, "WsaClient App Paths root")
    if check.error is not None:
        errors.append(check.error)
    if check.identity is not None:
        installation = WsaInstallation(
            status=STATUS_INSTALLED,
            source=SOURCE_APP_PATHS,
            scope=SCOPE_USER,
            install_location=package_root,
            version=check.identity.version,
            architecture=check.identity.architecture,
        )
        return installation, errors, stale_notes
    if check.missing:
        stale_notes.append(
            f"Stale WsaClient.exe App Paths evidence in HKCU\\{APP_PATHS_REGISTRY_KEY}: "
            f"{os.path.join(package_root, MANIFEST_FILE_NAME)} is missing "
            f"(default value {raw_value!r})"
        )
    return None, errors, stale_notes


def _probe_appx_repository(
) -> Tuple[Optional[WsaInstallation], List[str], List[str]]:
    """Probe per-user AppModel repository package registrations.

    Returns ``(installation, errors, stale_notes)``. A WSA package subkey whose
    PackageRootFolder is absent or points to a missing AppxManifest.xml yields a
    non-fatal stale note.
    """
    errors: List[str] = []
    stale_notes: List[str] = []
    module = winreg
    if module is None:
        return (
            None,
            ["Appx repository: Windows registry module is unavailable"],
            stale_notes,
        )
    names, error = _enumerate_subkeys("HKEY_CURRENT_USER", APPX_REPOSITORY_REGISTRY_KEY)
    if error is not None:
        errors.append(error)
    prefix = WSA_PACKAGE_NAME + "_"
    for name in names:
        if not name.lower().startswith(prefix.lower()):
            continue
        label = f"Appx repository package {name}"
        raw_root, read_error = _read_string_value(
            "HKEY_CURRENT_USER",
            APPX_REPOSITORY_REGISTRY_KEY + "\\" + name,
            PACKAGE_ROOT_FOLDER_VALUE,
            _string_value_types(module),
            True,
            label,
        )
        if read_error is not None:
            errors.append(read_error)
            continue
        package_root = _normalize_directory_path(raw_root)
        if not package_root:
            stale_notes.append(
                f"Stale Appx repository evidence at HKCU\\{APPX_REPOSITORY_REGISTRY_KEY}\\{name}: "
                f"{PACKAGE_ROOT_FOLDER_VALUE} is missing or empty"
            )
            continue
        check = _read_wsa_manifest(package_root, label)
        if check.error is not None:
            errors.append(check.error)
        if check.identity is None:
            if check.missing:
                stale_notes.append(
                    f"Stale Appx repository evidence at HKCU\\{APPX_REPOSITORY_REGISTRY_KEY}\\{name}: "
                    f"{os.path.join(package_root, MANIFEST_FILE_NAME)} is missing"
                )
            continue
        identity = check.identity
        full_version, full_architecture = _version_arch_from_package_full_name(name)
        installation = WsaInstallation(
            status=STATUS_INSTALLED,
            source=SOURCE_APPX_REPOSITORY,
            scope=SCOPE_USER,
            install_location=package_root,
            package_full_name=name,
            package_family_name=_family_from_package_full_name(name),
            version=identity.version or full_version,
            architecture=identity.architecture or full_architecture,
        )
        return installation, errors, stale_notes
    return None, errors, stale_notes


def _build_powershell_script() -> str:
    return (
        "$ErrorActionPreference = 'Stop'; "
        "$OutputEncoding = [Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
        "$packages = @(Get-AppxPackage -AllUsers -Name '" + WSA_PACKAGE_NAME + "' "
        "| Select-Object Name, PackageFullName, PackageFamilyName, InstallLocation, Version, Architecture); "
        "if ($packages.Count -eq 0) { Write-Output '[]' } "
        "else { ConvertTo-Json -InputObject $packages -Compress -Depth 3 }"
    )


def _parse_powershell_packages(
    stdout: Any,
) -> Tuple[Optional[List[Dict[str, Any]]], Optional[str]]:
    if not isinstance(stdout, str):
        return None, "PowerShell Get-AppxPackage probe returned no output"
    text = stdout.lstrip("\ufeff").strip()
    if not text:
        return None, "PowerShell Get-AppxPackage probe returned empty output"
    try:
        payload = json.loads(text)
    except Exception as exc:
        return None, f"PowerShell Get-AppxPackage probe returned invalid JSON: {exc}"
    if isinstance(payload, dict):
        payload = [payload]
    if not isinstance(payload, list):
        return None, "PowerShell Get-AppxPackage probe returned an unexpected JSON payload"
    packages: List[Dict[str, Any]] = []
    for item in payload:
        if not isinstance(item, dict):
            return None, "PowerShell Get-AppxPackage probe returned a non-object package entry"
        packages.append(item)
    return packages, None


def _probe_powershell_get_appxpackage(
    timeout: float = POWERSHELL_TIMEOUT,
) -> Tuple[Optional[WsaInstallation], List[str]]:
    """Optional PowerShell 5.1 Get-AppxPackage -AllUsers fallback probe.

    Any execution error, timeout, non-zero exit, or unparseable output returns a
    warning (leading to ``unknown``), never a clean negative.
    """
    warnings: List[str] = []
    command = [
        POWERSHELL_EXECUTABLE,
        "-NoLogo",
        "-NoProfile",
        "-NonInteractive",
        "-Command",
        _build_powershell_script(),
    ]
    try:
        result = process_tools.run_process(command, timeout)
    except Exception as exc:
        return None, [f"PowerShell Get-AppxPackage probe failed to run: {exc}"]
    if result is None:
        return None, ["PowerShell Get-AppxPackage probe could not run or timed out"]
    returncode = getattr(result, "returncode", None)
    if returncode != 0:
        stderr_text = _optional_text(getattr(result, "stderr", None)) or ""
        suffix = f": {stderr_text[:200]}" if stderr_text else ""
        return None, [
            f"PowerShell Get-AppxPackage probe exited with status {returncode!r}{suffix}"
        ]
    packages, parse_warning = _parse_powershell_packages(getattr(result, "stdout", None))
    if parse_warning is not None:
        return None, [parse_warning]
    for item in packages or []:
        name = _optional_text(item.get("Name"))
        if name is not None and name != WSA_PACKAGE_NAME:
            continue
        label = f"PowerShell package {name or WSA_PACKAGE_NAME}"
        package_root = _normalize_directory_path(item.get("InstallLocation"))
        if not package_root:
            warnings.append(f"{label}: InstallLocation is missing or empty")
            continue
        check = _read_wsa_manifest(package_root, label)
        if check.error is not None:
            warnings.append(check.error)
        if check.identity is None:
            if check.error is None:
                warnings.append(
                    f"{label}: AppxManifest.xml is missing or has an unexpected Identity"
                )
            continue
        identity = check.identity
        package_full_name = _optional_text(item.get("PackageFullName"))
        package_family_name = _optional_text(item.get("PackageFamilyName"))
        if package_family_name is None:
            package_family_name = _family_from_package_full_name(package_full_name)
        full_version, full_architecture = _version_arch_from_package_full_name(
            package_full_name
        )
        installation = WsaInstallation(
            status=STATUS_INSTALLED,
            source=SOURCE_POWERSHELL_GET_APPXPACKAGE,
            scope=SCOPE_ALL_USERS,
            install_location=package_root,
            package_full_name=package_full_name,
            package_family_name=package_family_name,
            version=identity.version
            or _optional_text(item.get("Version"))
            or full_version,
            architecture=identity.architecture
            or _optional_text(item.get("Architecture"))
            or full_architecture,
        )
        return installation, warnings
    return None, warnings


def _with_warnings(
    installation: WsaInstallation, warnings: List[str]
) -> WsaInstallation:
    if not warnings:
        return installation
    return replace(installation, warnings=tuple(warnings))


def detect_installation(include_powershell: bool = False) -> WsaInstallation:
    """Detect WSA installation state with read-only registry and manifest probes.

    The pure-Python registry probes run in the documented order and return the
    first validated installation. Registry candidates whose derived root lacks
    AppxManifest.xml are non-fatal stale evidence: when nothing validates, the
    status stays ``not_installed`` and the stale notes are exposed in
    ``warnings``. Genuine permission, read, or parse failures produce
    ``unknown`` when no positive installation is found; stale notes alone never
    cause ``unknown``. ``include_powershell=True`` additionally runs the optional
    PowerShell 5.1 ``Get-AppxPackage -AllUsers`` fallback only after the registry
    probes are negative; it is off by default because that cmdlet can be
    unreliable or denied in restricted environments.
    """
    if winreg is None or _current_system() != "Windows":
        return WsaInstallation(
            status=STATUS_UNKNOWN,
            warnings=("Windows registry detection is only available on Windows",),
        )
    fatal_errors: List[str] = []
    stale_notes: List[str] = []
    for probe in (_probe_service_image_path, _probe_app_paths, _probe_appx_repository):
        try:
            installation, probe_errors, probe_stale = probe()
        except Exception as exc:
            fatal_errors.append(f"{probe.__name__}: unexpected probe failure: {exc}")
            continue
        fatal_errors.extend(probe_errors)
        stale_notes.extend(probe_stale)
        if installation is not None:
            return _with_warnings(installation, fatal_errors + stale_notes)
    if include_powershell:
        try:
            installation, probe_errors = _probe_powershell_get_appxpackage()
        except Exception as exc:
            installation = None
            probe_errors = [f"PowerShell Get-AppxPackage probe failed unexpectedly: {exc}"]
        fatal_errors.extend(probe_errors)
        if installation is not None:
            return _with_warnings(installation, fatal_errors + stale_notes)
    if fatal_errors:
        return WsaInstallation(
            status=STATUS_UNKNOWN, warnings=tuple(fatal_errors + stale_notes)
        )
    return WsaInstallation(
        status=STATUS_NOT_INSTALLED, warnings=tuple(stale_notes)
    )


def is_installed(include_powershell: bool = False) -> Optional[bool]:
    """Return True if WSA is installed, False if absent, None when unknown."""
    return detect_installation(include_powershell=include_powershell).installed
