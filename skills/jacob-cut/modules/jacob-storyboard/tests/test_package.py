"""Run from a clean copy with the working directory outside the skill."""

from pathlib import Path
import subprocess
import sys
import hashlib
import json
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts/run.py"


def read(path):
    return json.loads(path.read_text())


class Package(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.base = Path(d.name)
        self.module = read(ROOT / "manifest.json")["name"]
        self.request = read(ROOT / "examples/request.json")
        sample = ROOT / "examples/make_sample.py"
        if sample.exists():
            subprocess.run([sys.executable, sample], cwd=self.base, check=True)

    def call(self, request, folder, code=0):
        src = self.base / "x.json"
        src.write_text(json.dumps(request, ensure_ascii=False))
        r = subprocess.run(
            [sys.executable, CLI, "run", src, folder],
            cwd=self.base,
            capture_output=True,
            text=True,
        )
        self.assertEqual(r.returncode, code, r.stderr)
        return r

    def test_first_run_and_review_boundary(self):
        self.call(self.request, "out")
        expected = read(ROOT / "examples/index.json")[0]["expected"]
        result = self.base / "out/result.json"
        record = read(self.base / "out/record.json")
        self.assertEqual(record["status"], expected)
        self.assertFalse(record["approval"])
        self.assertEqual(
            record["outputs"]["result.json"],
            hashlib.sha256(result.read_bytes()).hexdigest(),
        )
        self.call(self.request, "out", 2)
        self.assertEqual(record, read(self.base / "out/record.json"))
        self.assertFalse((self.base / "state.json").exists())
        review = {
            "schema": 1,
            "module": self.module,
            "run_id": record["id"],
            "result_sha256": record["outputs"]["result.json"],
            "reviewer": "test-only",
            "time": "2026-01-01T00:00:00Z",
            "scope": "synthetic",
            "decision": "pending",
            "evidence": ["fixture only"],
        }
        for decision, expected in [("pending", 0), ("approved", 2), ("revise", 2)]:
            review["decision"] = decision
            (self.base / "review.json").write_text(json.dumps(review))
            p = subprocess.run(
                [sys.executable, CLI, "check-review", "review.json"],
                cwd=self.base,
                capture_output=True,
            )
            self.assertEqual(p.returncode, expected, p.stderr)

    def test_contract(self):
        for i, bad in enumerate(
            [
                read(ROOT / "examples/invalid.json"),
                self.request | {"schema": True},
                self.request | {"fps": "30/0"},
                self.request | {"unlisted": 1},
            ]
        ):
            report = "bad-" + str(i)
            self.call(bad, report, 2)
            rec = read(self.base / report / "record.json")
            self.assertTrue(rec["error"])
            self.assertFalse((self.base / report / "result.json").exists())

    def test_invalid_case(self):
        q = self.request
        if self.module == "jacob-roughcut":
            q["cuts"][0]["out"] = 0.5
        elif self.module == "jacob-subtitle":
            q["cues"][0]["text"] = "只有二篇"
        elif self.module == "jacob-audio":
            q["track"] = 1
        elif self.module == "jacob-storyboard":
            q["actions"] = ["左", "左"]
        else:
            q["size"] = [640, 360]
        self.call(q, "reject", 2)
        rec = read(self.base / "reject/record.json")
        self.assertIn(rec["status"], ("blocked", "failed"))
        self.assertFalse(rec["approval"])
