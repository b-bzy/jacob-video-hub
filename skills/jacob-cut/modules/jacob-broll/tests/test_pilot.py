import os
import json
import sys
import tempfile
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from contract import load, save, select, validate
from run import run, history, compare, owning_commit
from render import Shot


def sample(name):
    return load(ROOT / "examples" / name / "input/shot.json")


FONT = Path(os.environ.get("JACOB_FONT", "/System/Library/Fonts/Hiragino Sans GB.ttc"))


class Contracts(unittest.TestCase):
    def test_untracked_copy_does_not_report_parent_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            git = ["git", "-C", root]
            subprocess.run([*git, "init", "-q"], check=True)
            subprocess.run(
                [
                    *git,
                    "-c",
                    "user.name=Fixture",
                    "-c",
                    "user.email=test@example.invalid",
                    "commit",
                    "-q",
                    "--allow-empty",
                    "-m",
                    "unrelated",
                ],
                check=True,
            )
            copy = root / "standalone"
            (copy / "scripts").mkdir(parents=True)
            (copy / "manifest.json").write_text("{}")
            (copy / "scripts/run.py").write_text("# example")
            self.assertIsNone(owning_commit(copy))
            subprocess.run([*git, "add", "standalone"], check=True)
            subprocess.run(
                [
                    *git,
                    "-c",
                    "user.name=Fixture",
                    "-c",
                    "user.email=test@example.invalid",
                    "commit",
                    "-q",
                    "-m",
                    "install",
                ],
                check=True,
            )
            self.assertEqual(
                owning_commit(copy),
                subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip(),
            )
            (copy / "scripts/run.py").write_text("# changed")
            self.assertIsNone(owning_commit(copy))

    def test_examples(self):
        for case in ("roles", "posts", "timing"):
            x = sample(case)
            validate(x)
            self.assertEqual(len(select(x)), int(case != "timing"))
        self.assertEqual(select(sample("roles") | {"scene": "unknown"}), [])

    def test_explain_absent_and_partial_match(self):
        from contract import choices

        for config in (
            sample("roles") | {"ratio": "3:4"},
            sample("roles") | {"scene": "unmatched"},
        ):
            note = choices(config)
            self.assertIs(note["approval"], False)
            self.assertEqual(note["selected"], select(config))
            self.assertCountEqual(
                [x["id"] for x in note["selected"] + note["excluded"]],
                [x["id"] for x in load(ROOT / "examples/index.json")],
            )
            self.assertIn("reveal", [x["id"] for x in note["excluded"]])
            self.assertTrue(all(x["reason"] for x in note["excluded"]))
        self.assertIn(
            "ratio",
            choices(sample("roles") | {"ratio": "3:4"})["selected"][0]["different"],
        )
        self.assertEqual(note["selected"], [])

    def test_boundaries(self):
        for case in ("early", "overlap"):
            cfg = load(ROOT / "examples" / case / "case.json")
            x = sample(cfg["base"])
            x["strokes"][0]["span"][0] = cfg["first"]
            x["beats"][0]["frame"] = cfg["first"]
            if case == "early":
                validate(x)
            else:
                with self.assertRaisesRegex(ValueError, "标题"):
                    validate(x)

    def test_silent_title_and_first_pen(self):
        x = sample("timing") | dict(title="", title_frames=0)
        x["strokes"][0]["span"] = [0, 20]
        x["beats"][0].update(spoken=0, frame=0)
        validate(x)
        shot = Shot(x, FONT)
        self.assertIsNone(shot.title)
        self.assertIsNotNone(shot.frame(0).getbbox())
        audio = shot.sounds()
        self.assertFalse(any(audio["keys.wav"]))
        self.assertTrue(any(audio["paper.wav"]))
        self.assertEqual(len(audio["keys.wav"]), len(audio["paper.wav"]))
        for diff in (dict(title="标题"), dict(title_frames=8)):
            with self.assertRaises(ValueError):
                validate(x | diff)

    def test_spoken_outside(self):
        x = sample("timing")
        x["frames"] = 56
        x["strokes"][0]["span"] = [51, 56]
        x["beats"][0]["spoken"] = 56
        with self.assertRaisesRegex(ValueError, "触发"):
            validate(x)

    def test_invalid(self):
        for change in (
            {"fps": "2"},
            {"schema": 2},
            {"start": -1},
            {"beats": []},
            {"extra": "x"},
            {"frames": 45},
        ):
            with self.assertRaises(ValueError):
                validate(sample("timing") | change)


