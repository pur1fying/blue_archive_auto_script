"""Behaviour of the bundled baas.scheduled-settings plugin and its panel backend.

Covers the regressions found in review: month-card switching must not skip an already
due event, overdue plans must apply in scheduled-time order, panel commands must refuse
writes while the plugin is disabled or untrusted, and the Windows task install must not
depend on PATH / USERDOMAIN from the plugin worker environment.
"""

import json
import os
import time
from datetime import datetime, timedelta, timezone

import pytest

PLUGIN_ID = "baas.scheduled-settings"


def _event(func_name, next_tick, enabled=True):
    return {
        "enabled": enabled,
        "priority": 1,
        "interval": 0,
        "daily_reset": [[20, 0, 0]],
        "next_tick": next_tick,
        "event_name": func_name,
        "func_name": func_name,
        "disabled_time_range": [],
        "pre_task": [],
        "post_task": [],
    }


@pytest.fixture
def sched(tmp_path, monkeypatch):
    from service.api import power_plans

    module = power_plans._sched()
    state_dir = tmp_path / "scheduled_settings"
    monkeypatch.setattr(module, "CONFIG_ROOT", tmp_path / "config")
    monkeypatch.setattr(module, "STATE_DIR", state_dir)
    monkeypatch.setattr(module, "LOG_FILE", state_dir / "apply.log")
    monkeypatch.setattr(module, "PLANS_FILE", state_dir / "plans.json")
    profile = tmp_path / "config" / "test"
    profile.mkdir(parents=True)
    (profile / "config.json").write_text(json.dumps({
        "rewarded_task_times": "5,5,5",
        "scrimmage_times": "5,5,5",
        "mainlinePriority": "29-3-max",
        "hardPriority": "29-3-3",
    }), encoding="utf-8")
    return module


def _profile(sched, config_id="test"):
    base = sched.CONFIG_ROOT / config_id

    def read(name):
        return json.loads((base / name).read_text(encoding="utf-8"))

    return read("config.json"), read("event.json")


def _enable_plugin(sched, digest="0" * 64, config_id="test"):
    path = sched.CONFIG_ROOT / config_id / "plugins.json"
    path.write_text(json.dumps({
        "schema_version": 1,
        "plugins": {PLUGIN_ID: {"enabled": True, "trusted_digest": digest, "revision": 0, "values": {}}},
    }), encoding="utf-8")


def test_monthly_off_keeps_already_due_rewarded_task(sched):
    due = int(datetime(2026, 12, 30, 20, 0, 0, tzinfo=timezone.utc).timestamp())  # 12-31 04:00 local
    (sched.CONFIG_ROOT / "test" / "event.json").write_text(json.dumps([
        _event("rewarded_task", due),
        _event("scrimmage", due),
    ]), encoding="utf-8")

    sched.apply_changes(
        "test",
        {"rewarded_task_times": "2,2,2", "scrimmage_times": "2,2,2"},
        {"rewarded_task": True, "scrimmage": False},
        "手动-无月卡",
    )

    cfg, events = _profile(sched)
    by_name = {event["func_name"]: event for event in events}
    assert cfg["rewarded_task_times"] == "2,2,2"
    assert by_name["rewarded_task"]["enabled"] is True
    assert by_name["rewarded_task"]["next_tick"] == due
    assert by_name["scrimmage"]["enabled"] is False


def test_enabling_a_disabled_event_arms_a_future_tick(sched):
    stale = int(time.time()) - 86400
    (sched.CONFIG_ROOT / "test" / "event.json").write_text(json.dumps([
        _event("scrimmage", stale, enabled=False),
    ]), encoding="utf-8")

    before = time.time()
    sched.apply_changes("test", {}, {"scrimmage": True}, "手动-有月卡")

    _, events = _profile(sched)
    by_name = {event["func_name"]: event for event in events}
    assert by_name["scrimmage"]["enabled"] is True
    assert by_name["scrimmage"]["next_tick"] > int(before)


def test_overdue_plans_apply_in_scheduled_time_order(sched):
    (sched.CONFIG_ROOT / "test" / "event.json").write_text("[]", encoding="utf-8")
    state = sched.load_state("test")
    state["scheduled_plans"] = [
        {"id": "s2", "name": "B", "at": "2027-01-01T02:00:00.000Z", "created": "2026-12-31 10:00:00",
         "changes": {"mainlinePriority": "29-3-3"}, "events": {}},
        {"id": "s1", "name": "A", "at": "2027-01-01T00:00:00.000Z", "created": "2026-12-31 11:00:00",
         "changes": {"mainlinePriority": "29-1-1"}, "events": {}},
    ]
    sched.save_state("test", state)

    now = datetime(2027, 1, 1, 11, 0, tzinfo=timezone(timedelta(hours=8)))
    results = sched.apply_scheduled("test", {"enable_monthly_switch": False, "month_card_expiry": ""}, now=now)

    cfg, _ = _profile(sched)
    assert cfg["mainlinePriority"] == "29-3-3"
    assert sched.load_state("test")["scheduled_plans"] == []
    order = [line.split("→", 1)[1].split("（", 1)[0] for line in results if line.startswith("计划体力方案→")]
    assert order == ["A", "B"]


def test_panel_commands_refuse_disabled_plugin(sched):
    from service.api import power_plans

    due = int(time.time()) - 60
    (sched.CONFIG_ROOT / "test" / "event.json").write_text(json.dumps([
        _event("rewarded_task", due),
        _event("scrimmage", due),
    ]), encoding="utf-8")
    (sched.CONFIG_ROOT / "test" / "plugins.json").write_text(json.dumps({
        "schema_version": 1,
        "plugins": {PLUGIN_ID: {"enabled": False, "trusted_digest": "0" * 64, "revision": 0, "values": {}}},
    }), encoding="utf-8")

    with pytest.raises(ValueError, match="禁用"):
        power_plans.monthly_apply("test", {"state": "on"})

    cfg, _ = _profile(sched)
    assert cfg["rewarded_task_times"] == "5,5,5"


def test_panel_commands_refuse_untrusted_package(sched):
    from service.api import power_plans

    _enable_plugin(sched, digest="0" * 64)
    sched.upsert_power_plan({"name": "N2/3", "mainlinePriority": "29-3-max"})
    with pytest.raises(ValueError, match="信任"):
        power_plans.apply("test", {"name": "N2/3"})


def test_windows_task_install_does_not_rely_on_worker_env(sched, monkeypatch):
    assert "USERDOMAIN" not in sched._PS_SCRIPT
    assert "USERNAME" not in sched._PS_SCRIPT
    assert "WindowsIdentity" in sched._PS_SCRIPT

    monkeypatch.setenv("PATH", "")
    monkeypatch.delenv("USERNAME", raising=False)
    monkeypatch.delenv("USERDOMAIN", raising=False)
    exe = sched._powershell_exe()
    if os.name == "nt":
        assert os.path.isabs(exe)
        assert os.path.isfile(exe)
    else:
        assert exe == "powershell"
