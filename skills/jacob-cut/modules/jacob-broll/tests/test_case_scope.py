"""Synthetic records live only in a temporary directory. They never populate the real index."""

import sys
import hashlib
from pathlib import Path
import unittest
import tempfile
import shutil
from unittest.mock import patch

base = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(base / "scripts"))
import contract


class ReviewScope(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        shutil.copytree(base / "schemas", self.root / "schemas")
        self.folder = self.root / "examples/fixture"
        (self.folder / "input").mkdir(parents=True)
        self.fields = dict(
            scene="synthetic", relation="test", density="low", ratio="3:4"
        )
        src = self.folder / "input/shot.json"
        contract.save(src, self.fields)
        # Local bytes and metadata for a temporary, synthetic case only.
        self.media = self.folder / "expected/approved.mp4"
        self.media.parent.mkdir()
        self.media.write_bytes(b"SYNTHETIC TEST OBJECT")
        self.meta = dict(
            self.fields,
            kind="Golden",
            skill="jacob-broll",
            id="fixture",
            exclude="synthetic fixture",
            version="test-only",
            input=contract.digest(src),
            asset=contract.digest(self.media),
            approval="approved",
        )
        note = "SYNTHETIC FIXTURE 模拟选择，确认列为标准案例"
        self.review = dict(
            case="fixture",
            version="test-only",
            asset=contract.digest(self.media),
            reviewer="Jacob",
            decision="approved",
            permission="cross-project-style",
            scope="dummy test scope",
            input=self.meta["input"],
            applies_to=self.fields,
            basis="temporary synthetic question and reply",
            evidence=note,
            evidence_sha256=hashlib.sha256(note.encode()).hexdigest(),
            time="2001-01-01T00:00:00+00:00",
        )
        contract.save(self.folder / "case.json", self.meta)
        contract.save(self.root / "examples/index.json", [self.meta])
        sandbox = patch.dict(contract.os.environ, {"JACOB_BROLL_CASES": ""})
        sandbox.start()
        self.addCleanup(sandbox.stop)
        hook = patch.object(contract, "ROOT", self.root)
        hook.start()
        self.addCleanup(hook.stop)

    def save(self, **changes):
        contract.save(self.folder / "review.json", self.review | changes)

    def test_scope_and_bytes(self):
        self.save()
        self.assertEqual(len(contract.select(self.fields)), 1)
        self.assertEqual(contract.select(self.fields | dict(ratio="16:9")), [])
        self.assertEqual(contract.select(self.fields | dict(density="high")), [])
        contract.save(self.folder / "input/shot.json", self.fields | dict(other=True))
        with self.assertRaisesRegex(ValueError, "版本"):
            contract.select(self.fields)

    def test_rejected_evidence(self):
        for note in ("待确认", "拒绝", "先保留为参考，继续测试", "仅限本片", "pending"):
            self.save(
                evidence=note, evidence_sha256=hashlib.sha256(note.encode()).hexdigest()
            )
            with self.assertRaisesRegex(ValueError, "未确认"):
                contract.select(self.fields)
        for change in (
            dict(evidence="other"),
            dict(asset="wrong"),
            dict(permission="project-only"),
            dict(time="2001-01-01"),
            dict(applies_to=self.fields | dict(density="high")),
        ):
            self.save(**change)
            with self.assertRaises(ValueError):
                contract.select(self.fields)

    def test_scope_contradictions_and_nondecisions(self):
        for note in (
            "仅通过本期",
            "只限这期",
            "继续",
            "撤回",
            "不 同 意",
            "未同意",
            "暂时不用作标准",
            "我没有同意作为跨期标准",
            "先不确认是标准案例",
            "不能批准成为标准样例",
            "仅限本片",
            "只作为参考",
            "确认现在可以剪",
            "可以作为跨期标准吗？",
            "请确认这版能否作为标准案例",
            "可以先试试看，日后再确认是否作为标准案例",
            "如果确认了就作为跨期标准",
            "我没说要把它作为标准案例",
            "Do you approve as Golden",
            "Please confirm if this can be a Golden",
            "确认收到标准案例",
            "我还没有决定是否作为标准样片",
            "I do not approve as a Golden",
            "ok",
        ):
            with self.subTest(note=note), self.assertRaisesRegex(ValueError, "未确认"):
                self.save(
                    evidence=note,
                    evidence_sha256=hashlib.sha256(note.encode()).hexdigest(),
                )
                contract.select(self.fields)

    def test_short_answer_requires_specific_cross_project_question(self):
        note = "可以"
        for question, ok in (
            ("只批准这个项目吗", False),
            ("fixture 其他版本可以作为标准案例吗", False),
            ("fixture test-only.1 确认可用作跨期标准案例吗", False),
            ("fixture-x test-only 确认可用作跨期标准案例吗", False),
            ("fixture test-only 确认可用作跨期标准案例吗", True),
        ):
            self.save(
                question=question,
                evidence=note,
                evidence_sha256=hashlib.sha256(note.encode()).hexdigest(),
            )
            if ok:
                self.assertEqual(len(contract.select(self.fields)), 1)
            else:
                with self.assertRaisesRegex(ValueError, "未确认"):
                    contract.select(self.fields)

    def test_time_actual_asset_and_external_library(self):
        self.save(time="2100-01-01T00:00:00+00:00")
        with self.assertRaisesRegex(ValueError, "时间"):
            contract.select(self.fields)
        self.save()
        with patch.dict(contract.os.environ, {"JACOB_BROLL_CASES": str(self.root)}):
            with self.assertRaisesRegex(ValueError, "同版样片"):
                contract.select(self.fields)
            shutil.copyfile(self.media, self.root / self.meta["asset"])
            self.assertEqual(len(contract.select(self.fields)), 1)
        self.media.write_bytes(b"REPLACEMENT")
        with self.assertRaisesRegex(ValueError, "同版样片"):
            contract.select(self.fields)
        self.assertEqual(contract.select(self.fields | {"scene": "unrelated"}), [])

    def test_index_alone_cannot_promote(self):
        self.save()
        contract.save(
            self.folder / "case.json",
            self.meta | dict(kind="Reference", approval="pending"),
        )
        with self.assertRaisesRegex(ValueError, "冲突"):
            contract.select(self.fields)
