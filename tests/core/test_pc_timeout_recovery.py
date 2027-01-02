"""PC/Steam connection guards and timeout recovery contracts."""

import asyncio
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import adbutils
import pytest

from core import Baas_thread as baas_thread_module
from core import main_page
from core.Baas_thread import Baas_thread
from core.device import connection
from core.exception import FunctionCallTimeout, PackageIncorrect, RequestHumanTakeOver
from service import runtime as service_runtime


def _make_pc_config_baas(server_name="Steam国际服"):
    """Build a minimal Baas-like object for initializing a PC/Steam Connection."""
    config = SimpleNamespace(server=server_name)
    static_config = SimpleNamespace(
        PC_app_process_name={
            "Global": ["BlueArchive"],
            "JP": ["BlueArchive"],
        }
    )
    config_set = SimpleNamespace(config=config, static_config=static_config)
    logger = Mock()
    return SimpleNamespace(
        logger=logger,
        get_logger=lambda: logger,
        get_config=lambda: config_set,
    )


def _mock_pc_window_env(monkeypatch, is_valid=True):
    """Stub Windows platform and win32_WindowInfo for offline PC Connection tests."""
    fake_window = SimpleNamespace(is_valid_window=Mock(return_value=is_valid))
    fake_window_cls = Mock(return_value=fake_window)
    monkeypatch.setattr(connection, "is_android_runtime", lambda: False)
    monkeypatch.setattr(connection.sys, "platform", "win32")
    monkeypatch.setitem(
        sys.modules,
        "core.device.window_capture.windows.window_info",
        SimpleNamespace(win32_WindowInfo=fake_window_cls),
    )
    return fake_window, fake_window_cls


def _make_pc_baas(window_valid=True):
    """Build a lightweight PC Baas_thread instance with real recovery methods."""
    baas = Baas_thread.__new__(Baas_thread)
    baas.is_android_device = False
    baas.is_android_runtime = False
    baas.flag_run = True
    baas.server = "Global"
    baas.package_name = None
    baas.activity_name = None
    baas.serial = None
    baas.logger = Mock()
    baas.connection = SimpleNamespace(
        app_process_window=SimpleNamespace(is_valid_window=Mock(return_value=window_valid)),
        get_current_package=Mock(side_effect=AssertionError("PC timeout recovery must not query ADB package")),
        close_current_app=Mock(side_effect=AssertionError("PC timeout recovery must not close Android app")),
    )
    baas.to_main_page = Mock()
    baas.push_and_log_error_msg = Mock()
    return baas


@pytest.mark.parametrize(
    "server_name,expected_region",
    [
        ("Steam国际服", "Global"),
        ("日服PC端", "JP"),
    ],
)
def test_pc_connection_init_and_non_android_guards(monkeypatch, server_name, expected_region):
    adb_mock = Mock()
    monkeypatch.setattr(connection, "adb", adb_mock)
    fake_window, fake_window_cls = _mock_pc_window_env(monkeypatch, is_valid=True)
    baas_stub = _make_pc_config_baas(server_name)

    conn = connection.Connection(baas_stub)

    assert conn.is_android_device() is False
    assert conn.get_server() == expected_region
    assert conn.get_serial() is None
    assert conn.get_package_name() is None
    assert conn.get_activity_name() is None
    assert conn.app_process_window is fake_window
    assert conn.is_mumu_family() is False
    fake_window_cls.assert_called_once_with(["BlueArchive"])

    assert conn.get_current_package() == ""
    info_messages = [call.args[0] for call in baas_stub.logger.info.call_args_list if call.args]
    assert "Get Current Package." not in info_messages

    with pytest.raises(RuntimeError, match="Android"):
        conn.close_current_app()
    with pytest.raises(RuntimeError, match="Android"):
        conn.adb_shell_bytes(["id"])
    with pytest.raises(RuntimeError, match="Android"):
        conn.list_packages()
    with pytest.raises(RuntimeError, match="Android"):
        conn.adb_connect()

    adb_mock.device.assert_not_called()
    adb_mock.connect.assert_not_called()


def test_pc_timeout_recovery_returns_to_main_page():
    baas = _make_pc_baas(window_valid=True)

    assert baas.deal_with_func_call_timeout() is True

    baas.to_main_page.assert_called_once_with(time_out=60)
    baas.connection.get_current_package.assert_not_called()
    baas.connection.close_current_app.assert_not_called()


def test_pc_timeout_recovery_fails_when_window_invalid():
    baas = _make_pc_baas(window_valid=False)

    assert baas.deal_with_func_call_timeout() is False

    baas.to_main_page.assert_not_called()
    baas.logger.error.assert_called_once()
    baas.connection.get_current_package.assert_not_called()
    baas.connection.close_current_app.assert_not_called()


def test_pc_timeout_recovery_catches_to_main_page_timeout():
    baas = _make_pc_baas(window_valid=True)
    baas.to_main_page.side_effect = FunctionCallTimeout("Co_detect function timeout reached.")

    assert baas.deal_with_func_call_timeout() is False

    baas.to_main_page.assert_called_once_with(time_out=60)
    baas.logger.error.assert_called_once()
    error_text = str(baas.logger.error.call_args.args[0])
    assert "main page" in error_text.lower()
    assert "serial" not in error_text.lower()


