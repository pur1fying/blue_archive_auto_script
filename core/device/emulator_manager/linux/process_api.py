"""Linux emulator process operations using psutil."""

import os
import subprocess
from typing import Optional

import psutil


def _resolve_path(emulator_path: str) -> str:
    return os.path.realpath(os.path.expanduser(emulator_path))


def start(emulator_path: str) -> None:
    path = _resolve_path(emulator_path)
    if os.path.isfile(path) and os.access(path, os.X_OK):
        subprocess.Popen([path], cwd=os.path.dirname(path))


def is_running(emulator_path: str) -> Optional[psutil.Process]:
    target_path = _resolve_path(emulator_path)
    for process in psutil.process_iter(["pid", "exe"]):
        try:
            process_path = process.info["exe"]
            if process_path and _resolve_path(process_path) == target_path:
                return process
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    return None


def terminate(emulator_path: str) -> bool:
    process = is_running(emulator_path)
    if process is None:
        return False
    try:
        process.terminate()
        return True
    except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
        return False
