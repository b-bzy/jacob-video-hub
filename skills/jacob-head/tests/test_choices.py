"""Regression, absence, corruption and handoff tests. No private previews."""

import importlib.util
from pathlib import Path
import sys
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import choices as app
import trial_io as io
import opening_audit as audit
import run


class OpeningChoices(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.home = Path(td.name)

    def test_reject_duplicate_and_nan(self):
        for data in ('{"a":1,"a":2}', '{"a":Infinity}'):
            p = self.home / "broken.json"
            p.write_text(data)
            with self.assertRaises(ValueError):
                io.read(p)

    def test_local_paths_and_moved_sources(self):
        a = self.home / "image.jpg"
        a.write_bytes(b"actual")
        for outside in [str(a.resolve()), "../image.jpg", ""]:
            self.assertRaises(ValueError, app.local, self.home, outside)
        (self.home / "other").mkdir()
        (self.home / "other" / "alias").symlink_to(a)
        self.assertRaises(ValueError, app.local, self.home / "other", "alias")

    def test_07_missing_assets_or_silent(self):
        cfg = dict(video="video.mp4", photo="hero.jpg",
                   covers=[f"cover{i}.png" for i in range(4)],
                   inserts=[dict(file=f"insert{i}.mp4", start=0) for i in range(4)],
                   text=dict(label="Demo",kicker="Sample",title="Test",caption="",credit=""))
        self.assertEqual(len(app.style_paths("07", cfg)), 10)
        for change in [
            dict(covers=cfg["covers"][:3]),
            dict(inserts=[]),
            dict(text=cfg["text"] | {"title": ""}),
            dict(full=True),
        ]:
            self.assertRaises(ValueError, app.style_paths, "07", cfg | change)
        with patch.object(
            app,
            "probe",
            return_value={"streams": [{"codec_type": "video", "duration": 12}]},
        ):
            with self.assertRaisesRegex(ValueError, "原声"):
                app.source(Path("A"), 9.9, True)
        with self.assertRaises(FileNotFoundError):
            app.bindings({"style": "07", "config": cfg}, self.home)

    def test_missing_or_tampered_local_media(self):
        path = self.home / "S"
        path.write_bytes(b"A")
        cfg = {
            "shots": ["S"] * 9,
            "hero": "S",
            "next": "S",
            "text": {
                "label": "A",
                "kicker": "B",
                "title": "C",
                "caption": "",
                "credit": "",
            },
        }
        req = dict(
            schema=1, case="x", reason="x", style="vlog-curtain", sfx=False, config=cfg
        )
        req["assets"] = app.bindings(req, self.home)
        io.schema("choice-input", req)
        path.write_bytes(b"B")
        self.assertRaisesRegex(ValueError, "改版", app.prepare, req, self.home)
        for v in [
            dict(schema=2),
            dict(style="all"),
            dict(delivery=True),
            dict(config=cfg | {"shots": ["S"] * 8}),
        ]:
            self.assertRaises(ValueError, io.schema, "choice-input", req | v)

    def test_voice_clock_short_long_shift_and_multitrack(self):
        v = dict(codec_type="video", duration="12")
        a = dict(codec_type="audio", duration="12")
        for invalid in [
            [v, a, a],
            [v, a | {"duration": "8"}],
            [v, a | {"start_time": ".025"}],
            [v | {"start_time": ".05"}, a],
        ]:
            with patch.object(app, "probe", return_value={"streams": invalid}):
                self.assertRaises(ValueError, app.source, Path("x"), 9.9, True)

    def test_wrong_voice_offset_and_quiet_part(self):
        import numpy as np

        source = np.random.default_rng(88).normal(0, 0.025, 48000)
        self.assertEqual(audit.sync(source, source)["lag_samples"], 0)
        self.assertRaisesRegex(
            ValueError, "偏移", audit.sync, source, np.roll(source, 1200)
        )
        self.assertRaisesRegex(ValueError, "未保留", audit.sync, source, source * 0)
        self.assertEqual(audit.sync(source * 0, source)["status"], "quiet-review")

    def test_black_and_return_checks(self):
        import numpy as np

        sample = np.zeros((367, 96, 54))
        tail = np.ones((158, 96, 54)) * 80
        with patch.object(audit, "grey", side_effect=[sample, tail]):
            self.assertRaisesRegex(
                ValueError, "209", audit.visuals, None, None, "07", 367
            )
        sample[36:56] = 40
        with patch.object(audit, "grey", return_value=sample):
            self.assertRaisesRegex(
                ValueError, "黑场", audit.visuals, None, None, "07", 367
            )

    def test_public_bundle_contains_no_private_gallery(self):
        self.assertEqual(io.read(ROOT / "examples/local.json"), {})
        self.assertEqual(app.gallery(self.home)["restored"], 0)

    def test_all_three_zoom_durations(self):
        for preset, n in [("lock140", 164), ("lock140-3s", 90), ("lock140-1.5s", 45)]:
            req = dict(
                source="local",
                source_sha256="f" * 64,
                scene="talking_head",
                schema=1,
                fps="30",
                body_frames=180,
                frames=n,
                preset=preset,
            )
            with (
                patch.object(Path, "resolve", return_value=Path("x")),
                patch.object(run, "digest", return_value="f" * 64),
                patch.object(run, "check_master"),
            ):
                run.prepare(req)
                self.assertRaisesRegex(
                    ValueError, "太短", run.prepare, req | {"frames": n - 1}
                )
            self.assertEqual(run.points(req)[-1], n - 1)

    def test_distinct_gallery_and_technical_cases(self):
        index = io.read(ROOT / "examples/index.json")
        self.assertFalse(any(r["kind"] == "Golden" for r in index))
        self.assertTrue(
            {"Edge", "Regression"}
            <= {r["kind"] for r in index}
        )
        for ref in index:
            if "guide" in ref:
                self.assertTrue((ROOT / "examples" / ref["guide"]).is_file())

    def test_failed_case_has_no_successful_record(self):
        dest = self.home / "failed"
        with self.assertRaises(ValueError):
            io.record(app, {"style": "07"}, dest, self.home)
        result = io.read(dest / "record.json")
        self.assertFalse(result["approval"])
        self.assertEqual(result["status"], "failed")
        self.assertRaises(FileExistsError, io.record, app, {}, dest, self.home)

    @unittest.skipUnless(importlib.util.find_spec("cv2"), "01–06 need OpenCV")
    def test_real_render_and_refuse_stale_or_incomplete_review(self):
        dest = self.home / "demo"
        cmd = [sys.executable, ROOT / "examples/choice/compare.py", dest, "--run"]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        rec, req, res, _ = io.verify(app, dest / "first")
        opinion = dict(
            schema=1,
            run_id=rec["id"],
            result_sha256=rec["outputs"]["result.json"],
            reviewer="test",
            observed="Test only",
            checks={k: True for k in app.CHECKS},
            checked_frames=res["check_frames"],
            decision="reviewed",
        )
        self.assertFalse(io.review(app, rec, res, opinion)["delivery"])
        for patch_data in [
            dict(decision="approved"),
            dict(run_id="other"),
            dict(checked_frames=[0]),
            dict(checks=opinion["checks"] | {"sound": False}),
        ]:
            self.assertRaises(
                ValueError, io.review, app, rec, res, opinion | patch_data
            )
        req["config"]["styles"]["05-text-first"]["lines"].pop()
        self.assertRaisesRegex(ValueError, "段数", app.prepare, req, dest)
        p = dest / "first" / "preview.mp4"
        p.write_bytes(b"wrong")
        self.assertRaisesRegex(ValueError, "交接物", io.verify, app, dest / "first")
