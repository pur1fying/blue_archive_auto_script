"""Cafe invitation switch invariants across the service, legacy GUI and CLI."""

import asyncio
import json
import logging
import time
from types import SimpleNamespace

import pytest

from core.config import default_config
from core.config.cafe_invite_switches import HAS_NO2_KEY, MARKER_NAME, MASTER_KEY, SUB_EVENTS
from core.config.config_set import ConfigSet
from core.scheduler import Scheduler
from module.cafe_reward import _cafe_invite_cafe_enabled
from service.conf.initializer import ConfigInitializer
from service.conf.manager import ConfigManager


@pytest.fixture
def initializer(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(ConfigSet, "static_config", None)
    return ConfigInitializer(tmp_path)


def write_profile(initializer, *, enabled=(), **values):
    """Create the files the legacy GUI writes, without the service migration."""
    path = initializer.config_root / "test"
    path.mkdir(parents=True)
    initializer.check_static_config()
    config = {**json.loads(default_config.DEFAULT_CONFIG), **values}
    events = json.loads(default_config.EVENT_DEFAULT_CONFIG)
    for item in events:
        if item["func_name"] in SUB_EVENTS:
            item["enabled"] = item["func_name"] in enabled
    (path / "config.json").write_text(json.dumps(config), encoding="utf-8")
    (path / "event.json").write_text(json.dumps(events), encoding="utf-8")
    return path


def invite_state(path):
    settings = ConfigSet("test")
    runtime = SimpleNamespace(
        config=settings.config, config_path=str(path), logger=logging.getLogger("cafe"),
        scheduler=Scheduler(None, str(path)),
    )
    return [_cafe_invite_cafe_enabled(runtime, cafe_no) for cafe_no in (1, 2)]


def sub_events(path):
    events = json.loads((path / "event.json").read_text(encoding="utf-8"))
    return {item["func_name"]: item for item in events if item["func_name"] in SUB_EVENTS}


def patch(root, resource, *operations):
    """Apply one frontend patch and return every resulting push."""
    async def run():
        manager = ConfigManager(root, asyncio.get_running_loop())
        snapshot = await manager.get_snapshot(resource, "test")
        updates = await manager.subscribe_updates()
        ops = [{"op": "replace", "path": path, "value": value} for path, value in operations]
        await manager.apply_patch(resource, "test", ops, snapshot.timestamp, origin="frontend")
        pushes = []
        while not updates.empty():
            pushes.append(updates.get_nowait())
        latest = await manager.get_snapshot(resource, "test")
        return ops, pushes, latest

    return asyncio.run(run())


def enable_path(path, name):
    events = json.loads((path / "event.json").read_text(encoding="utf-8"))
    index = next(i for i, item in enumerate(events) if item["func_name"] == name)
    return f"/{index}/enabled"


@pytest.mark.parametrize("master,has_no2,expected", [
    (True, True, [True, True]), (True, False, [True, False]), (False, True, [False, False]),
])
def test_unmigrated_profile_only_follows_the_master_switch(initializer, master, has_no2, expected):
    path = write_profile(initializer, **{MASTER_KEY: master, HAS_NO2_KEY: has_no2})
    assert not (path / MARKER_NAME).exists()
    assert invite_state(path) == expected


def test_migrated_profile_requires_the_cafe_task(initializer):
    path = write_profile(initializer, **{MASTER_KEY: True, HAS_NO2_KEY: True})
    initializer.check_cafe_invite_link("test")
    assert invite_state(path) == [True, True]
    patch(initializer.project_root, "event", (enable_path(path, "no2_cafe_invite"), False))
    assert invite_state(path) == [True, False]


def test_enabling_an_unavailable_cafe_is_reverted_and_pushed(initializer):
    path = write_profile(initializer, **{MASTER_KEY: False, HAS_NO2_KEY: False})
    initializer.check_cafe_invite_link("test")
    ops, pushes, latest = patch(
        initializer.project_root, "event", (enable_path(path, "no2_cafe_invite"), True))
    assert sub_events(path)["no2_cafe_invite"]["enabled"] is False
    assert [push["origin"] for push in pushes] == ["frontend", "backend"]
    assert pushes[0]["ops"] == ops
    assert pushes[1]["ops"][0]["value"] == latest.data
    assert pushes[0]["timestamp"] < pushes[1]["timestamp"] == latest.timestamp
    assert json.loads((path / "event.json").read_text(encoding="utf-8")) == latest.data
    assert json.loads((path / "config.json").read_text(encoding="utf-8"))[MASTER_KEY] is False


def test_enabling_a_cafe_task_aligns_it_and_turns_the_master_on(initializer):
    path = write_profile(initializer, **{MASTER_KEY: False, HAS_NO2_KEY: False})
    initializer.check_cafe_invite_link("test")
    _, pushes, _ = patch(
        initializer.project_root, "event", (enable_path(path, "no1_cafe_invite"), True))
    event = sub_events(path)["no1_cafe_invite"]
    hour, minute, second = event["daily_reset"][0]
    assert event["enabled"] is True and event["next_tick"] > time.time()
    assert event["next_tick"] % 86400 == hour * 3600 + minute * 60 + second
    assert json.loads((path / "config.json").read_text(encoding="utf-8"))[MASTER_KEY] is True
    assert [(push["resource"], push["origin"]) for push in pushes] == [
        ("event", "frontend"), ("event", "backend"), ("config", "backend")]


def test_master_switch_patch_cascades_to_the_cafe_tasks(initializer):
    path = write_profile(initializer, **{MASTER_KEY: False, HAS_NO2_KEY: True})
    initializer.check_cafe_invite_link("test")
    _, pushes, _ = patch(initializer.project_root, "config", ("/" + MASTER_KEY, True))
    assert all(event["enabled"] for event in sub_events(path).values())
    assert [(push["resource"], push["origin"]) for push in pushes] == [
        ("config", "frontend"), ("config", "backend"), ("event", "backend")]


def test_master_switch_patch_keeps_a_newer_scheduler_tick(initializer):
    path = write_profile(initializer, **{MASTER_KEY: False, HAS_NO2_KEY: True})
    initializer.check_cafe_invite_link("test")

    async def run():
        manager = ConfigManager(initializer.project_root, asyncio.get_running_loop())
        await manager.get_snapshot("event", "test")
        snapshot = await manager.get_snapshot("config", "test")
        written = Scheduler(None, str(path)).systole("lesson", 7777, force_task=True)
        ops = [{"op": "replace", "path": "/" + MASTER_KEY, "value": True}]
        await manager.apply_patch("config", "test", ops, snapshot.timestamp, origin="frontend")
        return written, (await manager.get_snapshot("event", "test")).data

    written, cached = asyncio.run(run())
    events = json.loads((path / "event.json").read_text(encoding="utf-8"))
    assert cached == events
    assert next(item for item in events if item["func_name"] == "lesson")["next_tick"] == int(written.timestamp())
    assert all(event["enabled"] for event in sub_events(path).values())


@pytest.mark.parametrize("resource,path,value", [
    ("config", "/name", "renamed"), ("event", "/0/interval", 1234),
])
def test_unrelated_patch_is_published_once(initializer, resource, path, value):
    write_profile(initializer, **{MASTER_KEY: True, HAS_NO2_KEY: True})
    initializer.check_cafe_invite_link("test")
    ops, pushes, _ = patch(initializer.project_root, resource, (path, value))
    assert [push["ops"] for push in pushes] == [ops]
