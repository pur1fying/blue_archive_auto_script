"""Device startup must respect the selected Android transport."""

import sys
from types import SimpleNamespace

import numpy as np
import pytest

from core import utils
from core.device import resolution


@pytest.fixture
def native_capture(monkeypatch):
    monkeypatch.setattr(utils, "_IS_ANDROID_RUNTIME", True)
    monkeypatch.setenv("BAAS_ANDROID_NATIVE_CAPTURE", "1")
    bridge = SimpleNamespace()
    monkeypatch.setitem(sys.modules, "android_backend", SimpleNamespace(native_device=bridge))
    return bridge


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
