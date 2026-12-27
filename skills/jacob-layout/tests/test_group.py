import copy
import itertools
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import semantic_layout as layout
from trial_io import read, schema
from run import prepare


class ContinuousTask(unittest.TestCase):
    def setUp(self):
        self.req = read(ROOT / "examples/semantic/group.json")

    def test_same_window_across_cues_chapters_and_shapes(self):
        for view, profile, caption, shape in itertools.product(
            layout.GEOMETRY, ["preview", "master"], ["shared", "separate"],
            [[204, 204], [320, 180], [180, 320]],
        ):
            with self.subTest(view=view, profile=profile, caption=caption, shape=shape):
                self.req.update(view=view, profile=profile, presenter_size=shape)
                self.req["settings"]["caption"] = caption
                schema("input", self.req)
                track = prepare(self.req)["track"]
                rows = track["scenes"]
                self.assertEqual([s["start_frame"] for s in rows], [0, 60, 210])
                self.assertEqual([s["end_frame"] for s in rows], [60, 210, 270])
                self.assertTrue(all(s["mode"] == "P2S" for s in rows))
                for key in ("presenter", "content", "subtitle", "legend"):
                    self.assertTrue(all(s[key] == rows[0][key] for s in rows))
                self.assertEqual(rows[0]["presenter"]["source"], shape)
                self.assertEqual(rows[0]["presenter"]["mask"], "none")
                layout.validate_boxes(
                    track["safe_area"],
                    [track["progress_bar"]] + [
                        rows[0][k] for k in ("presenter", "content", "subtitle", "legend")
                    ],
                    20,
                )

    def test_no_unsolicited_group_or_retiming(self):
        for scene in self.req["scenes"]:
            del scene["group"]
        scenes = prepare(self.req)["track"]["scenes"]
        self.assertEqual([s["mode"] for s in scenes], ["P2R", "P2S", "P2R"])
        self.assertNotEqual(scenes[0]["presenter"], scenes[1]["presenter"])
        self.assertTrue(all("legend" not in s and "group" not in s for s in scenes))

    def test_group_cannot_swallow_a_demo_or_a_new_camera(self):
        for change in (
            {"mode": "inspect"}, {"mode": "desktop"}, {"mode": "P1"},
            {"mode": "phone"}, {"mode": "chapter"}, {"mode": "point"},
            {"presenter_size": [180, 320]}, {"group": "new"},
            {"group": " "}, {"group": "x" * 81}, {"group": False},
        ):
            req = copy.deepcopy(self.req)
            req["scenes"][1].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                prepare(req)
        del self.req["scenes"][1]["group"]
        with self.assertRaisesRegex(ValueError, "跨镜头"):
            prepare(self.req)
