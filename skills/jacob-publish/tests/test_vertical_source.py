"""Offline source and decoded vertical-frame checks using disposable synthetic inputs."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from PIL import Image, ImageDraw, ImageFilter, PngImagePlugin

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import finalize_media as media
import project as pr


class VerticalSource(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name).resolve()
        self.work = self.base / "2000-01-01|制作中-测试"
        (self.work / pr.PROCESS).mkdir(parents=True)
        self.covers = self.base / "covers"
        self.covers.mkdir()
        self.art = self.covers / "正式封面_9x16.png"
        self.poster = self.covers / "正式封面_3x4.png"
        self.title = "来源测试"
        self.inputs = []
        for view, size in [("vertical", "180x320"), ("horizontal", "320x180"),
                           ("xiaohongshu", "240x320")]:
            source = self.base / (view + ".mp4")
            subprocess.run([
                "ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                f"color=c=green:s={size}:r=30:d=0.4", "-c:v", "libx264", source,
            ], check=True)
            self.inputs.extend(["--" + view, source])

    def artwork(self):
        for ratio, size in [("4x3", (320, 240)), ("16x9", (320, 180)), ("3x4", (240, 320))]:
            im = Image.new("RGB", size, "coral")
            ImageDraw.Draw(im).rectangle((20, 28, 196, 190), fill="orange")
            im.save(self.covers / f"正式封面_{ratio}.png")
        # Pin the original file, including metadata removed by staging.
        im = Image.new("RGB", (360, 640), "navy")
        ImageDraw.Draw(im).rectangle((12, 12, 340, 150), fill="cyan")
        metadata = PngImagePlugin.PngInfo()
        metadata.add_text("test", "approved")
        im.save(self.art, pnginfo=metadata)
        return pr.sha256(self.art)

    def finalize(self, expected=None, failure=None, require_receipt=False):
        args = [sys.executable, "-B", ROOT / "scripts/finalize_media.py", self.work,
                "--cover-title", self.title, "--covers", self.covers, *self.inputs]
        if expected is not None:
            args += ["--approved-vertical-sha256", expected]
        if require_receipt:
            args.append("--require-cover-receipt")
        result = subprocess.run(args, capture_output=True, text=True, cwd=self.base)
        if failure:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(failure, result.stderr)
            self.assertNotIn("首帧通过", result.stdout)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        saved = pr.finalization(self.work)["opening"]["vertical"]
        self.assertTrue(saved["source_verified"])
        self.assertEqual(saved["source_status"], "已核验")
        self.assertEqual(saved["approved_sha256"], pr.sha256(self.art))
        self.assertEqual(saved["artwork_sha256"], saved["approved_sha256"])
        self.assertGreaterEqual(float(saved["approved_psnr_db"]), 35.0)
        self.assertEqual(pr.sha256(self.work / saved["cover"]), pr.sha256(self.poster))
        self.assertEqual(saved["frame_source"], self.art.name)
        if os.environ.get("JACOB_VERTICAL_SOURCE_REPORT") == "1":
            print(json.dumps({k: saved[k] for k in (
                "source_kind", "approved_sha256", "artwork_sha256", "frame_source_sha256",
                "approved_psnr_db", "source_verified", "size",
            )}, ensure_ascii=False))
        return saved

    def test_independent_unverified_and_explicit_digest(self):
        expected = self.artwork()
        self.finalize(failure="来源未核实")
        self.finalize(expected, failure="封面验收", require_receipt=True)
        self.finalize("not-a-digest", failure="摘要")
        self.assertIsNone(pr.finalization(self.work))
        self.assertFalse(list(self.work.glob("*.mp4")))
        saved = self.finalize(expected)
        self.assertEqual(saved["source_kind"], "explicit_sha256")
        self.assertNotEqual(saved["frame_source_sha256"], expected)
        # Re-encoding an existing frame with only a changed PNG metadata digest
        # must not return an old approval merely because all media pixels match.
        with Image.open(self.art) as img:
            img.copy().save(self.art)
        self.finalize(expected, failure="摘要")
        self.finalize(pr.sha256(self.art))

    def test_missing_wrong_ratio_and_counterfeit_import(self):
        expected = self.artwork()
        self.art.unlink()
        self.finalize(expected, failure="缺少")
        with Image.open(self.poster) as image:
            image.save(self.art)
            self.finalize(expected, failure="比例")
            stretched = image.resize((360, 640))
            stretched.save(self.art)
            self.finalize(expected, failure="摘要")
            padded = stretched.filter(ImageFilter.GaussianBlur(16))
            padded.paste(image.resize((360, 480)), (0, 80))
            padded.save(self.art)
        self.finalize(failure="来源未核实")
        self.finalize(expected, failure="摘要")
        self.assertIsNone(pr.finalization(self.work))

    def test_wrong_decoded_first_frame_with_matching_wrong_adaptation(self):
        expected = self.artwork()
        original = self.base / "trusted.png"
        original.write_bytes(self.art.read_bytes())
        with Image.open(self.poster) as image:
            image.resize((360, 640)).save(self.art)
        out = self.base / "counterfeit.mp4"
        own = media.render(self.inputs[1], self.art, out, self.base / "frame.png",
                           aspect=(9, 16), replace_existing=False)
        self.assertGreaterEqual(float(own["psnr_db"]), 35)
        self.assertFalse(own["source_verified"])
        self.assertEqual(own["source_status"], "来源未核实")
        with self.assertRaisesRegex(ValueError, "来源未核实"):
            media.install(self.work, self.base, self.title, {"vertical": own})
        with self.assertRaisesRegex(ValueError, "首帧"):
            media.verify_vertical_movie(out, original, expected)
        with self.assertRaisesRegex(ValueError, "摘要"):
            media.verify_vertical_movie(out, self.art, expected)

    @unittest.skipUnless((ROOT.parent / "jacob-video-production/scripts/cover_contract.py").is_file(),
                         "requires the paired production contract")
    def test_receipt_cannot_be_bypassed_by_standalone_flag(self):
        config = json.loads((ROOT.parent / "jacob-cover/config.example.json").read_text())
        self.title = config["title_raw"]
        config.update(video=str(self.inputs[1]), video_sha256=pr.sha256(self.inputs[1]),
                      title_source="author", draft=False, output_dir=str(self.covers))
        (self.covers / "config.json").write_text(json.dumps(config))
        subprocess.run([
            sys.executable, "-B", ROOT.parent / "jacob-video-production/scripts/cover_contract.py",
            "render", self.covers,
        ], capture_output=True, text=True, check=True)
        saved = self.finalize(require_receipt=True)
        self.assertEqual(saved["source_kind"], "cover_receipt")
        self.finalize("0" * 64, failure="摘要")
        with Image.open(self.poster) as image:
            image.resize((1080, 1920)).save(self.art)
        self.finalize(pr.sha256(self.art), failure="核验")
        self.assertEqual(pr.finalization(self.work)["opening"]["vertical"], saved)
        (self.covers / "封面验收.json").unlink()
        self.finalize(pr.sha256(self.art), failure="封面验收")
