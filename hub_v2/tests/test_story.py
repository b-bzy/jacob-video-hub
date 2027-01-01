"""Real decoded frames and both listening clocks, with no installed project or library."""
from copy import deepcopy
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
import wave

import numpy as np
from PIL import Image, ImageFilter

from hub_v2.common import VIEWS, digest, fingerprint
from hub_v2 import framing, story


def movie(output, frames, *args):
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", *args, "-frames:v", str(frames),
                    "-c:v", "libx264", "-threads", "1", "-crf", "0", output], check=True)


def signal(path, order):
    samples = np.repeat(np.array(order, dtype="<i2"), 1600)
    with wave.open(str(path), "wb") as writer:
        writer.setparams((1, 2, 48000, 0, "NONE", ""))
        writer.writeframes(samples.tobytes())


def read_signal(path):
    with wave.open(str(path), "rb") as reader:
        return np.frombuffer(reader.readframes(reader.getnframes()), dtype="<i2")


class StoryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        root = cls.root = Path(tmp.name)
        cls.media = {"original": root/"source.mp4", "panel": root/"panel.mp4"}
        movie(cls.media["original"], 115, "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30")
        movie(cls.media["panel"], 72, "-i", cls.media["original"], "-vf", "trim=start_frame=43")
        cls.asset = dict(id="panel", kind="screen", views=list(VIEWS), purposes=["Show source"], size=[320,180],
                         source_frames=[43,115], media_frames=[0,72], frames=72,
                         sha256=digest(cls.media["panel"]), original=[0,0,320,180])
        cls.source = dict(frames=115, fps=30, opening=[0,43], audio_track=0, audio_offset=0,
                          events=[dict(id="tap", frames=[62,63], kind="click", region=[0,0,80,40]),
                                  dict(id="echo", frames=[63,66], kind="result", region=[0,0,80,40])],
                          assets=[cls.asset], data=[], sha256=digest(cls.media["original"]), size=[320,180])
        order = [*range(43), *range(83,115), *range(43,83)]
        signal(root/"source.wav", range(115))
        signal(root/"voice.wav", order)
        cls.clock = dict(source=fingerprint(cls.source), frames=115, fps=30, samples=184000, opening=[0,43], source_frames=order,
                         sections=[dict(id=i, frames=[a,b], source_frames=[u,u+b-a], speed=1)
                                   for i,a,b,u in (("A",0,43,0), ("C",43,75,83), ("B",75,115,43))],
                         words=[dict(text="One", samples=[73000,80200]),
                                dict(text="Two", samples=[83000,85800]),
                                dict(text="Continued", samples=[147200,160000])],
                         events=[dict(cls.source["events"][0], frames=[94,95]),
                                 dict(cls.source["events"][1], frames=[95,98])],
                         chapters=[dict(name="Intro", frame=0), dict(name="Part", frame=52)])
        cls.spec = dict(schema="story-v1", views={})
        cls.config = dict(schema="framing-v1", views={})
        for v, cuts in zip(VIEWS, ([0,43,115],[0,43,75,95,115],[0,43,75,115])):
            shots = [dict(id=f"shot-{i}", body=[a,b], asset="panel" if i else "original",
                          purpose="Show source") for i, (a,b) in enumerate(zip(cuts,cuts[1:]))]
            cls.spec["views"][v] = shots
            size = framing.PREVIEWS[v]
            height = round(size[0]*9/16)
            box = [0, (size[1]-height)//2, size[0], height]
            items = [dict(shot=s["id"], crop=[0,0,320,180], box=box,
                          regions=[[0,0,320,180]], reason="Keep full panel") for s in shots]
            cls.config["views"][v] = dict(size=size, avoid=[], items=items)
        cls.board = cls.plan(cls.spec, "board")

    @classmethod
    def plan(cls, spec, name):
        folder = cls.root/name
        folder.mkdir()
        return story.plan(cls.source, cls.media, cls.clock, cls.root, spec, folder)

    def test_reorder_three_views_actual_listening(self):
        rows = self.board["views"]
        self.assertEqual([len(rows[v]) for v in VIEWS], [2,4,3])
        shot = rows["horizontal"][1]
        self.assertEqual([part["source_frames"] for part in shot["spans"]], [[83,115],[43,83]])
        self.assertEqual(shot["voice"]["samples"], 115200)
        self.assertEqual([m["media_frame"] for m in shot["keys"]], [40,4,39])
        self.assertEqual(shot["chapters"][0]["frame"], 52)
        self.assertEqual([len(p["words"]) for p in shot["spans"]], [2,1])
        for view in VIEWS:
            clips = []
            for row in rows[view]:
                audition = read_signal(self.root/"board"/row["voice"]["file"])
                originals = [read_signal(self.root/"board"/part["audio"]["file"]) for part in row["spans"]]
                np.testing.assert_array_equal(audition, np.concatenate(originals))
                clips.append(audition)
                for mark in row["keys"]:
                    path = self.root/"board"/mark["file"]
                    self.assertEqual(digest(path), mark["sha256"])
                    with Image.open(path) as picture:
                        self.assertEqual(picture.size, (320,180))
            np.testing.assert_array_equal(np.concatenate(clips), read_signal(self.root/"voice.wav"))

    def test_crossing_word_and_operations(self):
        left, right = [row["spans"][0] for row in self.board["views"]["vertical"][-2:]]
        self.assertTrue(left["words"][0]["continues"])
        self.assertTrue(right["words"][0]["continued"])
        self.assertEqual(left["words"][0]["intersection"][1], right["words"][0]["intersection"][0])
        self.assertEqual([part["events"][0]["id"] for part in (left,right)], ["tap","echo"])
        self.assertEqual([left["source_frames"], right["source_frames"]], [[43,63],[63,83]])

    def test_revision_is_local(self):
        spec = deepcopy(self.spec)
        spec["views"]["vertical"][-1]["asset"] = "original"
        update = self.plan(spec, "revision")
        for view in VIEWS:
            for before, after in zip(self.board["views"][view], update["views"][view], strict=True):
                if before != after:
                    self.assertEqual((view, before["id"]), ("vertical", "shot-3"))
                    self.assertEqual(before["voice"], after["voice"])
        self.assertNotEqual(self.board, update)

    def test_bad_shots(self):
        for i, (n, bad) in enumerate([(0, {"asset":"panel"}), (0, {"body":[0,42]}),
                                     (1, {"body":[44,115]}), (1, {"body":[42,115]}),
                                     (1, {"id":"shot-0"}), (1, {"asset":"absent"}),
                                     (1, {"body":[43,114]}), (1, {"overlay":"third"})]):
            spec = deepcopy(self.spec)
            spec["views"]["horizontal"][n].update(bad)
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.plan(spec, f"invalid-{i}")

    def test_media_window_and_grant(self):
        shot = self.spec["views"]["horizontal"][1]
        for bad in (dict(views=["vertical"]), dict(purposes=["another use"]), dict(kind="visual"),
                    dict(source_frames=[44,115], media_frames=[0,71])):
            source = dict(self.source, assets=[dict(self.asset, **bad)])
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                story.selection(source, self.clock, "horizontal", shot)

    def test_visual_does_not_replace_delay_between_click_and_result(self):
        source = dict(self.source, assets=[dict(self.asset, kind="visual")])
        clock = dict(self.clock, events=[dict(kind="click", frames=[80,81]),
                                         dict(kind="result", frames=[90,92])])
        shot = dict(self.spec["views"]["horizontal"][1], body=[81,90])
        with self.assertRaisesRegex(ValueError, "through its result"):
            story.selection(source, clock, "horizontal", shot)
        story.selection(source, clock, "horizontal", dict(shot, body=[92,95]))

    def test_one_frame_third_subject_on_reordered_clip(self):
        subjects = [dict(frames=[0,40], visible=["presenter"]),
                    dict(frames=[40,41], visible=["presenter","screen","second screen"]),
                    dict(frames=[41,72], visible=["screen"])]
        source = dict(self.source, assets=[dict(self.asset, subjects=subjects)])
        shot = self.spec["views"]["horizontal"][1]
        with self.assertRaisesRegex(ValueError, "frame 43 media 40"):
            story.selection(source, self.clock, "horizontal", shot)
        subjects[1]["visible"].pop()
        _, _, visible = story.selection(source, self.clock, "horizontal", shot)
        self.assertEqual(visible[0], ["presenter","screen"])
        self.assertEqual(visible[32], ["presenter"])

    def test_phase_inside_speedup(self):
        clock = dict(sections=[dict(id="speed", frames=[0,100], source_frames=[0,109], speed=1.09)],
                     source_frames=[i*109//100 for i in range(100)])
        a, b = (story._spans(clock, *part)[0] for part in ((0,13), (13,100)))
        self.assertEqual([a["source_samples"][1], b["source_samples"][0]], [22672,22672])
        self.assertEqual(b["source_frames"], [14,109])

    def test_actual_geometry_reuse_and_peak(self):
        spec = deepcopy(self.config)
        spec["views"]["horizontal"]["items"][1].update(
            scales=[[640,360]], box=[80,45,480,270], motion=[dict(frame=80, crop=[0,0,320,180],
                                                                  box=[0,0,640,360])])
        budget = framing.budget(self.source, self.media, self.clock, self.board, spec)
        self.assertEqual(budget["materials"]["panel"]["alignment"]["frames"], 72)
        frames = budget["views"]["horizontal"]["frames"]
        self.assertEqual(frames[43]["scale"], [1.5,1.5])
        self.assertEqual(frames[43]["max_frame"], 80)
        self.assertEqual(frames[80]["scale"], [2,2])
        for view in VIEWS:
            actual = budget["views"][view]["frames"]
            self.assertEqual([r["source_frame"] for r in actual], self.clock["source_frames"])
            self.assertEqual([r["media_frame"] for r in actual[43:]], [*range(40,72), *range(40)])

    def test_budget_rejects_clip_distortion_and_missing_fields(self):
        for index, delta in [(0, dict(box=[80,45,480,270])), (0, dict(scales=[[160,90]])),
                             (1, dict(crop=[0,0,160,90])), (1, dict(box=[0,0,100,100])),
                             (1, dict(scales=[[4,2]])), (1, dict(regions=[[1,1,2,2]])),
                             (1, dict(motion=[dict(frame=115,crop=[0,0,320,180],box=[0,0,320,180])])),
                             (1, dict(fields=dict(object="rate", value="36", constraint="today")))]:
            spec = deepcopy(self.config)
            spec["views"]["horizontal"]["items"][index].update(delta)
            with self.subTest(delta=delta), self.assertRaises(ValueError):
                framing.budget(self.source, self.media, self.clock, self.board, spec)

    def test_only_motion_frame_intersects_reserved_area(self):
        spec = deepcopy(self.config)
        config = spec["views"]["vertical"]
        config["avoid"] = [[20,5,35,10]]
        config["items"][2]["motion"] = [dict(frame=93, crop=[0,0,320,180], box=[0,0,320,180])]
        with self.assertRaisesRegex(ValueError, "frame 93 region obstructed"):
            framing.budget(self.source, self.media, self.clock, self.board, spec)

    def test_reservation_and_stale_story(self):
        spec = deepcopy(self.config)
        spec["views"]["vertical"]["avoid"] = [[20,300,20,10]]
        with self.assertRaisesRegex(ValueError, "obstructed"):
            framing.budget(self.source, self.media, self.clock, self.board, spec)
        with self.assertRaisesRegex(ValueError, "Stale"):
            framing.budget(self.source, self.media, dict(self.clock, fps=24), self.board, self.config)

    def test_real_offset_rejected(self):
        shifted = dict(self.asset, media_frames=[1,72], source_frames=[43,114])
        with self.assertRaisesRegex(ValueError, "mismatch"):
            framing.verify_screen(self.source, self.media, shifted)

    def test_high_resolution_screen_on_common_grid(self):
        high, original = self.root/"full.mp4", self.root/"embedded.mp4"
        movie(high, 12, "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30")
        movie(original, 12, "-i", high, "-vf", "scale=320:180,pad=400:220:40:20")
        source = dict(frames=12, size=[400,220], events=[], data=[], sha256=digest(original))
        asset = dict(self.asset, size=[640,360], frames=12, sha256=digest(high),
                     original=[40,20,320,180], source_frames=[0,12], media_frames=[0,12])
        media = dict(original=original, panel=high)
        self.assertEqual(framing.verify_screen(source, media, asset)["frames"], 12)
        with self.assertRaisesRegex(ValueError, "mismatch"):
            framing.verify_screen(source, media, dict(asset, original=[48,20,320,180]))

    def test_required_regions_project_delay_and_clip(self):
        first, last = [21,9,51,42], [180,32,60,24]
        source = dict(self.source, events=[dict(kind="click", frames=[62,63], region=first),
                                          dict(kind="result", frames=[66,71], region=last)])
        asset = dict(self.asset, size=[480,270])
        self.assertEqual(framing.map_region(source, asset, first), [31,13,77,64])
        self.assertEqual(framing.required_regions(source, 62, source), [first])
        self.assertEqual(framing.required_regions(source, 65, source), [first,last])
        self.assertEqual(framing.required_regions(source, 66, source), [last])
        self.assertEqual(framing.required_regions(source, 71, source), [])
        for bad in (dict(kind="visual"), dict(original=[0,0,160,90]),
                    dict(size=[480,280]), dict(source_frames=[70,100])):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                framing.required_regions(source, 63, dict(asset, **bad))
        del source["events"][0]["region"]
        with self.assertRaises(ValueError):
            framing.required_regions(source, 62, source)

    def test_recording_stretch_rejected_before_pixels(self):
        with self.assertRaisesRegex(ValueError, "stretched"):
            framing.verify_screen(self.source, self.media, dict(self.asset, size=[640,180]))

    def test_protected_operation_reordered_and_split(self):
        # A legible but unrelated panel on the left must not substitute for the click on the right.
        media = dict(original=self.root/"operation.mp4")
        movie(media["original"], 115, "-f", "lavfi", "-i", "testsrc2=s=640x360:r=30",
              "-vf", "drawbox=0:0:640:360:black:fill:enable='lt(n,43)',"
                     "drawbox=498:38:94:70:white:fill:enable='eq(n,62)',"
                     "drawbox=498:38:94:70:black:fill:enable='between(n,63,80)'")
        rect = [500,40,90,65]
        events = [dict(kind="click", id="click", frames=[62,63], region=rect),
                  dict(kind="result", id="result", frames=[63,81], region=rect)]
        source = dict(self.source, size=[640,360], assets=[], events=events, sha256=digest(media["original"]))
        clock = dict(self.clock, source=fingerprint(source),
                     events=[dict(e, frames=[f+32 for f in e["frames"]]) for e in events])
        spec, config = deepcopy(self.spec), deepcopy(self.config)
        for v in VIEWS:
            for shot, item in zip(spec["views"][v], config["views"][v]["items"], strict=True):
                shot["asset"] = "original"
                item.update(crop=[0,0,640,360], regions=[[0,0,160,90]])
        folder = self.root/"operation"
        folder.mkdir()
        board = story.plan(source, media, clock, self.root, spec, folder)
        result = framing.budget(source, media, clock, board, config)
        self.assertGreaterEqual(result["materials"]["original"]["flat_regions"], 43+19)
        for v in VIEWS:
            frames = result["views"][v]["frames"]
            self.assertNotIn(rect, frames[93]["regions"])
            for n in range(94,113):
                self.assertIn(rect, frames[n]["regions"])
            self.assertNotIn(rect, frames[113]["regions"])
            bad = deepcopy(config)
            for item in bad["views"][v]["items"][1:]:
                item["crop"] = [0,0,320,180]
            with self.subTest(view=v), self.assertRaisesRegex(ValueError, "frame 94 region clipped"):
                framing.budget(source, media, clock, board, bad)
        self.assertNotEqual(frames[94]["source_frame"], frames[95]["source_frame"])
        vertical = result["views"]["vertical"]["frames"]
        self.assertNotEqual(vertical[94]["shot"], vertical[95]["shot"])
        bad = deepcopy(config)
        bad["views"]["vertical"]["items"][-1]["crop"] = [0,0,320,180]
        with self.assertRaisesRegex(ValueError, "frame 95 region clipped"):
            framing.budget(source, media, clock, board, bad)
        bad = deepcopy(config)
        bad["views"]["horizontal"]["avoid"] = [[510,43,20,20]]
        with self.assertRaisesRegex(ValueError, "frame 94 region obstructed"):
            framing.budget(source, media, clock, board, bad)
        # The same flat signal can be a state change, never readable text.
        fields = dict(object="units", value="5", unit="count", constraint="maximum")
        source = dict(source, data=[dict(source_frames=[62,63], region=rect, fields=fields)])
        board = dict(board, source_sha256=fingerprint(source))
        for v in VIEWS:
            for item, shot in zip(config["views"][v]["items"], board["views"][v], strict=True):
                if 94 in range(*shot["body"]):
                    item["fields"] = fields
        with self.assertRaisesRegex(ValueError, "blurred or blank"):
            framing.budget(source, media, clock, board, config)

    def test_exact_source_reading_is_mandatory(self):
        fields = dict(object="units", value="5", unit="count", constraint="maximum")
        record = dict(source_frames=[62,66], region=[0,0,160,60], fields=fields)
        source = dict(self.source, data=[record])
        board = dict(self.board, source_sha256=fingerprint(source))
        for replaced in (None, dict(fields, value="6"), dict(fields, unit="kg")):
            config = deepcopy(self.config)
            if replaced:
                config["views"]["horizontal"]["items"][1]["fields"] = replaced
            with self.subTest(fields=replaced), self.assertRaisesRegex(ValueError, "source data"):
                framing.budget(source, self.media, self.clock, board, config)
        config = deepcopy(self.config)
        for v in VIEWS:
            for item, shot in zip(config["views"][v]["items"], board["views"][v], strict=True):
                if shot["body"][0] < 98 and shot["body"][1] > 94:
                    item["fields"] = fields
        result = framing.budget(source, self.media, self.clock, board, config)
        for v in VIEWS:
            rows = result["views"][v]["frames"]
            self.assertEqual([r["frame"] for r in rows if r["fields"] == fields], list(range(94,98)))
            self.assertIn(record["region"], rows[95]["regions"])
            self.assertEqual(rows[94]["data"], [0])

    def test_native_detail(self):
        image = Image.new("L", (128,64))
        image.paste(255, (24,0,88,64))
        self.assertEqual(framing._sharp(image, "panel"), 255)
        with self.assertRaisesRegex(ValueError, "blurred"):
            framing._sharp(image.filter(ImageFilter.GaussianBlur(radius=4)), "panel")
