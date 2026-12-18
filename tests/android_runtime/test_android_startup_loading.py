import ast
import importlib.util
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[2]
ADAPTER = ROOT / "service/android/backend"
spec = importlib.util.spec_from_file_location("startup_loading", ADAPTER / "startup_loading.py")
loading = importlib.util.module_from_spec(spec)
spec.loader.exec_module(loading)


class StartupLoadingTests(unittest.TestCase):
    def test_ocr_io_has_timeout_raw_scores_and_closes_response(self):
        response = Mock(status_code=200, text='{"text":"x","char_scores":[0.87]}')
        requests = types.SimpleNamespace(post=Mock(return_value=response))
        baas = types.SimpleNamespace(ocr=Mock())
        baas.ocr.client.config.base_url = "http://local-ocr"
        with patch.dict(sys.modules, {"requests": requests}):
            self.assertEqual(loading._request_status(baas, object()), {"text": "x", "char_scores": [0.87]})
        self.assertEqual(requests.post.call_args.kwargs["timeout"], (0.3, 0.8))
        response.close.assert_called_once()

    def test_bootstrap_patch_is_idempotent_and_keeps_deadline_before_guard(self):
        source = (ADAPTER / "bootstrap.py").read_text()
        function = next(node for node in ast.parse(source).body if isinstance(node, ast.FunctionDef)
                        and node.name == "_patch_android_startup_loading")
        namespace = {}
        exec(compile(ast.Module(body=[function], type_ignores=[]), "bootstrap", "exec"), namespace)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "core").mkdir()
            path = root / "core/picture.py"
            path.write_text('import time\ndef co_detect(self):\n    while self.flag_run:\n        if expired():\n            raise TimeoutError()\n        # loading check\n        wait_loading(self)\n')
            namespace[function.name](root)
            first = path.read_text()
            namespace[function.name](root)
            self.assertEqual(path.read_text(), first)
            self.assertLess(first.index("if expired"), first.index("if is_startup_loading"))
            self.assertIn("fail_cnt = 0", first)
            self.assertNotIn("self.click", first)


if __name__ == "__main__":
    unittest.main()
