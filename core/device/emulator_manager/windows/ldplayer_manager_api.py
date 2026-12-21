import os
import re
import subprocess

from .auto_scan_simulator import auto_scan_simulators
from .get_adb_address import get_simulator_port
from .simulator_native import process_native_api


def ldplayer_control_api_backend(multi_instance_number=0, operation="start"):
    import winreg

    key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\leidian\LDPlayer9")
    try:
        install_path, _ = winreg.QueryValueEx(key, "DisplayIcon")
    finally:
        winreg.CloseKey(key)
    install_path = install_path.strip('"')
    if install_path.lower().endswith(".exe"):
        install_path = os.path.dirname(install_path)
    exe_path = os.path.join(install_path, 'ldconsole.exe')
    if operation == "start":
        subprocess.run([exe_path, "launch", "--index", str(multi_instance_number)])
        return get_simulator_port("leidian", multi_instance_number)
    if operation == "stop":
        subprocess.run([exe_path, "quit", "--index", str(multi_instance_number)])
        return None
    if operation == "get_path":
        player_path = os.path.join(install_path, 'dnplayer.exe')
        return player_path if os.path.exists(player_path) else None
    if operation == "get_manager_path":
        return exe_path
    if operation == "get_launch_status":
        target_address = get_simulator_port("leidian", multi_instance_number)
        pids, simulator_types = auto_scan_simulators(pid_detect=True)
        for pid, simulator_type in zip(pids, simulator_types):
            if simulator_type != "leidian":
                continue
            command_line = process_native_api("get_command_line_pid", str(pid)) or ""
            match = re.search(r"dnplayer\.exe\s+index=(\d+)", command_line, re.IGNORECASE)
            instance = match.group(1) if match else None
            if get_simulator_port("leidian", instance) == target_address:
                return "start_finished"
        return "not_launched"
    raise ValueError("NOT_SUPPORTED_OPERATION")
