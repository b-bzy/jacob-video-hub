"""Public, self-contained source clock tests using fresh generated pictures and PCM."""

from copy import deepcopy
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
import wave

import numpy as np

from hub_v2 import pace
from hub_v2.common import digest

STEP = 1600


def media(root, signal, offset=0):
    """Embed a silent decoy track before the selected delayed track."""
    path = root / "source.mov"
    duration = f"{len(signal)/48000:.6f}"
    subprocess.run([
        "ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
        f"testsrc2=size=96x64:rate=30:duration={duration}", "-f", "lavfi", "-i",
        f"anullsrc=r=48000:cl=mono:d={duration}", "-itsoffset", f"{offset/48000:.9f}",
        "-f", "s16le", "-ar", "48000", "-ac", "1", "-i", "pipe:0",
        "-map", "0:v", "-map", "1:a", "-map", "2:a", "-c:v", "libx264",
        "-c:a", "pcm_s16le", "-movie_timescale", "48000", path],
        input=signal[offset:].tobytes(), check=True)
    return {"original": path}


def pcm(path):
    with wave.open(str(path), "rb") as reader:
        return np.frombuffer(reader.readframes(reader.getnframes()), dtype="<i2")


def tone(n):
    return (9000 * np.sin(2*np.pi * np.arange(n*STEP) * 231 / 48000)).astype("<i2")


def transcript(frames, opening, words):
    return dict(frames=frames, opening=[0, opening], audio_offset=0, audio_track=1, fps=30,
                words=[dict(text=t, samples=[a*STEP, b*STEP]) for a, b, t in words],
                events=[], chapters=[dict(name="开场", frame=0)])


def decision(mode, *parts):
    return dict(schema="pace-v1", mode=mode,
                sections=[dict(id=f"part{i}", source_frames=[a, b], purpose=purpose,
                               speed=speed, reason="保留完整语义和演示")
                          for i, (a, b, purpose, speed) in enumerate(parts)])


