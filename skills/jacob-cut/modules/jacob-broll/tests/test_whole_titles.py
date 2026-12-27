"""Exercise the same non-destructive entry points used by Cut and by standalone B-roll."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MODULE / "scripts"))
import title_plan as tp


class Timeline(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.job = self.root / "a project"
        self.job.mkdir()
        self.put(
            "正文.json",
            {
                "frames": 180,
                "fps": "30",
                "chapters": [{"start": 0, "name": "导航文字"}],
                "words": [[0, 1, "我在说话"]],
            },
        )

    def put(self, name, data):
        path = self.job / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False))
        return path

    def cli(self, *flags, cut=False, fail=False):
        cmd = (
            [MODULE.parents[1] / "scripts/workflow.py", self.job, "handwriting-all"]
            if cut
            else [MODULE / "scripts/run.py", "handwriting-all", self.job]
        )
        result = subprocess.run(
            [sys.executable, "-B", *cmd, *flags],
            cwd=self.root,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode != 0, fail, result.stdout + result.stderr)
        return result.stderr if fail else json.loads(result.stdout)

    def test_typed_layers_omit_other_text(self):
        self.put(
            "文字轨.json",
            {
                "layers": [
                    {"role": "question", "text": "为什么？", "start": 0, "frames": 60},
                    {"role": "caption", "text": "点这里", "start": 0, "frames": 60},
                    {
                        "type": "text",
                        "role": "conclusion",
                        "text": "不挡脸",
                        "start": 60,
                        "frames": 60,
                    },
                    {"kind": "title", "text": "不挡脸", "start": 120, "frames": 60},
                    {"kind": "navigation", "title": "章节", "start": 0, "frames": 180},
                    {
                        "type": "evidence_label",
                        "title": "图内文字",
                        "start": 0,
                        "frames": 180,
                    },
                ]
            },
        )
        data = tp.scan(self.job)
        self.assertEqual(
            [c["lines"] for c in data["cards"]], [["为什么？"], ["不挡脸"]]
        )
        self.assertEqual(data["cards"][1]["frames"], 120)
        self.assertFalse(data["pending"])
        self.assertEqual(len(data["excluded"]), 4)

    def test_manifest_crossing_shots_and_unselected_titles(self):
        self.put(
            "任务.json",
            {
                "segments": [
                    {"id": "one", "span": [0, 3], "question": "不应出现在画面上"},
                    {"id": "two", "span": [3, 6], "cue": "不是标题"},
                ]
            },
        )
        self.put(
            "分镜.json",
            [
                {
                    "id": "one",
                    "pick": "hold",
                    "options": [
                        {"type": "hold"},
                        {"type": "line_art", "title": "落选方案"},
                    ],
                },
                {"id": "two", "pick": "hold", "name": "内部镜号"},
            ],
        )
        self.put(
            "字效清单.json",
            [
                {
                    "id": "A",
                    "start": 19,
                    "frames": 132,
                    "header": "用 AI 做自媒体",
                    "lines": ["我的头像", "挡住了我的脸"],
                    "line_starts": [9, 24],
                }
            ],
        )
        result = self.cli("--scan-only")
        self.assertEqual(result["count"], 1)
        self.assertEqual(
            result["titles"][0]["keys"], [28, 31, 34, 37, 43, 46, 49, 52, 55, 58]
        )
        self.assertEqual(result["titles"][0]["underline"], [65, 75])
        if (MODULE.parents[1] / "scripts/workflow.py").is_file():
            self.assertEqual(result, self.cli("--scan-only", cut=True))

    def test_empty_short_collision_and_protection(self):
        self.assertIn("no_editable_titles", self.cli("--scan-only", fail=True))
        self.put(
            "字效清单.json", [{"id": "1", "start": 0, "frames": 30, "lines": ["过短"]}]
        )
        self.assertIn("时长不足", self.cli("--scan-only", fail=True))
        first = {"id": "1", "start": 0, "frames": 90, "lines": ["标题"]}
        self.put(
            "字效清单.json",
            [first, dict(first, id="2", start=50, lines=["另一个标题"])],
        )
        self.assertIn("重叠", self.cli("--scan-only", fail=True))
        self.put("字效清单.json", [first])
        self.put(
            "手写装配.json",
            {
                "views": {
                    "horizontal": {
                        "box": [0, 0, 480, 260],
                        "protected": [[400, 100, 300, 160]],
                    }
                }
            },
        )
        self.assertIn("遮住", self.cli(self.root / "result", fail=True))

    def test_read_only_legacy_literals(self):
        self.put("分镜.json", [{"name": "实录", "range": [2, 4]}])
        (self.job / "装配.py").write_text(
            "raise AssertionError('must not run')\nDEFAULTS=[('上下','两区')]\nLESSONS={'实录':('看','这里')}\ndef lead_image(): pass\n"
        )
        plan = tp.scan(self.job)
        self.assertFalse(plan["pending"])
        self.assertEqual([p["start"] for p in plan["cards"]], [0, 60, 120])

    def test_real_batch_and_stale(self):
        self.put(
            "分镜.json",
            [
                {
                    "id": "q",
                    "range": [0, 3],
                    "pick": "hold",
                    "options": [{"type": "hold", "title": "怎么做？"}],
                },
                {"id": "a", "range": [3, 6], "headline": "看这里"},
            ],
        )
        source = self.job / "无标题底稿.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=white:s=640x360:r=30:d=6",
                "-f",
                "lavfi",
                "-i",
                "sine=f=400:r=48000:d=6",
                "-c:v",
                "libx264",
                "-c:a",
                "aac",
                source,
            ],
            check=True,
        )
        self.put(
            "手写装配.json",
            {
                "views": {
                    "horizontal": {"video": source.name, "box": [64, 56, 480, 240]}
                }
            },
        )
        target = self.root / "deliver"
        output = self.cli(target)
        self.assertEqual(
            (output["state"], output["keys"], output["count"]), ("checked", 7, 2)
        )
        self.assertTrue((target / "horizontal.mp4").is_file())
        self.assertEqual(output, self.cli("--verify", target))
        scanned = subprocess.run(
            [
                sys.executable,
                "-B",
                MODULE / "scripts/run.py",
                "handwriting-all",
                target / "horizontal.mp4",
                "--scan-only",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertEqual(json.loads(scanned.stdout)["state"], "verified_record")
        self.assertIn(
            "已合入",
            self.cli(
                self.root / "second",
                "--video",
                target / "horizontal.mp4",
                "--box",
                "64",
                "56",
                "480",
                "240",
                fail=True,
            ),
        )
        self.assertIn("已存在", self.cli(target, fail=True))
        report = tp.load(target / "结果.json")
        # Rewriting both file digests must not make a static title a dynamic one.
        original = target / "horizontal.mp4"
        altered = target / "static.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                original,
                "-vf",
                "select='eq(n,75)',loop=loop=179:size=1:start=0,setpts=N/30/TB",
                "-c:v",
                "libx264",
                "-c:a",
                "copy",
                altered,
            ],
            check=True,
        )
        altered.replace(original)
        import hashlib

        signature = hashlib.sha256(original.read_bytes()).hexdigest()
        report["files"][original.name] = signature
        report["videos"]["horizontal"]["sha256"] = signature
        (target / "结果.json").write_text(json.dumps(report))
        self.assertIn("逐字", self.cli("--verify", target, fail=True))
        scan = subprocess.run(
            [
                sys.executable,
                "-B",
                MODULE / "scripts/run.py",
                "handwriting-all",
                original,
                "--scan-only",
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertNotEqual(scan.returncode, 0)
        self.assertIn("逐字", scan.stderr)
        stem = target / report["layers"]["horizontal"][0]["keys"]
        stem.write_bytes(b"invalid")
        self.assertIn("输出已变化", self.cli("--verify", target, fail=True))
        self.put("分镜.json", [{"id": "q", "range": [0, 3], "title": "修改了"}])
        self.assertIn("已变动", self.cli("--verify", target, fail=True))
