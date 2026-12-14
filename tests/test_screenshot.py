"""Display-free tests for the screenshot helpers.  Run:  python3 -m unittest discover -s tests -v"""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import gi  # noqa: E402

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf  # noqa: E402

from oudesktop import screenshot  # noqa: E402


class CropTests(unittest.TestCase):
    def setUp(self):
        self.pb = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, 100, 80)

    def test_crop_inside(self):
        out = screenshot.crop(self.pb, 10, 20, 30, 40)
        self.assertEqual((out.get_width(), out.get_height()), (30, 40))

    def test_crop_clamps_negative_origin(self):
        out = screenshot.crop(self.pb, -10, -5, 30, 40)
        self.assertEqual((out.get_width(), out.get_height()), (20, 35))

    def test_crop_clamps_overflow(self):
        out = screenshot.crop(self.pb, 90, 70, 30, 40)
        self.assertEqual((out.get_width(), out.get_height()), (10, 10))


class SaveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.pb = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, 8, 8)

    def test_save_writes_png(self):
        path = screenshot.save(self.pb, self.tmp)
        self.assertTrue(os.path.isfile(path))
        self.assertTrue(path.endswith(".png"))
        self.assertGreater(os.path.getsize(path), 0)

    def test_save_never_overwrites(self):
        first = screenshot.save(self.pb, self.tmp)
        second = screenshot.save(self.pb, self.tmp)
        self.assertNotEqual(first, second)
        self.assertEqual(len(os.listdir(self.tmp)), 2)


class FitTests(unittest.TestCase):
    def test_small_images_are_not_upscaled(self):
        small = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, 40, 20)
        self.assertEqual(screenshot.fit(small, 400, 200).get_width(), 40)

    def test_large_images_keep_the_aspect_ratio(self):
        big = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, 400, 200)
        out = screenshot.fit(big, 200, 200)
        self.assertEqual((out.get_width(), out.get_height()), (200, 100))


class OcrTests(unittest.TestCase):
    def test_no_engines_means_empty_text(self):
        pb = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, 8, 8)
        with mock.patch.object(screenshot.util, "have", return_value=False), \
             mock.patch.object(screenshot.importlib.util, "find_spec", return_value=None):
            self.assertEqual(screenshot.ocr_engines(), [])
            self.assertEqual(screenshot.ocr(pb), "")

    def test_engine_order_prefers_rapidocr(self):
        with mock.patch.object(screenshot.util, "have", side_effect=lambda c: c == "tesseract"), \
             mock.patch.object(screenshot.importlib.util, "find_spec", side_effect=lambda m: object() if m == "rapidocr" else None):
            self.assertEqual(screenshot.ocr_engines(), ["rapidocr", "tesseract"])


if __name__ == "__main__":
    unittest.main()