class Pace(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.source = transcript(557, 90, [(6, 81, "开场。"), (135, 229, "继续。"),
                                           (248, 280, "请看"), (295, 345, "后面的操作。"),
                                           (450, 543, "已保存。")])
        self.source.update(audio_offset=6400, events=[
            dict(id="click", kind="click", frames=[401, 406]),
            dict(id="done", kind="result", frames=[406, 447])])
        self.source["chapters"].append(dict(name="保存", frame=401))
        self.signal = tone(557)
        self.signal[:6400] = 0
        self.signal[90*STEP:130*STEP] = 0
        self.signal[348*STEP:366*STEP] = 0
        self.local = decision("local", (0, 90, "opening", 1), (130, 239, "explanation", 1),
                              (239, 348, "explanation", 1.09), (366, 557, "operation", 1))
        self.trim = deepcopy(self.local)
        self.trim["mode"] = "trim"
        self.trim["sections"][2]["speed"] = 1

    def bind(self):
        self.media = media(self.root, self.signal, self.source["audio_offset"])
        self.source["sha256"] = digest(self.media["original"])

    def render(self, spec):
        folder = self.root / spec["mode"]
        folder.mkdir()
        clock = pace.propose(self.source, self.media, spec)
        report = pace.cut(self.source, self.media, clock, folder)
        self.assertEqual(report["samples"], clock["samples"])
        self.assertTrue((folder / "body.mp4").is_file())
        return clock, pcm(folder / "voice.wav")

    def test_three_real_cuts_approved_track_and_109_frames(self):
        self.bind()
        original = decision("original", (0, 90, "opening", 1), (90, 239, "explanation", 1),
                            (239, 366, "explanation", 1), (366, 557, "operation", 1))
        full, audio = self.render(original)
        self.assertEqual(full["frames"], 557)
        np.testing.assert_array_equal(audio, self.signal)
        trimmed, raw = self.render(self.trim)
        local, fast = self.render(self.local)
        self.assertEqual((trimmed["frames"], local["frames"]), (499, 490))
        self.assertEqual(local["sections"][2]["frames"], [199, 299])
        self.assertEqual(local["source_frames"][199:299], [239+i*109//100 for i in range(100)])
        self.assertEqual(local["events"][0]["frames"], [334, 339])
        self.assertEqual(local["chapters"][-1]["frame"], 334)
        self.assertEqual(trimmed["words"][-1]["samples"][0]-local["words"][-1]["samples"][0], 14400)
        np.testing.assert_array_equal(fast[:199*STEP], raw[:199*STEP])
        np.testing.assert_array_equal(fast[299*STEP:], raw[308*STEP:])
        np.testing.assert_array_equal(pcm(self.root / "local" / "source.wav"), self.signal)
        self.assertEqual(np.argmax(abs(np.fft.rfft(fast[200*STEP:230*STEP]))), 231)

    def test_story_order_reorders_pixels_voice_tokens_events_chapters(self):
        self.source = transcript(115, 43, [(5, 40, "开头"), (48, 76, "操作"), (85, 107, "讲解")])
        self.source["chapters"].append(dict(name="正文", frame=83))
        self.source["events"] = [dict(id="a", kind="click", frames=[45, 46]),
                                 dict(id="b", kind="result", frames=[46, 55]),
                                 dict(id="c", kind="click", frames=[89, 90]),
                                 dict(id="d", kind="result", frames=[90, 95])]
        self.signal = tone(115)
        self.bind()
        spec = decision("reorder", (0, 43, "opening", 1), (83, 115, "explanation", 1),
                        (43, 83, "operation", 1))
        clock, audio = self.render(spec)
        np.testing.assert_array_equal(audio, np.r_[self.signal[:43*STEP], self.signal[83*STEP:],
                                                   self.signal[43*STEP:83*STEP]])
        self.assertEqual([w["index"] for w in clock["words"]], [0, 2, 1])
        self.assertEqual([e["frames"][0] for e in clock["events"]], [49, 50, 77, 78])
        self.assertEqual(clock["chapters"][1]["frame"], 43)
        self.assertEqual(clock["samples"], 184000)
        for span in ([42, 83], [44, 83], [43, 84]):
            spec["sections"][2]["source_frames"] = span
            with self.assertRaises(ValueError):
                pace.propose(self.source, self.media, spec)

    def test_one_and_twenty_four_samples_short_then_actual_word_marker(self):
        self.source = transcript(90, 30, [(1, 25, "开场"), (30, 66, "讲解")])
        self.signal = tone(90)
        self.signal[60*STEP:] = 0
        self.bind_marker()
        choice = decision("local", (0, 30, "opening", 1), (30, 66, "explanation", 1.09))
        for delta in (1, 24):
            self.source["words"][1]["samples"][1] = 48000 + 57552 + delta
            with self.assertRaisesRegex(ValueError, f"短 {delta} 个源采样"):
                pace.propose(self.source, self.media, choice)
        choice["sections"][1]["source_frames"] = [30, 67]
        clock, audio = self.render(choice)
        self.assertEqual(clock["frames"], 64)
        end = 48000+round(57576/1.09)
        self.assertEqual(clock["words"][1]["samples"][1], end)
        self.assertAlmostEqual(np.argmax(abs(np.fft.rfft(audio[end-STEP:end], n=48000))), 1000, delta=40)
        self.assertIn("00:00:02,100", (self.root / "local" / "subtitle.srt").read_text())

    def bind_marker(self):
        end = 48000 + 57576
        self.signal[end-720:end] = 18000*np.hanning(720)*np.sin(np.arange(720)*np.pi/24)
        self.bind()

    def test_word_at_exact_frame_survives_plus_or_minus_one_sample(self):
        for edge in range(348, 352):
            self.signal[348*STEP:edge*STEP] = 0
            self.trim["sections"][2]["source_frames"][1] = edge
            for offset in (-1, 0, 1):
                self.source["words"][3]["samples"][1] = edge*STEP + offset
                if offset <= 0:
                    clock = pace._plan(self.source, self.trim, self.signal)
                    self.assertEqual(clock["words"][3]["samples"][1], (edge-40)*STEP + offset)
                else:
                    with self.assertRaisesRegex(ValueError, "切断"):
                        pace._plan(self.source, self.trim, self.signal)

    def test_source_audio_offset_and_stale_clock(self):
        self.bind()
        for change in (dict(audio_track=0), dict(audio_track=0, audio_offset=0),
                       dict(audio_offset=6399), dict(fps=24), dict(sha256="0"*64)):
            with self.assertRaises(ValueError):
                pace.propose(dict(self.source, **change), self.media, self.local)
        clock = pace.propose(self.source, self.media, self.local)
        clock["words"][-1]["samples"][0] -= 1
        with self.assertRaisesRegex(ValueError, "时钟已失效"):
            pace.cut(self.source, self.media, clock, self.root)
        self.assertFalse((self.root / "body.mp4").exists())

    def test_nonzero_origin_keeps_relative_delay_and_preview(self):
        self.bind()
        delayed = self.root / "delayed.mov"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-itsoffset", "0.25", "-i",
                        self.media["original"], "-map", "0", "-c", "copy",
                        "-movie_timescale", "48000", delayed], check=True)
        self.media["original"] = delayed
        self.source["sha256"] = digest(delayed)
        clock = pace.propose(self.source, self.media, self.local)
        self.assertEqual(clock["audio_offset"], 6400)
        pace.preview(self.source, self.media, clock, self.root)
        self.assertFalse((self.root / "body.mp4").exists())
        np.testing.assert_array_equal(pcm(self.root / "source.wav"), self.signal)
        with self.assertRaises(ValueError):
            pace.propose(dict(self.source, audio_offset=18400), self.media, self.local)
        _, audio = self.render(self.local)
        np.testing.assert_array_equal(pcm(self.root / "voice.wav"), audio)

    def test_same_sentence_weak_negation_and_protected_sections(self):
        for text in ("不可以", "有三十个", "已读 2 GB", "务必记住", "OpenAI", "仅限本期"):
            self.source["words"][2]["text"] = text
            with self.assertRaisesRegex(ValueError, "保护原速"):
                pace._plan(self.source, self.local, self.signal)
        self.source["words"][2]["text"] = "请看"
        self.source["words"][1].update(text="接着", samples=[135*STEP, 239*STEP])
        self.source["words"][2]["samples"][0] = 240*STEP
        with self.assertRaisesRegex(ValueError, "跳速"):
            pace._plan(self.source, self.local, self.signal)

    def test_adjacent_breaths_are_flagged_and_weak_audio_is_never_auto_removed(self):
        audio = tone(450)
        audio[571200:588960] = 41
        audio[600000:615840] = 33
        self.assertEqual(pace._breaths(audio), [[[571200, 588960], [600000, 615840]]])
        for level in (-32768, -33, 32):
            self.signal[350*STEP] = level
            with self.assertRaisesRegex(ValueError, "含原声"):
                pace._plan(self.source, self.trim, self.signal)

    def test_events_and_chapters_cannot_be_lost_or_accelerated(self):
        self.local["sections"][3].update(speed=1.09, purpose="explanation")
        with self.assertRaisesRegex(ValueError, "操作与回显"):
            pace._plan(self.source, self.local, self.signal)
        self.source["chapters"][1]["frame"] = 355
        with self.assertRaisesRegex(ValueError, "章点"):
            pace._plan(self.source, self.trim, self.signal)

    def test_data_window_survives_retiming_and_refuses_dropped_or_split_rows(self):
        self.bind()
        data = dict(source_frames=[369, 399], region=[0, 12, 80, 20],
                    fields=dict(object="Scale", value="50", unit="g", constraint="maximum"))
        self.source["data"] = [data]
        clock, signal = self.render(self.local)
        self.assertEqual(clock["data"][0]["frames"], [302, 332])
        self.assertIn("reading", clock["sections"][-1]["protect"])
        np.testing.assert_array_equal(signal[302*STEP:332*STEP], self.signal[369*STEP:399*STEP])
        reorder = decision("reorder", (0, 90, "opening", 1), (239, 366, "explanation", 1),
                           (90, 239, "explanation", 1), (366, 557, "operation", 1))
        # Even the first two source frames, still sampled 1:1 at 1.09x, are protected.
        for spec, span in ((self.local, [239, 241]), (self.trim, [348, 366]),
                           (self.trim, [347, 367]), (reorder, [220, 262])):
            data["source_frames"] = span
            with self.assertRaisesRegex(ValueError, "数据行"):
                pace.propose(self.source, self.media, spec)
        data["source_frames"] = [239, 366]
        moved, _ = self.render(reorder)
        self.assertEqual(moved["data"][0]["frames"], [90, 217])

    def test_reject_bad_mode_opening_and_unapproved_speed(self):
        for index, change in ((0, dict(speed=1.09)), (0, dict(source_frames=[1, 90])),
                              (1, dict(reason="")), (2, dict(speed=True)), (2, dict(speed=2.1)),
                              (2, dict(speed=.9)), (2, dict(purpose="reading")), (2, dict(extra=1))):
            spec = deepcopy(self.local)
            spec["sections"][index].update(change)
            with self.assertRaises(ValueError):
                pace._plan(self.source, spec, self.signal)
        for mode in ("original", "trim", "reorder", "other"):
            with self.assertRaises(ValueError):
                pace._plan(self.source, dict(self.local, mode=mode), self.signal)

    def test_rounding_must_not_exceed_actual_speed_limit(self):
        self.local["sections"][2].update(source_frames=[239, 244], speed=2)
        with self.assertRaisesRegex(ValueError, "实际倍速超过上限"):
            pace._plan(self.source, self.local, self.signal)

    def test_word_head_at_frame_boundary(self):
        self.signal[239*STEP:244*STEP] = 0
        for point in range(240, 244):
            self.trim["sections"][2]["source_frames"][0] = point
            for offset in (-1, 0, 1):
                self.source["words"][2]["samples"][0] = point*STEP + offset
                if offset >= 0:
                    clock = pace._plan(self.source, self.trim, self.signal)
                    self.assertEqual(clock["words"][2]["samples"][0], 199*STEP + offset)
                else:
                    with self.assertRaisesRegex(ValueError, "切断"):
                        pace._plan(self.source, self.trim, self.signal)
