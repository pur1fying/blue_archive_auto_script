"""Check repository precedence independently of the installed game scripts."""
import importlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


class RuntimeSelection(unittest.TestCase):
    def test_installer_and_active_helpers_use_the_same_backend(self):
        source = Path(__file__).resolve().parents[2] / "service/android"
        with tempfile.TemporaryDirectory() as temp, patch.dict(sys.modules), patch.object(
                sys, "path", [str(source), *sys.path]):
            import backend as android_backend
            sys.modules["android_backend"] = android_backend
            from backend import bootstrap

            root = Path(temp)
            staging = root / ".baas-next"
            package = staging / "service/android/backend"
            package.mkdir(parents=True)
            (package / "bootstrap.py").write_text(
                "def _install_android_support_files(root): return root.name", encoding="utf-8")
            (package / "version_probe.py").write_text("current = True", encoding="utf-8")
            with patch.object(bootstrap, "_install_android_support_files", return_value="apk") as fallback:
                self.assertEqual(bootstrap._ensure_android_support_files(root), "apk")
                self.assertEqual(bootstrap._ensure_android_support_files(staging), staging.name)
                fallback.assert_called_once_with(root)
            staging.rename(root / "active")
            with patch.object(android_backend, "__path__"), patch.dict(
                    bootstrap.os.environ, {"BAAS_ANDROID_INTERNAL_FILES_DIR": ""}):
                bootstrap._activate_bundled_service_transport(root / "active")
                self.assertTrue(importlib.import_module("android_backend.version_probe").current)
