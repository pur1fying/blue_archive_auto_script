import importlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

PYTHON_ROOT = Path(__file__).resolve().parents[2] / "service/android"


def load_android_cv2():
    # Exercise the wildcard export used by the embedded backend, including __all__.
    with tempfile.TemporaryDirectory() as directory, patch.dict(sys.modules):
        with patch.object(sys, "path", [directory, str(PYTHON_ROOT), *sys.path]):
            import backend as android_backend
            sys.modules["android_backend"] = android_backend
            from backend import bootstrap

            bootstrap._write_cv2_stub(Path(directory))
            sys.modules.pop("cv2")
            return importlib.import_module("cv2")


android_cv2 = load_android_cv2()


class AndroidTemplateMatchingTest(unittest.TestCase):
    def test_stub_exports_opencv_interpolation_flags(self):
        for name in ("INTER_LINEAR", "INTER_AREA", "INTER_NEAREST", "INTER_CUBIC"):
            with self.subTest(name=name):
                self.assertEqual(getattr(android_cv2, name), getattr(cv2, name))

    def test_linear_enlargement_and_area_reduction(self):
        source = np.random.default_rng(214).integers(0, 256, (12, 16, 3), dtype=np.uint8)
        for size, flag in [((21, 16), android_cv2.INTER_LINEAR), ((8, 6), android_cv2.INTER_AREA)]:
            with self.subTest(size=size):
                expected = cv2.resize(source, size, interpolation=flag)
                actual = android_cv2.resize(source, size, interpolation=flag)
                # Pillow and OpenCV round uint8 weighted averages differently.
                np.testing.assert_allclose(actual, expected, atol=1)

    def test_mask_resize_preserves_grayscale_and_accepts_scale_factors(self):
        mask = np.array([[0, 255, 0], [255, 0, 255]], dtype=np.uint8)
        nearest = android_cv2.resize(mask, (5, 3), interpolation=android_cv2.INTER_NEAREST)
        np.testing.assert_array_equal(nearest, cv2.resize(mask, (5, 3), interpolation=cv2.INTER_NEAREST))
        cubic = android_cv2.resize(mask, None, fx=2, fy=2, interpolation=android_cv2.INTER_CUBIC)
        self.assertEqual(cubic.shape, (4, 6))
        self.assertEqual(cubic.dtype, mask.dtype)
        linear = android_cv2.resize(mask, (6, 4), interpolation=android_cv2.INTER_LINEAR)
        self.assertFalse(np.array_equal(cubic, linear))

    def test_matches_opencv_for_grayscale_color_and_cropped_comparisons(self):
        rng = np.random.default_rng(27)
        for channels in (None, 3, 4):
            shape = (41, 53) if channels is None else (41, 53, channels)
            source = rng.integers(0, 256, shape, dtype=np.uint8)
            for target in (source[9:18, 17:28].copy(), source.copy()):
                for method in (cv2.TM_CCOEFF_NORMED, cv2.TM_SQDIFF):
                    with self.subTest(channels=channels, shape=target.shape, method=method):
                        expected = cv2.matchTemplate(source, target, method)
                        actual = android_cv2.matchTemplate(source, target, method)
                        # OpenCV's float32 correlation can leave a small SQDIFF
                        # residual even for an exact match; bound it by energy.
                        tolerance = (4 * np.finfo(np.float32).eps * np.sum(target.astype(np.float64) ** 2)
                                     if method == cv2.TM_SQDIFF else 2e-6)
                        np.testing.assert_allclose(actual, expected, rtol=1e-5, atol=tolerance)
                        self.assertEqual(actual.dtype, np.float32)
                        self.assertEqual(android_cv2.minMaxLoc(actual)[3], cv2.minMaxLoc(expected)[3])

    def test_constant_channels_use_opencv_normalization(self):
        source = np.zeros((23, 29, 3), dtype=np.uint8)
        source[:] = [20, 80, 160]
        constant_template = source[:7, :9].copy()
        varying_template = constant_template.copy()
        varying_template[1, 1] = [30, 60, 90]
        for target in (constant_template, varying_template):
            np.testing.assert_allclose(
                android_cv2.matchTemplate(source, target, cv2.TM_CCOEFF_NORMED),
                cv2.matchTemplate(source, target, cv2.TM_CCOEFF_NORMED), atol=1e-6
            )


if __name__ == "__main__":
    unittest.main()
