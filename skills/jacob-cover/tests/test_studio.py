"""Offline smoke test with a synthetic video. No credentials or local styles."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SIZES = {"4x3": (1280, 960), "3x4": (960, 1280), "16x9": (1280, 720), "9x16": (1080, 1920)}


class StudioTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.out = self.folder / "封面 01"

    def invoke(self, *args):
        return subprocess.run(
            args, capture_output=True, text=True, check=True,
            env=dict(os.environ, HOME=str(self.folder), PYTHONDONTWRITEBYTECODE="1",
                     JACOB_HUB_OFFLINE="1"),
        )

    def test_standalone(self):
        self.invoke(sys.executable, "-B", ROOT / "tools/studio_demo.py", self.out)
        for aspect, size in SIZES.items():
            with Image.open(self.out / f"正式封面_{aspect}.png") as image:
                self.assertEqual(image.size, size)
        with self.assertRaises(subprocess.CalledProcessError):
            self.invoke(sys.executable, "-B", ROOT / "tools/studio_demo.py", self.out)

    @unittest.skipUnless(shutil.which("ffmpeg"), "requires ffmpeg")
    def test_contract(self):
        src = self.folder / "demo.mp4"
        self.invoke("ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=320x180:duration=1:rate=30", "-c:v", "libx264", src)
        self.invoke(sys.executable, "-B", ROOT / "tools/studio_demo.py", self.out, "--video", src)
        tool = ROOT.parent / "jacob-video-production/scripts/cover_contract.py"
        self.invoke(sys.executable, "-B", tool, "draft-verify", self.out)
        receipt = json.loads((self.out / "封面试排核对.json").read_text())
        self.assertIs(receipt["approval"], False)
        with self.assertRaises(subprocess.CalledProcessError):
            self.invoke(sys.executable, "-B", tool, "verify", self.out)
        approved = self.folder / "fixture"
        approved.mkdir()
        config = json.loads((self.out / "config.json").read_text())
        config.update(title_source="author", draft=False, output_dir=str(approved))
        (approved / "config.json").write_text(json.dumps(config))
        self.invoke(sys.executable, "-B", tool, "render", approved)
        self.invoke(sys.executable, "-B", tool, "verify", approved)


if __name__ == "__main__":
    unittest.main()
