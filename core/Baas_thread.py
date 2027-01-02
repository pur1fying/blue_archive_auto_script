import json
import os
import threading
import time
import traceback

import cv2
import numpy as np

import module.explore_tasks.explore_task
from core import game_assets, main_page, position, utils
from core.config import daily_refresh
from core.config.config_set import ConfigSet
from core.device import emulator_lifecycle, resolution
from core.device.Control import Control
from core.device.Screenshot import Screenshot
from core.device.connection import Connection
from core.exception import FunctionCallTimeout, LogTraceback, PackageIncorrect, RequestHumanTakeOver
from core.notification import notify
from core.ocr import language as ocr_language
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
    'final_restriction_rls': module.final_restriction_rls.implement,
    'event_recap_story': module.event_recap_story.implement,
}


class Baas_thread:
    """Task scheduler runtime and automation facade shared with task modules."""

    def __init__(self, config, logger_signal=None, button_signal=None, update_signal=None, exit_signal=None,
                 jsonify=False):
        self.project_dir = os.path.dirname(os.path.abspath(os.path.dirname(__file__)))
        self.config_set = config
        self.config_path = self.config_set.config_dir
        self.config = None
        self.static_config = ConfigSet.static_config
        self.logger = utils.Logger(logger_signal, jsonify=jsonify)

        self.button_signal = button_signal
        self.update_signal = update_signal
        self.exit_signal = exit_signal

        self.connection = None
        self.is_android_runtime = utils.is_android_runtime()
        self.is_android_device = False
        self.control = None
        self.screenshot = None
        self.screenshot_interval = None
        self.u2_client = None
        self.u2 = None
        self.serial = None
        self.package_name = None
        self.activity_name = None
        self.server = None
        self.identifier = None
        self.current_game_activity = None
        self.dailyGameActivity = None
        self.resolution = None
        self.ratio = None

        self.process_name = None
        self.emulator_start_stat = None
        self.file_path = None
        self.wait_time = None

        self.scheduler = None
        self.flag_run = None
        self.next_time = 0
        self.task_finish_to_main_page = False
        self.last_refresh_u2_time = 0

        self.ocr = None
        self.ocr_language = None
        self.ocr_img_pass_method = None
        self.shared_memory_name = None
        self.rgb_feature = None
        self.latest_img_array = None
        self.stage_data = {}

    # ------------------------------------------------------------------
    # Basic accessors and OCR configuration
    # ------------------------------------------------------------------

    def set_ocr(self, ocr):
        self.ocr = ocr
        ocr_client = getattr(ocr, "client", None)
        ocr_config = getattr(ocr_client, "config", None)
        if (
            ocr is None
            or self.is_android_runtime
            or getattr(ocr_config, "server_is_remote", False)
        ):
            self.ocr_img_pass_method = 1
        else:
            from core.ocr.baas_ocr_client.Client import normalize_shared_memory_name

            self.ocr_img_pass_method = 0
            raw_dir = self.config_set.config_dir.rstrip("/\\") if self.config_set.config_dir else ""
            raw_name = os.path.basename(raw_dir)
            self.shared_memory_name = normalize_shared_memory_name(raw_name)

    def get_logger(self):
        return self.logger

    def get_config(self):
        return self.config_set

    def set_screenshot_interval(self, interval):
        self.screenshot_interval = self.screenshot.set_screenshot_interval(interval)

    def signal_stop(self):
        self.flag_run = False
        if self.button_signal is not None:
            self.button_signal.emit("启动")

    # ------------------------------------------------------------------
    # Initialization orchestration
    # ------------------------------------------------------------------

    def init_all_data(self):
        self.logger.section("Initializing All Data")
        self.flag_run = True
        init_funcs = [
            self.init_config,
            self.init_device,
            self.init_image_resource,
            self.init_rgb,
        ]
        self.scheduler = Scheduler(self.update_signal, self.config_path)
        for func in init_funcs:
            if not func():
                self.logger.critical("Initialization Failed")
                self.flag_run = False
                return False

        self.logger.section("Initialization Finished")
        return True

    def init_config(self):
        return daily_refresh.init_runtime_config(self)

    def init_device(self) -> bool:
        self.logger.section("Init Device")
        try:
            emulator_lifecycle.start_emulator(self)
        except Exception as e:
            self.logger.error(str(e))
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
            self.screenshot_interval = self.screenshot.screenshot_interval
            self.control = Control(self)

            self.check_resolution()
            ocr_language.detect_ocr_language(self)
            self.identifier = self.server
            if self.server == "Global":
                self.identifier += "_" + self.ocr_language
            if self.ocr is not None and self.ocr_language is not None:
                # Dynamically ensure the server OCR language model is initialized (e.g. JP ja-jp in service mode).
                self.ocr.init_baas_model(self)
                self.ocr.test_models([self.ocr_language], self.logger)
            self.logger.section("Device Init Finished")
            return True
        except Exception as e:
            self.logger.error(str(e))
            self.logger.error("Emulator initialization failed")
            return False

    def init_image_resource(self):
        return position.init_image_data(self)

    def init_rgb(self):
        try:
            file_name = self.project_dir + '/src/rgb_feature/' + self.identifier + '.json'
            with open(file_name, 'r', encoding='utf-8') as f:
                self.rgb_feature = json.load(f)['rgb_feature']
            self.logger.kv("RGB Features", f"{self.identifier} ({len(self.rgb_feature)})")
            return True
        except Exception as e:
            self.logger.error(str(e))
            self.logger.error("Rgb_Feature initialization failed")
            return False

    # ------------------------------------------------------------------
    # Input and screenshot facade
    # ------------------------------------------------------------------

    def click(self, x, y, count=1, rate=0, duration=0, wait_over=False):
        if not self.flag_run:
            raise RequestHumanTakeOver
        if self.control.method == "nemu":
            self.click_thread(x, y, count, rate, duration)
            return
        click_ = threading.Thread(target=self.click_thread, args=(x, y, count, rate, duration))
        click_.start()
        if wait_over:
            click_.join()

    def click_thread(self, x, y, count=1, rate=0, duration=0):
        if count == 1:
            self.logger.info(f"Click @ ({x},{y})")
        else:
            self.logger.info(f"Click {count} times @ ({x},{y})")
        for _ in range(count):
            if not self.flag_run:
                break
            if rate > 0:
                time.sleep(rate)
            click_x = int(min(1280, max(0, x + np.random.uniform(-5, 5))) * self.ratio)
            click_y = int(min(720, max(0, y + np.random.uniform(-5, 5))) * self.ratio)
            self.control.click(click_x, click_y)
            if duration > 0:
                time.sleep(duration)

    def swipe(self, fx, fy, tx, ty, duration=None, post_sleep_time=0):
        if not self.flag_run:
            raise RequestHumanTakeOver
        self.logger.info(f"swipe from ( {fx} , {fy} ) --> ( {tx} , {ty} )")
        self.control.swipe(fx * self.ratio, fy * self.ratio, tx * self.ratio, ty * self.ratio, duration)
        if post_sleep_time > 0:
            time.sleep(post_sleep_time)

    def u2_swipe(self, fx, fy, tx, ty, duration=None, post_sleep_time=0):
        if not self.flag_run:
            raise RequestHumanTakeOver
        self.logger.info(f"swipe from ( {fx} , {fy} ) --> ( {tx} , {ty} )")
        self.u2.swipe(fx * self.ratio, fy * self.ratio, tx * self.ratio, ty * self.ratio, duration)
        if post_sleep_time > 0:
            time.sleep(post_sleep_time)

    def u2_get_screenshot(self):
        img = cv2.cvtColor(np.array(self.u2.screenshot()), cv2.COLOR_RGB2BGR)
        return self.normalize_screenshot(img)

    def get_screenshot_array(self):
        if not self.flag_run:
            raise RequestHumanTakeOver
        return self.normalize_screenshot(self.screenshot.screenshot())

    def normalize_screenshot(self, img):
        return resolution.normalize_screenshot(self, img)

    def update_screenshot_array(self):
        img = self.get_screenshot_array()
        if img is None:
            self.logger.warning("Screenshot capture returned None; keeping previous frame.")
            return
        self.latest_img_array = img

    def check_resolution(self):
        resolution.check_resolution(self)

    def handle_resolution_dynamic_change(self):
        resolution.handle_resolution_dynamic_change(self)

    def wait_uiautomator_start(self):
        resolution.wait_uiautomator_start(self)

    # ------------------------------------------------------------------
    # Task scheduling loop and failure recovery
    # ------------------------------------------------------------------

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
        """Run scheduled tasks until stopped by the user or an unrecoverable error."""
        try:
            self.logger.section("Start Scheduler")
            self.solve('restart')  # check package and go to main_page
            while self.flag_run:
                next_task = self.scheduler.heartbeat()
                if next_task:
                    self.task_finish_to_main_page = True
                    self.daily_config_refresh()
                    if not utils.is_android_native_capture() and time.time() - self.last_refresh_u2_time > 10800:
                        self.solve('refresh_uiautomator2')
                    self.genScheduleLog(next_task)

                    task_sequence = (
                        [(task, 'pre_task') for task in next_task['pre_task']]
                        + [(next_task['current_task'], 'current_task')]
                        + [(task, 'post_task') for task in next_task['post_task']]
                    )

                    current_task_next_time = 0
                    for task, task_type in task_sequence:
                        if not self.flag_run:
                            break
                        self.logger.info(f"{task_type}: [ {task} ] start")
                        if task_type == 'current_task':
                            self.next_time = 0
                        if not self.solve(task):
                            self.signal_stop()
                            notify(title='', body='任务已停止')
                            return False
                        if task_type == 'current_task':
                            current_task_next_time = self.next_time

                    if self.flag_run:
                        next_tick = self.scheduler.systole(next_task['current_task'], current_task_next_time)
                        self.logger.info(next_task['current_task'] + " next_time : " + str(next_tick))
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
                        emulator_lifecycle.handle_post_run_action(self)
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

    def solve(self, activity) -> bool:
        """Execute one task from ``func_dict`` with bounded retry and recovery."""
        max_attempts = 3
        for attempt in range(max_attempts):
            # Expose the attempt index so tasks can avoid regenerating state on recovery retries.
            self._solve_attempt = attempt
            if attempt != 0:
                self.logger.info("Retry Task " + activity + " " + str(attempt))
            try:
                return func_dict[activity](self)
            except FunctionCallTimeout:
                if not self.deal_with_func_call_timeout():
                    if not self.flag_run:
                        return True  # Human take over
                    self.push_and_log_error_msg(
                        "Function Call Timeout",
                        "Failed to Restart Game when function call timeout",
                    )
                    return False
            except PackageIncorrect as e:
                if not self.deal_with_package_incorrect(e.message):
                    if not self.flag_run:
                        return True  # Human take over
                    self.push_and_log_error_msg("Package Incorrect", "Failed to Restart Game when package incorrect")
                    return False
            except Exception:
                if self.flag_run:
                    self.push_and_log_error_msg("Script Error Occurred", traceback.format_exc())
                    return False
                return True  # Human take over
        self.logger.error(f"Task '{activity}' failed after {max_attempts} attempts; stopping execution.")
        return False

    def deal_with_package_incorrect(self, curr_pkg) -> bool:
        """Attempt up to three restarts when the foreground package drifts."""
        if not self.is_android_device:
            self.logger.warning("Package recovery is only supported on Android devices.")
            return False
        self.logger.info("Handle package incorrect")
        self.logger.warning("Package incorrect")
        self.logger.warning(f"Expected: {self.package_name}")
        self.logger.warning(f"Get     : {curr_pkg}")
        self.logger.warning("Restarting game")
        for attempt in range(3):
            if attempt != 0:
                package = self.connection.get_current_package()
                if package == self.package_name:
                    self.logger.info("current app is target app, close the game and call task restart")
                    self.connection.close_current_app(package)
            try:
                func_dict['restart'](self)
                return True
            except RequestHumanTakeOver:
                return False
            except Exception:
                pass
        return False

    def deal_with_func_call_timeout(self) -> bool:
        """Recover from a ``co_detect`` timeout by restarting the game or returning to main page."""
        self.logger.info("Handle function call timeout")
        if not self.is_android_device:
            window = getattr(self.connection, "app_process_window", None)
            if window is not None and callable(getattr(window, "is_valid_window", None)) and not window.is_valid_window():
                self.logger.error("PC client window is no longer valid; cannot recover from timeout.")
                return False
            self.logger.info("PC client does not support automatic game restart; attempting to return to main page.")
            try:
                self.to_main_page(time_out=60)
                return True
            except RequestHumanTakeOver:
                return False
            except Exception as exc:
                self.logger.error(f"Return to main page after timeout failed: {exc}")
                return False
        try:
            package = self.connection.get_current_package()
            if package != self.package_name:
                return self.deal_with_package_incorrect(package)
            self.logger.info("current app is target app, close the game and call task restart")
            self.connection.close_current_app(package)
            func_dict['restart'](self)
            return True
        except RequestHumanTakeOver:
            return False
        except Exception as exc:
            self.logger.error(f"Game restart after timeout failed: {exc}")
            return False

    def push_and_log_error_msg(self, title, message):
        push(self.logger, self.config, title)
        LogTraceback(title, message, self)

    # ------------------------------------------------------------------
    # Thin delegates for main-page navigation, assets, and daily refresh
    # ------------------------------------------------------------------

    def daily_config_refresh(self):
        daily_refresh.daily_config_refresh(self)

    def to_main_page(self, skip_first_screenshot=False, time_out=600):
        main_page.to_main_page(self, skip_first_screenshot, time_out=time_out)

    def get_ap(self, is_main_page=False):
        return game_assets.get_ap(self, is_main_page)

    def get_pyroxene(self, is_main_page=False):
        return game_assets.get_pyroxene(self, is_main_page)

    def get_creditpoints(self, is_main_page=False):
        return game_assets.get_creditpoints(self, is_main_page)

    def main_page_update_data(self):
        self.get_ap(True)
        self.get_creditpoints(True)
        self.get_pyroxene(True)