class Media(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Path(self.tmp.name)
        self.x = sample("timing")
        self.rid = run(self.store, self.x, FONT)
        self.d = self.store / "runs" / self.rid

    def cli(self, *args):
        return json.loads(
            subprocess.check_output(
                [
                    sys.executable,
                    ROOT / "scripts/run.py",
                    args[0],
                    self.store,
                    *args[1:],
                ]
            )
        )

    def test_replay_and_rollback(self):
        a = self.rid
        self.cli("activate", a)
        result = self.cli("replay", a)
        self.assertFalse(result["diff"]["files"])
        self.assertFalse(result["diff"]["events"])
        self.assertFalse(result["diff"]["keyframes"])
        b = run(self.store, self.x | {"title": "时点示范"}, FONT)
        self.assertTrue(compare(self.store, a, b)["keyframes"])
        self.cli("activate", b)
        self.cli("activate", a)
        self.assertEqual(history(self.store, "current")["id"], a)
        with self.assertRaises(OSError):
            run(self.store, self.x, self.store / "missing")
        self.assertEqual(history(self.store, "current", False)["id"], a)

    def test_reuse_legacy_crop_when_upgrading_only_sound(self):
        p = self.d / "run.json"
        old = load(p)
        old.pop("framing")
        save(p, old)
        rid = run(
            self.store,
            self.x,
            FONT,
            parent=self.rid,
            reason="保留历史裁切",
            sound_only=True,
        )
        self.assertIsNone(history(self.store, rid)["framing"])

    def test_reuse_only_video(self):
        result = self.cli(
            "replay", self.rid, "--upgrade", "--sound-only", "--reason", "声音试验"
        )
        new = history(self.store, result["run"])
        self.assertEqual(new["reused_visual_from"], self.rid)
        self.assertEqual(new["framing"], "art-grid-v1")
        self.assertFalse(result["diff"]["events"])
        self.assertFalse(result["diff"]["keyframes"])
        self.assertNotIn("overlay.mov", result["diff"]["files"])
        self.assertNotIn("still.png", result["diff"]["files"])
        with self.assertRaisesRegex(ValueError, "不能换输入"):
            run(
                self.store,
                self.x | {"title": "时点示范"},
                FONT,
                parent=self.rid,
                reason="单改音频",
                sound_only=True,
            )

    def test_missing_click(self):
        p = self.d / "events.json"
        data = load(p)
        data["keys"].pop(0)
        save(p, data)
        with self.assertRaisesRegex(ValueError, "keys 事件"):
            Shot(self.x, FONT).verify(self.d)

    def test_wrong_pencil(self):
        data = load(self.d / "events.json")
        data["tips"][0]["xy"][0] += 3
        save(self.d / "events.json", data)
        with self.assertRaisesRegex(ValueError, "tips 事件"):
            Shot(self.x, FONT).verify(self.d)

    def test_changed_sound(self):
        p = self.d / "paper.wav"
        data = bytearray(p.read_bytes())
        data[-66] ^= 15
        p.write_bytes(data)
        with self.assertRaisesRegex(ValueError, "声音差异"):
            Shot(self.x, FONT).verify(self.d)

    def test_first_frame(self):
        events = load(self.d / "events.json")
        self.assertEqual(events["keys"], [5, 8, 11, 14])
        self.assertEqual(self.x["start"] + events["paper"][0][0], 351)
        self.assertEqual(len(events["tips"]), 19)
        with self.assertRaises(ValueError):
            history(self.store, "../" + self.rid)
