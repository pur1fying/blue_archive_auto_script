import json
import threading
import time
from datetime import datetime, timedelta, timezone

from core.config.json_file import write_json_atomic

lock = threading.Lock()


class Scheduler:

    def __init__(self, update_signal, path):
        super().__init__()
        self.event_map = {}
        self.first_waiting = None
        self.event_config_path = path + "/event.json"
        self.update_signal = update_signal
        self._event_config = []
        self._current_task = None
        self._valid_task_queue = []
        self._currentTaskDisplay = None
        self._waitingTaskDisplayQueue = []
        self.funcs = []
        self._read_config()

    def get_interval(self, func_name):
        for item in self._event_config:
            if item['func_name'] == func_name:
                return item['interval']
        return 0

    def get_daily_reset(self, func_name):
        for item in self._event_config:
            if item['func_name'] == func_name:
                resets = item.get('daily_reset') or []
                return [list(x) for x in resets]
        return []

    def is_event_enabled(self, func_name) -> bool:
        """Read-only check of the latest on-disk enabled state."""
        self._read_config()
        for item in self._event_config:
            if item['func_name'] == func_name:
                return bool(item.get('enabled', False))
        return False

    def _read_config(self):
        with lock:
            with open(self.event_config_path, 'r', encoding='utf-8') as f:
                self._event_config = json.load(f)
                if self.event_map == {}:
                    for item in self._event_config:
                        self.funcs.append(item['func_name'])
                        self.event_map[item['func_name']] = item['event_name']

    def _commit_change(self):
        write_json_atomic(self.event_config_path, self._event_config, indent=2)

    @classmethod
    def get_next_time(cls, hour, minute, second):
        t = datetime.now(timezone.utc)
        deltaDay = 0
        if t.hour > hour or (t.hour == hour and t.minute > minute) or (
            t.hour == hour and t.minute == minute and t.second > second):
            deltaDay = 1
        td = timedelta(days=deltaDay)
        return (t.replace(hour=hour, minute=minute, second=second, microsecond=0) + td).timestamp()

    def systole(self, task_name: str, next_time=0, force_task=False):
        if force_task or task_name == self._current_task['current_task']:
            # `lock` is a module-level non-reentrant Lock, and `_read_config()`
            # also acquires it: read directly inside `with lock:` and merge only
            # the target next_tick so concurrent enabled/patch writes survive.
            with lock:
                with open(self.event_config_path, 'r', encoding='utf-8') as f:
                    event_config = json.load(f)
                for event in event_config:
                    if event['func_name'] == task_name:
                        if next_time > 0:
                            event['next_tick'] = time.time() + next_time
                        else:
                            interval = event['interval']
                            if event['interval'] <= 0:
                                interval = 86400
                            daily_reset = event['daily_reset']  # [hour, minute, second] in UTC
                            sorted(daily_reset, key=lambda x: x[0] * 3600 + x[1] * 60 + x[2])
                            current = datetime.now(timezone.utc).timestamp()
                            temp = 2 ** 63

                            for i in range(0, len(daily_reset)):
                                temp = min(self.get_next_time(daily_reset[i][0], daily_reset[i][1], daily_reset[i][2]),
                                           temp)
                            if current + interval >= temp:
                                event['next_tick'] = temp
                            else:
                                if event['interval'] > 0:
                                    event['next_tick'] = time.time() + event['interval']
                                else:
                                    event['next_tick'] = time.time() + 86400
                        event['next_tick'] = int(event['next_tick'])
                        write_json_atomic(self.event_config_path, event_config, indent=2)
                        self._event_config = event_config
                        return datetime.fromtimestamp(event['next_tick'])

    def heartbeat(self):
        """
            Get the next task to be executed.
        """
        self.update_valid_task_queue()
        if len(self._valid_task_queue) != 0:
            self.first_waiting = True
            self._current_task = self._valid_task_queue[0]
            self._currentTaskDisplay = self.event_map[self._current_task['current_task']]
            self._valid_task_queue.pop(0)
            if self._waitingTaskDisplayQueue:
                self._waitingTaskDisplayQueue.pop(0)
            if self.update_signal is not None:
                self.update_signal.emit([self._currentTaskDisplay, *self._waitingTaskDisplayQueue])
            return self._current_task
        else:
            if self.first_waiting:
                self.first_waiting = False
                if self.update_signal is not None:
                    self.update_signal.emit(["暂无任务"])
            return None

    def update_valid_task_queue(self):
        """
            Update the task queue.
            1. Filter out unqualified unqualified tasks:
                a. enabled = False
                b. next_tick > current time
            2. Sort by priority.
        """
        self._read_config()
        time_since_epoch = time.time()
        now = datetime.now()
        time_since_midnight = Scheduler.convert_to_seconds(now.hour, now.minute, now.second)

        _valid_event = [x for x in self._event_config if x['enabled'] and x['next_tick'] <= time_since_epoch and \
                        not self.is_disable_period(x, time_since_midnight)]  # filter out event not ready
        _valid_event = sorted(_valid_event, key=lambda x: x['priority'])  # sort by priority

        self._valid_task_queue = []
        self._waitingTaskDisplayQueue = []
        for i in range(0, len(_valid_event)):
            self._waitingTaskDisplayQueue.append(_valid_event[i]['event_name'])
            thisTask = {
                "pre_task": [],
                "current_task": _valid_event[i]["func_name"],
                "post_task": [],
            }
            temp = []
            for j in range(0, len(_valid_event[i]["pre_task"])):
                if _valid_event[i]['pre_task'][j] not in self.funcs:
                    continue
                temp.append(_valid_event[i]['pre_task'][j])
            thisTask["pre_task"] = temp
            temp = []
            for j in range(0, len(_valid_event[i]["post_task"])):
                if _valid_event[i]["post_task"][j] not in self.funcs:
                    continue
                temp.append(_valid_event[i]["post_task"][j])
            thisTask["post_task"] = temp
            self._valid_task_queue.append(thisTask)

    @staticmethod
    def convert_to_seconds(hour, minute, second) -> float:
        return hour * 3600 + minute * 60 + second

    @staticmethod
    def is_disable_period(event_list, time_since_midnight) -> bool:
        disabled = event_list["disabled_time_range"]
        for period in disabled:
            start = Scheduler.convert_to_seconds(*period[0])
            end = Scheduler.convert_to_seconds(*period[1])
            if start <= time_since_midnight <= end:
                return True
        return False

    def is_wait_long(self) -> bool:
        """
        allows tactical challenge to be fully completed and triggers then action
        by determining whether the wait is less than 2 minutes
        """
        time_since_epoch = time.time()
        now = datetime.now()
        time_since_midnight = Scheduler.convert_to_seconds(now.hour, now.minute, now.second)

        _valid_event = [x for x in self._event_config if x['enabled'] and \
                        x['next_tick'] > time_since_epoch and \
                        not self.is_disable_period(x, time_since_midnight)]
        if _valid_event:
            event_list = min(_valid_event, key=lambda x: x['next_tick'])
            next_tick = event_list['next_tick']
            difference = next_tick - time_since_epoch
            return difference > 120

        return True

    def getWaitingTaskList(self):
        return self._waitingTaskDisplayQueue

    def getCurrentTaskName(self):
        return self._currentTaskDisplay
