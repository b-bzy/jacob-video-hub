"""Export-only checks. Do not reject an editor's multi-track source."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Delivery(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        subprocess.run(
            [sys.executable, ROOT / "examples/make_sample.py"],
            cwd=self.root,
            check=True,
        )
        self.args = json.loads((ROOT / "examples/request.json").read_text())

    def rejected(self, *opts):
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-i",
                "sample.mp4",
                *opts,
                "fault.mp4",
            ],
            cwd=self.root,
            check=True,
        )
        (self.root / "input.json").write_text(
            json.dumps(self.args | {"media": "fault.mp4"})
        )
        p = subprocess.run(
            [sys.executable, ROOT / "scripts/run.py", "run", "input.json", "report"],
            cwd=self.root,
            text=True,
            capture_output=True,
        )
        self.assertEqual(p.returncode, 2, p.stderr)
        r = json.loads((self.root / "report/result.json").read_text())
        self.assertEqual(r["status"], "blocked")
        return [item for item in r["issues"] if item["severity"] == "blocker"]

    def test_extra_audio(self):
        why = self.rejected("-map", "0:v", "-map", "0:a", "-map", "0:a", "-c", "copy")
        self.assertEqual(why[0]["owner"], "compose")
        self.assertIn("额外轨", why[0]["retest"])

    def test_inherited_chapter(self):
        (self.root / "metadata.txt").write_text(
            ";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=900\ntitle=stale\n"
        )
        why = self.rejected(
            "-i",
            "metadata.txt",
            "-map",
            "0:v",
            "-map",
            "0:a",
            "-map_chapters",
            "1",
            "-c",
            "copy",
        )
        self.assertIn("1 章", why[0]["evidence"])

    def test_bad_pts_can_hide_behind_correct_average(self):
        why = self.rejected(
            "-vf",
            "settb=1/30000,setpts='PTS+if(eq(N,17),400,0)'",
            "-enc_time_base",
            "1/30000",
            "-fps_mode",
            "vfr",
            "-c:v",
            "libx264",
            "-c:a",
            "copy",
        )
        self.assertEqual([item["at_frame"] for item in why], [17])
        self.assertIn("时间戳", why[0]["evidence"])
        self.assertEqual(why[0]["owner"], "compose")
