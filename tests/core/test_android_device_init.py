"""Device startup must respect the selected Android transport."""

import sys
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from core import utils
from core.Baas_thread import Baas_thread
from core.device import connection, resolution
from core.exception import RequestHumanTakeOver
from core.ocr.language import detect_ocr_language


@pytest.fixture
def native_capture(monkeypatch):
    monkeypatch.setattr(utils, "_IS_ANDROID_RUNTIME", True)
    monkeypatch.setenv("BAAS_ANDROID_NATIVE_CAPTURE", "1")
    bridge = SimpleNamespace()
    monkeypatch.setitem(sys.modules, "android_backend", SimpleNamespace(native_device=bridge))
    return bridge


@pytest.fixture
def global_game(native_capture, monkeypatch):
    monkeypatch.delenv("BAAS_ANDROID_GLOBAL_OCR_LANGUAGE", raising=False)
    return SimpleNamespace(
        server="Global", is_android_device=True, package_name="com.nexon.bluearchive",
        config=SimpleNamespace(android_global_ocr_language="auto"), logger=Mock(), u2=Mock(),
    )


@pytest.mark.parametrize("package,code,expected", [
    ("com.nexon.bluearchive", "Tw", "zh-tw"),
    ("com.nexon.bluearchiveone", "Kr", "ko-kr"),
    ("com.nexon.bluearchiveteen", "En", "en-us"),
])
def test_embedded_language_reads_the_selected_game(global_game, package, code, expected):
    global_game.package_name = package
    global_game.u2.shell.return_value = ('{"Language":"%s","VoiceLanguage":"JP"}' % code, 0)
    detect_ocr_language(global_game)
    assert global_game.ocr_language == expected
    global_game.u2.shell.assert_called_once()
    assert f"/Android/data/{package}/files/DeviceOption" in global_game.u2.shell.call_args.args[0]
    global_game.logger.warning.assert_not_called()


def test_profile_language_precedes_legacy_override_and_is_not_shared(global_game, monkeypatch):
    monkeypatch.setenv("BAAS_ANDROID_GLOBAL_OCR_LANGUAGE", "ko-kr")
    global_game.config.android_global_ocr_language = "zh-tw"
    detect_ocr_language(global_game)
    assert global_game.ocr_language == "zh-tw"
    global_game.config.android_global_ocr_language = "auto"
    detect_ocr_language(global_game)
    assert global_game.ocr_language == "ko-kr"
    global_game.u2.shell.assert_not_called()


@pytest.mark.parametrize("result", [
    ('{"Language":"Tw"}', 1), ("not json", 0), ("{}", 0), ('{"Language":"unknown"}', 0),
    RuntimeError("bridge unavailable"),
])
def test_unreadable_device_option_uses_supported_fallback(global_game, monkeypatch, result):
    monkeypatch.setenv("BAAS_ANDROID_GLOBAL_OCR_LANGUAGE", "invalid")
    global_game.config.android_global_ocr_language = "invalid"
    global_game.u2.shell.side_effect = [result]
    detect_ocr_language(global_game)
    assert global_game.ocr_language == "en-us"
    global_game.logger.warning.assert_called_once()


@pytest.mark.parametrize("server,expected", [("CN", "zh-cn"), ("JP", "ja-jp")])
def test_other_servers_ignore_global_language(global_game, server, expected):
    global_game.server = server
    global_game.config.android_global_ocr_language = "zh-tw"
    detect_ocr_language(global_game)
    assert global_game.ocr_language == expected
    global_game.u2.shell.assert_not_called()


def test_timeout_restarts_only_the_configured_game_via_the_local_bridge(global_game, monkeypatch):
    adb = Mock()
    monkeypatch.setattr(connection, "adb", adb)
    device = connection.Connection.__new__(connection.Connection)
    device.logger = global_game.logger
    device.Baas_thread = global_game
    device.serial = "local"
    device.is_android_runtime = True
    device.package = global_game.package_name
    global_game.u2.app_current.return_value = {"package": "another.app"}
    with pytest.raises(RequestHumanTakeOver):
        device.close_current_app()
    global_game.connection = device
    global_game.activity_name = ".MxUnityPlayerActivity"
    global_game.to_main_page = Mock()
    global_game.u2.app_current.side_effect = [{"package": device.package}, {"package": ""}]
    assert Baas_thread.deal_with_func_call_timeout(global_game)
    global_game.u2.app_stop.assert_called_once_with(device.package)
    global_game.u2.app_start.assert_called_once_with(device.package, global_game.activity_name)
    global_game.to_main_page.assert_called_once()
    adb.device.assert_not_called()


