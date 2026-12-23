"""Verify the public Android service surface without a device or a network."""

import importlib
from pathlib import Path
import tempfile
import unittest

from service.android import plugins, updates
from service.android.http import router
from service.app import app


class AndroidServiceLayout(unittest.TestCase):
    def test_legacy_imports_share_the_core_modules(self):
        from service import android_local_device, android_modes, android_ocr_client, android_ocr_installer
        from core.ocr.baas_ocr_client import android_client, server_installer

        self.assertEqual(android_local_device.ANDROID_LOCAL_METHOD, android_modes.ANDROID_LOCAL_METHOD)
        self.assertIs(android_ocr_client.BaasOcrClient, android_client.BaasOcrClient)
        self.assertIs(android_ocr_installer, server_installer)
        self.assertIs(importlib.import_module("service.plugins.android"), plugins)

    def test_android_routes_are_exposed(self):
        expected = {"/android/active-config", "/android/toggle", "/android/wiki", "/android/wiki/proxy"}
        self.assertEqual({route.path for route in router.routes}, expected)
        paths = [path for path in app.openapi()["paths"] if path.startswith("/android/")]
        self.assertCountEqual(paths, expected)

    def test_plugin_job_receives_shared_worker(self):
        with tempfile.TemporaryDirectory() as directory:
            job = plugins._prepare(Path(directory) / "jobs", b"{}")
            source = Path(__file__).resolve().parents[2] / "service/plugins/worker.py"
            self.assertEqual((job / "worker.py").read_bytes(), source.read_bytes())
            self.assertEqual((job / "request.json").read_bytes(), b"{}")

    def test_archive_target_uses_the_selected_repository(self):
        target = updates._github_archive_url_for_config(
            {"url": "https://github.com/Kiramei/baas-dev.git", "branch": "master"}
        )
        self.assertEqual(target, "https://codeload.github.com/Kiramei/baas-dev/zip/refs/heads/master")
