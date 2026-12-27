from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import safe_trial as trial
import jacob_layout as stable


class Trial(unittest.TestCase):
    def test_player_projections(self):
        self.assertEqual(trial.safe_limits("douyin"), (43, 282, 929, 1242))
        self.assertEqual(trial.safe_limits("xiaohongshu"), (43, 108, 929, 1080))

    def test_all_presets(self):
        for platform in trial.PLATFORMS:
            for form in trial.FORMS:
                for profile in ("preview", "master"):
                    p = trial.plan(platform, form, profile)
                    camera = p["regions"]["camera"]
                    self.assertEqual(camera[2], camera[3])
                    self.assertEqual(
                        set(p["regions"]), set(trial.audit(p, platform, profile))
                    )
                    self.assertFalse(
                        any(
                            any(v.values())
                            for v in trial.audit(p, platform, profile).values()
                        )
                    )
                    self.assertFalse(p["approval"])

    def test_does_not_override_camera(self):
        before = stable.plan("douyin", "b")
        trial.plan("douyin", "stack")
        self.assertEqual(stable.plan("douyin", "b"), before)
        b = before["b"]
        self.assertEqual([b[k] for k in ("x", "y", "w", "h")], [605, 324, 432, 432])
        risks = trial.audit(
            {
                "canvas": [1080, 1920],
                "regions": {
                    "camera": [605, 324, 432, 432],
                    "nav": [43, 144, 886, 130],
                    "caption": [43, 1390, 886, 108],
                },
            },
            "douyin",
        )
        self.assertEqual(risks["camera"]["right"], 108)
        self.assertEqual(risks["nav"]["top"], 138)
        self.assertEqual(risks["caption"]["bottom"], 256)
        self.assertEqual(
            trial.outside([43, 1073, 886, 108], trial.safe_limits("xiaohongshu"))[
                "bottom"
            ],
            101,
        )

    def test_stretched_and_obscured(self):
        p = trial.plan("xiaohongshu", "right")
        p["regions"]["camera"][3] -= 12
        with self.assertRaisesRegex(ValueError, "比例"):
            trial.verify(p)
        p = trial.plan("douyin", "right")
        p["regions"]["caption"][1] += 130
        with self.assertRaisesRegex(ValueError, "范围"):
            trial.verify(p)
        p = trial.plan("douyin", "stack")
        p["regions"]["camera"][0] += 70
        with self.assertRaisesRegex(ValueError, "重叠"):
            trial.verify(p)
