#!/usr/bin/env python3
"""Structural checks for Jacob-layout geometry. Run: python3 -m unittest discover -s tests -v"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import jacob_layout as jl  # noqa: E402


def intersects(a: dict, b: dict) -> bool:
    return not (
        a["x"] + a["w"] <= b["x"]
        or b["x"] + b["w"] <= a["x"]
        or a["y"] + a["h"] <= b["y"]
        or b["y"] + b["h"] <= a["y"]
    )


class JacobLayoutTests(unittest.TestCase):
    def test_canvas_aspect_ratios_are_not_interchangeable(self) -> None:
        d = jl.plan("douyin", "a")
        x = jl.plan("xiaohongshu", "a")
        self.assertEqual((d["canvas"]["w"], d["canvas"]["h"]), (1080, 1920))
        self.assertEqual((x["canvas"]["w"], x["canvas"]["h"]), (1080, 1440))
        self.assertEqual((d["aspect"], x["aspect"]), ("9:16", "3:4"))
        self.assertNotEqual(d["stage"]["h"], x["stage"]["h"])

    def test_b_is_a_width_locked_square_in_both_formats(self) -> None:
        for platform in ("douyin", "xiaohongshu"):
            p = jl.plan(platform, "b")
            b = p["b"]
            self.assertEqual(b["w"], b["h"])
            self.assertEqual(b["w"], 432)
            self.assertEqual((b["x"], b["y"]), (605, 324))
            self.assertEqual(b["x"] + b["w"], p["stage"]["x"] + p["stage"]["w"])

    def test_progress_stage_subtitle_are_separate(self) -> None:
        for platform in ("douyin", "xiaohongshu"):
            for variant in ("a", "b"):
                p = jl.plan(platform, variant)
                self.assertFalse(intersects(p["progress"], p["stage"]))
                self.assertFalse(intersects(p["stage"], p["subtitle"]))
                self.assertLess(p["progress"]["y"], p["stage"]["y"])
                self.assertLess(p["stage"]["y"], p["subtitle"]["y"])
                self.assertEqual(p["stage"]["x"], p["progress"]["x"])

    def test_a_text_never_enters_b_or_its_guard(self) -> None:
        for platform in ("douyin", "xiaohongshu"):
            p = jl.plan(platform, "b")
            self.assertEqual(len(p["a"]["boxes"]), 2)
            for box in p["a"]["boxes"]:
                self.assertFalse(intersects(box, p["b"]))
                self.assertFalse(intersects(box, p["b"]["guard"]))
                self.assertGreaterEqual(box["x"], p["stage"]["x"])
                self.assertGreaterEqual(box["y"], p["stage"]["y"])
                self.assertLessEqual(box["x"] + box["w"], p["stage"]["x"] + p["stage"]["w"])
                self.assertLessEqual(box["y"] + box["h"], p["stage"]["y"] + p["stage"]["h"])
                # Critical text stays inside the Jacob-cut guard; the wide stage is background only.
                guard = p["platform_guard"]
                self.assertGreaterEqual(box["x"], guard["x"])
                self.assertLessEqual(box["x"] + box["w"], guard["x"] + guard["w"])
                self.assertGreaterEqual(box["y"], guard["y"])
                self.assertLessEqual(box["y"] + box["h"], guard["y"] + guard["h"])
            first, second = p["a"]["boxes"]
            self.assertFalse(intersects(first, second))

    def test_a_only_has_no_b_window(self) -> None:
        for platform in ("douyin", "xiaohongshu"):
            p = jl.plan(platform, "a")
            self.assertIsNone(p["b"])
            self.assertEqual(len(p["a"]["boxes"]), 1)
            self.assertEqual(p["capacity"]["b_area_px2"], 0)

    def test_b_costs_more_content_in_3x4_than_9x16(self) -> None:
        d = jl.plan("douyin", "b")["capacity"]
        x = jl.plan("xiaohongshu", "b")["capacity"]
        self.assertLess(d["a_usage_vs_a_only"], 1)
        self.assertLess(x["a_usage_vs_a_only"], d["a_usage_vs_a_only"])
        self.assertEqual(round(d["b_share_of_canvas"], 3), 0.09)
        self.assertEqual(round(x["b_share_of_canvas"], 3), 0.12)

    def test_master_respects_each_target_width(self) -> None:
        for platform, width in (("douyin", 2160), ("xiaohongshu", 2880)):
            for variant in ("a", "b"):
                p = jl.plan(platform, variant, "master")
                self.assertEqual(p["canvas"], {"w": width, "h": 3840})
                a = p["a"]
                self.assertEqual(a["content_w"], a["content_right"] - a["content_x"])
                self.assertEqual(a["content_h"], a["content_bottom"] - a["content_top"])
                self.assertEqual(p["capacity"]["a_only_area_px2"], a["content_w"] * a["content_h"])
                self.assertEqual(p["capacity"]["a_with_b_area_px2"], sum(b["w"]*b["h"] for b in a["boxes"]))
                if variant == "a":
                    self.assertIsNone(p["b"])
                    self.assertEqual(a["content_w"], a["boxes"][0]["w"])
                    continue
                b = p["b"]
                self.assertEqual([b[k] for k in ("x","y","w","h","radius")],
                                 [round(px*width/1080) for px in (605,324,432,432,52)])
                self.assertEqual(b["x"] + b["w"], p["stage"]["x"] + p["stage"]["w"])
                self.assertEqual(p["capacity"]["b_area_px2"], b["w"]**2)
                upper, lower = a["boxes"]
                self.assertEqual(upper["x"] + upper["w"], b["guard"]["x"])
                self.assertEqual(lower["y"], b["guard"]["y"] + b["guard"]["h"])
                self.assertGreater(b["x"] + b["w"], p["platform_guard"]["x"] + p["platform_guard"]["w"])
                for box in a["boxes"]:
                    self.assertFalse(intersects(box, b["guard"]))


if __name__ == "__main__":
    unittest.main()
