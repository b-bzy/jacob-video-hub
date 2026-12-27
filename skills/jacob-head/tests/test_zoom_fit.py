import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from zoom_fit import check
from opening_zoom import render


class Fit(unittest.TestCase):
    def setUp(self):
        self.track = dict(
            canvas="1920x1080",
            fps="30",
            frames=180,
            layout="horizontal",
            progress_bar={"x": 100, "y": 80, "w": 1720, "h": 44},
            scenes=[
                dict(
                    id="a",
                    start_frame=0,
                    end_frame=180,
                    show_nav=True,
                    presenter={"x": 96, "y": 144, "w": 524, "h": 524},
                    content={"x": 664, "y": 144, "w": 1160, "h": 698},
                    subtitle={"x": 248, "y": 862, "w": 1424, "h": 78},
                )
            ],
        )

    def test_full_frame_crops_speaker(self):
        result = check(self.track, "lock140-1.5s", 60)
        self.assertLess(result["risk"]["presenter"]["worst"]["visible_fraction"], 0.21)
        self.assertEqual(result["risk"]["nav"]["worst"]["visible_fraction"], 0)
        self.assertEqual(result["suggestion"], "keep_original_until_review")
        self.assertFalse(result["approval"])

    def test_centered_pose_no_nav(self):
        t = self.track
        t["scenes"][0].update(
            presenter={"x": 812, "y": 384, "w": 200, "h": 240},
            show_nav=False,
            content=None,
            subtitle=None,
        )
        for name in ["lock140-1.5s", "lock140-3s", "lock140"]:
            self.assertEqual(check(t, name, 180)["risk"], {})

    def test_number_of_frames_and_gaps(self):
        for n in (0, 44, 181, True):
            self.assertRaises(ValueError, check, self.track, "lock140-1.5s", n)
        self.track["scenes"][0]["start_frame"] = 1
        self.assertRaises(ValueError, check, self.track, "lock140-1.5s", 60)

    def test_never_overwrite_either_zoom_file(self):
        with TemporaryDirectory() as folder:
            output = Path(folder) / "result.mp4"
            for target in (output, output.with_suffix(".mp4.json")):
                target.write_bytes(b"keep")
                self.assertRaises(FileExistsError, render, "unused", str(output), 1, {})
                self.assertEqual(target.read_bytes(), b"keep")
                target.unlink()
