"""Very soft speech inside a stroke must not bring effects back to full gain."""

from array import array
from fractions import Fraction
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from engine.broll_title import guard_dialogue, keyboard_track, rms
from engine.broll_pencil import paper_track


def shorts(data):
    x = array("h", data)
    if sys.byteorder != "little":
        x.byteswap()
    return x


class Quiet(unittest.TestCase):
    def test_soft_key_and_paper(self):
        for kind in ("paper", "keys"):

            def render(level):
                voice = array("f", [level]) * 48000 if level is not None else array("f")
                if kind == "paper":
                    return shorts(
                        paper_track(
                            [SimpleNamespace(start=1, end=14)], Fraction(30), 30, voice
                        )
                    )
                return shorts(keyboard_track([{"frame": 1}], Fraction(30), 30, voice))

            soft = render(0.0069)
            normal = render(0.0102)
            assertive = render(0.050)
            self.assertGreater(rms(soft), 0)
            self.assertLess(rms(soft), rms(normal))
            self.assertLess(rms(normal), rms(assertive))
            self.assertLess(rms(soft), 0.7 * rms(render(None)))
            self.assertFalse(any(soft[:1600]))
            self.assertFalse(any(soft[14 * 1600 :]))

    def test_short_trough(self):
        x = array("h", [500]) * 48000
        x[1000:2000] = array("h", [0]) * 1000
        v = array("f", [0.2]) * 48000
        v[22800:28000] = array("f", [0.006]) * 5200
        guard_dialogue(x, v)
        self.assertEqual(x[5600], 500)
        self.assertEqual(x[45000], 500)
        self.assertFalse(any(x[1000:2000]))
        self.assertGreater(rms(x[24000:26000]), 0)
        self.assertLess(rms(x[24000:26000]) / 32767, 0.001)
        self.assertLess(max(abs(a - b) for a, b in zip(x[5000:], x[5001:])), 2)

    def test_exact_reference_and_partial_last_hop(self):
        x = array("h", [190] * 1921)
        guard_dialogue(x, None)
        self.assertTrue(all(n == 190 for n in x))
        guard_dialogue(x, array("f", [0.0]) * 1921)
        self.assertTrue(all(0 < n <= 11 for n in x))
        z = array("h", [0] * 2000)
        guard_dialogue(z, array("f", [0.03]) * 2000)
        self.assertFalse(any(z))
