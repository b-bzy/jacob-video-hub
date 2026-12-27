"""Technical cases. These tests never grant approval or claim mobile visibility."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from copy import deepcopy
import subprocess

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import run
import trial_io as io
from layout_preview import proof
import semantic_layout as sl


class SemanticDelivery(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.home = Path(work.name)
        self.path = self.home / "run"
        doc = io.read(ROOT / "examples/semantic/demo.json")
        self.req = run.project(
            doc,
            doc["scenes"],
            "vertical",
            "preview",
            sl.DEFAULTS["vertical"],
            [320, 180],
            case="test",
            reason="Test seven scenes",
        )

    def test_standalone_and_replay(self):
        io.record(run, self.req, self.path, self.home)
        record, request, out, plan = io.verify(run, self.path)
        self.assertEqual(request, self.req)
        self.assertEqual(out["phone_review"], "待真机复核")
        self.assertTrue(
            set([89, 90, 299, 300, 659, 660, 899]) <= set(out["check_frames"])
        )
        self.assertEqual(len(plan["track"]["scenes"]), 9)
        second = self.home / "second"
        subprocess.run(
            [sys.executable, ROOT / "scripts/run.py", "replay", self.path, second],
            check=True,
            capture_output=True,
        )
        self.assertEqual(record["id"], io.read(second / "record.json")["previous"])
        self.assertEqual(record["outputs"], io.read(second / "record.json")["outputs"])
        with self.assertRaises(FileExistsError):
            io.record(run, self.req, self.path, self.home)

    def test_mutated_placement_resigned(self):
        io.record(run, self.req, self.path, self.home)
        p = self.path / "版式.json"
        obj = io.read(p)
        obj["vertical"]["scenes"][1]["presenter"]["w"] += 1
        p.write_text(json.dumps(obj))
        rec = io.read(self.path / "record.json")
        rec["outputs"][p.name] = io.sha(p)
        (self.path / "record.json").write_text(json.dumps(rec))
        with self.assertRaisesRegex(ValueError, "重算"):
            io.verify(run, self.path)

    def test_invalid_clock_and_intent(self):
        for field, val in [
            ("mode", "free"),
            ("exit", " "),
            ("id", "01"),
            ("span", [91 / 30, 6]),
            ("span", [89 / 30, 6]),
            ("presenter_size", [10, False]),
        ]:
            with self.subTest(field=field, value=val), self.assertRaises(ValueError):
                req = deepcopy(self.req)
                req["scenes"][1][field] = val
                io.schema("input", req)
                run.prepare(req)
        for value in [True, -0.00001]:
            req = deepcopy(self.req)
            req["scenes"][0]["span"][0] = value
            with self.assertRaises(ValueError):
                io.schema("input", req)
        req = deepcopy(self.req)
        req["clock"]["chapters"][0]["start"] = 0.0001
        with self.assertRaisesRegex(ValueError, "零"):
            run.prepare(req)

    def test_unknown_fields_and_duplicate_keys(self):
        for req in [
            dict(self.req, schema=2),
            dict(self.req, approval=True),
            dict(self.req, scenes=[]),
        ]:
            with self.assertRaises(ValueError):
                io.schema("input", req)
        p = self.home / "duplicate.json"
        for data in ('{"schema":1,"schema":2}', '{"schema":NaN}'):
            p.write_text(data)
            with self.assertRaises(ValueError):
                io.read(p)

    def test_media_error_is_local(self):
        with patch.object(sl, "WALLS", self.home):
            self.assertRaises(FileNotFoundError, run.prepare, self.req)
            req = deepcopy(self.req)
            req["settings"]["background"] = "freeform-canvas"
            self.assertTrue(run.prepare(req)["track"])

    def test_missing_font_or_wrong_person(self):
        from PIL import Image

        track = run.prepare(self.req)["track"]
        with self.assertRaisesRegex(ValueError, "字体"):
            proof(track, 100, font=self.home / "missing.ttf")
        p = self.home / "square.png"
        Image.new("RGB", (24, 24)).save(p)
        with self.assertRaisesRegex(ValueError, "比例"):
            proof(track, 100, person=p)
        with self.assertRaisesRegex(ValueError, "文字过长"):
            proof(track, 100, caption="W" * 300)
        with self.assertRaisesRegex(ValueError, "单行"):
            proof(track, 100, caption="A\nB")

    def test_changed_package_or_false_review(self):
        rec = io.record(run, self.req, self.path, self.home)
        with patch.object(io, "package", return_value={}):
            with self.assertRaisesRegex(ValueError, "版本"):
                io.verify(run, self.path)
        out = io.read(self.path / "result.json")
        checked = dict(
            schema=1,
            run_id=rec["id"],
            result_sha256=rec["outputs"]["result.json"],
            observed="Only synthetic test",
            reviewer="unit-test",
            checks={k: True for k in run.CHECKS},
            checked_frames=out["check_frames"],
            decision="reviewed",
        )
        self.assertFalse(io.review(run, rec, out, checked)["approval"])
        for patch_data in [
            dict(run_id="another"),
            dict(decision="revise"),
            dict(decision="approved"),
            dict(checked_frames=[0]),
            dict(checks=checked["checks"] | {"captions": False}),
        ]:
            self.assertRaises(
                ValueError, io.review, run, rec, out, checked | patch_data
            )

    def test_existing_output_preserved_on_failure(self):
        with self.assertRaises(ValueError):
            io.record(run, dict(self.req, profile="bad"), self.path, self.home)
        meta = io.read(self.path / "record.json")
        self.assertEqual(meta["status"], "failed")
        self.assertIn("profile", meta["error"])
        with self.assertRaises(ValueError):
            io.verify(run, self.path)

    def test_views_can_be_selected_independently(self):
        first = run.prepare(self.req)["track"]
        other = deepcopy(self.req)
        other["settings"]["caption"] = "separate"
        second = run.prepare(other)["track"]
        self.assertNotEqual(
            first["scenes"][4]["subtitle"], second["scenes"][4]["subtitle"]
        )
        self.assertEqual(first["backgrounds"], second["backgrounds"])
        self.assertEqual(first, run.prepare(self.req)["track"])

    def test_projection_drops_irrelevant_clock_details(self):
        doc = io.read(ROOT / "examples/semantic/demo.json")
        doc["chapters"][0]["short_name"] = "X"
        doc.update(words=["private"], edits=["private"])
        req = run.project(
            doc,
            doc["scenes"],
            "vertical",
            "preview",
            sl.DEFAULTS["vertical"],
            [320, 180],
            case="test",
            reason="Test seven scenes",
        )
        self.assertEqual(req, self.req)
