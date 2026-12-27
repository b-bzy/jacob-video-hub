"""Standalone proposal preserves the display layer without granting approval."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ProposalTitles(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)
        self.request = json.loads((ROOT / "examples/request.json").read_text())
        self.request.update(fps="30000/1001", frames=300)
        self.request["shot"].update(start=105, fps="30000/1001")
        self.card = {
            "lines": ["从左", "到右"],
            "start": 109,
            "frames": 72,
            "line_starts": [3, 17],
            "char_frames": [3, 8, 17, 22],
            "key_db": -8,
            "mark": "右",
            "underline": [30, 47],
            "style": "wave",
            "boxes": {
                "horizontal": [20, 30, 480, 260],
                "vertical": [40, 360, 340, 200],
            },
        }

    def call(self, *, fail=False):
        src = self.tmp / "in.json"
        src.write_text(json.dumps(self.request))
        dest = self.tmp / ("test-" + str(len(list(self.tmp.iterdir()))))
        result = subprocess.run(
            [sys.executable, "-B", ROOT / "scripts/run.py", "run", src, dest],
            capture_output=True,
            text=True,
            cwd=self.tmp,
            check=False,
        )
        self.assertEqual(result.returncode, 2 if fail else 0, result.stderr)
        if fail:
            self.assertFalse((dest / "result.json").exists())
            return
        data = json.loads((dest / "result.json").read_text())
        self.assertEqual(
            (data["status"], data["fps"], data["frames"]),
            ("needs_review", "30000/1001", 300),
        )
        self.assertFalse(json.loads((dest / "record.json").read_text())["approval"])
        return data

    def test_plain_title_retains_original_clock(self):
        self.request["shot"].update(title="从左到右", title_frames=60)
        result = self.call()
        for part in ("task", "row"):
            self.assertEqual(
                (result[part]["title"], result[part]["title_frames"]), ("从左到右", 60)
            )
            self.assertNotIn("text_card", result[part])

    def test_card_at_both_supported_locations(self):
        for level in [self.request, self.request["shot"]]:
            with self.subTest(top=level is self.request):
                level["text_card"] = self.card
                result = self.call()
                for part in ("task", "row"):
                    self.assertEqual(result[part]["text_card"], self.card)
                del level["text_card"]

    def test_default_window_and_empty_legacy_title(self):
        self.request["shot"].update(
            title="", title_frames=0, text_card={"lines": ["甲"]}
        )
        result = self.call()
        self.assertEqual(
            result["row"]["text_card"], {"lines": ["甲"], "start": 105, "frames": 90}
        )
        del self.request["shot"]["text_card"]
        row = self.call()["row"]
        self.assertNotIn("title", row)
        self.assertNotIn("text_card", row)

    def test_reject_invalid_card_or_conflicting_clocks(self):
        for override in (
            {"start": 5},
            {"frames": 87},
            {"lines": [""]},
            {"line_starts": [7, 3]},
            {"box": [1, 2, 301, 240]},
            {"mark": "错字"},
            {"typo": 18},
        ):
            with self.subTest(override=override):
                self.request["shot"]["text_card"] = self.card | override
                self.call(fail=True)
        self.request["shot"]["text_card"] = self.card
        self.request["text_card"] = self.card | {"frames": 80}
        self.call(fail=True)
        del self.request["text_card"]
        self.request["shot"].update(title="不相符", title_frames=60)
        self.call(fail=True)
        del self.request["shot"]["text_card"]
        self.request["shot"]["title_frames"] = 91
        self.call(fail=True)
