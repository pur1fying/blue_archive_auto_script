"""Lesson catalog migration and task-boundary invariants."""

import asyncio
import json
import logging
from types import SimpleNamespace

import pytest

from core.config import default_config
from core.config.config_set import ConfigSet
from core.config.lesson import LEGACY_CN_REGIONS, LEVELS, refresh_lesson_settings
from module import lesson
from service.channels.sync import SyncChannelHandler
from service.conf.initializer import ConfigInitializer
from service.conf.manager import ConfigManager

CATALOGS = json.loads(default_config.STATIC_DEFAULT_CONFIG)["lesson_region_name"]
CN = CATALOGS["CN"]
PRIORITIES = "lesson_each_region_object_priority"


@pytest.fixture
def initializer(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(ConfigSet, "static_config", None)
    return ConfigInitializer(tmp_path)


def profile(initializer, **values):
    path = initializer.config_root / "test" / "config.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"server": "官服", **values}), encoding="utf-8")
    initializer.check_config("test")
    settings = ConfigSet("test")
    return SimpleNamespace(
        config_set=settings, config=settings.config, static_config=settings.static_config,
        server=settings.server_mode, identifier=settings.server_mode, logger=logging.getLogger("lesson"),
    )


@pytest.mark.parametrize("server,key", [
    ("官服", "CN"), ("B服", "CN"), ("日服PC端", "JP"), ("国际服", "Global_en-us"),
])
def test_new_profiles_only_schedule_the_original_six(initializer, server, key):
    initializer.check_config("new", server=server)
    saved = ConfigSet("new").config
    assert saved.lesson_region_catalog == CATALOGS[key]
    assert saved.lesson_times == [1] * 6 + [0] * (len(CATALOGS[key]) - 6)
    assert saved.lesson_each_region_object_priority == [list(LEVELS)] * len(CATALOGS[key])


def test_global_language_uses_the_same_catalog_and_preserves_empty_tiers(initializer):
    size = len(CATALOGS["Global_en-us"])
    runtime = profile(initializer, server="国际服", lesson_times=[0, 5] + [0] * (size - 2),
                      lesson_each_region_object_priority=[[], ["normal"]])
    for identifier in ("Global_en-us", "Global_ko-kr", "Global_zh-tw"):
        runtime.identifier = identifier
        assert refresh_lesson_settings(runtime)
        assert runtime.config.lesson_times[:2] == [0, 5]
        assert runtime.config.lesson_each_region_object_priority[:2] == [[], ["normal"]]


def test_old_cn_default_keeps_its_short_list_until_confirmation(initializer):
    tiers = [list(LEVELS)] * len(LEGACY_CN_REGIONS)
    runtime = profile(initializer, lesson_times=[1] * 6, lesson_each_region_object_priority=tiers)
    initializer.check_config("test")
    saved = runtime.config_set.read_snapshot()
    assert saved.lesson_region_catalog == list(LEGACY_CN_REGIONS)
    assert saved.lesson_times == [1] * 6
    assert saved.lesson_each_region_object_priority == tiers
    assert lesson.implement(runtime) is True


@pytest.mark.parametrize("catalog,counts,tiers", [
    (CN[::-1], [1] * len(CN), [[]] * len(CN)),
    (CN + ["old"], [1] * (len(CN) + 1), [[]] * (len(CN) + 1)),
    ([], [5, 0], [["normal"], []]),
    (CN, [True] * len(CN), [[]] * len(CN)),
    (CN, [100] * len(CN), [[]] * len(CN)),
    (CN, [0] * len(CN), [["unknown"]] * len(CN)),
    (CN, [0] * len(CN), None),
])
def test_pending_review_survives_restart_and_skips_before_buying_tickets(
    initializer, catalog, counts, tiers, caplog
):
    fields = {"lesson_region_catalog": catalog, "lesson_times": counts, PRIORITIES: tiers}
    runtime = profile(initializer, purchase_lesson_ticket_times="3", **fields)
    initializer.check_config("test")
    saved = runtime.config_set.read_snapshot()
    assert {key: getattr(saved, key) for key in fields} == fields
    assert lesson.implement(runtime) is True
    assert "Skipping lessons" in caplog.text


def test_cn_upgrade_and_sync_confirmation_survive_restart(initializer, tmp_path):
    counts = [0, 4] + [0] * 8 + [2]
    tiers = [[], ["normal", "primary"]] + [["advanced"]] * 9
    running = profile(initializer, server="B服", lesson_times=counts,
                      lesson_each_region_object_priority=tiers)
    assert running.config.lesson_region_catalog == list(LEGACY_CN_REGIONS)
    assert running.config.lesson_times == counts
    assert running.config.lesson_each_region_object_priority == tiers
    assert CN[11] == "狂猎综合艺术地区"
    assert lesson.implement(running) is True
    fields = {"lesson_region_catalog": CN, "lesson_times": counts + [0], PRIORITIES: tiers + [list(LEVELS)]}

    async def confirm():
        manager = ConfigManager(tmp_path, asyncio.get_running_loop())
        channel = SyncChannelHandler(SimpleNamespace(config_manager=manager))
        resource = {"resource": "config", "resource_id": "test"}
        state = await channel._handle_message({"type": "pull", **resource})
        updates = await manager.subscribe_updates()
        ops = [{"op": "replace", "path": "/" + key, "value": value} for key, value in fields.items()]
        reply = await channel._handle_message({
            "type": "patch", **resource, "timestamp": state["timestamp"], "ops": ops,
        })
        assert reply["type"] == "patch_ack"
        assert updates.get_nowait()["ops"] == ops and updates.empty()

    asyncio.run(confirm())
    assert refresh_lesson_settings(running)
    initializer.check_config("test")
    for config in (running.config, ConfigSet("test").config):
        assert {key: getattr(config, key) for key in fields} == fields


def test_server_switch_and_unreadable_profile_skip_safely(initializer):
    runtime = profile(initializer)
    initializer.check_config("test", server="日服")
    assert lesson.implement(runtime) is True
    assert ConfigSet("test").config.lesson_region_catalog == CN
    assert runtime.config.server == "官服"
    (initializer.config_root / "test" / "config.json").write_text("{", encoding="utf-8")
    assert lesson.implement(runtime) is True
