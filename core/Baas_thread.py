import copy
import json
import math
import os
import shlex
import subprocess
import tempfile
import threading
import time
import traceback
from dataclasses import fields
from datetime import datetime

import cv2
import numpy as np
import psutil
import requests

import module.explore_tasks.explore_task
from core import position, picture, utils
from core.config.config_set import ConfigSet
from core.device import emulator_manager
from core.device.Control import Control
from core.device.Screenshot import Screenshot
from core.device.connection import Connection
from core.device.emulator_manager import process_api
from core.device.uiautomator2_client import BAAS_U2_Initer, __atx_agent_version__
from core.device.uiautomator2_client import U2Client
from core.exception import RequestHumanTakeOver, FunctionCallTimeout, PackageIncorrect, LogTraceback
from core.notification import notify, toast
from core.pushkit import push
from core.scheduler import Scheduler

func_dict = {
    'group': module.group.implement,
    'momo_talk': module.momo_talk.implement,
    'common_shop': module.shop.common_shop.implement,
    'cafe_reward': module.cafe_reward.implement,
    'no1_cafe_invite': module.no1_cafe_invite.implement,
    'no2_cafe_invite': module.no2_cafe_invite.implement,
    'lesson': module.lesson.implement,
    'rewarded_task': module.rewarded_task.implement,
    'arena': module.arena.implement,
    'create': module.create.implement,
    'explore_normal_task': module.explore_tasks.explore_task.explore_normal_task,
    'explore_hard_task': module.explore_tasks.explore_task.explore_hard_task,
    'mail': module.mail.implement,
    'main_story': module.main_story.implement,
    'group_story': module.group_story.implement,
    'mini_story': module.mini_story.implement,
    'scrimmage': module.scrimmage.implement,
    'collect_reward': module.collect_reward.implement,
    'normal_task': module.explore_tasks.sweep_task.sweep_normal_task,
    'hard_task': module.explore_tasks.sweep_task.sweep_hard_task,
    'clear_special_task_power': module.clear_special_task_power.implement,
    'de_clothes': module.de_clothes.implement,
    'tactical_challenge_shop': module.shop.tactical_challenge_shop.implement,
    'collect_daily_power': module.collect_reward.implement,
    'total_assault': module.total_assault.implement,
    'restart': module.restart.implement,
    'refresh_uiautomator2': module.refresh_uiautomator2.implement,
    'activity_sweep': module.sweep_activity.implement,
    'explore_activity_story': module.explore_activity_story.implement,
    'explore_activity_challenge': module.explore_activity_challenge.implement,
    'explore_activity_mission': module.explore_activity_mission.implement,
    'dailyGameActivity': module.dailyGameActivity.implement,
    'friend': module.friend.implement,
    'joint_firing_drill': module.joint_firing_drill.implement,
    'pass': module.collect_pass_reward.implement,
    'collect_daily_free_power': module.collect_daily_free_power.implement,
    'final_restriction_rls': module.final_restriction_rls.implement
}


