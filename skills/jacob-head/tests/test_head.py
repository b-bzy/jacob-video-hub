"""No personal media or user review is needed for these checks."""

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from run import digest, load, prepare, review, verify
from head_media import validate_clip


class Head(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        td = tempfile.TemporaryDirectory()
        cls.addClassCleanup(td.cleanup)
        cls.home = Path(td.name) / "data"
        subprocess.run(
            ["sh", ROOT / "examples/edge/reproduce.sh", cls.home],
            cwd=td.name,
            check=True,
            capture_output=True,
        )
        cls.source = cls.home / "chart.mp4"
        cls.real = cls.home / "control"
        cls.rec, cls.req, cls.out = verify(cls.real)

    def test_standalone_and_replay(self):
        subprocess.run(
            [sys.executable, ROOT / "examples/edge/compare.py", self.home],
            check=True,
            capture_output=True,
        )
        self.assertFalse(self.out["approval"])
        self.assertEqual(self.out["body_frames"], 90)
        self.assertEqual(load(self.real / "片头.json")["out"], 2)
        p = subprocess.run(
            [
                sys.executable,
                ROOT / "scripts/run.py",
                "run",
                self.home / "request.json",
                self.real,
            ],
            capture_output=True,
        )
        self.assertEqual(p.returncode, 2)
        self.assertEqual(digest(self.real / "head.mp4"), self.out["asset_sha256"])

    def test_input_boundaries(self):
        for patch in (
            dict(schema=True),
            dict(frames=44),
            dict(frames=91),
            dict(preset="lock140"),
            dict(source_sha256="0" * 64),
            dict(fps="25"),
            dict(approval=True),
        ):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                prepare(self.req | patch)
        prepare(self.req | dict(frames=45))

    def test_different_audio_same_picture(self):
        altered = self.home / "new.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                self.real / "head.mp4",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=650:sample_rate=48000:duration=2",
                "-map",
                "0:v:0",
                "-map",
                "1:a",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                altered,
            ],
            check=True,
        )
        with self.assertRaisesRegex(ValueError, "音频包"):
            validate_clip(self.source, altered, self.req)

    def test_unzoomed_copy_is_not_a_zoom(self):
        from fractions import Fraction
        from head_media import verify_picture

        with self.assertRaisesRegex(ValueError, "变焦轨迹"):
            verify_picture(
                self.source,
                self.source,
                ROOT / "presets/lock140-1.5s.json",
                Fraction(30),
                [10, 30],
            )

    def test_no_audio_or_extra_track(self):
        for name, maps in (("silent", []), ("extra", ["-map", "0:a", "-map", "0:a"])):
            f = self.home / (name + ".mp4")
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-i",
                    self.real / "head.mp4",
                    "-map",
                    "0:v",
                    *maps,
                    "-c",
                    "copy",
                    f,
                ],
                check=True,
            )
            with self.assertRaisesRegex(ValueError, "同步母版"):
                validate_clip(self.source, f, self.req)

    def test_review_is_bound_and_never_an_approval(self):
        info = dict(
            schema=1,
            run_id=self.rec["id"],
            asset_sha256=self.out["asset_sha256"],
            source_sha256=self.out["source_sha256"],
            reviewer="synthetic",
            observed="只用于验证交接",
            checked_frames=[0],
            decision="pending",
        )
        for patch in (
            dict(run_id="other"),
            dict(asset_sha256="a" * 64),
            dict(decision="approved"),
            dict(decision="exclude"),
            dict(decision="reviewed"),
            dict(checked_frames=[60]),
        ):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                review(self.rec, self.out, info | patch)
        self.assertFalse(
            review(
                self.rec,
                self.out,
                info
                | dict(decision="reviewed", checked_frames=self.out["check_frames"]),
            )["approval"]
        )
        self.assertEqual(
            review(self.rec, self.out, info | dict(decision="exclude", retest="测试"))[
                "decision"
            ],
            "exclude",
        )

    def test_moved_and_changed_asset(self):
        tmp = self.home / "moved"
        shutil.copytree(self.real, tmp)
        verify(tmp, self.source)
        (tmp / "head.mp4").write_bytes(b"not video")
        with self.assertRaisesRegex(ValueError, "交接物"):
            verify(tmp, self.source)

    def test_downsampled_preset(self):
        a, b = [
            load(ROOT / "presets" / (name + ".json"))
            for name in ("lock140", "lock140-1.5s")
        ]
        self.assertEqual(b["timing"]["releaseEnd"], 1.5)
        for key, values in a["curves"].items():
            self.assertEqual(
                [[round(t * 1.5 / 5.45, 8), v] for t, v in values], b["curves"][key]
            )
