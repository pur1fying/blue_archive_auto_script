"""Automation adapters for the authenticated, Shizuku-backed local display bridge.

No ADB connection, accessibility service, UIAutomator server, or preview decoder
is involved. Screenshots come from the same native capture source as the preview.
"""
import base64
import io
import json
import os
import socket
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

ANDROID_LOCAL_METHOD = "android_local"


def local_device_port():
    """The UI can restart and rebind while the Python service stays alive."""
    try:
        path = Path(os.environ["BAAS_ANDROID_INTERNAL_FILES_DIR"]) / "android-local-device-port"
        port = int(path.read_text(encoding="ascii").strip())
        if 0 < port <= 65535:
            return str(port)
    except (KeyError, OSError, ValueError) as error:
        raise RuntimeError("Android local-device port is unavailable") from error
    raise RuntimeError("Invalid Android local-device port")


def game_resolution(baas):
    """Read the virtual game display, never the phone's primary display."""
    baas.logger.section("Check Android Virtual Display")
    frame = baas.get_screenshot_array()
    if frame is None or not frame.size:
        raise RuntimeError("Android virtual display returned an empty frame")
    baas.latest_img_array = frame
    height, width = frame.shape[:2]
    return width, height


def _rpc(method, params):
    token_path = os.environ.get("BAAS_ANDROID_LOCAL_TOKEN_FILE", "")
    if not token_path:
        raise RuntimeError("Android local-device token is unavailable")
    token = Path(token_path).read_text(encoding="utf-8").strip()
    request = Request(
        f"http://127.0.0.1:{local_device_port()}/jsonrpc/0",
        data=json.dumps({"jsonrpc": "2.0", "id": "native-device", "method": method, "params": params}).encode(),
        headers={"Content-Type": "application/json", "x-baas-token": token},
        method="POST",
    )
    with urlopen(request, timeout=15) as response:
        payload = json.load(response)
    if payload.get("error"):
        raise RuntimeError(payload["error"].get("message", str(payload["error"])))
    return payload.get("result")


class AndroidLocalControl:
    def __init__(self, conn):
        self.serial = conn.serial

    def click(self, x, y):
        return _rpc("click", [int(x), int(y)])

    def swipe(self, x1, y1, x2, y2, duration):
        # The local bridge's existing JSON-RPC contract uses 5 ms steps.
        steps = max(1, min(2000, round(float(duration) * 200)))
        return _rpc("swipe", [int(x1), int(y1), int(x2), int(y2), steps])

    def long_click(self, x, y, duration):
        return self.swipe(x, y, x, y, duration)

    def scroll(self, x, y, clicks):
        direction = -1 if clicks > 0 else 1
        return self.swipe(x, y, x, y + direction * 240 * abs(clicks), 0.2)


class AndroidLocalScreenshot:
    def __init__(self, conn):
        self.serial = conn.serial

    def screenshot(self):
        import numpy as np
        from PIL import Image
        try:
            encoded = _rpc("takeScreenshot", [1.0, 100])
        except (URLError, ConnectionError, socket.timeout) as error:
            # The UI can rebind while a capture is in flight. Re-read its port
            # and token once for this read only. Never replay a tap or swipe.
            if not isinstance(getattr(error, "reason", error), (ConnectionError, socket.timeout)):
                raise
            encoded = _rpc("takeScreenshot", [1.0, 100])
        if not encoded:
            raise RuntimeError("The game capture source has not produced a frame")
        with Image.open(io.BytesIO(base64.b64decode(encoded))) as image:
            return np.asarray(image.convert("RGB"))[:, :, ::-1].copy()
