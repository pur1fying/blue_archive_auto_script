import subprocess
from .get_adb_address import get_simulator_port
from .mumu_manager_api import mumu_control_api_backend
from .bluestacks_module import find_display_name, read_registry_key
from .device_config import load_data


def start_simulator_uuid(uuid):
    return subprocess.Popen(load_data(uuid)['latest_command_line'])


def start_simulator_classic(simulator_type : str, multi_instance=None , return_status=False):
    if simulator_type in ["bluestacks_nxt","bluestacks_nxt_cn"]:
        from .auto_scan_simulator import auto_scan_simulators
        adb_list = auto_scan_simulators()
        if simulator_type != "bluestacks_nxt":
            region = "cn"
        else:
            region = ""
        if multi_instance is None and region == "cn":
            multi_instance = "BlueStacks"
        elif multi_instance is None:
            multi_instance = "BlueStacks App Player"

        def bst_read_registry_key(region):
            key_path = f"SOFTWARE\\BlueStacks_nxt{region}"
            value_name = "InstallDir"
            try:
                import winreg
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path, 0, winreg.KEY_READ) as key:
                    value, _ = winreg.QueryValueEx(key, value_name)
                return value + 'HD-Player.exe'
            except (FileNotFoundError, ImportError, OSError):
                return None

        exe_path = bst_read_registry_key(region)
        display_name = find_display_name(multi_instance, read_registry_key(region))
        if not exe_path or not display_name:
            if return_status == True:
                return ["not_launched", None]
            return None
        command = f""" "{exe_path}" --instance {display_name}"""
        subprocess.Popen(command,shell=True)
        if return_status == True:
            if get_simulator_port(simulator_type,multi_instance) in adb_list:
                return ["start_finished",get_simulator_port(simulator_type, multi_instance)]
            else:
                return ["not_launched",get_simulator_port(simulator_type, multi_instance)]
        else:
            return get_simulator_port(simulator_type, multi_instance)
    if simulator_type in ["mumu", "mumu_global"]:
        if multi_instance == None:
            multi_instance = 0
        if return_status == True:
            mumu_control_api_backend(simulator_type, multi_instance, "start")
            return [mumu_control_api_backend(simulator_type, multi_instance, 'get_launch_status'), get_simulator_port(simulator_type, multi_instance)]
        else:
            mumu_control_api_backend(simulator_type, multi_instance, 'start')
            return get_simulator_port(simulator_type, multi_instance)
