"""Offline Storyboard → mixed title scan → MP4 → Cut delivery regression."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

BROLL = Path(__file__).resolve().parents[1]
CUT = BROLL.parents[1]
BOARD = BROLL.parent / "jacob-storyboard"
FONT = CUT.parent / "jacob-cover/styles/studio/font.ttf"
PAIRED = all(p.is_file() for p in (
    CUT / "scripts/production_check.py", BOARD / "scripts/run.py", FONT
))
if PAIRED:
    with patch.object(sys, "path", [str(CUT / "scripts"), *sys.path]):
        from production_check import verify_titles


def put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


@unittest.skipUnless(PAIRED, "requires paired Cut, Storyboard and the Studio font")
class TitlePipeline(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.job = self.home / "project"
        self.sheet = self.job / "字效清单.json"
        self.batch = self.home / "batch"
        put(self.job / "正文.json", {
            "fps": "30", "frames": 270, "chapters": [{"start": 0, "name": "阶段"}],
        })
        # The legacy title renderer starts at frame 90, with three 60-frame titles.
        put(self.job / "horizontal/装配坐标.json", {"head": [0, 90]})
        self.rows = [
            {"id": "S02", "name": "讲解", "range": [3, 5]},
            {"id": "S03", "name": "示范", "range": [5, 7]},
        ]
        put(self.job / "分镜.json", self.rows)
        (self.job / "装配.py").write_text(
            "raise AssertionError('must not be executed')\n"
            "DEFAULTS=[('旧结尾',)]\n"
            "LESSONS={'讲解':('旧讲解',),'示范':('保留',)}\n"
            "def lead_image(): pass\n", encoding="utf-8",
        )

    def cli(self, program, *args, code=0):
        result = subprocess.run(
            [sys.executable, "-B", program, *args], cwd=self.home,
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, code, result.stderr + result.stdout)
        return result.stderr if code else json.loads(result.stdout)

    def scan(self, code=0):
        return self.cli(
            BROLL / "scripts/run.py", "handwriting-all", self.job, "--scan-only", code=code,
        )

    def test_full_sheet_must_be_confirmed_before_delivery(self):
        self.assertEqual(self.scan()["count"], 3)
        sheet = {"titles": [{"id": "all", "start": 90, "frames": 180, "lines": ["替换"]}]}
        put(self.sheet, sheet)
        refused = self.scan(code=2)
        self.assertIn("needs_review", refused)
        self.assertIn("legacy-all", refused)
        with self.assertRaisesRegex(ValueError, "待核对"):
            verify_titles(self.job, self.home / "unused.mp4", "horizontal", batch=self.batch)
        put(self.sheet, dict(sheet, replace_all=True))
        self.assertEqual([t["id"] for t in self.scan()["titles"]], ["all"])

    def propose(self, name, start, frames, **display):
        req = load(BOARD / "examples/request.json")
        req["frames"] = 270
        req["shot"].update(shot=name, start=start, frames=frames, **display)
        path = self.home / (name + ".json")
        put(path, req)
        dest = self.home / name
        self.cli(BOARD / "scripts/run.py", "run", path, dest)
        result = load(dest / "result.json")
        for part in ("task", "row"):
            for key, value in display.items():
                self.assertEqual(result[part][key], value)
        return result["task"], result["row"]

    def test_three_proposal_formats_without_supplementary_sheets(self):
        board = BOARD / "scripts/run.py"
        broll = BROLL / "scripts/run.py"
        source = self.home / "plain.mp4"
        subprocess.run([
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=white:s=640x360:r=30",
            "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono", "-t", "3",
            "-c:v", "libx264", "-c:a", "aac", source,
        ], check=True)
        legacy = dict(title="从左到右", title_frames=60)
        card = dict(lines=["从左", "到右"], start=12, frames=69,
                    line_starts=[5, 18], char_frames=[5, 9, 18, 22])
        cases = [
            ("legacy", legacy, {}, ["从左到右"], 0, 60),
            ("shot", {"text_card": card}, {}, card["lines"], 12, 69),
            ("top", {}, {"text_card": card}, card["lines"], 12, 69),
        ]
        report = {}
        for name, shot, top, lines, start, length in cases:
            with self.subTest(case=name):
                job = self.home / name
                req = load(BOARD / "examples/request.json")
                req["shot"].update(shot)
                req.update(top)
                put(job / "input.json", req)
                self.cli(board, "validate", job / "input.json")
                self.cli(board, "run", job / "input.json", job / "proposal")
                data = load(job / "proposal/result.json")
                for part in ("task", "row"):
                    for k, v in (shot | top).items():
                        self.assertEqual(data[part][k], v)
                put(job / "任务.json", {"segments": [data["task"]]})
                put(job / "分镜.json", [data["row"]])
                put(job / "正文.json", {"fps": "30", "frames": 90})
                for target in (job / "proposal/result.json", job):
                    plan = self.cli(broll, "handwriting-all", target, "--scan-only")
                    self.assertEqual((plan["count"], plan["pending"]), (1, []))
                    entry = plan["titles"][0]
                    self.assertEqual(
                        (entry["lines"], entry["start"], entry["frames"]),
                        (lines, start, length),
                    )
                batch = job / "batch"
                self.cli(broll, "handwriting-all", job, batch, "--video", source,
                         "--box", "80", "60", "480", "240", "--fonts", FONT)
                check = verify_titles(job, batch / "horizontal.mp4", "horizontal", batch=batch)
                self.assertEqual((check["keys"], len(check["cards"])), (4, 1))
                result = check["cards"][0]
                self.assertTrue(check["passed"] and result["exit_ok"])
                self.assertEqual((result["start"], result["exit_frame"]), (start, start + length))
                report[name] = dict(title=entry, sha256=check["sha256"], exit=result["exit_frame"])
        invalid = [
            ({"textCard": card}, "textCard"),
            ({"text_card": dict(card, typo=1)}, "typo"),
            (dict(legacy, title_frames=91), "超出镜头"),
            (dict(legacy, text_card=card), "冲突"),
        ]
        report["invalid"] = []
        for i, (fields, reason) in enumerate(invalid):
            req = load(BOARD / "examples/request.json")
            req["shot"].update(fields)
            src = self.home / "invalid.json"
            put(src, req)
            for args in [("validate", src), ("run", src, self.home / f"invalid-{i}")]:
                message = self.cli(board, *args, code=2)
                self.assertIn(reason, message)
            report["invalid"].append(message.strip())
        if os.environ.get("JACOB_TITLE_PIPELINE_REPORT") == "1":
            print(json.dumps({"handoff": report}, ensure_ascii=False))

    def test_static_and_late_frames_with_the_same_ten_presses(self):
        # A second 4.4 s reference has no cover and an 18-frame clean tail.
        job = self.home / "control"
        put(job / "正文.json", {"fps": "30", "frames": 150})
        put(job / "字效清单.json", [{
            "id": "C", "start": 0, "frames": 132,
            "lines": ["第一行字", "第二行字测试"], "line_starts": [9, 24],
        }])
        source = job / "base.mp4"
        subprocess.run([
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=white:s=640x360:r=30",
            "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono", "-t", "5",
            "-c:v", "libx264", "-c:a", "aac", source,
        ], check=True)
        self.cli(
            BROLL / "scripts/run.py", "handwriting-all", job, self.batch,
            "--video", source, "--box", "80", "60", "480", "240", "--fonts", FONT,
        )
        movie = self.batch / "horizontal.mp4"
        normal = verify_titles(job, movie, "horizontal", batch=self.batch)
        self.assertEqual((normal["frames"], normal["keys"]), (150, 10))
        self.assertEqual(normal["cards"][0]["exit_frame"], 132)
        self.assertTrue(normal["cards"][0]["exit_ok"])
        rejected = {}
        for start, last, error in [
            (0, 131, "逐字.*成片帧 9.*黄线.*成片帧 46"),
            (132, 132, "退场.*成片帧 132"),
            (132, 149, "退场.*成片帧 132"),
        ]:
            with self.subTest(start=start, last=last):
                altered = self.home / f"hold-{last}.mp4"
                subprocess.run([
                    "ffmpeg", "-v", "error", "-i", movie, "-filter_complex",
                    f"[0:v]split[a][b];[a][b]freezeframes=first={start}:last={last}:replace=131[v]",
                    "-map", "[v]", "-map", "0:a", "-c:v", "libx264", "-crf", "14",
                    "-c:a", "copy", altered,
                ], check=True)
                with self.assertRaisesRegex(ValueError, error) as raised:
                    verify_titles(job, altered, "horizontal", batch=self.batch)
                rejected[f"{start}-{last}"] = str(raised.exception)
        if os.environ.get("JACOB_TITLE_PIPELINE_REPORT") == "1":
            print(json.dumps({"control": normal, "rejected": rejected}, ensure_ascii=False))

    def video(self):
        source = self.job / "无标题底稿.mp4"
        subprocess.run([
            "ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi", "-i",
            "color=white:s=640x360:r=30", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono",
            "-t", "9.033333", "-c:v", "libx264", "-c:a", "aac", source,
        ], check=True)
        result = self.cli(
            BROLL / "scripts/run.py", "handwriting-all", self.job, self.batch,
            "--video", source, "--box", "80", "60", "480", "240",
            "--cover-frames", "1", "--fonts", FONT,
        )
        self.assertEqual(
            (result["state"], result["count"], result["keys"]), ("checked", 4, 12)
        )
        return self.batch / "horizontal.mp4"

    def visible(self, movie):
        raw = subprocess.check_output([
            "ffmpeg", "-v", "error", "-nostdin", "-i", movie,
            "-vf", "crop=480:240:80:60,format=gray", "-f", "rawvideo", "-",
        ])
        frames = np.frombuffer(raw, dtype=np.uint8).reshape(271, 240, 480)
        return np.any(frames < 128, axis=(1, 2))

    def test_storyboard_mixed_layers_and_real_movie(self):
        task1, row1 = self.propose("S01", 0, 90, title="从左到右", title_frames=60)
        task2, row2 = self.propose("S02", 90, 60, text_card={
            "lines": ["左边", "右边"], "start": 90, "frames": 60,
            "line_starts": [4, 18], "char_frames": [4, 8, 18, 23], "underline": [31, 42],
        })
        put(self.job / "任务.json", {"segments": [task1, task2]})
        put(
            self.job / "分镜.json",
            [row1 | {"name": "开场"}, row2 | {"name": "讲解"}, self.rows[1]],
        )
        put(self.sheet, [{"id": "new", "start": 210, "frames": 60, "lines": ["结束"]}])
        plan = self.scan()
        self.assertEqual(plan["pending"], [])
        # Expected absolute body frames, independent of the scanner's schedule function.
        expected = [
            (["从左到右"], 0, [3, 6, 9, 12], [19, 29]),
            (["左边", "右边"], 90, [94, 98, 108, 113], [121, 132]),
            (["保留"], 150, [153, 156], [163, 173]),
            (["结束"], 210, [213, 216], [223, 233]),
        ]
        self.assertEqual(
            [(t["lines"], t["start"], t["keys"], t["underline"]) for t in plan["titles"]],
            expected,
        )
        movie = self.video()
        check = verify_titles(self.job, movie, "horizontal", offset=1, batch=self.batch)
        self.assertTrue(check["passed"])
        self.assertEqual((check["frames"], check["keys"]), (271, 12))
        for card, (_, start, hits, marker) in zip(check["cards"], expected, strict=True):
            self.assertEqual(card["start"], start)
            self.assertTrue(card["letters_ok"] and card["marker_ok"])
            for key in ("letter_onsets", "key_onsets"):
                self.assertEqual([start + n for n, _ in card[key]], hits)
            self.assertEqual([start + n for n in card["marker_span"]], marker)

        # Frame zero is a cover. Hold only the last frame of the first title over
        # the gap. All later titles, audio packets and the total length stay intact.
        late = self.home / "late.mp4"
        subprocess.run([
            "ffmpeg", "-v", "error", "-nostdin", "-i", movie, "-filter_complex",
            "[0:v]split[a][b];[a][b]freezeframes=first=61:last=78:replace=60[held]",
            "-map", "[held]", "-map", "0:a", "-c:v", "libx264", "-crf", "14",
            "-c:a", "copy", late,
        ], check=True)
        normal = self.visible(movie)
        # Check the decoded title region independently, including both transitions
        # between adjacent cards, the extra cover and the last frame of the movie.
        boundaries = np.flatnonzero(np.diff(normal, prepend=False, append=False))
        self.assertEqual(boundaries.tolist(), [4, 61, 95, 151, 154, 211, 214, 271])
        self.assertEqual(
            np.flatnonzero(self.visible(late) != normal).tolist(), list(range(61, 79))
        )
        with self.assertRaisesRegex(ValueError, "退场") as error:
            verify_titles(self.job, late, "horizontal", offset=1, batch=self.batch)
        for card, frame in zip(check["cards"], [61, 151, 211, 271], strict=True):
            self.assertTrue(card["exit_ok"])
            self.assertEqual(card["exit_frame"], frame)
            self.assertEqual(card["exit_checked_frames"] > 0, frame < 271)
        if os.environ.get("JACOB_TITLE_PIPELINE_REPORT") == "1":
            report = {
                "titles": plan["titles"], "check": check,
                "visible_boundaries": boundaries.tolist(), "late": str(error.exception),
            }
            print(json.dumps(report, ensure_ascii=False))