def test_pc_timeout_recovery_human_takeover_exits_cleanly_in_solve(monkeypatch):
    baas = _make_pc_baas(window_valid=True)

    def stop_during_recovery(time_out=600):
        baas.flag_run = False
        raise RequestHumanTakeOver("Request Human Take Over.")

    baas.to_main_page.side_effect = stop_during_recovery
    monkeypatch.setitem(
        baas_thread_module.func_dict,
        "pc_timeout_stop_task",
        Mock(side_effect=FunctionCallTimeout("Co_detect function timeout reached.")),
    )

    assert baas.solve("pc_timeout_stop_task") is True

    baas.to_main_page.assert_called_once_with(time_out=60)
    baas.push_and_log_error_msg.assert_not_called()
    baas.logger.error.assert_not_called()


def test_pc_solve_recovers_after_first_timeout_and_succeeds(monkeypatch):
    baas = _make_pc_baas(window_valid=True)
    attempts = []

    def flaky_task(thread):
        attempts.append(thread._solve_attempt)
        if len(attempts) == 1:
            raise FunctionCallTimeout("Co_detect function timeout reached.")
        return True

    monkeypatch.setitem(baas_thread_module.func_dict, "pc_flaky_task", flaky_task)

    assert baas.solve("pc_flaky_task") is True
    assert attempts == [0, 1]
    baas.to_main_page.assert_called_once_with(time_out=60)
    baas.push_and_log_error_msg.assert_not_called()


def test_pc_solve_returns_false_without_serial_error_when_recovery_fails(monkeypatch):
    baas = _make_pc_baas(window_valid=True)
    baas.to_main_page.side_effect = FunctionCallTimeout("Co_detect function timeout reached.")
    monkeypatch.setitem(
        baas_thread_module.func_dict,
        "pc_stuck_task",
        Mock(side_effect=FunctionCallTimeout("Co_detect function timeout reached.")),
    )

    assert baas.solve("pc_stuck_task") is False

    baas.push_and_log_error_msg.assert_called_once()
    all_error_texts = [
        " ".join(str(arg) for arg in call.args)
        for call in baas.logger.error.call_args_list + baas.push_and_log_error_msg.call_args_list
    ]
    assert all_error_texts
    for text in all_error_texts:
        assert "serial" not in text.lower()


def test_pc_deal_with_package_incorrect_returns_false_safely(monkeypatch):
    baas = _make_pc_baas(window_valid=True)

    assert baas.deal_with_package_incorrect(None) is False
    baas.logger.warning.assert_called_once()
    baas.connection.get_current_package.assert_not_called()
    baas.connection.close_current_app.assert_not_called()

    def stop_on_package_incorrect(_thread):
        baas.flag_run = False
        raise PackageIncorrect(None)

    monkeypatch.setitem(baas_thread_module.func_dict, "pc_pkg_stop_task", stop_on_package_incorrect)
    assert baas.solve("pc_pkg_stop_task") is True
    baas.push_and_log_error_msg.assert_not_called()


def test_require_remote_rejects_pc_config_without_calling_adb(monkeypatch):
    monkeypatch.setattr(service_runtime, "is_android_runtime", lambda: False)
    _mock_pc_window_env(monkeypatch, is_valid=True)
    adb_device_mock = Mock()
    monkeypatch.setattr(adbutils.adb, "device", adb_device_mock)

    pc_baas_stub = _make_pc_config_baas("Steam国际服")
    session = SimpleNamespace(scrcpy_client=None, baas=pc_baas_stub)
    runtime = service_runtime.ServiceRuntime.__new__(service_runtime.ServiceRuntime)

    async def fake_get_session(_config_id):
        return session

    runtime.get_session = fake_get_session

    with pytest.raises(RuntimeError, match="Android"):
        asyncio.run(runtime.require_remote_("pc_steam"))

    adb_device_mock.assert_not_called()


def test_to_main_page_forwards_default_and_custom_timeout(monkeypatch):
    co_detect_mock = Mock()
    monkeypatch.setattr(main_page.picture, "co_detect", co_detect_mock)
    baas = Baas_thread.__new__(Baas_thread)
    baas.server = "Global"

    main_page.to_main_page(baas)
    assert co_detect_mock.call_args.kwargs["time_out"] == 600
    assert co_detect_mock.call_args.args[5] is False

    co_detect_mock.reset_mock()
    main_page.to_main_page(baas, skip_first_screenshot=True, time_out=60)
    assert co_detect_mock.call_args.kwargs["time_out"] == 60
    assert co_detect_mock.call_args.args[5] is True

    co_detect_mock.reset_mock()
    baas.to_main_page(time_out=60)
    assert co_detect_mock.call_args.kwargs["time_out"] == 60


def test_android_timeout_recovery_and_uninitialized_connection_compat(monkeypatch):
    adb_mock = Mock()
    adb_mock.device.return_value.app_current.return_value = SimpleNamespace(package="com.nexon.bluearchive")
    monkeypatch.setattr(connection, "adb", adb_mock)

    device = connection.Connection.__new__(connection.Connection)
    device.logger = Mock()
    device.serial = "emulator-5554"
    device.is_android_runtime = False

    assert device.is_android_device() is True

    baas = Baas_thread.__new__(Baas_thread)
    baas.is_android_device = True
    baas.flag_run = True
    baas.package_name = "com.nexon.bluearchive"
    baas.connection = device
    baas.logger = Mock()
    restart_mock = Mock(return_value=True)
    monkeypatch.setitem(baas_thread_module.func_dict, "restart", restart_mock)

    assert baas.deal_with_func_call_timeout() is True
    adb_mock.device.assert_called_with("emulator-5554")
    adb_mock.device.return_value.app_stop.assert_called_once_with("com.nexon.bluearchive")
    restart_mock.assert_called_once_with(baas)

    baas.package_name = None
    restart_mock.reset_mock()
    assert baas.deal_with_package_incorrect(None) is True
    restart_mock.assert_called_once_with(baas)