class Baas_thread:

    def __init__(self, config, logger_signal=None, button_signal=None, update_signal=None, exit_signal=None):
        self.project_dir = os.path.abspath(os.path.dirname(__file__))
        self.project_dir = os.path.dirname(self.project_dir)
        self.u2_client = None
        self.u2 = None
        self.dailyGameActivity = None
        self.config_set = config
        self.process_name = None
        self.emulator_start_stat = None
        self.lnk_path = None
        self.file_path = None
        self.wait_time = None
        self.serial = None
        self.scheduler = None
        self.screenshot_interval = None
        self.flag_run = None
        self.ocr_language = None
        self.identifier = None
        self.current_game_activity = None
        self.package_name = None
        self.server = None
        self.rgb_feature = None
        self.config_path = self.config_set.config_dir
        self.config = None
        self.ratio = None
        self.next_time = 0
        self.task_finish_to_main_page = False
        self.static_config = ConfigSet.static_config
        self.ocr = None
        self.logger = utils.Logger(logger_signal)
        self.last_refresh_u2_time = 0
        self.latest_img_array = None
        self.total_assault_difficulty_names = ["NORMAL", "HARD", "VERYHARD", "HARDCORE", "EXTREME", "INSANE", "TORMENT"]
        self.button_signal = button_signal
        self.update_signal = update_signal
        self.exit_signal = exit_signal
        self.stage_data = {}
        self.activity_name = None
        self.control = None
        self.screenshot = None
        self.ocr_img_pass_method = None
        self.shared_memory_name = None

    def set_ocr(self, ocr):
        self.ocr = ocr
        if self.ocr.client.config.server_is_remote:
            self.ocr_img_pass_method = 1
        else:
            self.ocr_img_pass_method = 0
            self.shared_memory_name = os.path.basename(self.config_set.config_dir)

    def get_logger(self):
        return self.logger

    def get_config(self):
        return self.config_set

    def click(self, x, y, count=1, rate=0, duration=0, wait_over=False):
        if not self.flag_run:
            raise RequestHumanTakeOver
        if self.control.method == "nemu":
            self.click_thread(x, y, count, rate, duration)
            return
        click_ = threading.Thread(target=self.click_thread, args=(x, y, count, rate, duration))
        click_.start()
        if wait_over:  # wait for click to be over
            click_.join()

    def click_thread(self, x, y, count=1, rate=0, duration=0):
        xspace_needed = 5 - len(str(x))
        yspace_needed = 3 - len(str(y))
        xspace = ""
        yspace = ""
        for i in range(0, xspace_needed):
            xspace += " "
        for i in range(0, yspace_needed):
            yspace += " "
        if count == 1:
            self.logger.info(f"Click @ ({x},{y})")
            pass
        else:
            self.logger.info(f"Click {count} times @ ({x},{y})")
        for i in range(count):
            if not self.flag_run:
                break
            if rate > 0:
                time.sleep(rate)
            click_x = max(0, x + np.random.uniform(-5, 5))
            click_y = max(0, y + np.random.uniform(-5, 5))
            click_x = int(min(1280, click_x) * self.ratio)
            click_y = int(min(720, click_y) * self.ratio)
            self.control.click(click_x, click_y)
            if duration > 0:
                time.sleep(duration)

    def u2_get_screenshot(self):
        img = cv2.cvtColor(np.array(self.u2.screenshot()), cv2.COLOR_RGB2BGR)
        return self.normalize_screenshot(img)

    def get_screenshot_array(self):
        if not self.flag_run:
            raise RequestHumanTakeOver
        return self.normalize_screenshot(self.screenshot.screenshot())

    def normalize_screenshot(self, img):
        if img is None or img.ndim < 2:
            return img
        height, width = img.shape[:2]
        if self.is_android_device and height > width:
            self.logger.warning(
                f"Portrait screenshot detected ({width}x{height}), rotating to landscape."
            )
            img = cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
            height, width = img.shape[:2]
        if self.is_android_device:
            self._sync_screenshot_resolution(width, height)
        return img

    def _sync_screenshot_resolution(self, width, height):
        if not getattr(self, 'resolution', None):
            return
        if width < height or (width, height) == self.resolution:
            return
        self.logger.warning(
            f"Screenshot size {width}x{height} differs from resolution "
            f"{self.resolution[0]}x{self.resolution[1]}, syncing from screenshot."
        )
        self.resolution = (width, height)
        self.ratio = width / 1280
        self.logger.info(f"Screen Size Ratio synced: {self.ratio}")

    def update_screenshot_array(self):
        img = self.get_screenshot_array()
        if img is None:
            self.logger.warning("Screenshot capture returned None; keeping previous frame.")
            return
        self.latest_img_array = img

    def signal_stop(self):
        self.flag_run = False
        if self.button_signal is not None:
            self.button_signal.emit("启动")

    def convert_lnk_to_exe(self, lnk_path):
        """
        Convert a Windows shortcut (.lnk) to the target executable path.
        """
        if lnk_path.endswith(".lnk"):
            try:
                import win32com.client
            except ImportError:
                self.logger.warning("It seems the platform is not Windows,"
                                    " skipping the shortcut conversion.")
                return

            shell = win32com.client.Dispatch("WScript.Shell")
            shortcut = shell.CreateShortCut(lnk_path)
            self.config_set.program_address = shortcut.Targetpath

    def extract_filename_and_extension(self):
        """
        Extract the filename and extension from a file path, specifically for .exe and .lnk files.
        """
        # target specific extensions
        specific_extensions = [".exe", ".lnk"]

        last_extension_pos = -1
        for ext in specific_extensions:
            pos = self.file_path.lower().rfind(ext)
            if pos > last_extension_pos:
                last_extension_pos = pos

        if last_extension_pos == -1:
            return self.file_path.strip()

        end_of_path = last_extension_pos + len(specific_extensions[0])
        actual_path = self.file_path[:end_of_path]

        # get the file name with extension
        file_name_with_extension = os.path.basename(actual_path)

        return file_name_with_extension

    def check_process_running(self, process_name):
        """
        Check if a process with the given name is running.
        """
        for proc in psutil.process_iter(['pid', 'name']):
            if proc.info['name'] == process_name:
                return True
        return False

    def start_check_emulator_stat(self, emulator_strat_stat, wait_time):
        if emulator_strat_stat:
            self.logger.info(f"-- BAAS Check Emulator Start --")
            if self.config.emulatorIsMultiInstance:
                name = self.config.multiEmulatorName
                num = self.config.emulatorMultiInstanceNumber
                self.logger.info(f"-- Start Multi Emulator --")
                self.logger.info(f"EmulatorName: {name}")
                self.logger.info(f"MultiInstanceNumber: {num}")
                emulator_manager.start_simulator_classic(name, num)
                self.logger.info(f" Start wait {wait_time} seconds for emulator to start. ")
                while self.flag_run:
                    time.sleep(0.01)
                    wait_time -= 0.01
                    if wait_time <= 0:
                        break
                else:
                    return False
                return True
            else:
                self.file_path = self.config.program_address
                self.process_name = self.extract_filename_and_extension()
                if self.check_process_running(self.process_name):
                    self.logger.info(f"-- Emulator Process {self.process_name} is running --")
                    return True
                else:
                    self.logger.warning(f"-- Emulator Process {self.process_name} is not running, start Emulator --")
                    process_api.start(self.file_path)
                    self.logger.info(f" Start wait {wait_time} seconds for emulator to start. ")
                    while self.flag_run:
                        time.sleep(0.01)
                        wait_time -= 0.01
                        if wait_time <= 0:
                            break
                    else:
                        return False
                    if self.check_process_running(self.process_name):
                        self.logger.info(f"Emulator Process {self.process_name} started SUCCESSFULLY")
                        return True
                    else:
                        self.logger.warning(f"Emulator Process {self.process_name} start FAIL")
                    return False
        return True

    def start_emulator(self):
        self.emulator_start_stat = self.config.open_emulator_stat
        self.wait_time = self.config.emulator_wait_time
        if not self.start_check_emulator_stat(self.emulator_start_stat, self.wait_time):
            raise Exception("Emulator start failed")

    def init_device(self) -> bool:
        self.logger.info("--------------Init Device----------------")
        try:
            self.start_emulator()
        except Exception as e:
            self.logger.error(e.__str__())
            self.logger.error("Emulator start failed")
            return False
        try:
            self.connection = Connection(self)
            self.is_android_device = self.connection.is_android_device()
            self.server = self.connection.get_server()
            self.current_game_activity = self.static_config.current_game_activity[self.server]

            if self.is_android_device:
                self.serial = self.connection.get_serial()
                self.package_name = self.connection.get_package_name()
                self.activity_name = self.connection.get_activity_name()

            self.screenshot = Screenshot(self)
            self.control = Control(self)
            self.set_screenshot_interval(self.config.screenshot_interval)

            self.check_resolution()
            self.get_ocr_language()
            self.identifier = self.server
            if self.server == "Global":
                self.identifier += "_" + self.ocr_language
            if self.ocr is not None and self.ocr_language is not None:
                # Dynamically ensure the server OCR language model is initialized (e.g. JP ja-jp in service mode).
                self.ocr.init_baas_model(self)
                self.ocr.test_models([self.ocr_language], self.logger)
            self.logger.info("--------Device Init Finished----------")
            return True
        except Exception as e:
            self.logger.error(e.__str__())
            self.logger.error("Emulator initialization failed")
            return False

    def get_ocr_language(self):
        self.logger.info("Get OCR Language.")
        self.ocr_language = None
        if self.is_android_device:
            self._get_android_device_ocr_language()
        else: # pc platform
            if self.server == "JP":
                self.ocr_language = "ja-jp"
            elif self.server == "Global":
                self._get_host_ocr_language()
        self.logger.info("Ocr Language : " + str(self.ocr_language))

    GLOBAL_DEVICE_OPTION_LANGUAGE_MAP = {
        "Kr": "ko-kr",
        "En": "en-us",
        "Tw": "zh-tw",
    }
    SUPPORTED_GLOBAL_OCR_LANGUAGES = frozenset(GLOBAL_DEVICE_OPTION_LANGUAGE_MAP.values())
    _DEVICE_OPTION_SHELL_TIMEOUT = 5

    def _get_host_ocr_language(self):
        path = os.path.join(os.getenv('LOCALAPPDATA'), '..', 'LocalLow', 'Nexon Games', 'Blue Archive', 'DeviceOption')
        if not os.path.exists(path):
            raise Exception("Local DeviceOption not found : " + path)
        self._read_DeviceOption_ocr_language(path)

    def _get_configured_global_ocr_language(self):
        cfg = self.config if self.config is not None else getattr(self.config_set, "config", None)
        configured = getattr(cfg, "global_ocr_language", None)
        if configured is None:
            return None
        value = str(configured).strip()
        if not value or value.lower() == "auto":
            return None
        normalized = value.lower()
        if normalized in self.SUPPORTED_GLOBAL_OCR_LANGUAGES:
            return normalized
        supported = ", ".join(sorted(self.SUPPORTED_GLOBAL_OCR_LANGUAGES))
        raise ValueError(
            f"Invalid global_ocr_language config: {configured!r}. "
            f"Expected 'auto' or one of: {supported}."
        )

    @staticmethod
    def _run_adb_shell(adb_device, command: str, timeout: float = 5):
        shell2 = getattr(adb_device, "shell2", None)
        if callable(shell2):
            res = shell2(command, timeout=timeout)
            output = res.output if isinstance(res.output, str) else res.output.decode("utf-8", errors="replace")
            return res.returncode, output
        try:
            output = adb_device.shell(command, timeout=timeout)
        except TypeError:
            output = adb_device.shell(command)
        text = output if isinstance(output, str) else output.decode("utf-8", errors="replace")
        return None, text

    def _get_android_device_option_path(self, adb_device) -> str:
        basic_path = ""
        try:
            _, raw_ext = self._run_adb_shell(
                adb_device,
                "echo $EXTERNAL_STORAGE",
                timeout=self._DEVICE_OPTION_SHELL_TIMEOUT,
            )
            basic_path = raw_ext.strip().rstrip("/")
        except Exception as e:
            self.logger.warning(f"Failed to query $EXTERNAL_STORAGE, fallback to /sdcard: {e}")
        if not basic_path:
            basic_path = "/sdcard"
        package_name = (self.package_name or "").strip()
        if not package_name or any(ch in package_name for ch in ("/", "\\", "\n", "\r", "\x00")):
            raise ValueError(f"Invalid Android package name: {self.package_name!r}")
        return "/".join([
            basic_path,
            "Android",
            "data",
            package_name,
            "files",
            "DeviceOption",
        ])

    @staticmethod
    def _build_device_option_su_paths(src: str):
        paths = [src]
        for prefix in ("/sdcard/", "/storage/emulated/0/"):
            if src.startswith(prefix):
                alt_path = "/data/media/0/" + src[len(prefix):]
                if alt_path not in paths:
                    paths.append(alt_path)
                break
        return paths

    def _read_android_device_option_via_sync(self, adb_device, src: str):
        sync = adb_device.sync
        src_file_info = sync.stat(src)
        is_src_file = (src_file_info.mode & 32768) != 0
        if not is_src_file:
            return None

        read_bytes = getattr(sync, "read_bytes", None)
        if callable(read_bytes):
            return read_bytes(src).decode("utf-8-sig")

        read_text = getattr(sync, "read_text", None)
        if callable(read_text):
            return read_text(src, encoding="utf-8-sig")

        fd, tmp_path = tempfile.mkstemp(prefix="baas_device_option_", suffix=".json")
        os.close(fd)
        try:
            sync.pull_file(src, tmp_path)
            with open(tmp_path, "r", encoding="utf-8-sig") as f:
                return f.read()
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

    @staticmethod
    def _is_cat_missing_file_error(output: str, path: str) -> bool:
        lower = output.lower()
        return "no such file or directory" in lower and (
            "cat:" in lower or path.lower() in lower
        )

    @staticmethod
    def _is_su_unavailable_error(output: str) -> bool:
        lower = output.lower()
        return "su:" in lower and (
            "not found" in lower or "inaccessible" in lower
        )

    def _read_android_device_option_via_su(self, adb_device, src: str):
        candidate_paths = self._build_device_option_su_paths(src)
        su_errors = []
        missing_paths = set()
        last_parse_error = None
        su_unavailable = False

        for path in candidate_paths:
            quoted_path = shlex.quote(path)
            commands = [
                f"su -c {shlex.quote(f'cat {quoted_path}')}",
                f"su 0 cat {quoted_path}",
            ]
            for cmd in commands:
                try:
                    returncode, output = self._run_adb_shell(
                        adb_device,
                        cmd,
                        timeout=self._DEVICE_OPTION_SHELL_TIMEOUT,
                    )
                except Exception as e:
                    su_errors.append(f"{cmd} -> {type(e).__name__}: {e}")
                    continue

                stripped = output.strip()
                if returncode is not None and returncode != 0:
                    su_errors.append(f"{cmd} (exit {returncode}) -> {stripped}")
                    if self._is_cat_missing_file_error(stripped, path):
                        missing_paths.add(path)
                    if self._is_su_unavailable_error(stripped):
                        su_unavailable = True
                        break
                    continue

                cleaned = output.lstrip("\ufeff").strip()
                if cleaned:
                    try:
                        data = json.loads(cleaned)
                    except json.JSONDecodeError as e:
                        if returncode == 0:
                            last_parse_error = ValueError(
                                f"Failed to parse Global Server DeviceOption JSON: {e}"
                            )
                        su_errors.append(f"{cmd} -> non-JSON output: {stripped}")
                        if self._is_cat_missing_file_error(stripped, path):
                            missing_paths.add(path)
                        if self._is_su_unavailable_error(stripped):
                            su_unavailable = True
                            break
                        continue

                    if isinstance(data, dict) and "Language" in data:
                        return self._parse_device_option_language(cleaned), su_errors, False, None

                    if returncode == 0:
                        last_parse_error = ValueError(
                            "Global Server DeviceOption JSON missing 'Language' field."
                        )
                    su_errors.append(f"{cmd} -> unexpected JSON output: {stripped}")
                else:
                    su_errors.append(f"{cmd} -> empty output")

            if su_unavailable:
                break

        confirmed_missing = bool(candidate_paths) and len(missing_paths) == len(candidate_paths)
        return None, su_errors, confirmed_missing, last_parse_error

    def _raise_android_device_option_error(
        self,
        adb_device,
        src: str,
        sync_error=None,
        su_errors=None,
        confirmed_missing_by_su: bool = False,
    ):
        su_errors = su_errors or []
        if confirmed_missing_by_su:
            msg = (
                f"Global Server DeviceOption File not exist: {src}. "
                "Please verify that the selected server/package matches the installed game "
                "and launch the game to the lobby at least once to generate DeviceOption."
            )
            self.logger.error(msg)
            raise FileNotFoundError(msg)

        ls_output = ""
        try:
            _, raw_ls = self._run_adb_shell(
                adb_device,
                f"ls -ld {shlex.quote(src)}",
                timeout=self._DEVICE_OPTION_SHELL_TIMEOUT,
            )
            ls_output = raw_ls.strip()
        except Exception as e:
            ls_output = f"{type(e).__name__}: {e}"

        combined_lower = " ".join(
            part for part in (ls_output, str(sync_error or "")) if part
        ).lower()
        if "permission denied" in combined_lower or "operation not permitted" in combined_lower:
            su_detail = f" ({'; '.join(su_errors)})" if su_errors else ""
            msg = (
                f"Permission denied reading Global Server DeviceOption ({src}) "
                f"and su fallback failed{su_detail}. "
                "On Android 11+, non-root ADB shell cannot access Android/data due to Scoped Storage. "
                "Please enable Root permission in your emulator settings, run `adb root`, "
                "or set `global_ocr_language` ('en-us', 'zh-tw', or 'ko-kr') in config.json."
            )
            self.logger.error(msg)
            raise PermissionError(msg)

        if "no such file or directory" in ls_output.lower():
            msg = (
                f"Global Server DeviceOption File not exist: {src}. "
                "Please verify that the selected server/package matches the installed game "
                "and launch the game to the lobby at least once to generate DeviceOption."
            )
            self.logger.error(msg)
            raise FileNotFoundError(msg)

        details = []
        if sync_error is not None:
            details.append(f"sync={sync_error}")
        if su_errors:
            details.append(f"su={'; '.join(su_errors)}")
        if ls_output:
            details.append(f"ls={ls_output}")
        detail_text = f" Details: {' | '.join(details)}" if details else ""
        msg = f"Failed to read Global Server DeviceOption ({src}).{detail_text}"
        self.logger.error(msg)
        raise RuntimeError(msg)

    def _get_android_device_ocr_language(self):
        if self.server == "CN":
            self.ocr_language = "zh-cn"
        elif self.server == "Global":
            configured_language = self._get_configured_global_ocr_language()
            if configured_language is not None:
                self.logger.info("Using configured Global OCR Language : " + configured_language)
                self.ocr_language = configured_language
                return

            adb_device = self.u2._adb_device
            src = self._get_android_device_option_path(adb_device)

            sync_error = None
            raw_content = None
            try:
                raw_content = self._read_android_device_option_via_sync(adb_device, src)
            except Exception as e:
                sync_error = e
                self.logger.warning(
                    f"Direct ADB sync read for DeviceOption failed ({e}), trying su fallback."
                )

            if raw_content is not None:
                self.ocr_language = self._parse_device_option_language(raw_content)
                return

            self.logger.warning(
                "Direct ADB access to Global Server DeviceOption failed; trying su fallback."
            )
            language, su_errors, confirmed_missing, parse_error = (
                self._read_android_device_option_via_su(adb_device, src)
            )
            if language is not None:
                self.logger.info("Read Global Server DeviceOption via su fallback.")
                self.ocr_language = language
                return
            if parse_error is not None:
                raise parse_error

            self._raise_android_device_option_error(
                adb_device,
                src,
                sync_error=sync_error,
                su_errors=su_errors,
                confirmed_missing_by_su=confirmed_missing,
            )
        elif self.server == "JP":
            self.ocr_language = "ja-jp"

    @classmethod
    def _parse_device_option_language(cls, raw_content: str) -> str:
        cleaned = raw_content.lstrip("\ufeff").strip()
        if not cleaned:
            raise ValueError("Global Server DeviceOption file is empty.")
        try:
            data = json.loads(cleaned)
        except json.JSONDecodeError as e:
            raise ValueError(f"Failed to parse Global Server DeviceOption JSON: {e}") from e
        if not isinstance(data, dict):
            raise ValueError("Global Server DeviceOption JSON root must be an object.")
        if "Language" not in data:
            raise ValueError("Global Server DeviceOption JSON missing 'Language' field.")
        game_lan = data["Language"]
        if isinstance(game_lan, str) and game_lan in cls.GLOBAL_DEVICE_OPTION_LANGUAGE_MAP:
            return cls.GLOBAL_DEVICE_OPTION_LANGUAGE_MAP[game_lan]
        raise ValueError("Global Server Invalid Language : " + str(game_lan) + ".")

    def _read_DeviceOption_ocr_language(self, _p):
        with open(_p, "r", encoding="utf-8-sig") as f:
            self.ocr_language = self._parse_device_option_language(f.read())

    def check_atx(self):
        self.logger.info("--------------Check ATX install ----------------")
        _d = self.u2._wait_for_device()
        if not _d:
            raise RuntimeError("USB device %s is offline " + self.serial)
        self.logger.info("Device [ " + self.serial + " ] is online.")

        version_url = self.u2.path2url("/version")
        try:
            version = requests.get(version_url, timeout=3).text
            if version != __atx_agent_version__:
                raise EnvironmentError("atx-agent need upgrade")
        except (requests.RequestException, EnvironmentError):
            self.set_up_atx_agent()
        self.wait_uiautomator_start()
        self.logger.info("Uiautomator2 service started.")

    def set_up_atx_agent(self):
        init = BAAS_U2_Initer(self.u2._adb_device, self.logger)
        init.install()

    def send(self, msg, task=None):
        if msg == "start":
            if self.button_signal is not None:
                self.button_signal.emit("停止")
            return self.thread_starter()
        elif msg == "stop":
            if self.button_signal is not None:
                self.button_signal.emit("启动")
            self.flag_run = False
        elif msg == "solve":
            return self.solve(task)

    def thread_starter(self):
        """
            Solving tasks given by the scheduler.
            Features:
            1.Never stop until user push the "stop" button on ui, or an unmanageable error occurs.
            2.task solve order is fully controlled by the scheduler (core/scheduler.py).
        """
        try:
            self.logger.info("-------------- Start Scheduler ----------------")
            self.solve('restart')  # check package and go to main_page
            while self.flag_run:
                nextTask = self.scheduler.heartbeat()  # get next task
                if nextTask:
                    self.task_finish_to_main_page = True
                    self.daily_config_refresh()
                    if time.time() - self.last_refresh_u2_time > 10800:
                        self.solve('refresh_uiautomator2')
                    self.genScheduleLog(nextTask)

                    task_with_log_info = []
                    for task in nextTask['pre_task']:
                        task_with_log_info.append((task, 'pre_task'))
                    task_with_log_info.append((nextTask['current_task'], 'current_task'))
                    for task in nextTask['post_task']:
                        task_with_log_info.append((task, 'post_task'))

                    currentTaskNextTime = 0
                    for task, task_type in task_with_log_info:
                        if not self.flag_run:
                            break
                        flg = False
                        self.logger.info(f"{task_type}: [ {task} ] start")
                        if task_type == 'current_task':
                            flg = True
                            self.next_time = 0
                        if not self.solve(task):
                            self.signal_stop()
                            notify(title='', body='任务已停止')
                            return False
                        if flg:
                            currentTaskNextTime = self.next_time

                    if self.flag_run:
                        next_tick = self.scheduler.systole(nextTask['current_task'], currentTaskNextTime)
                        self.logger.info(nextTask['current_task'] + " next_time : " + str(next_tick))
                    else:
                        self.logger.info("BAAS Exited, Reason : Human Take Over")
                        self.signal_stop()
                else:
                    if self.task_finish_to_main_page:
                        self.logger.info("all activities finished, return to main page")
                        push(self.logger, self.config)
                        self.to_main_page()
                        self.main_page_update_data()
                        self.task_finish_to_main_page = False
                    self.scheduler.update_valid_task_queue()
                    time.sleep(1)
                    if self.flag_run:  # allow user to stop script before then action
                        self.handle_then()
        except Exception as e:
            self.logger.error(traceback.format_exc())
            return False
        return True

    def genScheduleLog(self, task):
        self.logger.info("Scheduler : {")
        self.logger.info("                pre_task         : " + str(task["pre_task"]))
        self.logger.info("                current_task     : " + str(task["current_task"]))
        self.logger.info("                post_task        : " + str(task["post_task"]))
        self.logger.info("            }")

    def update_create_priority(self):
        for phase in range(1, 4):
            cfg_key_name = 'createPriority_phase' + str(phase)
            current_priority = self.config_set.get(cfg_key_name)
            res = []
            default_priority = self.static_config.create_default_priority[self.config_set.server_mode][
                "phase" + str(phase)]
            for i in range(0, len(current_priority)):
                if current_priority[i] in default_priority:
                    res.append(current_priority[i])
            for j in range(0, len(default_priority)):
                if default_priority[j] not in res:
                    res.append(default_priority[j])
            self.config_set.set(cfg_key_name, res)

    def solve(self, activity) -> bool:
        """
            execute the task by call the corresponding function in func_dict
        """
        max_attempts = 3
        for i in range(max_attempts):
            if i != 0:
                self.logger.info("Retry Task " + activity + " " + str(i))
            try:
                return func_dict[activity](self)
            except FunctionCallTimeout:
                if not self.deal_with_func_call_timeout():
                    self.push_and_log_error_msg("Function Call Timeout",
                                                "Failed to Restart Game when function call timeout")
                    return False
            except PackageIncorrect as e:
                pkg = e.message
                if not self.deal_with_package_incorrect(pkg):
                    self.push_and_log_error_msg("Package Incorrect", "Failed to Restart Game when package incorrect")
                    return False
            except Exception:
                if self.flag_run:
                    self.push_and_log_error_msg("Script Error Occurred", traceback.format_exc())
                    return False
                return True  # Human take over
        self.logger.error(f"Task '{activity}' failed after {max_attempts} attempts; stopping execution.")
        return False

    def deal_with_package_incorrect(self, curr_pkg):
        """
            1. no exception
        """
        self.logger.info("Handle package incorrect")
        self.logger.warning("Package incorrect")
        self.logger.warning("Expected: " + self.package_name)
        self.logger.warning("Get     : " + curr_pkg)
        self.logger.warning("Restarting game")
        for i in range(0, 3):
            if i != 0:  # skip first time check
                package = self.connection.get_current_package()
                if package == self.package_name:
                    self.logger.info("current app is target app, close the game and call task restart")
                    self.connection.close_current_app(package)
            try:
                func_dict['restart'](self)
                return True
            except RequestHumanTakeOver:
                return False
            except Exception as e:
                pass
        return False

    def deal_with_func_call_timeout(self):
        """
            deal with co_detect function time out with following logic
            1.current app is target app --> close the game and call task restart
            2.current app is not target app --> call task restart
            3.this func will not raise exception
        """
        self.logger.info("Handle function call timeout")
        package = self.connection.get_current_package()
        if package != self.package_name:
            self.deal_with_package_incorrect(package)
        else:
            for i in range(0, 3):
                self.logger.info("current app is target app, close the game and call task restart")
                self.connection.close_current_app(package)
            try:
                func_dict['restart'](self)
                return True
            except Exception as e:
                pass
        return False

    def push_and_log_error_msg(self, title, message):
        push(self.logger, self.config, title)
        LogTraceback(title, message, self)

    def to_main_page(self, skip_first_screenshot=False):
        img_reactions = {
            # 'normal_task_fight-pause': (908, 508),
            # 'normal_task_retreat-notice': (768, 507),
            'main_page_game-download-resource-notice': (761, 504),
            'main_page_game-download-resource-notice2': (761, 504),
            'main_page_game-download-resource-notice3': (761, 504),
            'main_page_net-work-unstable': (767, 501),
            "main_page_privacy-policy": (772, 501),
            'main_page_quick-home': (1236, 31),
            'main_page_daily-attendance': (640, 360),
            'main_page_item-expire': (925, 119),
            'main_page_skip-notice': (762, 507),
            'main_page_draw-card-point-exchange-to-stone-piece-notice': (933, 155),
            'normal_task_fight-end-back-to-main-page': (511, 662),
            "main_page_enter-existing-fight": (514, 501),
            'main_page_login-feature': (640, 360),
            'main_page_relationship-rank-up': (640, 360),
            'main_page_full-notice': (887, 165),
            'normal_task_task-info': (1126, 139),
            'normal_task_fight-confirm': (1168, 659),
            'normal_task_task-finish': (1038, 662),
            'normal_task_prize-confirm': (776, 655),
            'normal_task_fail-confirm': (643, 658),
            'final_restriction_rls_fail-confirm': (772, 658),
            'normal_task_fight-task-info': (420, 592),
            "normal_task_sweep-complete": (643, 585),
            "normal_task_start-sweep-notice": (887, 164),
            "normal_task_unlock-notice": (887, 164),
            "normal_task_help": (1017, 131),
            'normal_task_skip-sweep-complete': (643, 506),
            "normal_task_charge-challenge-counts": (887, 164),
            "purchase_ap_notice": (919, 165),
            "purchase_ap_notice-localized": (919, 165),
            "normal_task_task-operating-feature": (1000, 660),
            'normal_task_mission-operating-task-info': (1000, 664),
            'normal_task_mission-operating-task-info-notice': (416, 595),
            'normal_task_mission-pause': (768, 501),
            'normal_task_task-begin-without-further-editing-notice': (888, 163),
            'normal_task_task-operating-round-over-notice': (888, 163),
            'momo_talk_momotalk-peach': (1123, 122),
            'cafe_students-arrived': (922, 189),
            'cafe_quick-home': (1236, 31),
            'pass_menu': (1247, 40),
            'pass_mission-menu': (1247, 40),
            'group_sign-up-reward': (920, 159),
            'cafe_invitation-ticket': (835, 97),
            'lesson_lesson-information': (964, 117),
            'lesson_all-locations': (1138, 117),
            'lesson_lesson-report': (642, 556),
            'lesson_purchase-lesson-ticket-menu': (921, 169),
            'rewarded_task_purchase-bounty-ticket-menu': (921, 165),
            'scrimmage_purchase-scrimmage-ticket-menu': (921, 162),
            'arena_battle-win': (640, 530),
            'arena_battle-lost': (640, 468),
            'arena_season-record': (640, 538),
            'arena_best-record': (640, 538),
            'arena_opponent-info': (1012, 98),
            'plot_menu': (1202, 37),
            'plot_skip-plot-button': (1208, 116),
            'plot_skip-plot-notice': (770, 519),
            'activity_fight-success-confirm': (640, 663),
            'activity_task-info': (1128, 141),
            'activity_play-guide': (1184, 152),
            'normal_task_challenge-menu': (640, 490),
            'main_story_episode-info': (917, 161),
            "total_assault_reach-season-highest-record": (640, 528),
            "total_assault_total-assault-info": (1165, 107),
            "final_restriction_rls_formation-overwrite-success-notice": (640, 503),
            "final_restriction_rls_formation-overwrite-notice": (517, 574),
            "final_restriction_rls_formation-overwrite-menu": (1222, 99),
            "final_restriction_rls_copy-clear-unit-student-unavailable-notice": (517, 498),
            "final_restriction_rls_reward-details": (1126, 109),
            "final_restriction_rls_clear-unit-menu": (1104, 135),
            "final_restriction_rls_best-record": (640, 537),
            "cafe_cafe-reward-status": (985, 147),
        }
        update = {
            'CN': {
                'main_page_news': (1142, 104),
                'main_page_news2': (1142, 104),
                "main_page_net-work-unstable": (753, 500),
                'main_page_fail-to-load-game-resources': (740, 437),
            },
            'JP': {
                'main_page_news': (1142, 104),
                'main_page_attendance-reward': (642, 489),
                'main_page_download-additional-resources': (769, 535),
                'main_page_account-transfer-notice': (1006, 138),
                'main_page_fieldwork-notice': (1117, 190),
            },
            'Global': {
                'main_page_news': (1239, 50),
                'main_page_login-store': (883, 162),
                'main_page_notice2': (936, 96),
                'main_page_welcome-reward': (640, 548),
                'main_page_insufficient-inventory-space': (912, 140),
                'main_page_Failed-to-convert-errorResponse': (641, 511),
            }
        }
        img_reactions.update(**update[self.server])
        rgb_possibles = {
            'relationship_rank_up': (640, 360),
            'area_rank_up': (640, 100),
            'level_up': (640, 200),
            'reward_acquired': (640, 100),
            'story_spoiler_warning': (508, 658),
            # "fighting_feature": (1226, 51)
        }
        picture.co_detect(self, ["main_page"], rgb_possibles, None, img_reactions, skip_first_screenshot,
                          tentative_click=True)

    def init_image_resource(self):
        return position.init_image_data(self)

    def init_rgb(self):
        try:
            fileName = self.project_dir + '/src/rgb_feature/' + self.identifier + '.json'
            self.rgb_feature = json.load(open(fileName, 'r', encoding='utf-8'))['rgb_feature']
            return True
        except Exception as e:
            self.logger.error(e.__str__())
            self.logger.error("Rgb_Feature initialization failed")
            return False

    def init_config(self):
        try:
            self.update_create_priority()
            self.config = copy.deepcopy(self.config_set.config)
            for field in fields(self.config):
                value = getattr(self.config, field.name)
                # Telegram IDs are strings; signed/large IDs must not become lossy floats.
                if type(value) is not str or field.name == "push_telegram_chat_id":
                    continue
                if value.isdigit():
                    setattr(self.config, field.name, int(value))
                elif self.is_float(value):
                    setattr(self.config, field.name, float(value))
            return True
        except Exception as e:
            self.logger.error("Config initialization failed")
            self.logger.error(e.__str__())
            return False

    def swipe(self, fx, fy, tx, ty, duration=None, post_sleep_time=0):
        if not self.flag_run:
            raise RequestHumanTakeOver
        self.logger.info(f"swipe from ( " + str(fx) + " , " + str(fy) + " ) --> ( " + str(tx) + " , " + str(ty) + " )")
        self.control.swipe(fx * self.ratio, fy * self.ratio, tx * self.ratio, ty * self.ratio, duration)
        if post_sleep_time > 0:
            time.sleep(post_sleep_time)

    def u2_swipe(self, fx, fy, tx, ty, duration=None, post_sleep_time=0):
        if not self.flag_run:
            raise RequestHumanTakeOver
        self.logger.info(f"swipe from ( " + str(fx) + " , " + str(fy) + " ) --> ( " + str(tx) + " , " + str(ty) + " )")
        self.u2.swipe(fx * self.ratio, fy * self.ratio, tx * self.ratio, ty * self.ratio, duration)
        if post_sleep_time > 0:
            time.sleep(post_sleep_time)

    def get_ap(self, is_main_page=False):
        if is_main_page:
            region = {
                'CN': (485, 23, 586, 54),
                'Global': (536, 26, 619, 44),
                'JP': (536, 26, 619, 44)
            }
            region = region[self.server]
        else:
            region = {
                'CN': (530, 10, 642, 40),
                'Global': (502, 13, 612, 33),
                'JP': (502, 13, 612, 33)
            }
            region = region[self.server]
        ocr_res = self.ocr.get_region_res(
            self,
            region,
            "en-us",
            "AP",
            "0123456789/"
        )
        try:
            count_text, maximum_text = ocr_res.split('/')
            count = int(count_text)
            maximum = int(maximum_text)
            if 0 <= count <= 999 and 0 < maximum <= 999:
                data = {
                    "count": count,
                    "max": maximum,
                    "time": time.time()
                }
                self.config_set.set("ap", data)
                return count
        except ValueError:
            pass

        self.logger.warning("Failed to get AP.")
        return 999

    def get_pyroxene(self, is_main_page=False):
        if is_main_page:
            region = {
                "CN": (871, 25, 967, 52),
                "Global": (871, 25, 967, 52),
                "JP": (897, 26, 1008, 44)
            }
        else:
            region = {
                "CN": (965, 10, 1070, 40),
                "Global": (961, 10, 1072, 40),
                "JP": (932, 13, 1069, 33)
            }
        region = region[self.server]
        ocr_res = self.ocr.get_region_res(
            self,
            region,
            "en-us",
            "Pyroxene",
            "0123456789,",
            0.2
        )
        ret = 0
        for j in range(0, len(ocr_res)):
            if not ocr_res[j].isdigit():
                continue
            ret = ret * 10 + int(ocr_res[j])
        data = {
            "count": ret,
            "time": time.time()
        }
        self.config_set.set("pyroxene", data)
        return ret

    def get_creditpoints(self, is_main_page=False):
        if is_main_page:
            region = {
                'CN': (671, 20, 819, 52),
                'Global': (671, 20, 819, 52),
                'JP': (700, 26, 847, 44)
            }
        else:
            region = {
                'CN': (745, 10, 912, 40),
                'Global': (741, 10, 912, 40),
                'JP': (714, 13, 859, 33)
            }
        region = region[self.server]
        ocr_res = self.ocr.get_region_res(
            self,
            region,
            "en-us",
            "Credit Points",
            "0123456789,",
            0.2
        )
        ret = 0
        for j in range(0, len(ocr_res)):
            if not ocr_res[j].isdigit():
                continue
            ret = ret * 10 + int(ocr_res[j])
        data = {
            "count": ret,
            "time": time.time()
        }
        self.config_set.set("creditpoints", data)
        return ret

    @staticmethod
    def is_float(s):
        try:
            float(s)
            return True
        except ValueError:
            return False

    def init_all_data(self):
        self.logger.info("--------Initializing All Data----------")
        self.flag_run = True
        init_funcs = [
            self.init_config,
            self.init_device,
            self.init_image_resource,
            self.init_rgb
        ]
        self.scheduler = Scheduler(self.update_signal, self.config_path)
        for (func) in init_funcs:
            if not func():
                self.logger.critical("Initialization Failed")
                self.flag_run = False
                return False

        self.logger.info("--------Initialization Finished----------")
        return True

    def set_screenshot_interval(self, interval):
        self.screenshot_interval = self.screenshot.set_screenshot_interval(interval)

    def wait_uiautomator_start(self):
        for i in range(0, 10):
            try:
                self.u2.uiautomator.start()
                while not self.u2.uiautomator.running():
                    time.sleep(0.1)
                self.latest_img_array = self.normalize_screenshot(
                    cv2.cvtColor(np.array(self.u2.screenshot()), cv2.COLOR_RGB2BGR)
                )
                return
            except Exception as e:
                print(e)
                self.u2.uiautomator.start()

    def daily_config_refresh(self):
        now = datetime.now()
        hour = now.hour
        last_refresh = datetime.fromtimestamp(self.config.last_refresh_config_time)
        last_refresh_hour = last_refresh.hour
        daily_reset = 4 - (self.server == 'JP' or self.server == 'Global')
        if now.day == last_refresh.day and now.year == last_refresh.year and now.month == last_refresh.month and \
                ((hour < daily_reset and last_refresh_hour < daily_reset) or (
                        hour >= daily_reset and last_refresh_hour >= daily_reset)):
            return
        else:
            self.config.last_refresh_config_time = time.time()
            self.config_set.set("last_refresh_config_time", time.time())
            self.refresh_create_time()
            self.refresh_common_tasks()
            self.refresh_hard_tasks()
            self.logger.info("daily config refreshed")

    def refresh_create_time(self):
        self.config.alreadyCreateTime = 0
        self.config_set.set("alreadyCreateTime", 0)
        self.config_set.config.alreadyCreateTime = 0

    def refresh_common_tasks(self):
        from module.explore_tasks.sweep_task import read_task
        temp = self.config.mainlinePriority
        self.config.unfinished_normal_tasks = []
        if type(temp) is str:
            temp = temp.split(',')
        for i in range(0, len(temp)):
            try:
                self.config.unfinished_normal_tasks.append(read_task(temp[i], True))
            except Exception as e:
                self.logger.error(e.__str__())
        self.config_set.set("unfinished_normal_tasks", self.config.unfinished_normal_tasks)

    def refresh_hard_tasks(self):
        from module.explore_tasks.sweep_task import read_task
        self.config.unfinished_hard_tasks = []
        temp = self.config.hardPriority
        if type(temp) is str:
            temp = temp.split(',')
        for i in range(0, len(temp)):
            try:
                self.config.unfinished_hard_tasks.append(read_task(temp[i], False))
            except Exception as e:
                self.logger.error(e.__str__())
        self.config_set.set("unfinished_hard_tasks", self.config.unfinished_hard_tasks)

    def handle_then(self):
        action = self.config_set.config.then
        if action == '无动作' or not self.scheduler.is_wait_long():  # Do Nothing
            return
        elif action == '退出 Baas':  # Exit Baas
            self.exit_baas()
        elif action == '退出 模拟器':  # Exit Emulator
            self.exit_emulator()
        elif action == '退出 Baas 和 模拟器':  # Exit Baas and Emulator
            self.exit_emulator()
            self.exit_baas()
        elif action == '关机':  # Shutdown
            self.shutdown()
        self.signal_stop()  # avoid rerunning then action in case of error

    def exit_emulator(self):
        self.logger.info(f"-- BAAS Exit Emulator --")
        if self.config.emulatorIsMultiInstance:
            name = self.config.multiEmulatorName
            num = self.config.emulatorMultiInstanceNumber
            self.logger.info(f"-- Exit Multi Emulator --")
            self.logger.info(f"EmulatorName         : {name}")
            self.logger.info(f"MultiInstanceNumber  : {num}")
            emulator_manager.stop_simulator_classic(name, num)
        else:
            self.file_path = self.config.program_address
            if not process_api.terminate(self.file_path):
                self.logger.error("Emulator exit failed")
                return False
        return True

    def exit_baas(self):
        if self.exit_signal is not None:
            self.exit_signal.emit(0)

    def shutdown(self):
        try:
            self.start_shutdown()
            answer = toast(title='BAAS: Cancel Shutdown?',
                           body='All tasks have been completed: shutting down. Do you want to cancel?',
                           button='Cancel',
                           duration='long'
                           )
            # cancel button pressed
            if answer == {'arguments': 'http:Cancel', 'user_input': {}}:
                self.cancel_shutdown()
        except:
            self.logger.error("Failed to shutdown. It may be due to a lack of administrator privileges.")

    def start_shutdown(self):
        self.logger.info("Running shutdown")
        subprocess.run(["shutdown", "-s", "-t", "60"])

    def cancel_shutdown(self):
        self.logger.info("Shutdown cancelled")
        subprocess.run(["shutdown", "-a"])

    def check_resolution(self):
        if self.is_android_device:
            self.resolution = self._get_android_device_resolution()
        else:
            app_window = self.connection.app_process_window
            if app_window.is_fullscreen_or_maximized():
                self.resolution = app_window.get_resolution(activate=False)
                self.logger.warning("Window is fullscreen or maximized, skip auto resize to 1280x720.")
            else:
                self.resolution = app_window.get_resolution()
            if self.resolution != (1280, 720):
                if app_window.is_fullscreen_or_maximized():
                    self.logger.warning("Screen Size is not 1280x720, but auto resize only works in windowed mode.")
                else:
                    self.logger.warning("Window client area is not 1280x720, resizing it to 1280x720.")
                    success, final_resolution = app_window.resize_client_area(1280, 720)
                    self.resolution = app_window.get_resolution()
                    if success:
                        self.logger.info("Window client area resized to 1280x720.")
                    else:
                        self.logger.warning(f"Failed to resize window client area to 1280x720, final size: {final_resolution}.")

        self.logger.info("Screen Size  " + str(self.resolution))
        self.check_screen_ratio(self.resolution[0], self.resolution[1])
        if self.resolution[0] != 1280:
            self.logger.warning("Screen Size is not 1280x720, we recommend you to use 1280x720.")
        if self.ocr_img_pass_method == 0:
            self.ocr.create_shared_memory(self, self.resolution[0] * self.resolution[1] * 3)
        self.ratio = self.resolution[0] / 1280
        self.logger.info("Screen Size Ratio: " + str(self.ratio))

    def handle_resolution_dynamic_change(self):
        _new = self.connection.app_process_window.get_resolution()
        if self.resolution[0] == _new[0] and self.resolution[1] == _new[1]:
            return
        self.logger.warning("Screen Resolution change detected, we don't recommend you to change screen resolution while running the script.")

        _new = self._wait_resolution_change_finish(_new,10, 0.3)
        if self.resolution[0] == _new[0] and self.resolution[1] == _new[1]:
            self.logger.info("Resolution unchanged.")
            return

        self.check_screen_ratio(_new[0], _new[1])
        _new_ratio = _new[0] / 1280
        self.logger.info(f"Screen Resolution changed {self.resolution[0]}x{self.resolution[1]} --> {_new[0]}x{_new[1]}")
        self.logger.info(f"Screen Size Ratio changed {self.ratio} --> {_new_ratio}")

        self.resolution = _new
        self.ratio = _new_ratio

        if self.ocr_img_pass_method == 0:
            from core.ipc_manager import SharedMemory
            shm = SharedMemory.get(self.shared_memory_name)
            if shm.size < _new[0] * _new[1] * 3:
                self.logger.warning(f"Current shared memory size {shm.size} maybe not enough, recreate shared memory.")
                self.ocr.release_shared_memory(self.shared_memory_name)
                self.ocr.create_shared_memory(self, _new[0] * _new[1] * 3)

    def _wait_resolution_change_finish(self, last_res, static_cnt=10, interval=0.3):
        self.logger.info("Wait Resolution Change Finish")
        cnt = 0
        latest_res = last_res
        while 1:
            if cnt >= static_cnt:
                self.logger.info(f"Resolution change finished, current resolution: {latest_res[0]}x{latest_res[1]}")
                return latest_res
            _new = self.connection.app_process_window.get_resolution()
            if _new[0] == latest_res[0] and _new[1] == latest_res[1]:
                cnt += 1
            else:
                cnt = 0
                latest_res = _new
            time.sleep(interval)


    @staticmethod
    def _accept_resolution(x, y, std_x=16, std_y=9, threshold=0.05):
        return abs(x / y - std_x / std_y) <= threshold

    def check_screen_ratio(self, width, height):
        gcd = math.gcd(width, height)
        screen_ratio = width // gcd, height // gcd
        if screen_ratio == (16, 9):
            return
        self.logger.warning(f"Screen Ratio: {width}:{height} is not a precise 16:9 screen, we recommend you to use a precise 16:9 screen.")
        if self._accept_resolution(width, height, 16, 9, 0.05):
            self.logger.info(f"Screen Ratio close to 16:9. Accept it.")
            return
        self.logger.error(f"Invalid Screen Ratio: {width}:{height}, please adjust your screen resolution to 16:9.")
        raise Exception("Invalid Screen Ratio")

    def _get_android_device_resolution(self):
        self.u2_client = U2Client.get_instance(self.serial)
        self.u2 = self.u2_client.get_connection()
        self.check_atx()
        self.last_refresh_u2_time = time.time()
        return self.resolution_uiautomator2()

    def resolution_uiautomator2(self):
        for i in range(0, 3):
            try:
                info = self.u2.http.get('/info').json()
                w, h = info['display']['width'], info['display']['height']
                if w < h:
                    w, h = h, w
                return w, h
            except Exception as e:
                print(e)
                time.sleep(1)

    def main_page_update_data(self):
        self.get_ap(True)
        self.get_creditpoints(True)
        self.get_pyroxene(True)


if __name__ == '__main__':
    print(os.path.exists(
        "D:\\github\\bass\\blue_archive_auto_script\\src\\atx_app\\atx-agent_0.10.1_linux_386\\atx-agent"))
    # "D:\\github\\bass\\blue_archive_auto_script\\src\\atx_app\\atx-agent_0.10.0_linux_386\\atx-agent"
    import uiautomator2

    u2 = uiautomator2.connect("127.0.0.1:16512")
    from core.utils import Logger

    logger = Logger(None)
    init = BAAS_U2_Initer(u2._adb_device, logger)
    init.uninstall()
