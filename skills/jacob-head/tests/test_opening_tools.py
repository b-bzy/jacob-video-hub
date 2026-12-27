"""Only synthetic media. No online model, gallery or user profile is required."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import clean_presenter as cleanup
from choices import FONT_CN, FONT_LATIN
import hero_candidates as hero
from opening_audit import verify_hero
from select_opening import choose
from trial_io import read, sha


def ff(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-n", *args], check=True)


def frames(path, w, h):
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-nostdin", "-i", path, "-an",
                                   "-pix_fmt", "rgb24", "-f", "rawvideo", "-"])
    return np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3)


class LocalTools(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.out = self.home / "preview"

    def test_action_and_first_sentence_decisions(self):
        self.assertIsNone(choose("portrait", "demo"))
        self.assertIsNone(choose("portrait", "result", show_action=True))
        self.assertEqual(choose("portrait", "result"), "05")
        self.assertEqual(choose("wide", "recap"), "vlog-curtain")
        self.assertIsNone(choose("portrait", "recap", available=False))
        for i, intent in enumerate(("story", "rhythm", "person", "topic", "result", "alert", "recap"), 1):
            self.assertEqual(choose("portrait", intent), f"{i:02d}")

    def test_cover_only_and_repeated_frames(self):
        img = np.zeros((90, 160, 3), np.uint8)
        img[:, :80] = [229, 175, 52]
        cover = self.home / "title.png"
        Image.fromarray(img).save(cover)
        base = ["hero_candidates.py", str(self.home), "--layout", "wide"]
        with patch.object(sys, "argv", base + ["--cover", cover.name, "-o", str(self.out)]):
            hero.main()
        source, = read(self.out / "sources.json")["candidates"]
        self.assertEqual(source["sha256"], sha(cover))
        self.assertEqual(source["source"], cover.name)
        movie = self.home / "source.mp4"
        ff("-loop", "1", "-i", cover, "-t", "4", "-pix_fmt", "yuv420p", movie)
        dest = self.home / "frames"
        with patch.object(sys, "argv", base + ["--video", movie.name, "--step", "0.5", "-o", str(dest)]):
            hero.main()
        row, = read(dest / "sources.json")["candidates"]
        self.assertEqual(row["sha256"], sha(movie))
        self.assertEqual(row["candidate_sha256"], sha(dest / row["candidate"]))
        self.assertEqual(row["seconds"], 0)

    def test_wrong_revealed_border(self):
        original = self.home / "cover.png"
        pixels = np.full((180, 320, 3), 242, np.uint8)
        pixels[:12] = pixels[-12:] = 12
        Image.fromarray(pixels).save(original)
        movie = self.home / "wrong.mp4"
        ff("-loop", "1", "-framerate", "30", "-i", original, "-frames:v", "195", "-vf",
           "drawbox=t=fill:c=white:enable='gte(n,97)'", "-pix_fmt", "yuv420p", movie)
        with self.assertRaisesRegex(ValueError, "97"):
            verify_hero(movie, original, "vlog-curtain")

    def test_bound_words_and_short_edits_in_both_openings(self):
        for style, size in (("07", (360, 640)), ("vlog-curtain", (640, 360))):
            w, h = size
            title = self.home / (style + ".png")
            image = Image.new("RGB", size, "#264568")
            pen = ImageDraw.Draw(image)
            pen.rectangle((3, 3, w-4, h-4), outline="#ffad5c", width=3)
            pen.text((w//2, h//2), "TITLE", fill="white", font_size=28, anchor="mm")
            image.save(title)
            # The word occupies far below 1% of the pixels. Its disappearance
            # must not be masked by unchanged background, border or title timing.
            erase = f"drawbox=x={w//2-55}:y={h//2-25}:w=110:h=50:t=fill:c=0x264568:"
            cases = [
                ("normal", "null", None),
                ("blank", erase + "enable='between(n,97,194)'", 97),
                ("swapped", "drawbox=t=fill:c=white:enable='between(n,1,2)'", 1),
                ("single", erase + "enable='eq(n,143)'", 143),
                ("edge", "drawbox=x=2:y=30:w=5:h=28:t=fill:c=0x264568:enable='eq(n,194)'", 194),
            ]
            for label, effect, bad in cases:
                with self.subTest(style=style, label=label):
                    path = self.home / (style + "-" + label + ".mp4")
                    ff("-loop", "1", "-framerate", "30", "-i", title, "-frames:v", "195",
                       "-vf", effect, "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
                       "-pix_fmt", "yuv420p", path)
                    if bad is None:
                        self.assertEqual(verify_hero(path, title, style), [*range(4), *range(97, 195)])
                    else:
                        with self.assertRaisesRegex(ValueError, f"第 {bad} 帧"):
                            verify_hero(path, title, style)

    def test_eight_requests_validate(self):
        command = [sys.executable, "-B", ROOT / "scripts/sample_openings.py", self.out]
        if not (FONT_CN.is_file() and FONT_LATIN.is_file()):
            command.extend(["--font", ROOT.parent / "jacob-cover/styles/studio/font.ttf"])
        result = subprocess.run(command, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.count("validated"), 8)
        self.assertEqual(len(list(self.out.glob("*-request.json"))), 8)

    def presenter(self, *flags, success=True):
        cmd = [sys.executable, "-B", ROOT / "scripts/clean_presenter.py",
               self.home / "source.mp4", "--wall", self.home / "plate.png", "-o", self.out, *flags]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(proc.returncode == 0, success, proc.stderr)
        if not success:
            self.assertFalse(self.out.exists())
            return proc.stderr
        return json.loads(proc.stdout)

    def test_invalid_windows_and_missing_model(self):
        Image.new("RGB", (16, 16), "white").save(self.home / "plate.png")
        self.assertIn("模型", self.presenter("--model", self.home / "absent.onnx", success=False))
        self.assertIn("confirm-fixed", self.presenter("--matte", "x", "--box", "0","0","5","5", success=False))
        for coords in ([0,0,14,10], [-1,1,1,2], [1,2,0,2]):
            with self.assertRaises(ValueError):
                cleanup.rectangle(coords, 12, 12)

    def test_hairline_glasses_hand_and_empty_mask(self):
        # Fixed synthetic strokes represent a thin hairline, glasses and a raised hand.
        face = np.ones((48, 60, 3), np.uint8) * 12
        bg = np.ones_like(face) * 238
        alpha = np.zeros(face.shape[:2], np.float32)
        edit = np.ones_like(alpha)
        self.assertFalse(cleanup.composite(face, bg, alpha, edit))
        alpha[7, 16:40] = 1
        alpha[14:18, 18:36] = 1
        alpha[25:42, 50:55] = 1
        self.assertTrue(cleanup.composite(face, bg, alpha, edit))
        self.assertTrue(np.all(face[alpha > 0] == 12))
        self.assertTrue(np.all(face[alpha == 0] == 238))

    def test_only_real_pixel_changes_count(self):
        source = np.full((32, 32, 3), 126, np.uint8)
        before = source.copy()
        matte = np.ones((32, 32), np.float32)
        matte[:16, :] = 0.75
        edit = np.ones_like(matte)
        for wall in (before, before + 1):
            self.assertFalse(cleanup.composite(source, wall, matte, edit))
            np.testing.assert_array_equal(source, before)
        self.assertTrue(cleanup.composite(source, before + 4, matte, edit))
        self.assertEqual(int(source[0,0,0]), 127)

    def test_refuse_package_paths_links_and_overwrites(self):
        cover = self.home / "poster.png"
        Image.new("RGB", (160, 90), "gray").save(cover)
        previous = self.home / "existing"
        previous.mkdir()
        saved = previous / "review.json"
        saved.write_text("previous")
        link = self.home / "linked"
        link.symlink_to(previous, target_is_directory=True)
        dangling = self.home / "missing-link"
        dangling.symlink_to(self.home / "missing")
        for dest in (ROOT / "tests" / "no-write", previous, link / "out", dangling):
            with self.subTest(dest=dest):
                args = ["hero_candidates", str(self.home), "--layout", "wide", "--cover",
                        cover.name, "-o", str(dest)]
                with patch.object(sys, "argv", args), self.assertRaises(ValueError):
                    hero.main()
                with self.assertRaises(ValueError):
                    cleanup.render(type("Options", (), {"output": dest})())
        self.assertFalse((previous / "out").exists())
        self.assertEqual(saved.read_text(), "previous")
        alias = self.home / "alias.png"
        alias.symlink_to(cover)
        with self.assertRaisesRegex(ValueError, "链接"):
            hero.source(self.home.resolve(), alias.name)

    def test_playlist_inputs_rejected_before_decoding(self):
        for name in ("source.m3u8", "source.mp4", "source.mkv", "source.ffconcat"):
            path = self.home / name
            path.write_text("#EXTM3U\n#EXTINF:2,\nclip.ts\n")
            with patch.object(subprocess, "Popen") as start:
                with self.assertRaisesRegex(ValueError, "清单"):
                    next(hero.sample(path, (160, 90), 1))
                with self.assertRaisesRegex(ValueError, "清单"):
                    cleanup.timeline(path)
                start.assert_not_called()

    def test_real_fixed_window_skip_and_voice(self):
        source, matte = self.home / "source.mp4", self.home / "mask.mp4"
        Image.new("RGB", (48, 48), "#cc3311").save(self.home / "plate.png")
        ff("-f","lavfi","-i","color=blue:s=160x90:r=10:d=1","-f","lavfi","-i",
           "sine=sample_rate=48000:duration=1", "-c:a", "aac", "-c:v", "libx264", source)
        ff("-f","lavfi","-i","color=black:s=48x48:r=10:d=1","-vf",
           "drawbox=x=16:y=0:w=24:h=48:c=white:t=fill:enable='gte(n,2)'", matte)
        result = self.presenter("--matte", matte, "--confirm-fixed", "--box", "16", "16", "48", "48",
                                "--protect","0","0","16","12", "--exclude","3","4")
        self.assertEqual((result["processed"], result["excluded"], result["skipped"]), (7,1,2))
        self.assertGreater(result["audio_packets"], 0)
        data = frames(self.out / "preview.mp4", 160, 90)
        self.assertEqual(len(data), 10)
        self.assertGreater(data[7,45,22,0], 170)
        for n, y, x in [(0,45,22), (3,45,22), (7,40,45), (7,20,22), (7,55,100)]:
            self.assertGreater(data[n,y,x,2], 210)


if __name__ == "__main__":
    unittest.main()
