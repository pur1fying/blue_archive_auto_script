"""Scheduler.systole must keep event.json edits written while a task was running.

A plugin (for example the scheduled-settings plugin) can switch events off while the
scheduler is executing another task. systole used to write back the whole in-memory
event list it read in heartbeat(), silently undoing those edits.
"""

import json
import time

from core.scheduler import Scheduler


def _event(func_name, priority, next_tick):
    return {
        "enabled": True,
        "priority": priority,
        "interval": 0,
        "daily_reset": [[20, 0, 0]],
        "next_tick": next_tick,
        "event_name": func_name,
        "func_name": func_name,
        "disabled_time_range": [],
        "pre_task": [],
        "post_task": [],
    }


def _make_scheduler(tmp_path):
    config_dir = tmp_path / "config" / "test"
    config_dir.mkdir(parents=True)
    due = int(time.time()) - 5
    events = [_event("rewarded_task", 1, due), _event("scrimmage", 2, due)]
    path = config_dir / "event.json"
    path.write_text(json.dumps(events), encoding="utf-8")
    return Scheduler(None, str(config_dir)), path


def _read(path):
    return {event["func_name"]: event for event in json.loads(path.read_text(encoding="utf-8"))}


def test_systole_keeps_external_event_edits(tmp_path):
    scheduler, path = _make_scheduler(tmp_path)
    task = scheduler.heartbeat()
    assert task["current_task"] == "rewarded_task"

    # Another writer disables scrimmage while rewarded_task is running.
    events = json.loads(path.read_text(encoding="utf-8"))
    for event in events:
        if event["func_name"] == "scrimmage":
            event["enabled"] = False
    path.write_text(json.dumps(events), encoding="utf-8")

    before = time.time()
    scheduler.systole("rewarded_task")

    by_name = _read(path)
    assert by_name["scrimmage"]["enabled"] is False
    assert by_name["rewarded_task"]["enabled"] is True
    assert by_name["rewarded_task"]["next_tick"] >= int(before)


def test_systole_updates_only_the_finished_task(tmp_path):
    scheduler, path = _make_scheduler(tmp_path)
    original = _read(path)
    scheduler.heartbeat()

    before = time.time()
    scheduler.systole("rewarded_task", next_time=60)

    by_name = _read(path)
    assert by_name["rewarded_task"]["next_tick"] >= int(before) + 60
    assert by_name["scrimmage"]["next_tick"] == original["scrimmage"]["next_tick"]
