"""Cut handoff and decoded MP4 checks using synthetic assets and the bundled Studio."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest

from PIL import Image, ImageFilter, ImageOps

import delivery_handoff as handoff
import production_check as pc

SKILLS = Path(__file__).resolve().parents[2]
VERTICAL = "正式封面_9x16.png"
PLATFORM = "正式封面_3x4.png"


def run(*args):
    return subprocess.run(args, capture_output=True, text=True, check=True)


class ArtContract(unittest.TestCase):
    def test_missing_config_does_not_allow_artwork(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            with self.assertRaisesRegex(FileNotFoundError, "来源未核实"):
                pc.check_art(folder, "test", "本期", False)
            with self.assertRaisesRegex(ValueError, "来源未核实"):
                pc.checked_artwork(folder, "test", "本期", True)
            (folder / "config.json").symlink_to(folder / "missing")
            with self.assertRaisesRegex(ValueError, "来源未核实"):
                pc.check_art(folder, "test", "本期", False)


class VerticalHandoff(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.base = Path(temp.name).resolve()
        cls.work = cls.base / "2000-01-01|制作中-交接"
        cls.root = cls.work / "过程文件" / "测试工程"
        for view, size in [("vertical", "540x960"), ("horizontal", "640x360"),
                           ("xiaohongshu", "540x720")]:
            path = cls.root / view / "审看.mp4"
            path.parent.mkdir(parents=True)
            run("ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                f"color=c=0x2478ad:s={size}:r=30:d=0.4",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", path)
        source = cls.root / "horizontal" / "审看.mp4"
        cls.art = cls.base / "contract"
        cls.art.mkdir()
        cfg = pc.load(SKILLS / "jacob-cover/config.example.json")
        cfg.update(output_dir=str(cls.art), title_source="author", draft=False,
                   video=str(source), video_sha256=pc.sha(source))
        cls.title = cfg["title_raw"]
        (cls.art / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
        run(sys.executable, "-B", pc.cover_contract(), "render", cls.art)
        # The fixture supplies only the upstream review, not the artwork or movie checks.
        cls.flow = SimpleNamespace(
            root=cls.root, project={"id": "fixture", "source_sha256": pc.sha(source)},
            digest=pc.sha, status=lambda: dict(
                profile="master", goal="review",
                source={"status": "verified", "sha256": pc.sha(source)},
                stages={"review:" + view: {"status": "passed"} for view in pc.VIEWS},
            ),
        )
        cls.expected = pc.load(cls.art / "封面验收.json")["outputs"][VERTICAL]
        cls.platform = pc.sha(cls.art / PLATFORM)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=self.base)
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        for picture in self.art.glob("*.png"):
            shutil.copyfile(picture, self.folder / picture.name)
        self.image = self.folder / VERTICAL

    def plan(self, folder=None, **kwargs):
        return handoff.plan(self.flow, self.work, folder or self.folder, self.title, **kwargs)

    def emit(self, **result):
        if os.environ.get("JACOB_CUT_FIRST_REPORT") == "1":
            print(json.dumps({"case": self._testMethodName, **result}, ensure_ascii=False))

    def test_unconfirmed_png_cannot_issue_a_delivery_command(self):
        plan = self.plan()
        self.assertNotIn("local_plan", plan)
        self.assertIn("来源未核实", " ".join(plan["missing"]))
        self.emit(unverified=True, can_finalize=False)

    def test_reject_wrong_video_aspect_before_rescaling_to_reference(self):
        movie = self.root / "xiaohongshu/审看.mp4"
        with self.assertRaisesRegex(ValueError, "比例"):
            pc.first_frames(movie, self.image, approved_sha256=self.expected)
        self.emit(video_aspect="3x4", expected="9x16", rejected=True)

    def test_missing_ratio_and_substituted_native_file(self):
        self.image.unlink()
        missing = self.plan()
        self.assertNotIn("local_plan", missing)
        self.assertIn(VERTICAL, " ".join(missing["missing"]))
        shutil.copyfile(self.art / PLATFORM, self.image)
        with self.assertRaisesRegex(ValueError, "比例"):
            self.plan()
        with Image.open(self.art / PLATFORM) as artwork:
            artwork.resize(pc.SIZES["9x16"]).save(self.image)
        with self.assertRaisesRegex(ValueError, "摘要"):
            self.plan(approved_vertical_sha256=self.expected)
        for name in ("config.json", "封面验收.json"):
            shutil.copyfile(self.art / name, self.folder / name)
        with self.assertRaisesRegex(ValueError, "换错"):
            self.plan()
        self.emit(missing="blocked", wrong_ratio="blocked", replaced="blocked")

    def test_accepted_bundle_and_confirmed_png_preserve_platform_cover(self):
        for kind, directory, args in (
            ("cover_receipt", self.art, {}),
            ("explicit_sha256", self.folder, {"approved_vertical_sha256": self.expected}),
        ):
            with self.subTest(kind=kind):
                command = self.plan(directory, **args)["local_plan"]["finalize"]
                i = command.index("--approved-vertical-sha256")
                self.assertEqual(command[i + 1], self.expected)
                self.assertEqual("--require-cover-receipt" in command, kind == "cover_receipt")
                run(*command)
                receipt = pc.load(self.work / "过程文件/03_封面文件/定稿与首帧.json")
                record = receipt["opening"]["vertical"]
                self.assertTrue(record["source_verified"])
                self.assertEqual((record["source_kind"], record["approved_sha256"]),
                                 (kind, self.expected))
                self.assertEqual(pc.sha(self.work / record["cover"]), self.platform)
                self.assertEqual(pc.sha(directory / PLATFORM), self.platform)
                movie = self.work / record["video"]
                check = pc.first_frames(movie, directory / VERTICAL, approved_sha256=self.expected)
                self.assertTrue(check["source_verified"])
                self.assertFalse(pc.first_frames(movie, directory / VERTICAL)["source_verified"])
                self.emit(kind=kind, movie_sha256=pc.sha(movie), platform_sha256=self.platform,
                          approved_psnr_db=record["approved_psnr_db"], **check)

    def test_command_revalidates_after_the_plan(self):
        explicit = self.plan(approved_vertical_sha256=self.expected)["local_plan"]["finalize"]
        with Image.open(self.image) as artwork:
            ImageOps.mirror(artwork).save(self.image)
        changed = subprocess.run(explicit, capture_output=True, text=True)
        self.assertNotEqual(changed.returncode, 0)
        self.assertIn("摘要", changed.stderr)
        for name in ("config.json", "封面验收.json", "版式实测.json", VERTICAL):
            shutil.copyfile(self.art / name, self.folder / name)
        signed = self.plan()["local_plan"]["finalize"]
        for name in ("config.json", "封面验收.json"):
            (self.folder / name).unlink()
        removed = subprocess.run(signed, capture_output=True, text=True)
        self.assertNotEqual(removed.returncode, 0)
        self.assertIn("封面验收", removed.stderr)
        self.emit(changed_after_plan="blocked", removed_receipt="blocked")

    def test_decoded_movie_rejects_padded_and_stretched_first_frame(self):
        with Image.open(self.folder / PLATFORM) as artwork:
            stretched = artwork.resize(pc.SIZES["9x16"])
            padded = stretched.filter(ImageFilter.GaussianBlur(42))
            padded.paste(artwork.resize((1080, 1440)), (0, 240))
        for name, image in (("padded", padded), ("stretched", stretched)):
            with self.subTest(kind=name):
                image.save(self.image)
                movie = self.folder / (name + ".mp4")
                run("ffmpeg", "-v", "error", "-i", self.image, "-f", "lavfi", "-i",
                    "color=c=0x2478ad:s=1080x1920:r=25:d=0.16",
                    "-filter_complex", "[0:v]format=yuv420p[still];[still][1:v]concat=n=2:v=1:a=0",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", movie)
                with self.assertRaisesRegex(ValueError, "摘要"):
                    pc.first_frames(movie, self.image, approved_sha256=self.expected)
                with self.assertRaisesRegex(ValueError, "首帧与本期封面不一致"):
                    pc.first_frames(movie, self.art / VERTICAL, approved_sha256=self.expected)
                self.emit(kind=name, substituted_reference="blocked",
                          decoded_mismatch="blocked", movie_sha256=pc.sha(movie))