def test_desktop_close_keeps_adb(monkeypatch):
    adb = Mock()
    monkeypatch.setattr(connection, "adb", adb)
    device = connection.Connection.__new__(connection.Connection)
    device.logger = Mock()
    device.serial = "emulator-5554"
    device.is_android_runtime = False
    device.close_current_app("com.nexon.bluearchive")
    adb.device.assert_called_once_with(device.serial)
    adb.device.return_value.app_stop.assert_called_once_with("com.nexon.bluearchive")


def test_native_serial_follows_rebind_and_preserves_port_errors(native_capture, monkeypatch):
    monkeypatch.setenv("BAAS_ANDROID_U2_SERIAL", "127.0.0.1:7912")
    ports = iter(("39171", "39493"))
    native_capture.local_device_port = lambda: next(ports)
    assert utils.android_u2_serial() == "127.0.0.1:39171"
    assert utils.android_u2_serial() == "127.0.0.1:39493"

    def unavailable():
        raise RuntimeError("Missing port")

    native_capture.local_device_port = unavailable
    with pytest.raises(RuntimeError, match="Missing port"):
        utils.android_u2_serial()


def test_fixed_port_apk_without_port_reader(native_capture, monkeypatch):
    monkeypatch.delenv("BAAS_ANDROID_U2_SERIAL", raising=False)
    assert utils.android_u2_serial() == utils.ANDROID_DEFAULT_U2_SERIAL


def test_native_resolution_uses_first_game_frame_without_atx(native_capture, monkeypatch):
    def unexpected(*args, **kwargs):
        pytest.fail("Native capture must not probe ATX or query the primary display")

    client = SimpleNamespace(get_connection=lambda: object())
    monkeypatch.setattr(resolution.U2Client, "get_instance", lambda serial: client)
    monkeypatch.setattr(resolution, "check_atx", unexpected)
    monkeypatch.setattr(resolution, "_query_uiautomator2_resolution", unexpected)
    frame = np.zeros((540, 960, 3), dtype=np.uint8)
    baas = SimpleNamespace(
        logger=SimpleNamespace(section=lambda *_: None, kv=lambda *_: None, warning=lambda *_: None),
        is_android_device=True, serial="127.0.0.1:39171", ocr_img_pass_method=1,
        get_screenshot_array=lambda: frame,
    )
    resolution.check_resolution(baas)
    assert baas.resolution == (960, 540)
    assert baas.ratio == 0.75
    assert baas.latest_img_array is frame
    assert baas.u2_client is client
    baas.get_screenshot_array = lambda: None
    with pytest.raises(RuntimeError, match="empty frame"):
        resolution.check_resolution(baas)


@pytest.mark.parametrize("embedded", [True, False])
def test_non_native_paths_keep_atx(embedded, monkeypatch):
    monkeypatch.setattr(utils, "_IS_ANDROID_RUNTIME", embedded)
    monkeypatch.setenv("BAAS_ANDROID_NATIVE_CAPTURE", "0" if embedded else "1")
    monkeypatch.setenv("BAAS_ANDROID_U2_SERIAL", "localhost:1234")
    assert utils.android_u2_serial() == "localhost:1234"
    client = SimpleNamespace(get_connection=lambda: object())
    monkeypatch.setattr(resolution.U2Client, "get_instance", lambda serial: client)
    checks = []
    monkeypatch.setattr(resolution, "check_atx", checks.append)
    monkeypatch.setattr(resolution, "_query_uiautomator2_resolution", lambda _: (1280, 720))
    baas = SimpleNamespace(serial="localhost:1234")
    assert resolution._get_android_device_resolution(baas) == (1280, 720)
    assert checks == [baas]
