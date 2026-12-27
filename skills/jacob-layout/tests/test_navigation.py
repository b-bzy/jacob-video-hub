"""Studio and portable layouts must both honor navigation intent."""

import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import semantic_layout as sl
import run


class Navigation(unittest.TestCase):
    clock = {
        "fps": "30",
        "frames": 900,
        "chapters": [{"name": str(i), "start": 10 * i} for i in range(3)],
    }

    def plans(self, view, styles, modes, profile="preview"):
        scenes = [
            dict(
                id=str(i),
                span=[10 * i, 10 * (i + 1)],
                mode=mode,
                cue="demo",
                exit="end",
            )
            for i, mode in enumerate(modes)
        ]
        settings = sl.with_progress(sl.DEFAULTS[view], styles)
        request = run.project(
            self.clock,
            scenes,
            view,
            profile,
            settings,
            [320, 180],
            case="test",
            reason="navigation test",
        )
        return run.prepare(request)["track"]

    def test_detail_only_layout_keeps_a_visible_rail(self):
        for view in sl.GEOMETRY:
            for mode in ["P4", "P5"]:
                for profile in ["preview", "master"]:
                    for style in sl.NAV_STYLES:
                        with self.subTest(
                            view=view, mode=mode, profile=profile, style=style
                        ):
                            track = self.plans(
                                view, {"style": style}, [mode] * 3, profile
                            )
                            self.assertEqual(
                                [s["show_nav"] for s in track["scenes"]],
                                [style != "none"] * 3,
                            )
                            self.assertEqual(track["navigation"]["style"], style)
                            if style not in ("none", "slim"):
                                w, h = map(int, track["canvas"].split("x"))
                                self.assertGreater(
                                    track["progress_bar"]["h"], 0.09 * min(w, h)
                                )
                            for row in track["scenes"]:
                                self.assertIsNone(row["presenter"])
                                sl.validate_boxes(
                                    track["safe_area"],
                                    [
                                        row["content"],
                                        row["subtitle"],
                                        track["progress_bar"],
                                    ],
                                    20,
                                )

    def test_scene_opt_out_and_explicit_none(self):
        for view in sl.GEOMETRY:
            for style, visibility, goal in [
                ("slim", "scene", [False, True, False]),
                ("slim", "always", [True] * 3),
                ("line", "scene", [False, True, False]),
                ("none", "always", [False] * 3),
            ]:
                track = self.plans(
                    view,
                    dict(style=style, visibility=visibility),
                    ["inspect", "talk", "chapter"],
                )
                self.assertEqual([s["show_nav"] for s in track["scenes"]], goal)
            with self.assertRaises(ValueError):
                self.plans(
                    view,
                    dict(style="slim", visibility="never"),
                    ["inspect", "talk", "chapter"],
                )
            preset = json.loads((ROOT / "presets/style.json").read_text())["progress"]
            self.assertEqual(
                preset["style"], "auto" if "auto" in sl.NAV_STYLES else "slim"
            )
            expected = (
                [True, True, True]
                if preset["style"] == "auto"
                else [False, True, False]
            )
            self.assertEqual(
                [
                    s["show_nav"]
                    for s in self.plans(view, preset, ["P4", "P1", "P5"])["scenes"]
                ],
                expected,
            )
