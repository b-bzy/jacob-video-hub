"""Offline composition with two distinct slots, a gap and a cover frame."""

import json
import subprocess
import sys
import tempfile
import unittest
import wave
from fractions import Fraction
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import title_video as tv
from engine import broll_title as title


class Glyph:
    def __init__(self, w, h, fps):
        self.width = w
        self.height = h
        self.fps = fps

    def frame(self, n):
        image = Image.new("RGBA", (self.width, self.height))
        d = ImageDraw.Draw(image)
        if n >= 4:
            d.text((18, 14), "JACOB", font_size=36, fill="#102F46")
        if n >= 8:
            d.text((18, 65), "CUT", font_size=52, fill="#102F46")
        if n >= 14:
            d.rounded_rectangle(
                (18, 125, min(159, 18 + (n - 13) * 36), 138), 5, fill="#FFDC71"
            )
        return image


class TitleVideoTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root = Path(d.name)
        self.source = self.root / "source.mp4"
        self.output = self.root / "output.mp4"
        meta = self.root / "chapters.txt"
        meta.write_text(
            ";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/30\nSTART=0\nEND=90\ntitle=Sample\n"
        )
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=white:s=640x360:r=30:d=3",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=370:sample_rate=48000:d=3",
                "-i",
                meta,
                "-map",
                "0:v",
                "-map",
                "1:a",
                "-map_chapters",
                "2",
                "-c:v",
                "libx264",
                "-c:a",
                "aac",
                self.source,
            ],
            check=True,
        )
        self.cards = []
        for j, (start, box) in enumerate(
            [(0, [314, 10, 204, 168]), (48, [10, 120, 286, 186])]
        ):
            folder = self.root / f"test {j}"
            folder.mkdir()
            card = {
                "id": str(j),
                "start": start,
                "frames": 30,
                "box": box,
                "overlay": folder / "overlay.mov",
                "keys": folder / "keys.wav",
                "events": folder / "events.json",
                "paper": None if j else "#EFF5F6",
            }
            events = [
                {"char": "A", "frame": 4, "row": 0},
                {"char": "B", "frame": 8, "row": 1},
            ]
            title.write_video(card["overlay"], Glyph(*box[2:], Fraction(30)), 30)
            card["events"].write_text(
                json.dumps({"events": events, "underline": [14, 18]})
            )
            with wave.open(str(card["keys"]), "wb") as wav:
                wav.setparams((1, 2, 48000, 0, "NONE", ""))
                wav.writeframes(title.keyboard_track(events, Fraction(30), 30, []))
            self.cards.append(card)

    def compose(self, cards=None):
        return tv.compose(
            self.source,
            self.output,
            self.cards if cards is None else cards,
            Fraction(30),
            89,
            cover_frames=1,
        )

    def test_movies_and_readback(self):
        before = tv.sha(self.source)
        result = self.compose()
        self.assertTrue(result["passed"], result)
        self.assertEqual(result["frames"], 90)
        self.assertEqual(result["chapters"], 1)
        self.assertEqual(before, tv.sha(self.source))
        # First title starts on the frame immediately after the cover.
        for n, wanted in (
            (0, False),
            (4, False),
            (5, True),
            (30, True),
            (31, False),
            (48, False),
        ):
            pixels = tv.read_frame(self.output, n, 30, self.cards[0]["box"])
            self.assertEqual(bool((pixels < 128).any()), wanted, n)
        with self.assertRaisesRegex(ValueError, "新"):
            self.compose()

    def test_reject_bounds_and_duplicate(self):
        c = self.cards[0]
        for seq in [
            [c, c],
            [c, dict(c, id="other")],
            [dict(c, box=[555, 2, 204, 168])],
            [dict(c, start=80)],
        ]:
            with self.assertRaises(ValueError):
                self.compose(seq)
        self.assertFalse(self.output.exists())

    def held_frame(self, start, count):
        """Replace only the selected frames with the first card's last frame."""
        held = self.root / f"late-{start}-{count}.mp4"
        subprocess.run(
            [
                "ffmpeg", "-v", "error", "-i", self.output,
                "-filter_complex",
                "[0:v]split[main][src];[src]trim=start_frame=30:end_frame=31,"
                "crop=204:168:314:10,setpts=PTS-STARTPTS[still];"
                f"[main][still]overlay=314:10:enable='between(round(t*30),{start},{start+count-1})'[v]",
                "-map", "[v]", "-map", "0:a", "-c:v", "libx264", "-c:a", "copy", held,
            ],
            check=True,
        )
        return held

    def test_exit_first_frame_short_window_and_reappearance(self):
        self.assertTrue(self.compose()["passed"])
        for first, count in [(31, 1), (31, 18), (33, 1)]:
            with self.subTest(first=first, count=count):
                movie = self.held_frame(first, count)
                pixels = tv.read_frame(movie, first, 30, self.cards[0]["box"])
                self.assertTrue((pixels < 128).any())
                with self.assertRaisesRegex(ValueError, f"退场.*{first}"):
                    tv.verify_encoded(
                        movie, self.cards, 30, 89, source=self.source,
                        cover_frames=1, source_cover_frames=1,
                    )

    def test_adjacent_titles_same_slot_and_no_postroll(self):
        # The second title starts on the exact boundary, and ends at EOF.
        cards = [dict(self.cards[0], start=29), dict(self.cards[1], start=59)]
        cards[1]["box"] = cards[0]["box"]
        cards[1]["overlay"] = cards[0]["overlay"]
        result = self.compose(cards)
        self.assertTrue(result["passed"], result)
        report = tv.verify_encoded(
            self.output, cards, 30, 89, source=self.source,
            cover_frames=1, source_cover_frames=1,
        )
        one, two = report["cards"]
        self.assertEqual((one["exit_frame"], one["exit_checked_frames"]), (60, 6))
        self.assertEqual((two["exit_frame"], two["exit_checked_frames"]), (90, 0))
        self.assertTrue(one["exit_ok"] and two["exit_ok"])

    def test_adjacent_different_slot_does_not_exempt_the_old_box(self):
        cards = [self.cards[0], dict(self.cards[1], start=30)]
        self.assertTrue(self.compose(cards)["passed"])
        with self.assertRaisesRegex(ValueError, "退场.*31"):
            tv.verify_encoded(
                self.held_frame(31, 1), cards, 30, 89, source=self.source,
                cover_frames=1, source_cover_frames=1,
            )

    def test_reject_silent_keys(self):
        with wave.open(str(self.cards[1]["keys"]), "wb") as f:
            f.setparams((1, 2, 48000, 0, "NONE", ""))
            f.writeframes(bytes(96000))
        with self.assertRaisesRegex(ValueError, "按键"):
            self.compose()
        self.assertFalse(self.output.exists())

    def test_readback_flags_missing_effects(self):
        item = self.cards[0].copy()
        item.update(hits=[4, 8], underline=[14, 18])
        plain = tv.sound(self.source, self.root / "plain.f32", 1, 144000)
        result = tv.measure(self.source, item, Fraction(30), 1, plain, plain, 1)
        self.assertFalse(result["passed"])
        self.assertEqual(len(result["warnings"]), 3)

    def test_static_picture_with_all_matching_keys_fails(self):
        original = self.compose()
        self.assertTrue(original["passed"])
        frozen = self.root / "frozen.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                self.output,
                "-vf",
                "select='eq(n,20)',loop=loop=89:size=1:start=0,setpts=N/30/TB",
                "-c:v",
                "libx264",
                "-c:a",
                "copy",
                frozen,
            ],
            check=True,
        )
        card = self.cards[0] | {"hits": [4, 8], "underline": [14, 18]}
        source = tv.sound(self.source, self.root / "source.f32", 1, 144000)
        track = tv.sound(frozen, self.root / "frozen.f32", 1, 144000)
        check = tv.measure(frozen, card, Fraction(30), 1, source, track, 1)
        self.assertGreater(check["keys_projection"], 0.90)
        self.assertFalse(check["letters_ok"])
        self.assertFalse(check["marker_ok"])
        self.assertFalse(check["passed"])
        with self.assertRaisesRegex(ValueError, "逐字"):
            tv.verify_encoded(
                frozen,
                [card],
                30,
                89,
                source=self.source,
                cover_frames=1,
                source_cover_frames=1,
            )

    def test_readback_rejects_a_single_off_by_one_and_a_muted_press(self):
        self.compose()
        card = self.cards[0] | {"hits": [4, 8], "underline": [14, 18]}
        source = tv.sound(self.source, self.root / "base.f32", 1, 144000)
        actual = tv.sound(self.output, self.root / "real.f32", 1, 144000)
        check = tv.measure(self.output, card, Fraction(30), 0, source, actual, 1)
        self.assertFalse(check["letters_ok"])
        self.assertFalse(check["marker_ok"])
        shifted = card | {"hits": [4, 9]}
        checked = tv.measure(self.output, shifted, Fraction(30), 1, source, actual, 1)
        self.assertFalse(checked["letters_ok"])
        # A missing single click can still pass a whole-card average.
        muted = actual.copy()
        muted[9 * 1600 : 11 * 1600] = source[9 * 1600 : 11 * 1600]
        missing = tv.measure(self.output, card, Fraction(30), 1, source, muted, 1)
        self.assertFalse(missing["passed"])
        self.assertTrue(missing["letters_ok"] and missing["marker_ok"])
        self.assertLess(abs(missing["key_onsets"][1][1]), 0.1)

    def test_correct_file_and_false_event_clock(self):
        self.compose()
        report = tv.verify_encoded(
            self.output,
            self.cards,
            Fraction(30),
            89,
            source=self.source,
            cover_frames=1,
            source_cover_frames=1,
        )
        self.assertEqual(report["keys"], 4)
        self.assertTrue(all(row["frames_checked"] == 30 for row in report["cards"]))
        with self.assertRaisesRegex(ValueError, "黄线时钟"):
            tv.verify_encoded(
                self.output,
                [self.cards[0] | {"expected_underline": [14, 19]}],
                30,
                89,
                source=self.source,
                cover_frames=1,
                source_cover_frames=1,
            )
        with self.assertRaisesRegex(ValueError, "逐字时钟"):
            tv.verify_encoded(
                self.output,
                [self.cards[0] | {"char_frames": [3, 8]}],
                30,
                89,
                source=self.source,
                cover_frames=1,
                source_cover_frames=1,
            )
