"""Daily config refresh must follow server reset boundaries without wiping counts at midnight."""

import json
import logging
from datetime import datetime
from types import SimpleNamespace

import core.config.daily_refresh as daily_refresh
from core.config.config_set import ConfigSet
from core.config.daily_refresh import daily_config_refresh, init_runtime_config
from service.conf.initializer import ConfigInitializer


def _build_runtime(tmp_path, monkeypatch, *, server="CN", last_refresh_ts=0.0, already_create_time=0):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(ConfigSet, "static_config", None)
    profile = tmp_path / "config" / "test"
    profile.mkdir(parents=True)
    seed = {
        "server": "官服" if server == "CN" else ("日服" if server == "JP" else "国际服"),
        "createTime": "999",
        "alreadyCreateTime": already_create_time,
        "last_refresh_config_time": last_refresh_ts,
        "mainlinePriority": "",
        "hardPriority": "",
    }
    (profile / "config.json").write_text(json.dumps(seed), encoding="utf-8")

    initializer = ConfigInitializer(tmp_path)
    initializer.check_static_config()
    initializer.check_and_update_user_config("test")
    settings = ConfigSet("test")
    runtime = SimpleNamespace(
        server=server,
        config_set=settings,
        static_config=settings.static_config,
        logger=logging.getLogger("test_daily_refresh"),
    )
    assert init_runtime_config(runtime)
    return runtime


def _freeze_now(monkeypatch, dt: datetime):
    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return dt if tz is None else dt.astimezone(tz)

    monkeypatch.setattr(daily_refresh, "datetime", FixedDateTime)
    monkeypatch.setattr(daily_refresh.time, "time", lambda: dt.timestamp())


def test_daily_refresh_does_not_reset_after_midnight_before_cn_reset_hour(tmp_path, monkeypatch):
    last_refresh = datetime(2026, 12, 14, 19, 34, 58)
    runtime = _build_runtime(
        tmp_path,
        monkeypatch,
        server="CN",
        last_refresh_ts=last_refresh.timestamp(),
        already_create_time=186,
    )
    _freeze_now(monkeypatch, datetime(2026, 12, 15, 0, 36, 36))

    daily_config_refresh(runtime)

    assert runtime.config.alreadyCreateTime == 186
    assert runtime.config_set.get("alreadyCreateTime") == 186


def test_daily_refresh_resets_at_cn_reset_hour(tmp_path, monkeypatch):
    last_refresh = datetime(2026, 12, 14, 19, 34, 58)
    runtime = _build_runtime(
        tmp_path,
        monkeypatch,
        server="CN",
        last_refresh_ts=last_refresh.timestamp(),
        already_create_time=186,
    )
    _freeze_now(monkeypatch, datetime(2026, 12, 15, 4, 0, 1))

    daily_config_refresh(runtime)

    assert runtime.config.alreadyCreateTime == 0
    assert runtime.config_set.get("alreadyCreateTime") == 0


def test_daily_refresh_resets_between_pre_reset_and_post_reset_same_calendar_day(tmp_path, monkeypatch):
    last_refresh = datetime(2026, 12, 15, 1, 30, 0)
    runtime = _build_runtime(
        tmp_path,
        monkeypatch,
        server="JP",
        last_refresh_ts=last_refresh.timestamp(),
        already_create_time=5,
    )
    _freeze_now(monkeypatch, datetime(2026, 12, 15, 2, 59, 59))
    daily_config_refresh(runtime)
    assert runtime.config.alreadyCreateTime == 5

    _freeze_now(monkeypatch, datetime(2026, 12, 15, 3, 0, 0))
    daily_config_refresh(runtime)
    assert runtime.config.alreadyCreateTime == 0
    assert runtime.config_set.get("alreadyCreateTime") == 0


def test_config_set_persists_already_create_time_across_reloads(tmp_path, monkeypatch):
    runtime = _build_runtime(
        tmp_path,
        monkeypatch,
        server="CN",
        last_refresh_ts=datetime(2026, 12, 14, 19, 34, 58).timestamp(),
        already_create_time=0,
    )
    runtime.config.alreadyCreateTime = int(runtime.config.alreadyCreateTime) + 1
    runtime.config_set.set("alreadyCreateTime", runtime.config.alreadyCreateTime)

    reloaded = SimpleNamespace(
        server="CN",
        config_set=ConfigSet("test"),
        static_config=runtime.static_config,
        logger=logging.getLogger("test_daily_refresh"),
    )
    assert init_runtime_config(reloaded)
    assert reloaded.config.alreadyCreateTime == 1
    assert int(reloaded.config.createTime) - int(reloaded.config.alreadyCreateTime) == 998
