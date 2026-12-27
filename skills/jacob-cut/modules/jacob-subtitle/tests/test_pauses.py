"""Controller-free trials. Run with unittest discover -s tests."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


BASE = Path(__file__).resolve().parents[1] / "examples/pauses"


def load(path):
    return json.loads(path.read_text())


class Pauses(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.folder = Path(d.name)
        self.out = self.folder / "对照"
        self.query = self.folder / "字幕请求.json"
        self.sample = load(BASE / "input.json")

    def call(self, code=0, verify=False):
        if not verify:
            self.query.write_text(json.dumps(self.sample, ensure_ascii=False))
        p = subprocess.run(
            [sys.executable, BASE / "propose.py", self.query, self.out]
            + (["--verify"] if verify else []),
            cwd=self.folder,
            capture_output=True,
            text=True,
        )
        self.assertEqual(p.returncode, code, p.stderr)
        self.assertNotIn("Traceback", p.stderr)
        if not verify and code and not (self.out / "report.json").exists():
            self.assertTrue((self.out / "original/record.json").exists())
        return p

    def snapshot(self):
        return {
            str(p.relative_to(self.out)): p.read_bytes()
            for p in self.out.rglob("*")
            if p.is_file()
        }

    def test_frame_ranges_and_read_only_replay(self):
        self.call()
        baseline = self.snapshot()
        report = load(self.out / "report.json")
        self.assertIs(report["approval"], False)
        self.assertEqual(report["status"], "awaiting_review")
        self.assertEqual(
            [q["display"] for q in report["cues"]], [[0, 25], [29, 55], [59, 90]]
        )
        self.assertEqual([g["frames"] for g in report["gaps"]], [4, 4])
        self.assertEqual((report["original_max_ms"], report["max_ms"]), (100, 34))
        self.assertTrue(all(q["error_frames"] <= 2 for q in report["cues"]))
        proposal = load(self.out / "proposal.json")
        self.assertEqual(proposal["cues"][0]["protect"], ["可能"])
        self.assertEqual(proposal["terms"], ["售前"])
        self.call(verify=True)
        self.call(2)
        self.assertEqual(baseline, self.snapshot())

    def test_shared_boundary_gets_no_gap(self):
        self.sample["words"][1][0] = 0.8
        self.sample["cues"][0]["end"] = self.sample["cues"][1]["start"] = 0.8
        self.call()
        m = load(self.out / "report.json")
        self.assertEqual(m["gaps"], [{"before": 3, "frames": 4}])
        self.assertEqual(m["cues"][0]["display"][-1], m["cues"][1]["display"][0])

    def test_apply_glossary_once_to_imported_srt(self):
        self.sample.pop("cues")
        self.sample["srt"] = "原件.srt"
        self.sample["glossary"] = {"甲": "乙", "乙": "丙"}
        src = self.folder / "原件.srt"
        src.write_text(
            "1\n00:00:00,000 --> 00:00:00,900\n可能甲\n\n2\n00:00:00,900 --> 00:00:01,900\n售前\n\n3\n00:00:01,900 --> 00:00:03,000\n售前\n"
        )
        self.call()
        self.assertIn("可能乙", (self.out / "fitted/字幕.srt").read_text())
        self.assertNotIn("glossary", load(self.out / "proposal.json"))
        self.call(verify=True)
        src.write_text(src.read_text().replace("甲", "乙"))
        self.call(2, verify=True)

    def test_sentence_timing_or_missing_words_cannot_claim_accuracy(self):
        self.sample["timing"] = "sentence"
        self.call(2)
        self.assertFalse((self.out / "report.json").exists())
        self.out = self.folder / "无词界"
        self.sample = load(BASE / "input.json")
        for key in ("terms", "words"):
            del self.sample[key]
        del self.sample["cues"][0]["protect"]
        self.call(2)
        self.assertFalse((self.out / "proposal.json").exists())

    def test_protected_terms_and_qualifiers_precede_retiming(self):
        for i in range(3):
            self.sample = load(BASE / "input.json")
            self.out = self.folder / str(i)
            self.sample["cues"][i]["text"] = "省略"
            self.call(2)
            self.assertFalse((self.out / "proposal.json").exists())
            self.assertEqual(
                load(self.out / "original/result.json")["status"], "blocked"
            )

    def test_refuse_unsupported_frame_rate_and_flashes(self):
        self.sample["fps"] = "25"
        self.call(2)
        self.assertFalse((self.out / "report.json").exists())
        self.out = self.folder / "短闪"
        self.sample["fps"] = "30"
        self.sample["words"][0][1] = 0.4
        self.sample["cues"][0]["end"] = 0.45
        self.assertIn("18 帧", self.call(2).stderr)
        self.assertFalse((self.out / "report.json").exists())

    def test_actual_screen_frame_checked_separately(self):
        # 61 ms of trailing text can extend to a third displayed frame.
        import runpy

        with self.subTest("display"):
            path = sys.path[:]
            try:
                measure = runpy.run_path(str(BASE / "propose.py"))["measure"]
            finally:
                sys.path[:] = path
            made = [{"start": 0.0, "end": 1.067, "text": "售前"}]
            with self.assertRaisesRegex(ValueError, "显示偏差"):
                measure(made, made, [(0, 1.006)], [(0, 1)], 90)
            made[0]["end"] = 1.066
            measured, _ = measure(made, made, [(0, 1.006)], [(0, 1)], 90)
            self.assertEqual(measured[0]["display"], [0, 32])

    def test_modified_report_output_or_input_fails_replay(self):
        self.call()
        for path in (
            self.out / "report.json",
            self.out / "fitted/字幕.srt",
            self.out / "original/record.json",
            self.out / "proposal.json",
            self.query,
        ):
            with self.subTest(name=path):
                old = path.read_bytes()
                if path.name in ("report.json", "record.json"):
                    path.write_text(json.dumps(load(path) | {"approval": True}))
                else:
                    path.write_bytes(old + b" ")
                altered = self.snapshot()
                self.call(2, verify=True)
                self.assertEqual(altered, self.snapshot())
                path.write_bytes(old)
        self.call(verify=True)
