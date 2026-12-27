import copy
import sys
import unittest
from pathlib import Path

from PIL import ImageColor

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / "scripts"))
from contract import load, schema, validate
from render import Shot


class ResultCue(unittest.TestCase):
    def setUp(self):
        self.x = load(BASE / "examples/reveal/input/shot.json")

    def test_paper_is_neutral_until_the_right_word(self):
        shot = Shot(self.x, None)
        for i, (cx, when, color) in enumerate(((220, 52, "coral"), (510, 80, "mint"))):
            for f in range(40, 100):
                pixel = shot.frame(f).getpixel((cx, 209))
                if f < when:
                    self.assertEqual(pixel[3], 0, f)
                else:
                    self.assertEqual(pixel, ImageColor.getcolor(shot.palette[color], "RGBA"))
            self.assertEqual(shot.events()["reveals"][i], {
                "stroke": i + 1, "frame": when,
                "word": self.x["beats"][i+1]["word"], "fill": color,
            })
        self.assertEqual(shot.events()["paper"], [[0, 18], [20, 38]])
        schema("output", {**shot.events(), "artifacts": {
            n: "f" * 64 for n in ("overlay.mov", "keys.wav", "paper.wav", "preview.mp4", "still.png")
        }})

    def test_legacy_drawing_and_explicit_regular_match(self):
        x = load(BASE / "examples/roles/input/shot.json")
        x.update(title="", title_frames=0)
        a, b = Shot(x, None), Shot(dict(x, ink_weight="regular"), None)
        self.assertNotIn("reveals", a.events())
        for t in [0, x["strokes"][0]["span"][1], x["frames"]-1]:
            self.assertEqual(a.frame(t).tobytes(), b.frame(t).tobytes())
        self.assertGreater(Shot(self.x, None).board.line_width, 3)

    def test_cannot_color_from_a_different_frame_or_open_stroke(self):
        for change in ({"fill_at": 8}, {"fill_at": 51}, {"fill_at": 100},
                       {"fill_at": True}, {"points": [[70, 70], [90, 150]]},
                       {"points": [[91, 91], [96, 95], [91, 91]]}):
            x = copy.deepcopy(self.x)
            x["strokes"][0].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                validate(x)
        self.x["beats"][1]["spoken"] += 1
        with self.assertRaisesRegex(ValueError, "原话起帧"):
            validate(self.x)
        self.x["beats"][1]["spoken"] -= 1
        del self.x["strokes"][0]["fill"]
        with self.assertRaisesRegex(ValueError, "闭合"):
            validate(self.x)

    def test_strong_ink_stays_inside(self):
        self.x["strokes"][0]["points"][0][0] = 3
        self.x["strokes"][0]["points"][-1][0] = 3
        with self.assertRaisesRegex(ValueError, "线端"):
            validate(self.x)
