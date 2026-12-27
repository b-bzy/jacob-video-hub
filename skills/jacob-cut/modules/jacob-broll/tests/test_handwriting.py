"""Exercise character timing, sound alignment and card fit without mutating any project."""

import json
import sys
import tempfile
import unittest
import wave
from array import array
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import handwriting as hw


class HandwritingTest(unittest.TestCase):
    def setUp(self):
        self.example = json.loads((ROOT / "examples/handwriting/shot.json").read_text())

    def test_scale_extrema_and_fallback(self):
        for fps in (Fraction(30), Fraction(30000, 1001), Fraction(60)):
            self.assertAlmostEqual(hw.pop(0, fps), 0.85)
            self.assertAlmostEqual(hw.pop(round(0.067 * fps), fps), 1.08)
            self.assertEqual(hw.pop(round(0.20 * fps), fps), 1)
        with (
            tempfile.TemporaryDirectory() as tmp,
            self.assertRaisesRegex(ValueError, "缺字"),
        ):
            hw.Card(self.example, Path(tmp))

    def test_native_example_when_available(self):
        try:
            fonts = hw.find_fonts(None)
        except ValueError:
            # A portable install can run the motion tests without the editor's font pack.
            return
        spec = self.example.copy()
        spec.pop("key_db")
        card = hw.Card(spec, fonts)
        if fonts.is_file():
            self.assertEqual(fonts.name, "font.ttf")
            self.assertEqual(set(card.fonts.values()), {fonts})
        else:
            self.assertEqual(card.fonts["我"].parent.name, "Xiaolai")
            self.assertEqual(card.fonts["A"].parent.name, "Excalifont")
        self.assertEqual(
            "".join(e["char"] for e in card.events), "我的头像挡住了我的脸"
        )
        self.assertEqual(
            [e["frame"] for e in card.events], [9, 12, 15, 18, 24, 27, 30, 33, 36, 39]
        )
        self.assertGreater(card.marker_start, 39 + 6)

        def yellow(frame):
            return sum(
                n
                for n, rgba in card.frame(frame).getcolors(100000)
                if rgba[:3] == (255, 220, 113)
            )

        self.assertEqual(yellow(card.marker_start - 1), 0)
        self.assertGreater(yellow(card.marker_start), 0)
        self.assertGreater(yellow(card.marker_end), yellow(card.marker_start))
        with self.assertRaisesRegex(ValueError, "时间不足"):
            hw.Card(dict(spec, frames=48), fonts)
        with self.assertRaisesRegex(ValueError, "触发帧"):
            hw.Card(dict(spec, line_starts=[9, 10]), fonts)
        spec.update(size=[786, 482], frames=79)
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "sample"
            details = hw.render(spec, output, fonts)
            self.assertEqual(details["key_db"], -8)
            with wave.open(str(output / "keys.wav")) as f:
                pcm = array("h", f.readframes(f.getnframes()))
            if sys.byteorder != "little":
                pcm.byteswap()
            self.assertAlmostEqual(details["keys_peak_dbfs"], -32, delta=0.1)
            for i in range(spec["frames"]):
                if any(i == e["frame"] for e in details["events"]):
                    self.assertTrue(any(pcm[i * 1600 : (i + 1) * 1600]))
            self.assertFalse(any(pcm[: 9 * 1600]))
            self.assertFalse(any(pcm[46 * 1600 :]))
            with self.assertRaisesRegex(ValueError, "已存在"):
                hw.render(spec, output, fonts)

    def test_wave_timing_marker_and_fallback(self):
        self.assertGreater(hw.deflection(1, 30, 0), hw.deflection(1, 30, 5))
        self.assertEqual(hw.deflection(6, 30, 0), 0)
        fonts = hw.find_fonts(None)
        spec = self.example | {
            "style": "wave",
            "mark": "挡住",
            "underline": [48, 57],
            "char_frames": [9, 13, 16, 19, 24, 27, 30, 33, 36, 39],
        }
        c = hw.Card(spec, fonts)
        self.assertEqual([e["frame"] for e in c.events], spec["char_frames"])
        self.assertLess(c.span, c.width / 2)
        self.assertEqual(c.frame(57).tobytes(), c.frame(c.count - 1).tobytes())
        for bad in (
            {"char_frames": [9, 10]},
            {"underline": [45, 60]},
            {"mark": "消失"},
            {"style": "unknown"},
            {"char_frames": [9, 13, 13, 19, 24, 27, 30, 33, 36, 39]},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                hw.Card(spec | bad, fonts)
