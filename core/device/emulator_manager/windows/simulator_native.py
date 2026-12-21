from typing import Optional
import psutil
import re

def process_native_api(input_type: str, process_input: str) -> Optional[str]:
    if input_type == "terminate_name":
        for process in psutil.process_iter(['pid', 'name']):
            if process.info['name'].lower() == process_input.lower():
                process_input = process.info['pid']
                input_type = "terminate_pid"
                break
        else:
            raise FileNotFoundError("no_such_process")
    if input_type == "terminate_pid":
        p = psutil.Process(int(process_input))
        try:
            p.terminate()
            p.wait(timeout=3)
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.TimeoutExpired):
            if psutil.pid_exists(int(process_input)):
                raise
        return "OPERATION_SUCCEEDED"
    if input_type == "get_command_line_name":
        output = []
        for process in psutil.process_iter(["name", "cmdline"]):
            try:
                if (process.info["name"] or "").casefold() == process_input.casefold():
                    output.append(" ".join(process.info["cmdline"] or []))
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue
        return output
    if input_type == "get_command_line_pid":  # 以pid获取命令行参数
        try:
            return " ".join(psutil.Process(int(process_input)).cmdline())
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            return None
    if input_type == "get_exe_path_name":
        output = []
        for process in psutil.process_iter(["name", "exe"]):
            try:
                if (process.info["name"] or "").casefold() == process_input.casefold() and process.info["exe"]:
                    output.append(process.info["exe"])
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue
        return output
    if input_type == "get_exe_path_pid":
        try:
            return psutil.Process(int(process_input)).exe()
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            return None


def get_pid_by_cmdline(target_cmdline):
    normalize = lambda value: re.sub(r" +", " ", value.replace('"', '').replace('\\\\', '\\')).strip()
    normalized_target = normalize(target_cmdline)
    matched_pids = []
    for process in psutil.process_iter(["pid", "cmdline"]):
        try:
            command_line = normalize(" ".join(process.info["cmdline"] or []))
            if normalized_target in command_line:
                matched_pids.append(str(process.info["pid"]))
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
    return matched_pids
