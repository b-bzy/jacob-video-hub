"""The first audible sample, gap and output clock must all survive independent execution."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]


def load(p):
    return json.loads(p.read_text())


def sha(f):
    return hashlib.sha256(f.read_bytes()).hexdigest()


def pcm(path):
    return subprocess.check_output(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-i",
            path,
            "-map",
            "0:a:0",
            "-af",
            "aresample=48000:first_pts=0",
            "-ac",
            "2",
            "-f",
            "s24le",
            "-",
        ]
    )


def timeline(x):
    f = {k: x[k] for k in ("fps", "frames", "track", "edits", "words", "deletions")}
    x["binding"]["timeline"] = hashlib.sha256(
        json.dumps(f, sort_keys=True).encode()
    ).hexdigest()


class AudioCuts(unittest.TestCase):
    def setUp(self):
        trial = TemporaryDirectory()
        self.addCleanup(trial.cleanup)
        self.d = Path(trial.name)
        self.base = self.d / "数据"
        subprocess.run(
            [sys.executable, ROOT / "examples/cuts/make.py", self.base],
            check=True,
            cwd=self.d,
        )
        self.req = load(self.base / "request.json")
        self.raw = Path(self.req["source"])
        self.live = Path(self.req["media"])

    def cli(self, x, out="", code=0):
        q = self.d / "x.json"
        q.write_text(json.dumps(x, ensure_ascii=False))
        args = ["run", q, self.d / out] if out else ["validate", q]
        r = subprocess.run(
            [sys.executable, "-B", ROOT / "scripts/run.py", *args],
            text=True,
            capture_output=True,
            cwd=self.d,
        )
        self.assertEqual(r.returncode, code, r.stderr or r.stdout)
        self.assertNotIn("Traceback", r.stderr)
        return r.stderr or r.stdout

    def test_real_start_preserved_even_below_a_frame(self):
        for j, (offset, length) in enumerate(((300, 2.7), (25, 2.975))):
            src = self.raw
            if j:
                src = self.d / "late.mov"
                subprocess.run(
                    [
                        "ffmpeg",
                        "-v",
                        "error",
                        "-f",
                        "lavfi",
                        "-i",
                        "color=size=64x64:rate=30:duration=3",
                        "-itsoffset",
                        "0.025",
                        "-f",
                        "lavfi",
                        "-i",
                        f"sine=frequency=703:sample_rate=48000:duration={length}",
                        "-c:v",
                        "libx264",
                        "-c:a",
                        "pcm_s16le",
                        src,
                    ],
                    check=True,
                )
            data = dict(
                schema=1, mode="voice", source=str(src), track=0, fps="30", frames=90
            )
            self.cli(data, str(j))
            rendered = pcm(self.d / str(j) / "人声.wav")
            self.assertEqual(len(rendered), 144000 * 6)
            self.assertEqual(rendered, pcm(src))
            self.assertEqual(
                next(i // 6 for i, value in enumerate(rendered) if value),
                offset * 48 + 1,
            )

    def test_disallow_late_end_even_with_a_matching_stream_duration(self):
        req = dict(
            schema=1, mode="voice", source=str(self.raw), track=0, fps="30", frames=81
        )
        self.assertIn("结束时间", self.cli(req, "bad", 2))
        self.assertFalse((self.d / "bad/人声.wav").exists())

    def test_full_coverage_and_original_pcm(self):
        self.cli(self.req)
        self.cli(self.req, "first")
        out = self.d / "first"
        res = load(out / "result.json")
        self.assertEqual(res["status"], "awaiting_listen")
        self.assertFalse(load(out / "record.json")["approval"])
        self.assertEqual(len(list(out.glob("*.wav"))), 7)
        points = res["listening"]
        self.assertEqual(
            [r["listen_frames"] for r in points], [[0, 30], [6, 66], [45, 75]]
        )
        self.assertEqual(points[1]["source_samples"], [57600, 81600])
        self.assertEqual(points[1]["heard"], "样本甲样本乙")
        self.assertEqual(points[1]["deletions"], self.req["deletions"])
        self.assertEqual(points[1]["activity_ms"], 500)
        self.assertEqual(pcm(out / "01-原声.wav"), pcm(self.raw)[9600 * 6 : 129600 * 6])
        self.assertEqual(
            pcm(out / "01-剪后.wav"), pcm(self.live)[9600 * 6 : 105600 * 6]
        )
        self.assertEqual(
            pcm(out / "01-删去段.wav"), pcm(self.raw)[57600 * 6 : 81600 * 6]
        )
        self.assertIn("删去「标记」", (out / "复听.md").read_text())
        self.cli(self.req, "second")
        self.assertEqual(res, load(self.d / "second/result.json"))
        self.cli(self.req, "first", 2)

    def test_invalid_joins_and_inconsistent_words(self):
        for k, v in (
            (
                "edits",
                [
                    {**self.req["edits"][0], "body_frames": [0, 37]},
                    self.req["edits"][1],
                ],
            ),
            ("words", [[1, 2, "A"], [1.5, 2.5, "B"]]),
            ("deletions", [dict(self.req["deletions"][0], out=2)]),
        ):
            x = load(self.base / "request.json")
            x[k] = v
            timeline(x)
            self.cli(x, code=2)
        x = load(self.base / "request.json")
        x["words"] = []
        self.assertIn("锁定", self.cli(x, code=2))
        timeline(x)
        self.cli(x)
        self.cli(x | {"events": []}, code=2)
        self.cli(x | {"mode": "mix"}, code=2)

    def test_wrong_audio_track_and_swapped_waveform(self):
        self.assertIn("锁定", self.cli(self.req | {"track": 1}, code=2))
        self.req["track"] = 1
        timeline(self.req)
        self.assertIn("音轨不存在", self.cli(self.req, code=2))
        self.req["track"] = 0
        timeline(self.req)
        with self.live.open("r+b") as f:
            f.seek(-4, 2)
            f.write(b"abcd")
        self.assertIn("人声与锁定", self.cli(self.req, code=2))

    def test_fractional_fps_exact_sample_positions_and_adjacent_cuts(self):
        x = self.req
        x.update(fps="30000/1001", frames=75, deletions=[])
        x["edits"][1].update({"in": 1.2, "out": 2.5})
        adjusted = self.d / "clock.wav"
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-i",
                self.raw,
                "-af",
                "aresample=48000:first_pts=0,atrim=end_sample=120120",
                "-ac",
                "2",
                "-c:a",
                "pcm_s24le",
                adjusted,
            ],
            check=True,
        )
        x["binding"]["media"] = sha(adjusted)
        x["media"] = str(adjusted)
        timeline(x)
        self.cli(x, "fractional")
        result = load(self.d / "fractional/result.json")
        p = result["listening"][1]
        self.assertNotIn("removed", p)
        self.assertEqual(p["after"]["span"], [9610, 105706])
        self.assertEqual(result["listening"][-1]["after"]["span"][-1], 120120)

    def test_incompatible_binding_or_missing_decision(self):
        x = self.req.copy()
        del x["deletions"]
        self.assertIn("deletions", self.cli(x, code=2))
        x = self.req.copy()
        x["source"], x["media"] = x["media"], x["source"]
        self.assertIn("锁定", self.cli(x, code=2))
        self.assertIn("字段", self.cli(self.req | {"approval": True}, code=2))
