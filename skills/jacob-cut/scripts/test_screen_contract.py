"""Synthetic offline checks for source operations and per-frame redaction."""
import json
import subprocess
import unittest

from project_source import sha256
from screen_guard import POLICY, REFERENCE, mask_filter, protect, scan
from test_workflow import Fixture
from workflow_project import load, save
from workflow_state import Workflow


OPS = [
    {"id": "click-1", "kind": "click", "in": 0.1, "out": 0.5},
    {"id": "result-1", "kind": "result", "in": 0.5, "out": 0.8},
]
LIMITS = {"click": 1.25, "result": 1}
MASK = {"frames": [2, 8], "box": [8, 12, 20, 16], "reason": "合成字段"}


def edit(start, end, low, high, speed=1):
    return {"in": start, "out": end, "body_frames": [low, high],
            "source": "demo.mp4", "reason": "test", "speed": speed}


class Operations(unittest.TestCase):
    def test_contiguous_cuts_and_project_speed(self):
        clock = dict(fps=30, frames=30, edits=[edit(0, 0.3, 0, 9), edit(0.3, 1, 9, 30)])
        spans = protect(OPS, LIMITS, clock)
        self.assertEqual([s["body_frames"] for s in spans], [[3, 15], [15, 24]])
        fast = dict(fps=30, frames=15, edits=[edit(0, 1, 0, 15, 2)])
        for limits in (LIMITS, dict(click=2, result=1)):
            with self.assertRaisesRegex(ValueError, "限速"):
                protect(OPS, limits, fast)
        self.assertEqual(len(protect(OPS, dict(click=2, result=2), fast)), 2)

    def test_missing_click_cut_display_and_duplicate(self):
        for edits in (
            [edit(0.3, 1, 0, 21)],
            [edit(0, 0.7, 0, 21)],
            [edit(0, 0.3, 0, 9), edit(0.4, 1, 9, 27)],
            [edit(0, 0.5, 0, 15), edit(0, 1, 15, 45)],
        ):
            with self.assertRaisesRegex(ValueError, "剪断|完整|重复"):
                protect(OPS, LIMITS, dict(fps=30, frames=edits[-1]["body_frames"][1], edits=edits))

    def test_order_comes_from_source_instead_of_list_or_cut_order(self):
        clock = dict(fps=30, frames=30, edits=[edit(0, 1, 0, 30)])
        self.assertEqual(protect(OPS[::-1], LIMITS, clock), protect(OPS, LIMITS, clock))
        nested = [dict(OPS[1], id="overlay", **{"in": 0.21, "out": 0.65})]
        self.assertEqual(len(protect(OPS[::-1] + nested, LIMITS, clock)), 3)
        adjacent = [dict(OPS[0], out=0.51), OPS[1] | {"in": 0.51}]
        self.assertEqual(len(protect(adjacent, LIMITS, clock)), 2)
        clock["edits"] = [edit(0.5, 1, 0, 15), edit(0, 0.5, 15, 30)]
        for ops in (OPS, OPS[::-1]):
            with self.assertRaisesRegex(ValueError, "先后顺序"):
                protect(ops, LIMITS, clock)

    def test_total_duration_rejects_accumulated_rounding_and_false_speed(self):
        action = [dict(id="result", kind="result", **{"in": 0, "out": 1})]

        def split(lengths, declared=1):
            edits, cursor, n = [], 0, len(lengths)
            for i, length in enumerate(lengths):
                edits.append(edit(i/n, (i+1)/n, cursor, cursor + length, declared))
                cursor += length
            return dict(fps=24, frames=cursor, edits=edits)

        # Alternating round-up and round-down preserve the complete duration.
        ok = protect(action, LIMITS, split([2, 3, 2, 3, 2] * 2))[0]
        self.assertEqual((ok["effective_frames"], ok["effective_rate"]), (24, 1))
        for lengths in ([2]*10, [2]*8, [2, 3, 2, 3, 2, 2, 3, 2, 2, 2]):
            with self.assertRaisesRegex(ValueError, "实际速度"):
                protect(action, LIMITS, split(lengths))
        with self.assertRaisesRegex(ValueError, "总帧长"):
            protect(action, {"result": 2}, split([2]*8))
        allowed = protect(action, {"result": 1.5}, split([2]*8, declared=1.5))[0]
        self.assertEqual(allowed["effective_rate"], 1.5)

    def test_bad_masks(self):
        for invalid in (dict(frames=[0, 31]), dict(box=[310, 0, 20, 10]),
                        dict(box=[0, 0, 320, 120]), dict(reason="")):
            with self.assertRaises(ValueError):
                mask_filter([MASK | invalid], (320, 180), 30)
        with self.assertRaisesRegex(ValueError, "总面积"):
            mask_filter([MASK | dict(box=[x, 0, 120, 150]) for x in (0, 120)], (320, 180), 30)


