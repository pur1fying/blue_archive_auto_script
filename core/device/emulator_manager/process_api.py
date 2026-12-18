import plistlib
import os
import psutil
import subprocess
import sys

from typing import Optional, Union


def is_macos_app_bundle(path: str) -> bool:
    cleaned = path.strip().strip('"\'')
    if not cleaned:
        return False
    normalized = os.path.normpath(cleaned)
    return normalized.lower().endswith('.app') and os.path.isdir(normalized)


def resolve_macos_app_executable(app_path: str) -> Optional[str]:
    cleaned = app_path.strip().strip('"\'')
    if not cleaned:
        return None
    normalized = os.path.normpath(cleaned)
    if not (normalized.lower().endswith('.app') and os.path.isdir(normalized)):
        return None
    info_plist = os.path.join(normalized, 'Contents', 'Info.plist')
    if os.path.isfile(info_plist):
        try:
            with open(info_plist, 'rb') as fp:
                info = plistlib.load(fp)
            exe_name = info.get('CFBundleExecutable')
            if isinstance(exe_name, str) and exe_name.strip():
                candidate = os.path.join(normalized, 'Contents', 'MacOS', exe_name.strip())
                if os.path.isfile(candidate):
                    return candidate
        except Exception:
            pass
    bundle_name = os.path.splitext(os.path.basename(normalized))[0]
    fallback = os.path.join(normalized, 'Contents', 'MacOS', bundle_name)
    if os.path.isfile(fallback):
        return fallback
    return None


def match_lists(target_args: list[str], process_cmdline: list[str]):
    # target_args and process_cmdline have different format for their strings, so this method check if they're equals
    for string in target_args:
        cleaned_str = string.strip('"\'')
        if not cleaned_str:
            continue
        if cleaned_str not in process_cmdline:
            return False
    return True


def extract_args(emulator_path: str) -> tuple[str, list[str]]:
    # Resolve the emulator's actual executable path from a shortcut if provided
    if emulator_path.lower().endswith('.lnk'):
        try:
            import win32com.client
            shell = win32com.client.Dispatch("WScript.Shell")
        except ImportError:
            return emulator_path, []
        shortcut = shell.CreateShortCut(emulator_path)
        emulator_path = os.path.abspath(shortcut.Targetpath)

        # Extract command line arguments from the shortcut
        arguments = [arg for arg in (shortcut.Arguments or "").split(" ") if arg]
    else:
        # No .lnk file, so there are no additional arguments
        arguments = []

    return emulator_path, arguments


def start(emulator_path: str):
    cleaned = emulator_path.strip().strip('"\'')
    if not cleaned:
        return
    if sys.platform == 'darwin' and is_macos_app_bundle(cleaned):
        subprocess.Popen(['open', '-a', os.path.normpath(cleaned)])
        return
    if os.path.isfile(cleaned):
        directory = os.path.dirname(os.path.abspath(cleaned))
        path, args = extract_args(cleaned)
        cmd = [path] + [arg for arg in args if arg]
        subprocess.Popen(cmd, shell=(sys.platform == 'win32'), cwd=directory)


def is_running(emulator_path) -> Union[psutil.Process, None]:
    if not emulator_path:
        return None
    cleaned = emulator_path.strip().strip('"\'')
    if sys.platform == 'win32':
        # Initialize the COM library for .lnk resolution on Windows worker threads
        try:
            import pythoncom
            pythoncom.CoInitialize()
        except ImportError:
            if cleaned.lower().endswith('.lnk'):
                return None

    target_path, target_args = extract_args(cleaned)
    if sys.platform == 'darwin' and is_macos_app_bundle(target_path):
        resolved = resolve_macos_app_executable(target_path)
        if resolved:
            target_path = resolved
    normalized_target = os.path.normcase(os.path.realpath(target_path))

    # Iterate over all running processes
    for proc in psutil.process_iter(attrs=['pid', 'name', 'exe', 'cmdline']):
        try:
            process_info = proc.info
            process_exe = process_info.get('exe')  # Use get to handle potential None values

            if process_exe is not None:
                process_cmdline = process_info.get('cmdline') or []
                # Compare the executable path and command line arguments
                if os.path.normcase(os.path.realpath(process_exe)) == normalized_target:
                    if not target_args or (process_cmdline and match_lists(target_args, process_cmdline)):
                        p = psutil.Process(process_info['pid'])
                        return p  # Emulator process is running
        except Exception as e:
            print(e)
    return None


def terminate(emulator_path: str) -> bool:
    p = is_running(emulator_path)
    try:
        if p is not None:
            p.terminate()
            return True  # Emulator process terminated successfully
    except Exception as e:
        print(e)

    return False  # Emulator process not found or termination failed
