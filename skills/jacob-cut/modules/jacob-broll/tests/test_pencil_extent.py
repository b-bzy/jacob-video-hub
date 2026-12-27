"""The tip can be inside the canvas while the eraser is already outside."""

import sys
import unittest
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from engine.broll_pencil import PencilOverlay, Stroke, direction_for


class PencilExtent(unittest.TestCase):
    def test_draw_inward_for_entire_line_at_both_scales(self):
        for scale in (1, 4):
            pts = [
                [x * scale, y * scale] for x, y in [(540, 261), (540, 347), (714, 347)]
            ]
            size = (768 * scale, 432 * scale)
            fps = Fraction(30)
            spec = {"points": pts, "in": "0", "out": "13/30"}
            stroke = Stroke(spec, fps, 0, *size)
            self.assertEqual(stroke.direction, (-1, -1))
            layer = PencilOverlay(size, fps, [stroke])
            for i in range(13):
                l, t, r, b = layer.frame(i).getbbox()
                self.assertTrue(0 < l < r < size[0] and 0 < t < b < size[1])
            self.assertEqual(stroke.trace(12)[-1], tuple(pts[-1]))
            self.assertEqual((stroke.start, stroke.end), (0, 13))

    def test_good_lines_and_vertical_edge(self):
        self.assertEqual(direction_for([[100, 250], [204, 258]], 768, 432), (1, -1))
        self.assertEqual(direction_for([[100, 180], [104, 14]], 768, 432), (1, 1))
        self.assertEqual(direction_for([[645, 180], [23, 180]], 768, 432), (1, -1))

    def test_impossible_horizontal_clearance_and_clipped_cap(self):
        with self.assertRaisesRegex(ValueError, "笔杆"):
            direction_for([[8, 246], [762, 226]], 768, 432)
        with self.assertRaisesRegex(ValueError, "笔尖"):
            direction_for([[0, 125], [126, 125]], 768, 432)


if __name__ == "__main__":
    unittest.main()