class ScreenProject(Fixture):
    def test_silent_synthetic_motion(self):
        movie = self.root / "demo.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=s=128x96:r=30:d=1", "-f", "lavfi", "-i",
                        "anullsrc=d=1", "-c:v", "libx264", "-c:a", "aac", movie], check=True)
        self.assertTrue(scan(movie, 0)["candidates"])
        self.assertEqual(json.loads(self.cli("screen-scan"))["candidates"], [])

    def test_standalone_and_roughcut_share_source_checks(self):
        save(self.root / POLICY, dict(schema=1, operations=OPS, limits=LIMITS))
        path = self.root / "正文.json"
        clock = load(path)
        for change, reason in ((dict(source="另一期.mp4"), "本期原片"),
                               ({"in": 0.1, "out": 1.1}, "超出原片时长")):
            save(path, clock | {"edits": [clock["edits"][0] | change]})
            for args in (("screen-check",), ("screen-check", "--filter"), ("check", "roughcut")):
                self.assertIn(reason, self.cli(*args, code=2))

    def test_actual_movie_and_cut_clock_do_not_get_per_cut_tolerance(self):
        # A silent action occupying 24 source frames is squeezed into 16 body frames.
        source = self.root.parent / "silent.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=s=160x90:r=24:d=1", "-f", "lavfi", "-i", "anullsrc=d=1",
                        "-c:v", "libx264", "-c:a", "aac", source], check=True)
        self.root = self.root.parent / "24fps"
        self.cli("init", "--source", source, "--fps", "24", "--visual-mode", "screen_plus",
                 "--canvas", "vertical", "--profile", "preview")
        movie = self.root / "底片.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-i", source, "-vf", "setpts=2*PTS/3,fps=24",
                        "-af", "atempo=1.5", "-frames:v", "16", "-c:v", "libx264",
                        "-c:a", "aac", movie], check=True)
        spec = dict(schema=1, operations=[{"id": "result", "kind": "result", "in": 0, "out": 1}],
                    limits={"result": 1})
        save(self.root / POLICY, spec)
        edits = [edit(i/8, (i+1)/8, 2*i, 2*i+2) | {"source": source.name} for i in range(8)]
        clock = dict(fps=24, frames=16, words=[], chapters=[], edits=edits)
        path = self.root / "正文.json"
        save(path, clock)
        for args in (("screen-check",), ("check", "roughcut")):
            self.assertIn("实际速度", self.cli(*args, code=2))
        save(path, clock | {"frames": 24, "edits": [edit(0, 1, 0, 24) | {"source": source.name}]})
        self.assertIn("底片.mp4", self.cli("screen-check", code=2))

    def test_policy_is_part_of_the_roughcut_snapshot(self):
        self.finish("roughcut")
        self.assertEqual(Workflow(self.root).status()["stages"]["roughcut"]["status"], "passed")
        policy = self.root / POLICY
        spec = dict(schema=1, operations=OPS, limits=LIMITS)
        save(policy, spec)
        self.assertEqual(Workflow(self.root).status()["stages"]["roughcut"]["status"], "stale")
        self.finish("roughcut")
        save(policy, spec | dict(limits=dict(click=0.5, result=1)))
        self.assertEqual(Workflow(self.root).status()["stages"]["roughcut"]["status"], "stale")
        self.assertIn("限速", self.cli("check", "roughcut", code=2))

    def test_pipeline_cannot_skip_a_previously_locked_guard(self):
        from screen_guard import delivery_guard

        policy = self.root / POLICY
        spec = dict(schema=1, operations=OPS, limits=LIMITS)
        save(policy, spec)
        self.finish("roughcut")
        clock = self.root / "正文.json"
        content = self.root / "保留项.json"
        save(content, dict(kind="custom", required=["demo"], absent={"demo": "合成样本无演示"}))
        save(self.root / "本地制作.json", dict(
            source=str(self.raw), source_sha256=sha256(self.raw),
            clock=clock.name, clock_sha256=sha256(clock),
            content=content.name, content_sha256=sha256(content),
        ))
        self.assertTrue(delivery_guard(self.root, load(clock), sha256(self.raw), strict=True))
        policy.unlink()
        for flags in ([], ["--screening"]):
            self.assertIn("录屏保护记录缺失", self.cli("pipeline-check", *flags, code=2))
        save(policy, spec | dict(operations=[]))
        self.assertIn("录屏保护记录有变化", self.cli("pipeline-check", code=2))
        save(policy, spec)
        self.raw_copy_check(clock)
        Workflow(self.root).change("roughcut", "合成样本撤回", reset=True)
        self.assertIn("录屏保护已撤回", self.cli("pipeline-check", code=2))

    def raw_copy_check(self, clock):
        from screen_guard import delivery_guard

        with self.assertRaisesRegex(ValueError, "原片或剪辑"):
            delivery_guard(self.root, load(clock), "0"*64, strict=True)
        changed = load(clock)
        changed["edits"][0]["speed"] = 2
        with self.assertRaisesRegex(ValueError, "原片或剪辑"):
            delivery_guard(self.root, changed, sha256(self.raw), strict=True)
        movie = self.root / "底片.mp4"
        original = movie.read_bytes()
        movie.write_bytes(b"replaced")
        self.assertIn("对应的底片已变", self.cli("pipeline-check", code=2))
        movie.write_bytes(original)

    def test_temporal_and_spatial_redaction(self):
        ref = self.root / REFERENCE
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=s=320x180:r=30:d=1", "-c:v", "libx264", ref], check=True)
        movie = self.root / "底片.mp4"
        spec = dict(schema=1, operations=OPS, limits=LIMITS, masks=[MASK], reference_sha256=sha256(ref))
        save(self.root / POLICY, spec)
        good = self.cli("screen-check", "--filter").strip()

        def encode(filters):
            movie.unlink()
            subprocess.run(["ffmpeg", "-v", "error", "-i", ref, "-i", self.raw,
                            "-map", "0:v:0", "-map", "1:a:0", "-vf", filters,
                            "-c:v", "libx264", "-qp", "0", "-c:a", "copy", movie], check=True)

        encode(good)
        result = json.loads(self.cli("screen-check"))
        self.assertEqual(result["inspected_frames"], 30)
        self.assertFalse(result["approval"])
        self.cli("check", "roughcut")
        self.finish("roughcut")
        from project_history import checkpoint, restore

        rid = checkpoint(Workflow(self.root), "无损遮挡底片恢复")["snapshot"]
        index = load(self.root / "runs" / rid / "index.json")
        self.assertNotIn(REFERENCE, index["files"])
        target = self.root.parent / "恢复"
        with self.assertRaisesRegex(ValueError, "screen-reference"):
            restore(self.root, rid, target)
        with self.assertRaisesRegex(ValueError, "参照"):
            restore(self.root, rid, target, screen_reference=movie)
        self.assertFalse(target.exists())
        restore(self.root, rid, target, screen_reference=ref)
        self.assertEqual(Workflow(target).status()["stages"]["roughcut"]["status"], "passed")
        for bad in (good.replace("n,2,7", "n,3,7"),
                    good.replace("w=20", "w=32"),
                    good + ",drawbox=x=90:y=0:w=16:h=16:color=red:t=fill:enable='eq(n,24)'"):
            encode(bad)
            self.assertIn("不一致", self.cli("screen-check", code=2))
        save(self.root / POLICY, spec | dict(reference_sha256="0" * 64))
        self.assertIn("参照", self.cli("screen-check", code=2))
