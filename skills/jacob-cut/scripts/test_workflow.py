"""Offline P0 checks. Synthetic fixtures live only in a temporary directory."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from review_inputs import task_version
from workflow_project import load, save
from workflow_state import Workflow


class Fixture(unittest.TestCase):
    def cli(self, *args, code=0):
        cmd = [sys.executable, Path(__file__).with_name("workflow.py"), self.root, *args]
        run = subprocess.run(cmd, text=True, capture_output=True, check=False)
        self.assertEqual(run.returncode, code, run.stdout + run.stderr)
        return run.stdout + run.stderr

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "测试工程"
        self.raw = Path(tmp.name) / "录屏.mp4"
        self.video(self.raw, "320x180")
        self.args = [
            "init",
            "--source",
            self.raw,
            "--fps",
            "30",
            "--visual-mode",
            "screen_plus",
            "--canvas",
            "horizontal",
            "--canvas",
            "vertical",
            "--profile",
            "preview",
        ]
        self.cli(*self.args)
        d = self.root
        shutil.copy(self.raw, d / "底片.mp4")
        save(
            d / "正文.json",
            {
                "fps": "30",
                "frames": 30,
                "chapters": [{"start": n / 3, "name": k} for n, k in enumerate("甲乙丙")],
                "edits": [
                    {
                        "source": self.raw.name,
                        "in": 0,
                        "out": 1,
                        "body_frames": [0, 30],
                        "speed": 1,
                        "reason": "test",
                    }
                ],
                "words": [[0, 0.2, "甲"], [0.4, 0.6, "乙"]],
            },
        )
        (d / "字幕.srt").write_text("1\n00:00:00,000 --> 00:00:00,500\n甲")
        subprocess.run(["ffmpeg", "-v", "error", "-i", self.raw, d / "人声.wav"], check=True)
        shutil.copy(d / "人声.wav", d / "混音.wav")
        spec = {
            "source": "fixture",
            "window": [0, 1],
            "edit_mode": "screen_plus",
            "edit_reason": "操作",
            "timeline": {"file": "正文.json", "sha256": Workflow(d).digest(d / "正文.json")},
            "require_new_visual": False,
            "segments": [{"id": "a", "span": [0, 1], "cue": "甲", "need": "context", "question": "演示什么"}],
        }
        save(d / "任务.json", spec)
        (d / "任务.lock").write_text(task_version(spec))
        save(
            d / "分镜.json",
            [
                {
                    "id": "a",
                    "pick": "hold",
                    "layout": "original",
                    "visible": "操作",
                    "reason": "已有完整画面",
                    "options": [{"type": "hold", "idea": "保留操作"}],
                }
            ],
        )

    def video(self, path, size, signal="anullsrc=d=1"):
        options = (
            f"ffmpeg -v error -f lavfi -i color=s={size}:r=30:d=1 "
            f"-f lavfi -i {signal} -c:v libx264 -preset ultrafast -c:a aac"
        )
        subprocess.run([*options.split(), path], check=True)

    def synthetic_decision(self, version):
        # Synthetic fixtures live only under the temporary test directory.
        from datetime import datetime, timezone
        from project_approval import target

        return {
            "request": target(self.root, version)["request"],
            "version": version, "decision": "approved", "scope": "project-storyboard",
            "reviewer": "synthetic reviewer", "time": datetime.now(timezone.utc).isoformat(),
            "authority": "user", "confirmation": "Approved for synthetic fixture only",
            "evidence": "temporary synthetic test, no real approval",
        }

    def finish(self, *names):
        for name in names:
            Workflow(self.root).change(name, "测试夹具 " + name)


class WorkflowTest(Fixture):
    def test_init_and_dependency(self):
        self.cli(*self.args, code=2)
        self.cli("complete", "audio", "--note", "提前提交", code=2)
        self.cli("complete", "roughcut", "--note", "待核", code=2)
        self.cli("check", "roughcut")
        self.assertEqual(json.loads(self.cli("status", "--json"))["next"], ["roughcut"])
        self.finish("roughcut", "timeline", "subtitle", "storyboard")
        self.assertEqual(Workflow(self.root).status()["stages"]["approval"]["status"], "awaiting_review")
        self.cli("complete", "broll", "--note", "跳过审批", code=2)
        self.cli("check", "approval", code=2)
        self.cli("invalidate", "timeline", "--note", "重校词表")
        rows = Workflow(self.root).status()["stages"]
        self.assertEqual(rows["roughcut"]["status"], "passed")
        self.assertEqual(rows["subtitle"]["status"], "stale")
        self.assertEqual(rows["storyboard"]["status"], "stale")
        self.assertTrue((self.root / "分镜.json").exists())

    def test_task_lock(self):
        path = self.root / "任务.lock"
        path.unlink()
        self.cli("lock-task", code=2)
        self.finish("roughcut", "timeline")
        self.assertIn("lock-task", self.cli("check", "storyboard", code=2))
        self.cli("lock-task")
        self.cli("lock-task", code=2)
        self.cli("check", "storyboard")
        self.assertFalse((self.root / "确认.json").exists())

    def test_scoped_goal(self):
        p = self.root / "project.json"
        save(p, load(p) | {"goal": "subtitle"})
        self.finish("roughcut", "timeline", "subtitle")
        state = Workflow(self.root).status()
        self.assertTrue(state["complete"])
        self.assertNotIn("broll", state["stages"])
        self.cli("check", "storyboard", code=2)
        (self.root / "字幕.srt").write_text("空")
        self.cli("check", "subtitle", code=2)
        self.assertEqual(Workflow(self.root).status()["next"], ["subtitle"])

    def test_detect_replacement(self):
        self.finish("roughcut", "timeline", "subtitle", "storyboard")
        path = self.root / "正文.json"
        clock = load(path)
        clock["words"][0][2] = "新词"
        save(path, clock)
        rows = Workflow(self.root).status()["stages"]
        self.assertEqual(rows["timeline"]["status"], "stale")
        self.assertEqual(rows["roughcut"]["status"], "passed")
        self.finish("timeline")
        self.cli("check", "storyboard", code=2)
        clock["edits"][0]["speed"] = 2
        save(path, clock)
        self.assertEqual(Workflow(self.root).status()["next"], ["roughcut"])
        self.cli("check", "roughcut", code=2)
