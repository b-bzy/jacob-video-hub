import itertools
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import semantic_layout as sl
from layout_preview import proof


class SceneTest(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads((ROOT / "examples/semantic/demo.json").read_text())

    def track(self, view="vertical", profile="preview", ratio=(252, 252), **opts):
        return sl.compile_track(
            self.doc,
            self.doc["scenes"],
            view,
            profile,
            {**sl.DEFAULTS[view], **opts},
            list(ratio),
        )

    def test_all_modes_and_ratios(self):
        for view, profile, ratio, caption in itertools.product(
            sl.GEOMETRY,
            ["preview", "master"],
            [(1, 1), (4, 3), (9, 16), (16, 9)],
            ["shared", "separate"],
        ):
            track = self.track(view, profile, ratio, caption=caption)
            self.assertEqual(
                [int(x) for x in track["canvas"].split("x")], sl.GEOMETRY[view][profile]
            )
            for s in track["scenes"]:
                f = s["presenter"]
                if s["mode"] in ("P4", "P5"):
                    self.assertIsNone(f)
                    self.assertEqual(s["show_nav"], track["navigation"]["visibility"]=="always")
                    continue
                self.assertEqual(f["mask"], "none")
                self.assertAlmostEqual(
                    f["w"] * ratio[1], f["h"] * ratio[0], delta=max(ratio)
                )
                if s["mode"] == "P3D":
                    self.assertEqual(f["x"], track["safe_area"]["x"])
                    if caption == "separate":
                        self.assertLess(f["y"] + f["h"], s["subtitle"]["y"])
                    else:
                        self.assertLess(f["x"] + f["w"], s["subtitle"]["x"])

    def test_background_is_per_chapter(self):
        track = self.track()
        self.assertEqual(
            [p["style"] for p in track["backgrounds"]],
            ["freeform-canvas", "macos-desktop", "freeform-canvas"],
        )
        self.assertEqual(track["backgrounds"][1]["wallpaper"], "waves-arctic")
        self.assertEqual(proof(track, 360, only=True).size, (1080, 1920))
        self.assertEqual(self.track("xiaohongshu", "master")["canvas"], "2880x3840")
        for wall in sl.WALLPAPERS:
            self.assertEqual(
                self.track(wallpaper=wall)["backgrounds"][1]["wallpaper"], wall
            )

    def test_cut_and_no_skipped_frames(self):
        self.doc["fps"] = "30000/1001"
        self.doc["frames"] = 899
        rows = self.track()["scenes"]
        self.assertEqual(rows[-1]["end_frame"], 899)
        self.assertTrue(
            all(a["end_frame"] == b["start_frame"] for a, b in itertools.pairwise(rows))
        )
        self.doc["scenes"][1]["span"][0] = 3.2
        with self.assertRaises(ValueError):
            self.track()

    def test_bad_config_or_scene(self):
        for kw in (
            {"wallpaper": "../path"},
            {"background": "guess"},
            {"caption": "side"},
            {"ratio": [0, 3]},
        ):
            with self.assertRaises(ValueError):
                self.track(**kw)
        self.doc["scenes"][0]["exit"] = ""
        with self.assertRaises(ValueError):
            self.track()

    def test_mobile_and_rollover(self):
        self.doc["scenes"][4]["mode"] = "phone"
        track = self.track()
        self.assertEqual(track["backgrounds"][1]["style"], "ios-mobile")
        self.assertEqual(track["scenes"][4]["mode"], "P3M")
        self.doc["chapters"] = [{"start": 0, "name": "一章"}]
        self.doc["scenes"][4]["mode"] = "desktop"
        with self.assertRaisesRegex(ValueError, "六次"):
            self.track()

    def test_native_portrait_and_boundaries(self):
        t = self.track()
        self.assertEqual(t["scenes"][4]["presenter"]["y"], 1036)
        self.assertEqual(
            self.track(caption="separate")["scenes"][4]["presenter"]["y"], 920
        )
        self.assertEqual(t["scenes"][1]["presenter"]["x"], 631)
        with self.assertRaisesRegex(ValueError, "帧号越界"):
            proof(t, t["frames"])
