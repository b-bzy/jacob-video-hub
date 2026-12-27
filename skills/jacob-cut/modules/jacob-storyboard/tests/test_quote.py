"""A valid set of anchors cannot hide a changed non-anchor word."""

import json
import sys
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Quotes(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        self.x = json.loads((ROOT / "examples/edge/input/control.json").read_text())

    def run_case(self, x, ok=True):
        q = self.d / "input.json"
        q.write_text(json.dumps(x, ensure_ascii=False))
        out = self.d / str(len(list(self.d.iterdir())))
        r = subprocess.run(
            [sys.executable, ROOT / "scripts/run.py", "run", q, out],
            text=True,
            capture_output=True,
            cwd=self.d,
        )
        self.assertEqual(r.returncode, 0 if ok else 2, r.stderr + str(x))
        self.assertNotIn("Traceback", r.stderr)
        self.assertFalse(json.loads((out / "record.json").read_text())["approval"])
        return json.loads((out / "result.json").read_text()) if ok else r.stderr

    def test_quote_includes_words_between_identical_anchors(self):
        proposal = self.run_case(self.x)
        self.assertEqual(proposal["task"]["quotation"]["word_range"], [0, 4])
        self.assertEqual(proposal["task"]["quotation"]["status"], "matched")
        self.assertEqual(proposal["task"]["word_indices"], [0, 2])
        self.assertIn(
            "先核参数", self.run_case(self.x | {"cue": "售前售前再交接"}, False)
        )
        self.assertIn("未覆盖", self.run_case(self.x | {"cue_range": [0, 3]}, False))
        self.assertEqual(
            self.run_case(self.x | {"cue": "售前先核参数。 售前再交接！"})["status"],
            "needs_review",
        )

    def test_facts_cannot_be_replaced_or_fused(self):
        for words, wrong in (
            ("可能在", "在"),
            ("和法务", "法务"),
            ("不能", "能"),
            ("四篇", "五篇"),
            ("1.2%", "12%"),
            ("-30 dB", "30 dB"),
            ("10%", "10"),
            ("三千多", "三千"),
        ):
            self.x["words"][1][2] = words
            err = self.run_case(self.x | {"cue": "售前" + wrong + "售前再交接"}, False)
            self.assertIn("0.220 秒", err)
        self.x["words"][1][2] = "1.2%"
        self.assertEqual(
            self.run_case(self.x | {"cue": "售前１．２％，售前再交接"})["status"],
            "needs_review",
        )

    def test_ambiguity_requires_range_in_repeated_voice(self):
        x = self.x
        x["words"] = [[i / 2, (i + 1) / 2, "售前"] for i in range(6)]
        x["word_indices"] = [2, 3]
        x["shot"].update(start=30, frames=30)
        x["shot"]["beats"][1].update(frame=15, spoken=15)
        x["cue"] = "售前售前售前"
        self.assertIn("cue_range", self.run_case(x, False))
        for span in ([1, 4], [2, 5]):
            q = self.run_case(x | {"cue_range": span})["task"]["quotation"]
            self.assertEqual(q["word_range"], span)
            self.assertEqual(q["shot_words"], [2, 4])

    def test_trivial_variations_do_not_count_as_second_idea(self):
        for value in ("待补", " ... ", self.x["shot"]["reason"] + " 。"):
            self.assertIn("备选", self.run_case(self.x | {"alternative": value}, False))
        self.assertIn(
            "动作",
            self.run_case(self.x | {"actions": ["圈出主角", "圈出 主角。"]}, False),
        )
        self.assertIn(
            "类型",
            self.run_case(
                self.x | {"shot": self.x["shot"] | {"relation": "cause"}}, False
            ),
        )
        y = json.loads((ROOT / "examples/request.json").read_text())
        self.assertEqual(
            self.run_case(y)["task"]["quotation"]["status"], "needs_word_timing"
        )

    def test_caption_offsets_are_explicit_and_tied_to_each_shot(self):
        csv = self.d / "shots.csv"
        csv.write_text(
            "镜号,起始秒,结束秒,问题,口播,镜头类型,选择依据\nS01,0,1,问题,可能 / 需要,保留原片,保留上文\nS02,1,2,问题,四篇,保留原片,给出数字\n"
        )
        srt = self.d / "shown.srt"
        text = "1\n00:00:00,033 --> 00:00:00,433\n可能\n\n2\n00:00:00,433 --> 00:00:01,033\n需要\n\n3\n00:00:01,033 --> 00:00:02,033\n四篇\n"
        srt.write_text(text)
        x = dict(
            mode="audit",
            schema=1,
            table=str(csv),
            fps="30",
            frames=60,
            srt=str(srt),
            cover_frames=1,
        )
        shots = self.run_case(x)["shots"]
        self.assertEqual(shots[0]["captions"]["last"], 2)
        self.assertIn("cover_frames", self.run_case(x | {"cover_frames": 0}, False))
        for case, term in (
            (text.replace("四篇", "五篇"), "S02"),
            (text.replace("00:00:01,033", "00:00:01,100"), "S01"),
            (text.replace("00:00:01,033 -->", "00:00:00,940 -->"), "重叠"),
            (text.split("\n\n3")[0], "缺失"),
        ):
            srt.write_text(case)
            self.assertIn(term, self.run_case(x, False))
