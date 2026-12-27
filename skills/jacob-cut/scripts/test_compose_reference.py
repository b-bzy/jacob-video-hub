"""Exercise the compose entry with a real decoded clean plate and an incorrect rail."""
import json
import shutil
import unittest
from unittest.mock import patch

import test_navigation as fixtures
import workflow_checks as checks


class ComposeReference(unittest.TestCase):
    def test_reference_is_forwarded_and_tracked(self):
        rig = fixtures.NavGate()
        self.addCleanup(rig.doCleanups)
        rig.setUp()
        view = "horizontal"
        settings = dict(style="none", visibility="always")
        style = dict(progress=settings, layouts={view: {"strategy": "semantic"}})
        path, bar, _ = rig.make(view, settings, view)
        folder = path.parent
        clean = rig.compose(path, bar, clean=True)
        movie = folder / "审看.mp4"
        rig.compose(path, bar).rename(movie)
        (rig.root / "任务.json").write_text("{}")
        (rig.root / "分镜.json").write_text("[]")
        (folder / "实际.json").write_text("[]")
        spec = folder / "无轨参照.json"
        record = {"file": clean.name, "sha256": fixtures.pd._sha(clean), "cover_offset": 0}
        def bind(**kw):
            spec.write_text(json.dumps({"navigation_reference": record | kw}))

        def inspect():
            # Only unrelated audio/timeline and opening checks are stubbed.
            with patch.object(checks, "media"), patch.object(checks, "check_timeline"), \
                    patch("opening_fit.compose_check", return_value=[]):
                return checks.inspect(rig.root, "compose:" + view, {"fps": "30", "profile": "preview"},
                                      style, fixtures.pd._sha)
        with self.assertRaisesRegex(ValueError, "待核"):
            inspect()
        bind(file="../empty.mp4")
        with self.assertRaisesRegex(ValueError, "待核"):
            inspect()
        bind(sha256="0"*64)
        with self.assertRaisesRegex(ValueError, "摘要"):
            inspect()
        bind(file=movie.name, sha256=fixtures.pd._sha(movie))
        with self.assertRaisesRegex(ValueError, "独立"):
            inspect()
        bind()
        self.assertEqual(set(inspect()), {f"{view}/{spec.name}", f"{view}/{clean.name}"})
        other, active, _ = rig.make(view, {"style":"line","visibility":"always"}, "line")
        shutil.copyfile(rig.compose(other, active), movie)
        with self.assertRaisesRegex(ValueError, "隐藏区"):
            inspect()
