"""Desktop emulator process lifecycle and post-run host actions."""

import os
import subprocess
import time

import psutil

from core import utils
from core.device import emulator_manager
from core.device.emulator_manager import process_api
from core.notification import toast


def extract_executable_name(file_path: str) -> str:
    """Extract the executable filename for .exe or .lnk command paths."""
    specific_extensions = ('.exe', '.lnk')
    lower_path = file_path.lower()
    last_pos = max((lower_path.rfind(ext) for ext in specific_extensions), default=-1)
    if last_pos == -1:
        return file_path.strip()
    actual_path = file_path[:last_pos + 4]
    return os.path.basename(actual_path)


def is_process_running(process_name: str) -> bool:
    """Return True if any active OS process matches ``process_name``."""
    for proc in psutil.process_iter(['pid', 'name']):
        if proc.info['name'] == process_name:
            return True
    return False


def _wait_for_startup(baas, wait_time: float) -> bool:
    """Wait ``wait_time`` seconds while honoring ``baas.flag_run``."""
    baas.logger.info(f" Start wait {wait_time} seconds for emulator to start. ")
    remaining = wait_time
    while baas.flag_run:
        time.sleep(0.01)
        remaining -= 0.01
        if remaining <= 0:
            return True
    return False


def _ensure_emulator_started(baas, enabled: bool, wait_time: float) -> bool:
    """Start the configured desktop emulator when auto-start is enabled."""
    if not enabled:
        return True
    baas.logger.section("Check Emulator Start")
    if baas.config.emulatorIsMultiInstance:
        name = baas.config.multiEmulatorName
        num = baas.config.emulatorMultiInstanceNumber
        baas.logger.kv("Emulator Mode", "multi-instance")
        baas.logger.kv("Emulator Name", name)
        baas.logger.kv("Instance Index", num)
        emulator_manager.start_simulator_classic(name, num)
        return _wait_for_startup(baas, wait_time)

    baas.file_path = baas.config.program_address
    baas.process_name = extract_executable_name(baas.file_path)
    if is_process_running(baas.process_name):
        baas.logger.kv("Emulator Process", f"{baas.process_name} (running)")
        return True

    baas.logger.warning(f"Emulator process {baas.process_name} is not running; starting it.")
    process_api.start(baas.file_path)
    if not _wait_for_startup(baas, wait_time):
        return False
    if is_process_running(baas.process_name):
        baas.logger.kv("Emulator Process", f"{baas.process_name} (started)")
        return True
    baas.logger.warning(f"Emulator process {baas.process_name} failed to start.")
    return False


def start_emulator(baas) -> None:
    """Start the configured desktop emulator unless running inside Android."""
    if utils.env_enabled("BAAS_ANDROID"):
        baas.logger.info("Android embedded mode detected; skip desktop emulator startup.")
        return
    baas.emulator_start_stat = baas.config.open_emulator_stat
    baas.wait_time = baas.config.emulator_wait_time
    if not _ensure_emulator_started(baas, baas.emulator_start_stat, baas.wait_time):
        raise Exception("Emulator start failed")


def exit_emulator(baas) -> bool:
    """Stop the configured desktop emulator instance or executable process."""
    baas.logger.section("Exit Emulator")
    if baas.config.emulatorIsMultiInstance:
        name = baas.config.multiEmulatorName
        num = baas.config.emulatorMultiInstanceNumber
        baas.logger.kv("Emulator Name", name)
        baas.logger.kv("Instance Index", num)
        emulator_manager.stop_simulator_classic(name, num)
        return True

    baas.file_path = baas.config.program_address
    if not process_api.terminate(baas.file_path):
        baas.logger.error("Emulator exit failed")
        return False
    return True


def shutdown_host(baas) -> None:
    """Schedule a 60-second Windows host shutdown with a cancelable toast."""
    try:
        baas.logger.info("Running shutdown")
        subprocess.run(["shutdown", "-s", "-t", "60"])
        answer = toast(
            title='BAAS: Cancel Shutdown?',
            body='All tasks have been completed: shutting down. Do you want to cancel?',
            button='Cancel',
            duration='long',
        )
        if answer == {'arguments': 'http:Cancel', 'user_input': {}}:
            baas.logger.info("Shutdown cancelled")
            subprocess.run(["shutdown", "-a"])
    except Exception:
        baas.logger.error("Failed to shutdown. It may be due to a lack of administrator privileges.")


def handle_post_run_action(baas) -> None:
    """Execute the configured post-schedule action (exit BAAS, emulator, or shutdown)."""
    action = baas.config_set.config.then
    if action == '无动作' or not baas.scheduler.is_wait_long():
        return
    if action == '退出 Baas':
        if baas.exit_signal is not None:
            baas.exit_signal.emit(0)
    elif action == '退出 模拟器':
        exit_emulator(baas)
    elif action == '退出 Baas 和 模拟器':
        exit_emulator(baas)
        if baas.exit_signal is not None:
            baas.exit_signal.emit(0)
    elif action == '关机':
        shutdown_host(baas)
    baas.signal_stop()
