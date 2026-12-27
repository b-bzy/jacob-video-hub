"""Prove that a repeated delivery of the same event cannot double the gain."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from importlib.util import spec_from_file_location, module_from_spec

ROOT = Path(__file__).resolve().parents[1]
spec = spec_from_file_location("jacob_audio", ROOT / "scripts/run.py")
audio = module_from_spec(spec)
spec.loader.exec_module(audio)


class Events(unittest.TestCase):
    def test_cloned_sound_and_same_start_rejected_but_repetition_allowed(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            subprocess.run(
                [sys.executable, ROOT / "examples/make_sample.py"], cwd=d, check=True
            )
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=970:sample_rate=48000:duration=0.08",
                    d / "tick.wav",
                ],
                check=True,
            )
            shutil.copyfile(d / "tick.wav", d / "renamed.wav")
            req = json.loads((ROOT / "examples/request.json").read_text())
            req.update(
                mode="mix",
                source=str(d / "sample.mp4"),
                events=[
                    dict(file=str(d / "tick.wav"), start=10, gain_db=-12),
                    dict(file=str(d / "renamed.wav"), start=10, gain_db=-19),
                ],
            )
            with self.assertRaisesRegex(ValueError, "第 10 帧重复"):
                audio.process(req, None)
            req["events"][1]["start"] = 25
            self.assertEqual(audio.process(req, None)["status"], "validated")
            req["events"][1]["start"] = 89
            with self.assertRaisesRegex(ValueError, "越界"):
                audio.process(req, None)
