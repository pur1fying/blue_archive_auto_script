"""Per-profile shop snapshots must never silently reassign a purchase."""

import asyncio
import json
import logging
from types import SimpleNamespace

import pytest

from core.config import default_config
from core.config.config_set import ConfigSet
from core.config.shop import SHOP_CONFIG_SPECS, refresh_shop_settings, shop_needs_review
from module.shop import common_shop, tactical_challenge_shop
from module.shop.shop_utils import refresh_count
from service.channels.sync import SyncChannelHandler
from service.conf.initializer import ConfigInitializer
from service.conf.manager import ConfigManager
from service.runtime import ServiceRuntime

STATIC = json.loads(default_config.STATIC_DEFAULT_CONFIG)


@pytest.fixture
def initializer(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(ConfigSet, "static_config", None)
    return ConfigInitializer(tmp_path)


def test_initialization_uses_each_final_server_and_recovers_corrupt_json(initializer):
    for profile, server in [("first", "国际服"), ("second", "日服"), ("third", "官服")]:
        if profile == "second":
            directory = initializer.config_root / profile
            directory.mkdir()
            (directory / "config.json").write_text("{", encoding="utf-8")
        initializer.check_config(profile, server=server)
    for profile in ("first", "second", "third"):
        settings = ConfigSet(profile)
        for key, snapshot, prices in SHOP_CONFIG_SPECS:
            catalog = STATIC[prices][settings.server_mode]
            assert getattr(settings.config, key) == [0] * len(catalog)
            assert getattr(settings.config, snapshot) == catalog


@pytest.mark.parametrize("key,snapshot,prices", SHOP_CONFIG_SPECS)
def test_initialization_only_resizes_empty_lists_and_backfills_compatible_profiles(
    initializer, key, snapshot, prices
):
    catalog = STATIC[prices]["CN"]
    selected = [1] + [0] * (len(catalog) - 1)
    data = {"server": "官服", key: [0], snapshot: [["obsolete", 10]]}
    initializer._sync_shop_catalog_snapshots("test", data)
    assert data[key] == [0] * len(catalog)
    assert data[snapshot] == catalog
    data = {"server": "官服", key: selected}
    initializer._sync_shop_catalog_snapshots("test", data)
    assert data[key] == selected and data[snapshot] == catalog
    data = {"server": "unknown", key: selected}
    initializer._sync_shop_catalog_snapshots("test", data)
    assert data == {"server": "unknown", key: selected}


@pytest.mark.parametrize("key,snapshot,prices", SHOP_CONFIG_SPECS)
@pytest.mark.parametrize("change", ["legacy", "reorder", "price", "insert", "remove", "invalid"])
def test_unconfirmed_selection_survives_restarts_and_skips_before_device_access(
    initializer, key, snapshot, prices, change, caplog
):
    catalog = STATIC[prices]["CN"]
    old = [row[:] for row in catalog]
    if change == "reorder":
        old[0], old[1] = old[1], old[0]
    elif change == "price":
        old[0][1] += 1
    elif change == "insert":
        old.pop(0)
    elif change == "remove":
        old.append(["obsolete", 10])
    elif change == "legacy":
        old = []
    selected = [1] + [0] * max(0, len(old) - 1)
    if change == "invalid":
        selected[0] = 2
    path = initializer.config_root / "test" / "config.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"server": "官服", key: selected, snapshot: old}), encoding="utf-8")
    for _ in range(2):
        initializer.check_config("test")
        settings = ConfigSet("test")
        assert getattr(settings.config, key) == selected
        assert getattr(settings.config, snapshot) == old
    runtime = SimpleNamespace(
        config_set=settings, config=settings.config, static_config=settings.static_config,
        server=settings.server_mode, logger=logging.getLogger("shop"),
    )
    task = common_shop if key == "CommonShopList" else tactical_challenge_shop
    assert task.implement(runtime) is True
    assert "Skipping" in caplog.text
    assert not shop_needs_review([1] + [0] * (len(catalog) - 1), catalog, catalog)


def test_shop_refresh_bounds():
    assert [refresh_count(value) for value in (-1, "0", "2", 3, "5", None, "")] == [0, 0, 2, 3, 3, 0, 0]


def test_sync_confirmation_survives_server_change_and_next_service_start(initializer, tmp_path):
    key, snapshot, prices = SHOP_CONFIG_SPECS[0]
    old, current = STATIC[prices]["CN"], STATIC[prices]["Global"]
    path = initializer.config_root / "test" / "config.json"
    path.parent.mkdir(parents=True)
    selected = [1] + [0] * (len(old) - 1)
    path.write_text(json.dumps({"server": "官服", key: selected, snapshot: old}), encoding="utf-8")
    initializer.check_config("test", server="国际服")
    before = json.loads(path.read_text(encoding="utf-8"))
    assert before[snapshot] == old and before[key] == selected
    settings = ConfigSet("test")
    running = SimpleNamespace(
        config_set=settings, config=settings.config, server=settings.server_mode,
        logger=logging.getLogger("shop"),
    )
    confirmed = [int(index == current.index(old[0])) for index in range(len(current))]

    async def confirm():
        loop = asyncio.get_running_loop()
        manager = ConfigManager(tmp_path, loop)
        channel = SyncChannelHandler(SimpleNamespace(config_manager=manager))
        resource = {"resource": "config", "resource_id": "test"}
        state = await channel._handle_message({"type": "pull", **resource})
        updates = await manager.subscribe_updates()
        operations = [
            {"op": "replace", "path": "/" + key, "value": confirmed},
            {"op": "replace", "path": "/" + snapshot, "value": current},
        ]
        reply = await channel._handle_message({
            "type": "patch", **resource, "timestamp": state["timestamp"], "ops": operations,
        })
        assert reply["type"] == "patch_ack"
        assert updates.get_nowait()["ops"] == operations
        assert updates.empty()
        assert getattr(running.config, key) == selected
        assert refresh_shop_settings(running)
        assert getattr(running.config, key) == confirmed
        assert getattr(running.config, snapshot) == current
        ServiceRuntime(tmp_path, loop)._ensure_config()

    asyncio.run(confirm())
    after = json.loads(path.read_text(encoding="utf-8"))
    assert after == {**before, key: confirmed, snapshot: current}
    assert not shop_needs_review(after[key], after[snapshot], current)


def test_running_shop_rejects_server_switch_or_unreadable_profile(initializer):
    initializer.check_config("test", server="官服")
    settings = ConfigSet("test")
    running = SimpleNamespace(
        config_set=settings, config=settings.config, server=settings.server_mode,
        logger=logging.getLogger("shop"),
    )
    initializer.check_config("test", server="国际服")
    assert not refresh_shop_settings(running)
    assert running.config.server == "官服"
    (initializer.config_root / "test" / "config.json").write_text("{", encoding="utf-8")
    assert not refresh_shop_settings(running)
