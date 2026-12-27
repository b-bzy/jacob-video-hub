"""Isolated tests of advisory quality, project lock, recovery and partner handoff."""
from pathlib import Path
from types import SimpleNamespace
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import delivery_handoff
from project_history import checkpoint, restore
from quality_route import regions, route
from resume import P0, P0_EXTENDED, choose, selection
from test_workflow import Fixture
from workflow_dependencies import fingerprint
from workflow_project import load, save
from workflow_state import Workflow


class ContentWindow(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "vertical").mkdir()
        self.flow = SimpleNamespace(root=self.root, project={"canvases": ["vertical"]})
        self.state = dict(goal="review", profile="master", source={"status": "verified"},
                          stages={"roughcut": {"status": "passed"}, "layout:vertical": {"status": "passed"}})

    def advise(self, slot, presenter=None, observed=None):
        layout = self.root / "vertical/版式.json"
        scene = dict(id="scene", start_frame=0, end_frame=20, presenter=presenter, content=slot)
        save(layout, {"vertical": {"scenes": [scene]}})
        before = layout.read_bytes()
        observations = None
        if observed:
            observations = self.root / "观察.json"
            save(observations, dict(schema=1, items=[observed]))
        result = route(self.flow, self.state, observations)
        self.assertFalse(result["rendered"] or result["approval"])
        self.assertEqual(before, layout.read_bytes())
        return {item["kind"]: item for item in result["items"]}

    def test_screen_and_editable(self):
        slot = dict(w=800, h=1000)
        self.assertEqual(self.advise(slot)["unknown"]["action"], "inspect")
        self.assertEqual(self.advise(dict(slot, kind="screen"))["screen"]["action"], "inspect")
        for kind in ("title", "text", "line_art", "progress"):
            self.assertEqual(self.advise(dict(slot, type=kind))["editable"]["action"], "native")
        image = dict(slot, source=[300, 400], kind="screenshot")
        self.assertIn("advice", self.advise(image)["evidence"])

    def test_presenter_and_content_have_independent_crops(self):
        slot = dict(w=900, h=900, crop_src=dict(x=10, y=10, w=640, h=640),
                    source=[1920, 1080], kind="recording")
        result = self.advise(slot, dict(w=200, h=320, source=[360, 480]))
        self.assertEqual(result["screen"]["action"], "plan")
        self.assertEqual(result["screen"]["source"], [640, 640])
        self.assertEqual(result["presenter"]["action"], "keep")
        with self.assertRaisesRegex(ValueError, "裁区"):
            list(regions("vertical", dict(aroll=dict(slot, crop_src=[0, 0, -2, 40]))))

    def test_crop_bounds_and_unverified_size(self):
        image = dict(kind="image", source=[100, 100], w=100, h=100)
        for crop in ([90, 90, 200, 200], [101, 0, 100, 100], [0, 99, 2, 2],
                     dict(x=90, y=90, w=200, h=200)):
            with self.subTest(crop=crop), self.assertRaisesRegex(ValueError, "裁区超出"):
                self.advise(dict(image, crop_src=crop))
        exact = dict(image, crop_src=[0, 0, 100, 100])
        self.assertEqual(self.advise(exact)["evidence"]["action"], "keep")
        self.assertEqual(self.advise(dict(image, crop_src=[20, 20, 80, 80]))["evidence"]["action"], "plan")
        self.assertEqual(self.advise(dict(exact, source=None))["evidence"]["action"], "inspect")

    def test_semantic_geometry_requires_evidence_for_content_type(self):
        layout = Path(__file__).resolve().parents[2] / "jacob-layout"
        data = subprocess.check_output([
            sys.executable, "-B", layout / "scripts/semantic_layout.py",
            layout / "examples/semantic/demo.json", "--canvas", "vertical", "--profile", "master"
        ])
        path = self.root / "vertical/版式.json"
        path.write_bytes(data)
        result = route(self.flow, self.state)
        unknown = [r for r in result["items"] if r["kind"] == "unknown"]
        self.assertEqual(len(unknown), sum(bool(s.get("content")) for s in load(path)["vertical"]["scenes"]))
        self.assertGreaterEqual(len(unknown), 3)
        self.assertTrue(all(r["action"] == "inspect" and "类型待核" in r["reason"] for r in unknown))
        shots = [dict(id=row["id"], pick=kind)
                 for row, kind in zip(unknown, ["line_art", "evidence", "hold"])]
        save(self.root / "分镜.json", shots)
        self.state["stages"]["storyboard"] = {"status": "passed"}
        rows = route(self.flow, self.state)["items"]
        kinds = {r["id"]: r["kind"] for r in rows if r["kind"] != "presenter"}
        self.assertEqual([kinds[s["id"]] for s in shots], ["editable", "evidence", "unknown"])
        self.assertEqual(path.read_bytes(), data)

    def test_manual_evidence_uses_layout_and_cannot_change_frame_range(self):
        note = dict(view="vertical", id="scene", observation="clear", kind="evidence")
        result = self.advise(dict(w=200, h=200), observed=note)
        self.assertEqual(list(result), ["evidence"])
        self.assertEqual(result["evidence"]["action"], "keep")
        self.assertEqual(result["evidence"]["target"], [200, 200])
        with self.assertRaisesRegex(ValueError, "不符"):
            self.advise(dict(w=200, h=200), observed=dict(note, frames=[20, 40]))


