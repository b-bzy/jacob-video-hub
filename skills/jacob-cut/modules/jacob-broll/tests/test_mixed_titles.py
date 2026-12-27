"""No project code is executed while merging timed layers and legacy captions."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

MODULE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MODULE / "scripts"))
import title_plan


class Mixed(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.temp = Path(tmp.name)
        self.job = self.temp / "装配"
        self.job.mkdir()
        self.json(
            self.job / "正文.json",
            {
                "fps": "30",
                "frames": 1380,
                "chapters": [{"name": "只用作导航", "start": 0}],
            },
        )
        self.rows = [
            {"name": "步骤", "range": [4 * i + 2, 4 * i + 4]} for i in range(11)
        ]
        self.json(self.job / "分镜.json", self.rows)
        self.sheet = self.temp / "字效清单.json"
        self.first = {
            "id": "T01",
            "lines": ["原理", "示例"],
            "start": 0,
            "frames": 60,
            "line_starts": [0, 9],
            "key_db": -12,
        }
        (self.job / "装配.py").write_text(
            "raise RuntimeError('NEVER EXECUTE')\nDEFAULTS=[('默认','标题')]\nLESSONS={'步骤':('演示','环节')}\ndef lead_image(): pass\n"
        )

    def json(self, path, val):
        path.write_text(json.dumps(val, ensure_ascii=False))

    def test_t01_only_recovers_remaining_22(self):
        baseline = title_plan.scan(self.job)
        self.assertEqual(len(baseline["cards"]), 23)
        self.json(self.sheet, [self.first])
        for path in [self.temp, self.job, self.sheet, self.job / "分镜.json"]:
            with self.subTest(path=path):
                result = title_plan.scan(path)
                self.assertEqual(result["pending"], [])
                cards = result["cards"]
                self.assertEqual(len(cards), 23)
                self.assertEqual(
                    [card["start"] for card in cards], list(range(0, 1380, 60))
                )
                self.assertEqual(cards[0], self.first | {"source": "字效清单.json"})
                self.assertEqual(
                    [card["lines"] for card in cards[1:]],
                    [card["lines"] for card in baseline["cards"][1:]],
                )

    def test_fully_covered_legacy_runs_and_crossing_shots(self):
        # Neither a shot boundary nor two adjacent legacy spans reset the new animation.
        self.json(
            self.sheet,
            [
                self.first | {"frames": 95},
                {"id": "T02", "start": 95, "frames": 85, "lines": ["跨镜标题"]},
            ],
        )
        result = title_plan.scan(self.job)
        self.assertEqual(result["pending"], [])
        self.assertEqual(
            [(c["start"], c["frames"]) for c in result["cards"][:3]],
            [(0, 95), (95, 85), (180, 60)],
        )
        self.json(self.sheet, [self.first, self.first | {"id": "T02", "start": 60}])
        result = title_plan.scan(self.job)
        self.assertEqual(result["pending"], [])
        self.assertEqual(result["cards"][0]["frames"], 120)
        self.assertEqual(len(result["cards"]), 22)

    def test_all_legacy_windows_require_confirmation_and_identify_each_shot(self):
        self.rows[0]["id"] = "S01"
        self.json(self.job / "分镜.json", self.rows)
        for rows in (
            [dict(self.first, frames=1380)],
            [
                dict(self.first, frames=695),
                {"id": "B", "start": 695, "frames": 685, "lines": ["第二部分"]},
            ],
        ):
            self.json(self.sheet, rows)
            for path in (self.temp, self.job, self.sheet, self.job / "分镜.json"):
                with self.subTest(rows=len(rows), path=path.name):
                    result = title_plan.scan(path)
                    self.assertEqual(len(result["pending"]), 1)
                    issue = result["pending"][0]
                    self.assertIn("replace_all", issue["reason"])
                    self.assertEqual(issue["count"], 23)
                    self.assertEqual(issue["affected"][1]["shot"], "S01")
                    self.assertEqual(
                        [(r["id"], r["span"]) for r in issue["affected"]],
                        [(f"legacy-{i}", [i, i + 60]) for i in range(0, 1380, 60)],
                    )
            self.json(self.sheet, {"replace_all": True, "titles": rows})
            for path in (self.job, self.sheet):
                result = title_plan.scan(path)
                self.assertFalse(result["pending"])
                self.assertEqual(len(result["cards"]), len(rows))
                replaced = [x for x in result["excluded"] if "span" in x]
                self.assertEqual(len(replaced), 23)

    def test_both_scan_commands_block_unconfirmed_whole_replacement(self):
        self.json(self.sheet, [dict(self.first, frames=1380)])
        commands = [[MODULE / "scripts/run.py", "handwriting-all", self.sheet]]
        workflow = MODULE.parents[1] / "scripts/workflow.py"
        if workflow.is_file():
            commands.append([workflow, self.job, "handwriting-all"])
        for args in commands:
            result = subprocess.run(
                [sys.executable, "-B", *args, "--scan-only"],
                cwd=self.temp,
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("needs_review", result.stderr)
            self.assertIn("replace_all", result.stderr)

    def test_confirmation_is_boolean_and_belongs_to_one_complete_sheet(self):
        full = dict(self.first, frames=1380)
        for flag in (False, 1, "true", None):
            with self.subTest(flag=flag):
                self.json(self.sheet, {"replace_all": flag, "titles": [full]})
                self.assertTrue(title_plan.scan(self.job)["pending"])
        self.json(self.sheet, [dict(full, replace_all=True)])
        self.assertTrue(title_plan.scan(self.job)["pending"])
        for cards in ([], [self.first]):
            with self.subTest(cards=cards):
                self.json(self.sheet, {"replace_all": True, "titles": cards})
                result = title_plan.scan(self.job)
                self.assertTrue(result["pending"])
                self.assertEqual(len(result["cards"]), 23)
        self.json(self.sheet, {"replace_all": True, "titles": [self.first]})
        self.assertEqual(title_plan.scan(self.job)["pending"][0]["uncovered"], [[60, 1380]])
        # A same-named file in the other directory must not inherit approval.
        rest = [dict(self.first, id="B", start=60, frames=1320)]
        other = self.job / self.sheet.name
        self.json(other, rest)
        self.assertTrue(title_plan.scan(other)["pending"])
        self.json(other, {"replace_all": True, "titles": rest})
        self.assertTrue(title_plan.scan(self.job)["pending"])

    def test_confirmation_does_not_cancel_conflicts_or_schedule_checks(self):
        full = dict(self.first, frames=1380)
        for payload in (
            {"titles": [full], "cards": []},
            {"titles": [dict(full, line_starts=[6, 3])]},
            {"titles": [full, dict(self.first, id="B", lines=["冲突", "标题"])]},
        ):
            with self.subTest(payload=payload):
                self.json(self.sheet, dict(payload, replace_all=True))
                self.assertTrue(title_plan.scan(self.job)["pending"])

    def test_disjoint_sheets_and_disabled_ranges_cannot_confirm_each_other(self):
        self.json(self.sheet, [dict(self.first, frames=720)])
        rest = dict(self.first, id="B", start=720, frames=660)
        for extra in (rest, dict(rest, text_card=False)):
            self.json(self.job / "titles.json", [extra])
            issues = title_plan.scan(self.job)["pending"]
            self.assertEqual(issues[0]["count"], 23)

    def test_complete_mirror_is_lossless_but_same_timing_with_changed_text_is_not(self):
        original = title_plan.scan(self.job)["cards"]
        copy = [
            dict(id=c["id"], start=c["start"], frames=c["frames"], lines=c["lines"])
            for c in original
        ]
        self.json(self.sheet, copy)
        mirrored = title_plan.scan(self.job)
        self.assertEqual(mirrored["pending"], [])
        self.assertEqual(len(mirrored["cards"]), 23)
        copy[-1]["lines"] = ["不同结论"]
        self.json(self.sheet, copy)
        self.assertTrue(title_plan.scan(self.job)["pending"])

    def test_named_or_custom_json_in_legacy_project_cannot_bypass_check(self):
        for path in (self.job / "titles.json", self.temp / "临时导出.json"):
            with self.subTest(path=path.name):
                self.json(path, [dict(self.first, frames=1380)])
                self.assertTrue(title_plan.scan(path)["pending"])
                path.unlink()

    def test_distinct_interval_before_legacy_titles_keeps_all_23(self):
        (self.job / "horizontal").mkdir()
        self.json(self.job / "horizontal/装配坐标.json", {"head": [0, 60]})
        self.json(
            self.job / "正文.json",
            {"fps": "30", "frames": 1440, "chapters": [{"name": "一", "start": 0}]},
        )
        for row in self.rows:
            row["range"] = [n + 2 for n in row["range"]]
        self.json(self.job / "分镜.json", self.rows)
        baseline = title_plan.scan(self.job)["cards"]
        self.assertEqual(len(baseline), 23)
        self.json(self.sheet, [self.first])
        result = title_plan.scan(self.job)
        self.assertFalse(result["pending"])
        self.assertEqual(len(result["cards"]), 24)
        self.assertEqual(
            [(x["start"], x["frames"], x["lines"]) for x in result["cards"][1:]],
            [(x["start"], x["frames"], x["lines"]) for x in baseline],
        )

    def test_partial_windows_and_conflicting_claims_block(self):
        self.json(self.sheet, [self.first | {"start": 15}])
        result = title_plan.scan(self.temp)
        self.assertEqual(
            [p["uncovered"] for p in result["pending"]], [[[0, 15]], [[75, 120]]]
        )
        self.json(
            self.sheet,
            [self.first, self.first | {"id": "T02", "lines": ["冲突", "原文"]}],
        )
        result = title_plan.scan(self.temp)
        self.assertTrue(any("重叠" in p["reason"] for p in result["pending"]))

    def test_skip_disabled_titles_and_ordinary_captions(self):
        self.rows[0]["text_card"] = False
        self.json(self.job / "分镜.json", self.rows)
        self.json(
            self.sheet,
            [{"role": "subtitle", "text": "普通对白", "start": 0, "frames": 60}],
        )
        plan = title_plan.scan(self.temp)
        self.assertEqual(plan["pending"], [])
        self.assertEqual(len(plan["cards"]), 22)
        self.assertEqual(plan["cards"][0]["lines"], ["默认", "标题"])
        self.assertNotIn(60, [t["start"] for t in plan["cards"]])

    def test_task_mirror_never_resurrects_old_or_muted_text(self):
        isolated = self.temp / "fresh"
        isolated.mkdir()
        task = {"id": "first", "span": [0, 3], "title": "只写一次", "title_frames": 65}
        self.json(isolated / "任务.json", {"segments": [task]})
        row = task | {"box": [46, 80, 620, 320]}
        self.json(isolated / "分镜.json", [row])
        result = title_plan.scan(isolated)
        self.assertFalse(result["pending"])
        self.assertEqual(len(result["cards"]), 1)
        self.assertEqual(result["cards"][0]["box"], row["box"])
        for option in (
            {"text_card": False},
            {"role": "subtitle"},
            {"handwriting": False},
        ):
            self.json(isolated / "分镜.json", [row | option])
            self.assertFalse(title_plan.scan(isolated)["cards"])
        self.json(isolated / "分镜.json", [row | {"title": "被篡改"}])
        self.assertTrue(title_plan.scan(isolated)["pending"])


@unittest.skipUnless(
    (MODULE.parent / "jacob-storyboard/scripts/run.py").is_file(),
    "requires paired Storyboard",
)
class Handoff(unittest.TestCase):
    def test_proposal_reaches_scanner_once(self):
        board = MODULE.parent / "jacob-storyboard"
        for layer in [
            {"title": "从左到右", "title_frames": 60},
            {
                "text_card": {
                    "lines": ["从左", "到右"],
                    "line_starts": [5, 18],
                    "header": "讲解",
                    "start": 12,
                    "frames": 69,
                    "mark": "到右",
                    "box": [24, 34, 500, 300],
                }
            },
        ]:
            with tempfile.TemporaryDirectory() as tmp, self.subTest(layer=layer):
                root = Path(tmp)
                source = json.loads((board / "examples/request.json").read_text())
                source["shot"].update(layer)
                req = root / "input.json"
                req.write_text(json.dumps(source))
                out = root / "proposal"
                subprocess.run(
                    [sys.executable, "-B", board / "scripts/run.py", "run", req, out],
                    cwd=tmp,
                    check=True,
                    capture_output=True,
                )
                result = json.loads((out / "result.json").read_text())
                (root / "正文.json").write_text(json.dumps({"fps": "30", "frames": 90}))
                (root / "任务.json").write_text(
                    json.dumps({"segments": [result["task"]]})
                )
                (root / "分镜.json").write_text(json.dumps([result["row"]]))
                for path in (out, out / "result.json", root, root / "分镜.json"):
                    plan = title_plan.scan(path)
                    self.assertEqual(plan["pending"], [])
                    self.assertEqual(len(plan["cards"]), 1)
                    card = plan["cards"][0]
                    self.assertEqual(card["id"], "S01")
                    if "text_card" in layer:
                        self.assertEqual(
                            {k: card[k] for k in layer["text_card"]}, layer["text_card"]
                        )
                    else:
                        self.assertEqual(
                            (card["start"], card["frames"], card["lines"]),
                            (0, 60, ["从左到右"]),
                        )
                    self.assertEqual(
                        len(title_plan.schedule(card, 30)["char_frames"]), 4
                    )
