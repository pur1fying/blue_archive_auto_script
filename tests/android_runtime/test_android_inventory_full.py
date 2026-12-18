import ast
import importlib.util
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[2]
ADAPTER = ROOT / "service/android/backend"
ENV = {"BAAS_ANDROID": "1", "BAAS_ANDROID_NATIVE_CAPTURE": "1"}


def load(name):
    spec = importlib.util.spec_from_file_location(name, ADAPTER / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def raw(text, score=0.99):
    return {"text": text, "char_scores": [score] * len(text)}


def baas():
    instance = types.SimpleNamespace(server="CN", flag_run=True, ratio=1.0,
                                     latest_img_array=object(), logger=Mock(),
                                     ocr=Mock(), signal_stop=Mock(), update_screenshot_array=Mock())
    instance.signal_stop.side_effect = lambda: setattr(instance, "flag_run", False)
    return instance


COLOR = '''import time
def wait_loading(self):
    startTime = time.time()
    while self.flag_run and loading(self):
        self.update_screenshot_array()
        loadingTime = time.time() - startTime
        time.sleep(0.1)
'''
# wait_loading from baas-dev master 5658a048: a fresh frame may end loading
# before loadingTime is measured. Keep both the stop and confirmed-page exits.
COLOR_HOME_GUARD = '''import time
def wait_loading(self):
    startTime = time.time()
    # Home artwork can match the sparse loading colors. A confirmed page
    # must take precedence so navigation can inspect its own end conditions.
    while (self.flag_run and not match_rgb_feature(self, "main_page") and
           match_rgb_feature(self, "loadingNotWhite") and match_rgb_feature(self, "loadingWhite")):
        self.update_screenshot_array()
        if not self.flag_run or match_rgb_feature(self, "main_page"):
            break
        loadingTime = round(time.time() - startTime, 3)
        self.logger.info("Detected loading, loading time: " + str(loadingTime))
        time.sleep(self.screenshot_interval)
    return
'''
PICTURE = '''import time
def co_detect(self):
    while self.flag_run:
        # loading check
        wait_loading(self)
        return True
'''
THREAD = '''import time
class Baas_thread:
    def solve(self, activity) -> bool:
        try:
                return func_dict[activity](self)
        except FunctionCallTimeout:
                return self.restart_game()
'''
# Match the indentation of the real solver's try/except nested in its retry loop.
THREAD = THREAD.replace("        try:\n", "        for attempt in range(3):\n            try:\n")
THREAD = THREAD.replace("        except FunctionCallTimeout:\n", "            except FunctionCallTimeout:\n")
THREAD += '''
    def thread_starter(self):
        try:
            return self.finish_round()
        except Exception as e:
            self.logger.error(traceback.format_exc())
            return False
'''


class AndroidInventoryFullTest(unittest.TestCase):
    def test_ocr_uses_raw_complete_response_bounded_http_and_no_shared_memory(self):
        guard = load("inventory_full")
        instance = baas()
        instance.ocr.client.config.base_url = "http://127.0.0.1:1145"
        instance.ocr.client.get_image_bytes.return_value = b"PNG"
        response = Mock(status_code=200, text=json.dumps(raw("ocr")))
        request = Mock(return_value=response)
        with patch.dict(sys.modules, {"requests": types.SimpleNamespace(post=request)}):
            self.assertEqual(guard._read_line(instance, instance.latest_img_array, 1.0, (1, 2, 3, 4), 0.2), raw("ocr"))
        self.assertEqual(request.call_args.args, ("http://127.0.0.1:1145/ocr_for_single_line",))
        self.assertEqual(request.call_args.kwargs["timeout"], (0.2, 0.2))
        self.assertEqual(json.loads(request.call_args.kwargs["files"]["data"][1])["image"], {"pass_method": 1})
        self.assertEqual(request.call_args.kwargs["files"]["image"][1], b"PNG")
        response.close.assert_called_once()
        instance.ocr.get_region_res.assert_not_called()

    def test_ocr_deadline_stops_before_a_new_request(self):
        guard = load("inventory_full")
        with patch.object(guard.time, "monotonic", return_value=2), patch.object(guard, "_read_line") as read:
            with self.assertRaises(TimeoutError):
                guard._read_notice(baas(), 1)
        read.assert_not_called()

    def test_each_ocr_notice_reads_a_fixed_frame_and_ratio_even_if_shared_latest_changes(self):
        guard = load("inventory_full")
        instance = baas()
        original = instance.latest_img_array
        def read(_baas, frame, ratio, _region, _remaining):
            self.assertIs(frame, original)
            self.assertEqual(ratio, 1.0)
            instance.latest_img_array = object()
            instance.ratio = 2
            return raw("text")
        with patch.object(guard, "_read_line", side_effect=read) as reader:
            guard._read_notice(instance, guard.time.monotonic() + 1)
        self.assertEqual(reader.call_count, len(guard.REGIONS))

    def test_bootstrap_patches_all_three_boundaries_idempotently_and_catches_before_restart(self):
        bootstrap = load("bootstrap")
        guard = load("inventory_full")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "core").mkdir()
            for name, text in (("picture", PICTURE), ("color", COLOR), ("Baas_thread", THREAD)):
                (root / "core" / (name + ".py")).write_text(text)
            bootstrap._patch_android_inventory_full(root)
            first = {name: (root / "core" / (name + ".py")).read_text() for name in ("picture", "color", "Baas_thread")}
            bootstrap._patch_android_inventory_full(root)
            self.assertEqual(first, {name: (root / "core" / (name + ".py")).read_text() for name in first})
            for name, text in first.items():
                compile(text, name, "exec")
            self.assertLess(first["picture"].index("handle_inventory_full(self)"), first["picture"].index("wait_loading(self)"))
            self.assertEqual(first["color"].count("handle_inventory_full(self)"), 2)
            self.assertLess(first["Baas_thread"].index("except InventoryFull"), first["Baas_thread"].index("except FunctionCallTimeout"))
            thread_ast = ast.parse(first["Baas_thread"])
            cls = next(node for node in thread_ast.body if isinstance(node, ast.ClassDef))
            namespace = {"InventoryFull": guard.InventoryFull, "FunctionCallTimeout": type("FunctionCallTimeout", (Exception,), {}),
                         "finish_inventory_full_task": guard.finish_inventory_full_task,
                         "check_claim_task_result": guard.check_claim_task_result}
            exec(compile(ast.Module(body=[cls], type_ignores=[]), "test_solver", "exec"), namespace)
            instance = baas()
            instance.restart_game = Mock()
            namespace["func_dict"] = {"mail": Mock(side_effect=guard.InventoryFull(True))}
            with patch.dict(os.environ, ENV):
                self.assertTrue(namespace["Baas_thread"].solve(instance, "mail"))
            instance.restart_game.assert_not_called()
            namespace["func_dict"]["mail"].assert_called_once()
            instance = baas()
            instance.finish_round = Mock(side_effect=guard.InventoryFull(True))
            with patch.dict(os.environ, ENV):
                self.assertFalse(namespace["Baas_thread"].thread_starter(instance))
            instance.signal_stop.assert_called_once()
            self.assertFalse(instance.flag_run)
            self.assertFalse(instance.logger.warning.called)

    def test_old_gitcode_round_end_without_false_return_is_rejected_without_partial_patches(self):
        bootstrap = load("bootstrap")
        # GitCode's stale 31194a6f revision has a bare return in this exception
        # boundary; canonical 5658a048 propagates an explicit False to its caller.
        old_thread = THREAD.replace("            return False\n", "            return\n", 1)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "core").mkdir()
            sources = {"picture": PICTURE, "color": COLOR, "Baas_thread": old_thread}
            for name, source in sources.items():
                (root / "core" / (name + ".py")).write_text(source)
            with self.assertRaisesRegex(
                RuntimeError,
                "Unsupported Android backend revision: Cannot safely install .*core/Baas_thread.py",
            ):
                bootstrap._patch_android_inventory_full(root)
            self.assertEqual(
                sources,
                {name: (root / "core" / (name + ".py")).read_text() for name in sources},
                "a rejected compatibility boundary must not publish any of the three patches",
            )

    def test_wait_loading_detects_a_notice_that_arrives_inside_its_loop(self):
        bootstrap = load("bootstrap")
        guard = load("inventory_full")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "core").mkdir()
            for name, text in (("picture", PICTURE), ("color", COLOR), ("Baas_thread", THREAD)):
                (root / "core" / (name + ".py")).write_text(text)
            bootstrap._patch_android_inventory_full(root)
            tree = ast.parse((root / "core/color.py").read_text())
            function = next(node for node in tree.body if isinstance(node, ast.FunctionDef))
            check = Mock(side_effect=(False, guard.InventoryFull(True)))
            namespace = {"handle_inventory_full": check, "time": Mock(), "loading": lambda _instance: True}
            namespace["time"].time.return_value = 1
            exec(compile(ast.Module(body=[function], type_ignores=[]), "test_loading", "exec"), namespace)
            instance = baas()
            with self.assertRaises(guard.InventoryFull):
                namespace["wait_loading"](instance)
            instance.update_screenshot_array.assert_called_once()
            self.assertEqual(check.call_count, 2)
            namespace["time"].sleep.assert_not_called()

    def test_current_backend_wait_loading_preserves_fresh_home_and_stop_exits(self):
        bootstrap = load("bootstrap")
        guard = load("inventory_full")
        for exit_condition in ("home", "stop", "inventory"):
            with self.subTest(exit_condition=exit_condition), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                (root / "core").mkdir()
                for name, text in (("picture", PICTURE), ("color", COLOR_HOME_GUARD), ("Baas_thread", THREAD)):
                    (root / "core" / (name + ".py")).write_text(text)
                bootstrap._patch_android_inventory_full(root)
                source = (root / "core/color.py").read_text()
                bootstrap._patch_android_inventory_full(root)
                self.assertEqual((root / "core/color.py").read_text(), source)
                function = next(node for node in ast.parse(source).body if isinstance(node, ast.FunctionDef))
                instance = baas()
                instance.at_home = False

                def capture():
                    instance.at_home = exit_condition == "home"
                    instance.flag_run = exit_condition != "stop"

                instance.update_screenshot_array.side_effect = capture
                check = Mock(side_effect=(False, guard.InventoryFull(True) if exit_condition == "inventory" else False))
                namespace = {"handle_inventory_full": check, "time": Mock(),
                             "match_rgb_feature": lambda value, feature: value.at_home if feature == "main_page" else True}
                namespace["time"].time.return_value = 1
                exec(compile(ast.Module(body=[function], type_ignores=[]), "current_backend_loading", "exec"), namespace)
                if exit_condition == "inventory":
                    with self.assertRaises(guard.InventoryFull):
                        namespace["wait_loading"](instance)
                else:
                    namespace["wait_loading"](instance)
                instance.update_screenshot_array.assert_called_once()
                self.assertEqual(check.call_count, 2)
                namespace["time"].sleep.assert_not_called()
                instance.logger.info.assert_not_called()


if __name__ == "__main__":
    unittest.main()
