import json
import shutil
import subprocess
import tempfile
import unittest
import wave
from pathlib import Path

import dialogue_review as dr
import numpy as np


class DialogueReviewTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.media = self.root / "voice.wav"
        self.transcript = self.root / "words.json"
        self.folder = self.root / "review"
        mono = np.zeros(22 * dr.RATE, dtype=np.int16)
        # The simulated interjection straddles a 20-second boundary.
        mono[1980 * dr.HOP : 2020 * dr.HOP] = 8000
        with wave.open(str(self.media), "wb") as f:
            f.setparams((2, 2, dr.RATE, 0, "NONE", ""))
            f.writeframes(np.column_stack((mono, -mono)).astype("<i2").tobytes())
        dr.save(
            self.transcript, {"words": [[19.1, 19.7, "三乘四"], [20.3, 20.9, "因为"]]}
        )

    def review(self, stage="final", index_only=True):
        index = dr.scan_media(
            self.media, self.folder, stage, words=self.transcript, index_only=index_only
        )
        form = json.loads((self.folder / "review.json").read_text())
        form["reviewer"] = "测试听审人"
        for key, row in form["windows"].items():
            row.update(heard=True, result="pass", note=f"测试位置 {key} 覆盖")
            for item in row["candidates"].values():
                item.update(decision="keep", note="测试边界弱音，保留")
        return index, form

    def verify(self, form, stage="final", **kwargs):
        dr.save(self.folder / "review.json", form)
        return dr.check_review(self.media, self.folder, stage, **kwargs)

    def test_transcript_omission_and_overlap_across_windows(self):
        index, form = self.review(index_only=False)
        left, right = index["windows"]
        self.assertEqual(left["listen"], [0, 21])
        self.assertEqual(right["listen"], [19, 22])
        self.assertIn("词缝", left["candidates"][0]["kind"])
        with wave.open(str(self.folder / right["file"])) as wav:
            self.assertEqual((wav.getnframes(), wav.getnchannels()), (3 * dr.RATE, 2))
        self.verify(form)
        (self.folder / right["file"]).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "试听文件"):
            self.verify(form)

    def test_unheard_unresolved_and_stale_reviews(self):
        _, form = self.review()
        last = form["windows"]["0002"]
        last["heard"] = False
        with self.assertRaisesRegex(ValueError, "0002"):
            self.verify(form)
        last["heard"] = True
        last["result"] = "fix"
        with self.assertRaisesRegex(ValueError, "0002"):
            self.verify(form)
        last["result"] = "pass"
        choice = form["windows"]["0001"]["candidates"]["C0001"]
        for decision in ("cut", "fix", ""):
            choice["decision"] = decision
            with self.assertRaisesRegex(ValueError, "C0001"):
                self.verify(form)
        choice["decision"] = "keep"
        with self.assertRaisesRegex(ValueError, "阶段"):
            self.verify(form, "source")
        with self.assertRaisesRegex(ValueError, "偏移"):
            self.verify(form, offset=1 / 30)
        with self.assertRaisesRegex(ValueError, "音轨"):
            self.verify(form, track=1)
        moved = self.root / "moved.json"
        shutil.copy2(self.transcript, moved)
        self.transcript.write_text("{}")
        with self.assertRaisesRegex(ValueError, "词表"):
            self.verify(form)
        self.verify(form, words=moved)
        self.media.write_bytes(b"new")
        with self.assertRaisesRegex(ValueError, "媒体"):
            self.verify(form, words=moved)

    def test_source_cut_and_changed_window(self):
        index, form = self.review(stage="source")
        form["windows"]["0001"]["candidates"]["C0001"].update(
            decision="cut", note="测试删去短声"
        )
        self.verify(form, "source")
        index["windows"][1]["core"][0] += 0.5
        path = self.folder / "index.json"
        dr.save(path, index)
        form["index_sha256"] = dr.digest(path)
        with self.assertRaisesRegex(ValueError, "断档"):
            self.verify(form, "source")

    def test_filler_restart_stretched_word_and_empty_words(self):
        dr.save(
            self.transcript,
            {
                "segments": [
                    {
                        "words": [
                            {"start": 0, "end": 0.2, "word": "嗯，"},
                            {"start": 0.25, "end": 0.55, "word": "一套"},
                            {"start": 0.55, "end": 0.9, "word": "一整套"},
                            {"start": 1.5, "end": 2.25, "word": "sk"},
                        ]
                    }
                ]
            },
        )
        rows = dr.read_words(self.transcript, 1 / 30, 3.0)
        self.assertAlmostEqual(rows[0][0], 1 / 30)
        kinds = "".join(h["kind"] for h in dr.suggest(rows, np.full(300, -20.0), 3))
        for expected in ("语气音", "重复", "短词"):
            self.assertIn(expected, kinds)
        dr.save(self.transcript, {"words": []})
        with self.assertRaisesRegex(ValueError, "词级"):
            dr.scan_media(self.media, self.folder, "source", words=self.transcript)
        self.assertFalse(self.folder.exists())

    def test_no_transcript_and_immutable_scan(self):
        scan = dr.scan_media(self.media, self.folder, "source", index_only=True)
        self.assertEqual(scan["windows"][0]["candidates"][0]["kind"], "孤立短声")
        with self.assertRaisesRegex(ValueError, "词表"):
            dr.check_review(self.media, self.folder, "source", words=self.transcript)
        with self.assertRaisesRegex(ValueError, "已存在"):
            dr.scan_media(self.media, self.folder, "source")
        with self.assertRaisesRegex(ValueError, "音轨"):
            dr.scan_media(self.media, self.root / "new", "source", track=8)

    def test_nonzero_aac_start_and_track_selection(self):
        src = self.root / "tracks.m4a"
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "anullsrc=r=48000:d=1",
                "-itsoffset",
                "0.35",
                "-f",
                "lavfi",
                "-i",
                "anoisesrc=r=48000:d=0.15:s=8",
                "-map",
                "0:a:0",
                "-map",
                "1:a:0",
                "-c:a",
                "aac",
                src,
            ],
            check=True,
        )
        with self.assertRaisesRegex(ValueError, "全静音"):
            dr.scan_media(src, self.folder, "source", track=0)
        index = dr.scan_media(src, self.folder, "source", track=1, index_only=True)
        hint = index["windows"][0]["candidates"][0]
        self.assertAlmostEqual(hint["start"], 0.35, delta=0.025)
        self.assertAlmostEqual(hint["end"], 0.50, delta=0.025)


if __name__ == "__main__":
    unittest.main()
