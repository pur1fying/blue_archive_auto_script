"""Push settings must survive profile upgrades and runtime normalization."""

import json
import logging
from types import SimpleNamespace

from core.config.config_set import ConfigSet
from core.config.daily_refresh import init_runtime_config
from service.conf.initializer import ConfigInitializer


def test_push_credentials_remain_strings_after_profile_upgrade(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(ConfigSet, "static_config", None)
    profile = tmp_path / "config" / "test"
    profile.mkdir(parents=True)
    legacy = {"push_after_error": True, "push_telegram_chat_id": "-1001234567890123456"}
    (profile / "config.json").write_text(json.dumps(legacy), encoding="utf-8")

    initializer = ConfigInitializer(tmp_path)
    initializer.check_static_config()
    initializer.check_and_update_user_config("test")
    settings = ConfigSet("test")
    assert settings.config.push_gotify_url == settings.config.push_gotify_token == ""
    settings.set("push_gotify_url", "https://push.example.org/gotify/")
    settings.set("push_gotify_token", "001234567890123456789")
    runtime = SimpleNamespace(
        config_set=settings, static_config=settings.static_config, logger=logging.getLogger()
    )
    assert init_runtime_config(runtime)
    assert runtime.config.push_after_error is True
    assert runtime.config.push_telegram_chat_id == legacy["push_telegram_chat_id"]
    assert runtime.config.push_gotify_url == "https://push.example.org/gotify/"
    assert runtime.config.push_gotify_token == "001234567890123456789"