class LegacyAndPartners(unittest.TestCase):
    def test_old_projects_require_a_matching_engine(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            save(root / "project.json", {"schema": 1})
            for layouts, commit in [({}, P0), ({"vertical": {"strategy": "semantic"}}, P0_EXTENDED)]:
                save(root / "style.json", dict(layouts=layouts))
                _, lock, _ = selection(root)
                self.assertEqual(lock["commit"], commit)
                with self.assertRaisesRegex(ValueError, "兼容程序"):
                    choose(lock, root)
            self.assertFalse((root / "versions.lock").exists())
            save(root / "versions.lock", {})
            with self.assertRaisesRegex(ValueError, "冲突"):
                selection(root)

    def test_changed_and_missing_partner_block_handoff(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            entry = base / "jacob-cover/check.py"
            entry.parent.mkdir()
            entry.write_bytes(b"# fixture")
            from project_source import sha256

            spec = dict(entry=entry.name, commit="fixture",
                        files=("*.py",), content=fingerprint({entry.name: sha256(entry)}))
            with patch.object(delivery_handoff, "PACKAGES", {"cover": spec}):
                self.assertIn("cover", delivery_handoff.partners(base))
                entry.write_bytes(b"# replaced")
                with self.assertRaisesRegex(ValueError, "恢复"):
                    delivery_handoff.partners(base)
                entry.unlink()
                with self.assertRaisesRegex(ValueError, "恢复"):
                    delivery_handoff.partners(base)


class Restoring(Fixture):
    def test_same_source_relocates_replaced_source_rejected(self):
        self.finish("roughcut", "timeline")
        flow = Workflow(self.root)
        rid = checkpoint(flow, "合成素材恢复检查")["snapshot"]
        clone = self.raw.with_name("新位置.mp4")
        self.raw.rename(clone)
        invalid = self.root.parent / "异版.mp4"
        invalid.write_bytes(b"different")
        target = self.root.parent / "恢复"
        with self.assertRaisesRegex(ValueError, "不同"):
            restore(self.root, rid, target, source=invalid)
        self.assertFalse(target.exists())
        restore(self.root, rid, target, source=clone)
        restored = Workflow(target)
        self.assertEqual(restored.source(), clone.resolve())
        self.assertEqual(restored.status()["stages"]["timeline"]["status"], "passed")
        self.assertEqual(load(target / "versions.lock"), flow.pin)
        self.assertFalse((self.root / "source.local.json").exists())
        with self.assertRaisesRegex(ValueError, "全新目录"):
            restore(self.root, rid, target, source=clone)

    def test_withdrawal_survives_recovery(self):
        self.finish("roughcut", "timeline", "subtitle")
        flow = Workflow(self.root)
        rid = checkpoint(flow, "退回前的合成样本")["snapshot"]
        flow.change("timeline", "合成样本撤回时间轴", reset=True)
        target = self.root.parent / "复查"
        restore(self.root, rid, target)
        stages = Workflow(target).status()["stages"]
        self.assertEqual(stages["roughcut"]["status"], "passed")
        self.assertNotEqual(stages["timeline"]["status"], "passed")
        self.assertNotEqual(stages["subtitle"]["status"], "passed")
