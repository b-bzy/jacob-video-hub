"""A speaker/drawing experiment does not change the standard layout."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from focus_trial import schedule, verify
from safe_trial import plan


class FocusStudy(unittest.TestCase):
    def test_static_control_and_return_in_both_resolutions(self):
        for view in ("douyin", "xiaohongshu"):
            for form in ("right", "stack"):
                for profile in ("preview", "master"):
                    base = plan(view, form, profile)
                    obj = schedule(view, form, profile, 376, 96, 325)
                    first, diagram, last = obj["parts"]
                    self.assertEqual(first["regions"], base["regions"])
                    self.assertEqual(last["regions"], base["regions"])
                    self.assertNotIn("camera", diagram["regions"])
                    self.assertEqual(
                        diagram["regions"]["caption"], base["regions"]["caption"]
                    )
                    self.assertEqual(
                        sum(i["span"][1] - i["span"][0] for i in obj["parts"]), 376
                    )
                    self.assertIs(obj["approval"], False)

    def test_overlap_camera_shift_and_authorization_rejected(self):
        for field in ("extra", "shift", "authority", "gap", "summary", "label"):
            obj = schedule("douyin", "right", "preview", 376, 96, 325)
            first, middle, last = obj["parts"]
            if field == "extra":
                middle["regions"]["camera"] = first["regions"]["camera"]
            if field == "shift":
                last["regions"]["camera"][0] += 1
            if field == "authority":
                obj["approval"] = True
            if field == "gap":
                middle["span"][0] += 1
            if field == "summary":
                middle["regions"]["summary"][2] -= 1
            if field == "label":
                middle["regions"]["caption"][1] -= 1
            with self.assertRaises(ValueError):
                verify(obj)

    def test_invalid_or_empty_time(self):
        for span in [
            (0, 99),
            (96, 96),
            (99, 98),
            (99, 380),
            (1, 376),
            (10.1, 21),
            (True, 24),
        ]:
            with self.assertRaises(ValueError):
                schedule("xiaohongshu", "stack", "preview", 376, *span)


if __name__ == "__main__":
    unittest.main()
