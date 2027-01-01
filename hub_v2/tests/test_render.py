"""Offline round trips with a local synthetic source and a trimmed recording."""
from copy import deepcopy
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

import numpy as np
from PIL import Image, ImageFilter

from hub_v2 import render
from hub_v2.common import VIEWS, digest


def _fixture(root):
    source = root/"source.mp4"
    clip = root/"clip.mp4"
    subprocess.run([*render.FFMPEG, "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30",
                    "-vf", "drawbox=490:30:110:86:black:fill,drawbox=490:30:110:86:white:fill:enable='gte(n,16)'",
                    "-frames:v", "20", "-c:v", "libx264", "-crf", "10", source], check=True)
    subprocess.run([*render.FFMPEG, "-i", source, "-vf", "trim=start_frame=11,setpts=PTS-STARTPTS",
                    "-c:v", "libx264", "-crf", "10", clip], check=True)
    subprocess.run([*render.FFMPEG, "-f", "lavfi", "-i", "sine=sample_rate=48000:frequency=467",
                    "-af", "atrim=end_sample=32000", "-c:a", "pcm_s16le", root/"voice.wav"], check=True)
    (root/"subtitle.srt").write_text(
        "1\n00:00:00,002 --> 00:00:00,100\n开头\n\n2\n00:00:00,200 --> 00:00:00,600\nResult\n\n",
        encoding="utf-8")
    asset = dict(id="screen", kind="screen", source_frames=[11, 20], media_frames=[0, 9], views=list(VIEWS),
                 size=[640, 360], sha256=digest(clip), original=[0, 0, 640, 360])
    region = [500, 40, 90, 65]
    tap = dict(id="tap", kind="click", frames=[14, 15], region=region)
    echo = dict(id="echo", kind="result", frames=[16, 17], region=region)
    spec = dict(opening=[0, 4], assets=[asset], size=[640, 360], sha256=digest(source),
                frames=20, data=[], events=[tap, echo])
    order = [*range(4), *range(11, 20), *range(4, 11)]
    clock = dict(opening=[0, 4], source_frames=order, frames=len(order), fps=30, samples=32000,
                 events=[dict(tap, frames=[7, 8]), dict(echo, frames=[9, 10])],
                 words=[dict(text="开头", samples=[90, 4801]),
                                                    dict(text="Result", samples=[9600, 28800])])
    views = {}
    for view in VIEWS:
        w, h = render.PREVIEW[view]
        rows = []
        for n, src in enumerate(order):
            alt = view != "horizontal" and 4 <= n < 13
            motion = 10 <= n < 13
            top = round(w * 9/16)
            rows.append(dict(frame=n, source_frame=src, media_frame=src-11 if alt else src,
                             asset="screen" if alt else "original", shot="a" if n < 4 else
                             ("b" if n < 13 else "c"), scales=[[768, 432]] if motion else [],
                             crop=[64, 36, 512, 288] if motion else [0, 0, 640, 360],
                             box=[0, (h-top)//2, w, top], data=[],
                             regions=[[128, 90, 216, 86]] + ([region] if 7 <= n < 10 else []),
                             max_frame=0 if n < 4 else (10 if n < 13 else 13),
                             smallest_frame=0 if n < 4 else (6 if n < 13 else 15),
                             fields={"value": "hidden"}))
        views[view] = dict(size=[w, h], frames=rows, avoid=[])
    return spec, dict(original=source, screen=clip), clock, dict(views=views)


class RenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cls.source, cls.media, cls.clock, cls.budget = _fixture(cls.root)
        cls.report = render.render(cls.source, cls.media, cls.clock, cls.root, cls.budget, cls.root)
        cls.assets = {"original": cls.source, "screen": cls.source["assets"][0]}

    def test_three_movies_and_waveforms(self):
        self.assertEqual(self.report["device"], "pending")
        for view in VIEWS:
            result = self.report["views"][view]
            self.assertEqual(result["sha256"], digest(self.root/f"{view}.mp4"))
            self.assertEqual(result["audio"]["samples"], 32000)
            self.assertEqual(result["subtitles"], 2)
            self.assertEqual(len(result["checks"]), 20)
            self.assertEqual(result["checks"][4]["media_frame"], 11 if view == "horizontal" else 0)
            self.assertEqual(result["checks"][13]["media_frame"], 4)

    def test_reordered_frame_matches_original(self):
        # Decode independently by video filter. The first frame after the jump
        # to the earlier passage really is source frame 4.
        def frame(path, n):
            data = subprocess.check_output([*render.FFMPEG, "-i", path, "-vf", f"select=eq(n\\,{n})",
                                            "-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"])
            return Image.frombytes("RGB", (640, 360), data)

        decoded = frame(self.root/"horizontal.mp4", 13)
        render._pixels(frame(self.media["original"], 4), decoded, "reorder")
        with self.assertRaises(ValueError):
            render._pixels(frame(self.media["original"], 13), decoded, "reorder")

    def test_anonymous_decoded_previews(self):
        result = render.extract(self.clock, self.budget, self.root, self.root)
        for view in VIEWS:
            records = [r for r in result["frames"] if r["view"] == view]
            self.assertTrue({0, 3, 6, 7, 8, 9, 10, 12, 13, 15, 19} <= {r["frame"] for r in records})
            for row in records:
                self.assertRegex(row["file"], r"^[a-f0-9]{32}\.png$")
                self.assertNotIn("fields", row)
                path = self.root/row["file"]
                self.assertEqual(row["sha256"], digest(path))
                with Image.open(path) as preview:
                    self.assertEqual(preview.size, render.PREVIEW[view])

    def test_unauthorized_opening_and_wrong_segment_offset(self):
        for n, key, value in ((1, "crop", [1, 0, 639, 360]), (4, "media_frame", 11)):
            plan = deepcopy(self.budget["views"]["vertical"])
            plan["frames"][n][key] = value
            with self.assertRaisesRegex(ValueError, f"第 {n} 帧"):
                render._binding(self.source, self.clock, self.assets, plan, "vertical")

    def test_expired_scope_or_visual_over_operation(self):
        for changed in (dict(views=["horizontal"]), dict(source_frames=[12, 20]),
                        dict(media_frames=[0, 8]), dict(kind="visual")):
            assets = deepcopy(self.assets)
            assets["screen"].update(changed)
            with self.assertRaisesRegex(ValueError, "vertical b"):
                render._binding(self.source, self.clock, assets, self.budget["views"]["vertical"], "vertical")

    def test_wrong_file_identity(self):
        swapped = dict(original=self.media["screen"], screen=self.media["original"])
        with self.assertRaisesRegex(ValueError, "更换"):
            render.render(self.source, swapped, self.clock, self.root, self.budget, self.root)

    def test_repeated_recording_preserves_local_frame_numbers(self):
        plan = deepcopy(self.budget["views"]["vertical"])
        # Return to the same clip after one frame of the original.
        plan["frames"][8].update(asset="original", media_frame=15)
        render._binding(self.source, self.clock, self.assets, plan, "vertical")
        frames = list(render._sources(self.media, self.assets, plan))
        self.assertEqual(frames[9].tobytes(), next(render._frames(
            self.media["screen"], [640, 360], [5])).tobytes())

    def test_swapped_sides_and_late_motion_fail_readback(self):
        rows = self.budget["views"]["horizontal"]["frames"]
        raw = next(render._frames(self.media["original"], [640, 360], [17]))
        left = dict(rows[10], crop=[0, 0, 320, 180], box=[0, 0, 320, 180], regions=[[80, 80, 96, 60]])
        correct = render._picture(raw, left, [640, 360])
        render._compare(raw, correct, left, "left")
        for wrong in (dict(left, crop=[320, 0, 320, 180]), dict(left, box=[320, 0, 320, 180]), rows[9]):
            bad = render._picture(raw, wrong, [640, 360])
            with self.assertRaisesRegex(ValueError, "left"):
                render._compare(raw, bad, left, "left")

    def test_actual_encoded_motion_one_frame_late(self):
        rows = self.budget["views"]["horizontal"]["frames"]
        image = next(render._frames(self.root/"horizontal.mp4", [640, 360], [10]))
        raw = next(render._frames(self.media["original"], [640, 360], [17]))
        render._compare(raw, image, rows[10], "motion")
        with self.assertRaisesRegex(ValueError, "motion"):
            render._compare(raw, image, rows[9], "motion")

    def test_avoid_area_rechecked_at_overlay_change(self):
        plan = deepcopy(self.budget["views"]["horizontal"])
        plan["avoid"] = [[80, 70, 10, 8]]
        with self.assertRaisesRegex(ValueError, "第 10 帧"):
            render._binding(self.source, self.clock, self.assets, plan, "horizontal")

    def test_unrelated_region_cannot_replace_click_or_echo(self):
        for n in (7, 8, 9):
            plan = deepcopy(self.budget["views"]["horizontal"])
            plan["frames"][n].update(regions=[[30, 30, 100, 100]], crop=[0, 0, 320, 180])
            with self.assertRaisesRegex(ValueError, f"第 {n} 帧"):
                render._binding(self.source, self.clock, self.assets, plan, "horizontal")

    def test_click_delay_and_solid_echo_survive_cross_shot(self):
        for view in VIEWS:
            plan = deepcopy(self.budget["views"][view])
            plan["frames"][9]["shot"] = "new"
            operations = render._binding(self.source, self.clock, self.assets, plan, view)
            self.assertEqual(sorted(operations), [7, 8, 9])
            frames = self.report["views"][view]["checks"]
            self.assertEqual(frames[7]["operation"][0]["baseline"], "decoded")
            self.assertEqual(frames[7]["operation"][0]["native"], 0)
            self.assertGreater(frames[9]["operation"][0]["decoded"], 200)

    def test_missing_operation_location_or_forged_clock(self):
        for patch in (dict(region=[]), dict(frames=[8, 9])):
            clock = deepcopy(self.clock)
            clock["events"][0].update(patch)
            with self.assertRaisesRegex(ValueError, "操作区域|按原速"):
                render._operations(self.source, clock)

    def test_pointer_lost_in_downscaling_or_replaced_with_still(self):
        before = Image.new("RGB", (100, 100), "black")
        after = before.copy()
        after.putpixel((50, 50), (255, 255, 255))
        tiny = after.resize((4, 4), Image.Resampling.BOX)
        with self.assertRaisesRegex(ValueError, "消失"):
            render._visible(before, after, None, tiny, "small")
        after.paste("white", (40, 40, 60, 60))
        with self.assertRaisesRegex(ValueError, "消失"):
            render._visible(before, after, before, before, "still")

    def test_data_window_including_single_frame(self):
        clock = dict(self.clock, data=[dict(frames=[1, 2]), dict(frames=[4, 8])])
        plan = deepcopy(self.budget["views"]["horizontal"])
        self.assertTrue({1, 4, 6, 7} <= set(render._points(clock, plan["frames"])))
        data = [dict(source_frames=[1, 2], fields=dict(value="hidden"), region=[128, 90, 216, 86])]
        source = dict(self.source, data=data)
        assets = dict(self.assets, original=source)
        with self.assertRaisesRegex(ValueError, "数据窗口"):
            render._binding(source, clock, assets, plan, "horizontal")
        plan["frames"][1]["data"] = [0]
        render._binding(source, clock, assets, plan, "horizontal")

    def test_detect_blur_and_small_occlusion(self):
        image = next(render._frames(self.media["original"], [640, 360], [3]))
        covered = image.copy()
        covered.paste("white", (180, 100, 185, 105))
        for wrong in (covered, image.filter(ImageFilter.GaussianBlur(2))):
            with self.assertRaises(ValueError):
                render._pixels(image, wrong, "evidence")

    def test_detect_audio_drift_and_missing_tail(self):
        ref = np.sin(np.arange(32000) * 0.051).reshape(-1, 1)
        for wrong in (np.roll(ref, 1600, axis=0), ref[:-24], np.pad(ref, ((0, 1024), (0, 0)))):
            with self.assertRaises(ValueError):
                render._waveform(ref, wrong)

    def test_subtitles_are_read_back_from_the_movie(self):
        for field, value in (("text", "changed"), ("samples", [0, 4801])):
            words = deepcopy(self.clock["words"])
            words[0][field] = value
            with self.assertRaises(ValueError):
                render._subtitles(self.root/"vertical.mp4", words)


if __name__ == "__main__":
    unittest.main()
