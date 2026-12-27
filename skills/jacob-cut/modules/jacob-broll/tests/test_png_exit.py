"""Decode synthetic archived PNG timelines, including the frames after each title."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from title_motion import verify_png_track


class ArchivedExits(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.track = self.root / "字轨/horizontal"
        self.track.mkdir(parents=True)
        meta = self.root / "装配/horizontal/装配坐标.json"
        meta.parent.mkdir(parents=True)
        meta.write_text(json.dumps({"lead": [10, 8], "canvas": [320, 160]}))

    def check(
        self, *, cover=0, tail=20, adjacent=None, linger=(), early=False,
        ink=True, gold=True, dark=False, transparent=False,
    ):
        # The second card may reuse the original box or occupy the slot alongside it.
        cards = [("A", 0, 20)]
        if adjacent:
            cards.append(("B", 33, {"same": 20, "shift": 70, "other": 170}[adjacent]))
        total = cards[-1][1] + 33 + tail
        titles, track = [], []
        for name, start, x in cards:
            titles.append(
                dict(
                    id=name,
                    start=start,
                    frames=33,
                    keys=[start + 3, start + 6],
                    underline=[start + 12, start + 16],
                )
            )
            for i in (0, 3, 6, 12, 13, 14, 15):
                layer = (
                    Image.new("RGBA", (300, 110))
                    if transparent else Image.new("RGB", (300, 110), "white")
                )
                self.draw_title(layer, x - 10, i)
                filename = f"{name}{i}.png"
                layer.save(self.track / filename)
                track.append(
                    dict(frame=start + i, box=[x, 8, 130, 110], file=filename, id=name)
                )
        (self.track / "track.json").write_text(json.dumps(track))
        summary = dict(
            fps="30", frames=total, count=len(cards), keys=2 * len(cards), titles=titles
        )
        raw = bytearray()
        for t in range(-cover, total):
            im = Image.new("RGB", (320, 160), "#102F46" if dark and t >= 33 else "white")
            for _, start, x in cards:
                if start <= t < start + 33 and not (early and t == 32):
                    self.draw_title(im, x, t - start, y=8)
            if t - 33 in linger:
                self.draw_title(im, 20, 32, y=8, ink=ink, gold=gold)
            ImageDraw.Draw(im).text((20, 124), "Regular captions", fill="black")
            raw.extend(im.tobytes())
        movie = self.root / "test.mp4"
        subprocess.run(
            [
                "ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-s", "320x160",
                "-pix_fmt", "rgb24", "-r", "30", "-i", "-", "-c:v", "libx264",
                "-crf", "17", "-pix_fmt", "yuv420p", movie,
            ],
            input=raw,
            check=True,
        )
        return verify_png_track(movie, self.root, "horizontal", summary, cover)

    @staticmethod
    def draw_title(im, x, frame, *, y=0, ink=True, gold=True):
        draw = ImageDraw.Draw(im)
        if ink:
            for i, letter in enumerate("AB"):
                if frame >= 3 + i * 3:
                    draw.text(
                        (x + 14 + i * 51, y + 10), letter, font_size=48, fill="#102F46"
                    )
        if gold and frame >= 12:
            draw.rectangle(
                (x + 12, y + 75, x + 12 + min(4, frame - 11) * 25, y + 84), "#FFDC71"
            )

    def test_actual_last_frame_and_first_missing_or_late(self):
        for cover, delay in ((0, 1), (1, 18)):
            with self.subTest(cover=cover, delay=delay):
                with self.assertRaisesRegex(ValueError, f"退场.*正文帧 33，成片帧 {33 + cover}"):
                    self.check(cover=cover, linger=range(delay))
        with self.assertRaisesRegex(ValueError, "末帧.*32"):
            self.check(early=True)

    def test_reappearance_within_window_and_partial_residue(self):
        for ink, gold in [(True, True), (False, True), (True, False)]:
            with self.subTest(ink=ink, gold=gold):
                with self.assertRaisesRegex(ValueError, "退场.*36"):
                    self.check(linger=[3], ink=ink, gold=gold)

    def test_adjacent_titles_do_not_mask_a_late_exit(self):
        for slot in ["same", "shift", "other"]:
            with self.subTest(slot=slot):
                self.assertEqual(self.check(cover=1, adjacent=slot, tail=0)["keys"], 4)
                with self.assertRaisesRegex(ValueError, "退场.*33"):
                    self.check(cover=1, adjacent=slot, linger=[0], tail=0)

    def test_alpha_and_actual_residue_after_the_next_first_letter(self):
        self.assertEqual(self.check(transparent=True)["keys"], 2)
        with self.assertRaisesRegex(ValueError, "退场.*正文帧 37，成片帧 38"):
            self.check(transparent=True, adjacent="same", cover=1, linger=[4])

    def test_actual_end_of_body_and_short_tail(self):
        for cover, tail in [(0, 0), (1, 0), (1, 1), (0, 20)]:
            with self.subTest(cover=cover, tail=tail):
                result = self.check(cover=cover, tail=tail)
                self.assertEqual(result["markers"], 1)
                self.assertEqual(
                    result["exits"], [{"id": "A", "last": 32, "after": min(tail, 6)}]
                )
        self.assertEqual(self.check(dark=True)["keys"], 2)
