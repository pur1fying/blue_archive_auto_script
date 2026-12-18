from __future__ import annotations

import re
import unittest
from typing import Dict, List, Optional, Tuple
from unittest.mock import patch

from service.app import DEFAULT_CORS_ORIGIN_REGEX, app


async def _asgi_request(
    method: str,
    path: str,
    headers: Optional[Dict[str, str]] = None,
    query_string: bytes = b"",
    client: Tuple[str, int] = ("127.0.0.1", 50000),
) -> Tuple[int, Dict[str, str], bytes]:
    raw_headers: List[Tuple[bytes, bytes]] = [
        (k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in (headers or {}).items()
    ]
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("ascii"),
        "query_string": query_string,
        "headers": raw_headers,
        "client": client,
        "server": ("127.0.0.1", 8000),
    }
    status_code = 0
    resp_headers: Dict[str, str] = {}
    body_chunks: List[bytes] = []

    async def receive() -> Dict[str, object]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: Dict[str, object]) -> None:
        nonlocal status_code
        msg_type = message.get("type")
        if msg_type == "http.response.start":
            status_code = int(message["status"])
            for k, v in message.get("headers", []):
                resp_headers[k.decode("latin-1").lower()] = v.decode("latin-1")
        elif msg_type == "http.response.body":
            chunk = message.get("body", b"")
            if chunk:
                body_chunks.append(chunk)

    await app(scope, receive, send)
    return status_code, resp_headers, b"".join(body_chunks)


class ServiceCorsTests(unittest.IsolatedAsyncioTestCase):
    def test_default_cors_regex_allows_tauri_custom_scheme_and_local_origins(self) -> None:
        pattern = re.compile(DEFAULT_CORS_ORIGIN_REGEX)
        for allowed in (
            "tauri://localhost",
            "http://tauri.localhost",
            "https://tauri.localhost",
            "http://localhost:8191",
            "http://127.0.0.1:51359",
            "http://[::1]:8000",
            "http://192.168.1.10:8000",
        ):
            self.assertIsNotNone(pattern.match(allowed), "expected origin to be allowed: %s" % allowed)

        for rejected in (
            "tauri://evil.example",
            "tauri://localhost.evil.example",
            "tauri://localhost:1234",
            "http://evil.example",
            "https://example.com",
            "null",
        ):
            self.assertIsNone(pattern.match(rejected), "expected origin to be rejected: %s" % rejected)

    async def test_tauri_scheme_origin_allowed_for_preflight_and_loopback_http_routes(self) -> None:
        origin = "tauri://localhost"

        status, headers, _ = await _asgi_request(
            "OPTIONS",
            "/auth/remember",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("access-control-allow-origin"), origin)
        self.assertEqual(headers.get("access-control-allow-credentials"), "true")

        status, headers, _ = await _asgi_request(
            "OPTIONS",
            "/system/logs/clear",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("access-control-allow-origin"), origin)
        self.assertEqual(headers.get("access-control-allow-credentials"), "true")

        with patch("service.api.http.read_system_logs", return_value=[]), patch(
            "service.api.http.system_log_files", return_value=[]
        ):
            status, headers, _ = await _asgi_request(
                "GET",
                "/system/logs",
                query_string=b"limit=5",
                headers={"Origin": origin},
            )
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("access-control-allow-origin"), origin)
        self.assertEqual(headers.get("access-control-allow-credentials"), "true")

    async def test_untrusted_tauri_or_external_origins_rejected(self) -> None:
        for origin in ("tauri://evil.example", "tauri://localhost.evil.example", "https://evil.example"):
            status, headers, _ = await _asgi_request(
                "OPTIONS",
                "/auth/remember",
                headers={
                    "Origin": origin,
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "content-type",
                },
            )
            self.assertEqual(status, 400, "expected 400 for %s" % origin)
            self.assertIsNone(headers.get("access-control-allow-origin"))


if __name__ == "__main__":
    unittest.main()
