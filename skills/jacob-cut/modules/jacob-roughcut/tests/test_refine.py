"""Tests are local calibration tones. They never grant production approval."""

import subprocess
import sys
import unittest
import wave
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import dialogue_review as dr
import refine
from module_io import load, write


class Rework(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.src = self.base / "tones.mov"
        self.voice = self.base / "calibration.wav"
        pcm = np.zeros(48000 * 4, dtype=float)
        for a, b, hz in [
            (0.1, 0.55, 425),
            (0.76, 0.96, 315),
            (1.2, 1.55, 1240),
            (1.85, 2.1, 560),
            (2.42, 2.68, 750),
            (2.97, 3.79, 890),
        ]:
            start = round(a * 48000)
            stop = round(b * 48000)
            pcm[start:stop] = 0.15 * np.sin(
                np.arange(stop - start) * np.pi * hz / 24000
            )
            # A short attack avoids false residuals from broadband edges of the test tone.
            fade = 0.5 - 0.5 * np.cos(np.linspace(0, np.pi, 480))
            pcm[start : start + 480] *= fade
            pcm[stop - 480 : stop] *= fade[::-1]
        with wave.open(str(self.voice), "wb") as w:
            w.setparams((1, 2, 48000, 0, "NONE", ""))
            w.writeframes((pcm * 32767).astype("<i2").tobytes())
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=s=160x90:r=30:d=4",
                "-i",
                self.voice,
                "-c:v",
                "libx264",
                "-c:a",
                "pcm_s16le",
                self.src,
            ],
            check=True,
        )
        self.req = {
            "schema": 1,
            "source": str(self.src),
            "fps": "30",
            "audio_track": 0,
            "words": [
                [0.1, 0.55, "一些"],
                [1.2, 1.55, "Skill"],
                [1.85, 2.1, "然后"],
                [2.42, 2.68, "然后"],
                [2.97, 3.79, "可能只有三次"],
            ],
            "required_words": [1, 4],
            "cuts": [{"in": 0, "out": 4, "speed": 1, "reason": "合成连续声"}],
        }
        self.filler = {
            "kind": "filler",
            "in": 0.70,
            "out": 1.06,
            "heard": "模拟漏词",
            "reason": "测试额外短声",
            "edges_heard": True,
            "operation_safe": True,
        }
        self.repeat = {
            **self.filler,
            "kind": "repeat",
            "in": 1.74,
            "out": 2.23,
            "remove": [2],
            "heard": "然后",
        }

    def make(self):
        dst = self.base / "trial"
        write(self.base / "request.json", self.req)
        subprocess.run(
            [
                sys.executable,
                "-B",
                ROOT / "scripts/run.py",
                "run",
                self.base / "request.json",
                dst,
            ],
            check=True,
            stdout=subprocess.PIPE,
        )
        return dst

    def listen_fixture(self, folder, stage, fixes=()):
        path = folder / "听审" / stage / "review.json"
        data = load(path)
        data["reviewer"] = "synthetic test"
        for key, row in data["windows"].items():
            row.update(
                heard=True,
                note="synthetic fixture " + key,
                fixes=list(fixes),
                result="fix" if fixes else "pass",
            )
            for cid, item in row["candidates"].items():
                item.update(decision="keep", note="test oscillator " + cid)
        write(path, data)
        return data

    def test_real_rebuild_and_portable_rescan(self):
        first = self.make()
        self.listen_fixture(first, "source")
        self.listen_fixture(first, "rough", [self.filler, self.repeat])
        new = refine.finish(first, self.base / "recut")
        clip = load(new / "result.json")
        self.assertEqual(load(first / "result.json")["frames"], 120)
        self.assertLess(clip["frames"], 120)
        self.assertEqual(clip["source_word_indices"], [0, 1, 3, 4])
        self.assertEqual(load(new / "正文词界.json")["frames"], clip["frames"])
        self.assertFalse(
            load(new / "听审/rough/review.json")["windows"]["0001"]["heard"]
        )
        pcm = np.frombuffer(
            subprocess.check_output(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-i",
                    new / "底片.mp4",
                    "-f",
                    "f32le",
                    "-ac",
                    "1",
                    "-ar",
                    "48000",
                    "-",
                ]
            ),
            "<f4",
        )
        spectrum = np.abs(np.fft.rfft(pcm))

        def band(hz):
            k = round(hz * len(pcm) / 48000)
            return max(spectrum[k - 3 : k + 4])

        self.assertGreater(band(1240), 100 * band(315))
        self.assertGreater(band(750), 100 * band(560))
        for role, media in (("source", self.src), ("rough", new / "底片.mp4")):
            self.listen_fixture(new, role)
            dr.check_review(media, new / "听审" / role, role)
        self.assertIsNone(refine.finish(new, self.base / "unchanged"))
        self.assertFalse((self.base / "unchanged").exists())

    def test_source_cut_must_reach_actual_timeline(self):
        first = self.make()
        obj = self.listen_fixture(first, "source")
        self.listen_fixture(first, "rough")
        key = next(iter(obj["windows"]["0001"]["candidates"]))
        obj["windows"]["0001"]["candidates"][key]["decision"] = "cut"
        write(first / "听审/source/review.json", obj)
        with self.assertRaisesRegex(ValueError, "保留"):
            refine.finish(first, self.base / "false-pass")

    def test_guards_on_both_sides(self):
        for bad in [
            {"in": 0.4},
            {"out": 1.195},
            {"operation_safe": False},
            {"edges_heard": False},
            {"out": 1.4},
            {"in": 0.79},
        ]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                refine.revised(self.req, [self.filler | bad], "rough")
        for word in (
            "可能",
            "一",
            "二",
            "能",
            "只",
            "才",
            "不",
            "没",
            "至少",
            "120",
            "Skill",
            "额度",
        ):
            req = deepcopy(self.req)
            req["words"][2][2] = word
            with self.subTest(word=word), self.assertRaises(ValueError):
                refine.revised(req, [self.repeat], "rough")
        req = deepcopy(self.req)
        req["words"][1][2] = "也"
        req["words"][2][2] = "许"
        with self.assertRaisesRegex(ValueError, "跨词"):
            refine.revised(req, [self.repeat], "rough")

    def test_text_context(self):
        for words, joined in (
            ("这一套、一整套的", "这一整套的"),
            ("去提心、提升一下", "去提升一下"),
            ("去提心提升一下", "去提升一下"),
        ):
            speech = [[j * 0.11, (j + 1) * 0.11, w] for j, w in enumerate(words)]
            self.assertTrue(any(joined in x[3] for x in dr.restarts(speech)))
        self.assertFalse(
            dr.suggest(
                [(0, 0.25, "金额"), (0.25, 0.50, "额外"), (0.5, 0.72, "额度")],
                np.full(72, -20),
                0.72,
            )
        )
        self.assertTrue(
            any(
                "语气" in x["kind"]
                for x in dr.suggest([(0, 0.2, "额")], np.full(20, -20), 0.2)
            )
        )
