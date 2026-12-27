"""Use generated test patterns only. All feedback here is synthetic."""

from copy import deepcopy
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest

EX = Path(__file__).resolve().parents[1] / "examples"
SCRIPT = EX / "listening/collect.py"


class Listening(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        t = tempfile.TemporaryDirectory()
        cls.addClassCleanup(t.cleanup)
        cls.root = Path(t.name)
        cls.folder = cls.root / "pairs" / "校准"
        cls.folder.mkdir(parents=True)
        subprocess.run(
            [sys.executable, EX / "make_sample.py"], cwd=cls.root, check=True
        )
        for letter, n in [("A", 45), ("B", 90)]:
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-nostdin",
                    "-i",
                    cls.root / "sample.mp4",
                    "-frames:v",
                    str(n),
                    "-c:v",
                    "libx264",
                    "-c:a",
                    "copy",
                    cls.folder / (letter + ".mp4"),
                ],
                check=True,
            )
        cls.benchmark = cls.root / "trial.json"
        cls.trials = dict(
            approval=False,
            cases=[
                dict(
                    case=name,
                    approval=False,
                    runs=[
                        dict(variant=v, id=f"{v}-{i}", seconds=i + 0.2)
                        for v in ("pilot", "v8")
                        for i in range(3)
                    ],
                )
                for name in ("first", "second")
            ],
        )
        cls.benchmark.write_text(json.dumps(cls.trials))
        old = sys.path[:]
        try:
            cls.ns = runpy.run_path(str(SCRIPT))
        finally:
            sys.path[:] = old
        cls.blank = cls.ns["prepare"](cls.folder.parent, cls.benchmark)

    def setUp(self):
        self.form = deepcopy(self.blank)
        self.opinion = self.form["盲听"]["校准"]
        self.rows = self.form["逐次记录"]

    def verify(self):
        return self.ns["check"](self.blank, self.form)

    def test_defaults_unknown_not_zero(self):
        result = self.verify()
        self.assertEqual(result["待听审"], ["校准"])
        self.assertFalse(result["人工与费用齐全"])
        self.assertEqual(len(result["批次"]), 4)
        for part in result["批次"]:
            self.assertEqual(part["统计"]["机器秒"]["中位数"], 1.2)
            self.assertIsNone(part["统计"]["人工操作分钟"]["中位数"])
            self.assertEqual(part["统计"]["人工修改轮次"]["已记录"], 0)

    def test_one_side_longer_can_tag_extra_frame(self):
        self.opinion.update(
            复核人="合成测试",
            倾向="A",
            严重度="事实错误",
            原因="测试某版数字错误",
            问题帧=[{"版本": "B", "帧": 89}],
        )
        ans = self.verify()
        self.assertTrue(ans["意见"]["校准"]["需复核事实"])
        self.assertFalse(any(ans[k] for k in ("approval", "registered", "golden")))
        for side, n in [("A", 45), ("B", 90), ("A", True), ("B", -1), ("A", 2.4)]:
            self.opinion["问题帧"] = [{"版本": side, "帧": n}]
            with self.assertRaises(ValueError):
                self.verify()

    def test_each_problem_requires_side_and_frame(self):
        self.opinion.update(
            复核人="合成测试",
            倾向="两版都要改",
            严重度="建议改进",
            原因="重复提醒",
            问题帧=[],
        )
        for side in ("A", "B"):
            with self.assertRaises(ValueError):
                self.verify()
            self.opinion["问题帧"].append({"版本": side, "帧": 0})
        self.assertFalse(self.verify()["待听审"])
        self.opinion["原因"] = "  "
        with self.assertRaises(ValueError):
            self.verify()

    def test_no_approval_or_unreported_edits(self):
        for key, value in [
            ("approval", True),
            ("golden", True),
            ("试验", "unknown"),
            ("schema", True),
        ]:
            self.form = deepcopy(self.blank)
            self.form[key] = value
            with self.assertRaises(ValueError):
                self.verify()
        self.form = deepcopy(self.blank)
        self.form["盲听"]["校准"]["文件"]["A"]["sha256"] = "invalid"
        with self.assertRaises(ValueError):
            self.verify()

    def test_first_measurement_does_not_autofill_others(self):
        for i, row in enumerate(self.rows):
            row.update(
                人工操作分钟=i + 1,
                人工修改轮次=0,
                新增付费元=0,
                操作记录="计时模拟",
                修改记录="模拟修改",
                费用记录="模拟费用",
            )
            if i == 0:
                stats = self.verify()["批次"][0]["统计"]
                self.assertEqual(stats["人工操作分钟"], {"已记录": 1, "中位数": None})
        result = self.verify()
        self.assertTrue(result["人工与费用齐全"])
        self.assertEqual(result["批次"][0]["统计"]["人工操作分钟"]["中位数"], 2)
        self.assertEqual(result["批次"][0]["统计"]["人工修改轮次"]["中位数"], 0)
        self.assertFalse(result["approval"])

    def test_measured_no_charge_does_not_prove_zero_editing_time(self):
        q = self.rows[0]
        q.update(新增付费元=0, 费用记录="试验用费用依据")
        self.assertIsNone(self.verify()["批次"][0]["统计"]["人工操作分钟"]["中位数"])
        q["人工操作分钟"] = 0
        with self.assertRaisesRegex(ValueError, "操作记录"):
            self.verify()
        q["操作记录"] = "独立模拟计时"
        q["人工修改轮次"] = 0
        with self.assertRaisesRegex(ValueError, "修改记录"):
            self.verify()

    def test_machine_seconds_are_read_only_and_cost_needs_source(self):
        for fields in (
            {"机器秒": 0},
            {"新增付费元": 0},
            {"人工操作分钟": True, "操作记录": "模拟"},
            {"人工修改轮次": 2.5, "修改记录": "模拟"},
            {"人工操作分钟": -1, "操作记录": "模拟"},
            {"新增付费元": float("inf"), "费用记录": "模拟"},
            {"运行": "other"},
        ):
            self.rows[0] = self.blank["逐次记录"][0] | fields
            with self.assertRaises(ValueError):
                self.verify()
        self.rows.pop()
        with self.assertRaises(ValueError):
            self.verify()

    def test_input_changes_and_duplicate_run_rejected(self):
        bench = deepcopy(self.trials)
        duplicate = bench["cases"][0]["runs"]
        duplicate[0]["id"] = duplicate[1]["id"]
        path = self.root / "dup.json"
        path.write_text(json.dumps(bench))
        with self.assertRaises(ValueError):
            self.ns["prepare"](self.folder.parent, path)
        path.write_text(json.dumps(self.trials) + " ")
        revised = self.ns["prepare"](self.folder.parent, path)
        with self.assertRaises(ValueError):
            self.ns["check"](revised, self.form)

    def test_cli_replay_refuses_swapped_copies_and_overwrite(self):
        dest = self.root / "form.json"

        def cli(mode):
            return subprocess.run(
                [
                    sys.executable,
                    SCRIPT,
                    mode,
                    self.folder.parent,
                    self.benchmark,
                    dest,
                ],
                text=True,
                capture_output=True,
                cwd=self.root,
            )

        r = cli("prepare")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = dest.read_bytes()
        self.assertEqual(cli("prepare").returncode, 2)
        self.assertEqual(cli("check").stdout, r.stdout)
        a, b = self.folder / "A.mp4", self.folder / "B.mp4"
        saved = a.read_bytes()
        try:
            a.write_bytes(b.read_bytes())
            self.assertEqual(cli("check").returncode, 2)
            b.write_bytes(saved)
            self.assertEqual(cli("check").returncode, 2)
        finally:
            b.write_bytes(a.read_bytes())
            a.write_bytes(saved)
        self.assertEqual(dest.read_bytes(), data)
