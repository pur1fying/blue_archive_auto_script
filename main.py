import json
import os
import traceback

from core.exception import RuntimeInitializationError
from core.utils import Logger, env_enabled


class Main:
    def __init__(self, logger_signal=None, ocr_needed=None, *, jsonify=False, lazy_data=False, **kwargs):
        self.ocr_needed = ocr_needed
        self.ocr = None
        self.logger = Logger(logger_signal, jsonify=jsonify)
        self.project_dir = os.path.abspath(os.path.dirname(__file__))
        self.logger.info(self.project_dir)
        if not lazy_data:
            self.init_all_data()
        self.threads = {}

    def init_all_data(self, need_ocr_update_check=True):
        try:
            self.init_ocr(need_ocr_update_check=need_ocr_update_check)
        except Exception as exc:
            self.logger.error("OCR initialization failed")
            self.logger.error(traceback.format_exc())
            if not env_enabled("BAAS_ALLOW_MISSING_OCR"):
                raise RuntimeInitializationError("ocr", str(exc) or type(exc).__name__) from exc
            self.logger.warning("Ocr Init Incomplete. Continuing because missing OCR is allowed.")
        if self.init_static_config() is False:
            raise RuntimeInitializationError("config", "Static config initialization failed")
        self.logger.info("-- All Data Initialization Complete Script ready--")
        return True

    def init_ocr(self, need_ocr_update_check=True):
        from core.ocr import ocr

        if need_ocr_update_check:
            try:
                from core.ocr.baas_ocr_client.server_installer import check_git

                check_git(self.logger)
            except Exception:
                self.logger.error("OCR Update Failed.")
                self.logger.error(traceback.format_exc())
                self.logger.info("Try to Start OCR Server Without Update.")
        self.ocr = ocr.Baas_ocr(logger=self.logger, ocr_needed=self.ocr_needed)
        return True

    def get_thread(
            self,
            config,
            name="1",
            logger_signal=None,
            button_signal=None,
            update_signal=None,
            exit_signal=None
    ):
        from core.Baas_thread import Baas_thread

        t = Baas_thread(config, logger_signal, button_signal, update_signal, exit_signal)
        t.set_ocr(self.ocr)
        self.threads.setdefault(name, t)
        return t

    def stop_script(self, name):
        if name in self.threads:
            self.threads[name].flag_run = False
            del self.threads[name]
            return True
        else:
            return False

    def init_static_config(self):
        from core.config.config_set import ConfigSet

        try:
            if ConfigSet.static_config is None:
                ConfigSet._init_static_config()
            self.static_config = ConfigSet.static_config
            return True
        except Exception:
            self.logger.error("Static Config initialization failed")
            self.logger.error(traceback.format_exc())
            return False

    def operate_dict(self, dic):
        for key in dic:
            if type(dic[key]) is dict:
                dic[key] = self.operate_dict(dic[key])
            else:
                dic[key] = self.operate_item(dic[key])
        return dic

    def is_float(self, s):
        try:
            float(s)
            return True
        except ValueError:
            return False

    def operate_item(self, item):
        if type(item) is int or type(item) is bool or type(item) is float or item is None:
            return item
        if type(item) is str:
            if item.isdigit():
                return int(item)
            elif self.is_float(item):
                return float(item)
            else:
                if item.count(",") == 2:
                    temp = item.split(",")
                    for j in range(0, len(temp)):
                        if temp[j].isdigit():
                            temp[j] = int(temp[j])
                    item = temp
                return item
        else:
            temp = []
            for i in range(0, len(item)):
                if type(item[i]) is dict:
                    temp.append(self.operate_dict(item[i]))
                else:
                    temp.append(self.operate_item(item[i]))
            return temp


if __name__ == '__main__':
    from core.Baas_thread import Baas_thread
    from core.config.config_set import ConfigSet

    ocr_needed = ["en-us"]
    INSTANCE = Main(ocr_needed=ocr_needed)
    config = ConfigSet(config_dir="global")
    bThread = Baas_thread(config, None, None, None)
    bThread.set_ocr(INSTANCE.ocr)
    bThread.init_all_data()
    # tt.update_screenshot_array()
    # for i in range(0, 10):
    #     tt.ocr.get_region_res(tt, (1005, 94, 1240, 129), "ko-kr", "lesson region name")
    # exit(0)
    # from module import create
    # create.create_phase(bThread, 3)

    # create.select_node(bThread, 1)

    # print(json.dumps(res, indent=4))
    # print(len(res))
    # exit(0)
    # bThread.thread_starter()
    # bThread.solve("refresh_uiautomator2")
    # bThread.solve("explore_activity_challenge")
    # bThread.solve("activity_sweep")
    # bThread.solve("tactical_challenge_shop")
    bThread.solve("explore_activity_mission")
    # bThread.solve("explore_activity_story")
    # bThread.solve("common_shop")
    # bThread.solve("total_assault")
    # bThread.solve("cafe_reward")
    # bThread.solve("momo_talk")
    # bThread.solve("explore_normal_task")
    # bThread.solve("explore_hard_task")
    # bThread.solve("normal_task")
    # bThread.solve("hard_task")
    # bThread.solve("arena")
    # bThread.solve("lesson")
    # bThread.solve("group")
    # bThread.solve("mail")
    # bThread.solve("collect_reward")
    # bThread.solve("main_story")
    # bThread.solve("group_story")
    # bThread.solve("mini_story")
    # bThread.solve("clear_special_task_power")
    # bThread.solve("scrimmage")
    # bThread.solve("rewarded_task")
    # bThread.solve("create")
    # bThread.solve("dailyGameActivity")
    # bThread.solve("friend")
    # bThread.solve("joint_firing_drill")
