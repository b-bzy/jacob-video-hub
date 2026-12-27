"""Offline aspect and missing-source regression tests."""
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import finalize_media as media


class NativeCover(unittest.TestCase):
    def test_vertical_cover_is_independent(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            platform = folder / "正式封面_3x4.png"
            native = folder / "正式封面_9x16.png"
            out = folder / "out.png"
            Image.new("RGB", (96, 128), "red").save(platform)
            with self.assertRaises(ValueError):
                media.frame_image(platform, out, 180, 320)
            Image.new("RGB", (96, 128), "red").save(native)
            with self.assertRaises(ValueError):
                media.frame_image(platform, out, 180, 320)
            Image.new("RGB", (90, 160), "blue").save(native)
            media.frame_image(platform, out, 180, 320)
            with Image.open(out) as image:
                self.assertEqual(image.size, (180, 320))
                self.assertGreater(image.convert("RGB").getpixel((0, 0))[2], 245)

    def test_unverified_working_art_fails(self):
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "config.json").write_text("{}")
            with self.assertRaises(ValueError):
                media.verify_covers(folder, "试排")
