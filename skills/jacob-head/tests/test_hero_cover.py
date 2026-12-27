"""Verify the current-project cover contract on synthetic stills and rendered PCM."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageChops

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import asong_voice as vertical
import choices
import hero_candidates
import vlog_open as wide

WORDS = dict(label="", kicker="", title="Example", caption="", credit="")


def poster(size):
    image = Image.new("RGB", size, "#6688cc")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, size[0] - 1, size[1] - 1), outline="#ff9911", width=2)
    draw.text((size[0] // 2, size[1] // 2), "Title", anchor="mm", fill="white")
    return image


class HeroCover(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "current"
        self.root.mkdir()
        poster((90, 160)).save(self.root / "portrait.png")
        poster((160, 90)).save(self.root / "wide.png")
        (self.root / "voice.mp4").write_bytes(b"placeholder")
        self.configs = {
            "07": dict(
                video="voice.mp4",
                photo="portrait.png",
                covers=["portrait.png"] * 4,
                inserts=["wide.png"] * 4,
            ),
            "vlog-curtain": dict(
                shots=["wide.png"] * 9, hero="wide.png", next="portrait.png"
            ),
        }

    def plan(self, style, cfg):
        request = dict(
            schema=1,
            case="example",
            reason="current cover",
            style=style,
            sfx=True,
            config=cfg,
        )
        request["assets"] = choices.bindings(request, self.root)
        choices.schema("choice-input", request)
        with (
            patch.object(choices, "source"),
            patch.object(choices.subprocess, "check_output", return_value="test"),
            patch.multiple(
                choices,
                SERIF=self.root / "wide.png",
                BOLD=self.root / "wide.png",
                FONT_CN=self.root / "wide.png",
                FONT_LATIN=self.root / "wide.png",
            ),
        ):
            return choices.prepare(request, self.root)

    def test_preprinted_with_or_without_legacy_copy(self):
        for style, cfg in self.configs.items():
            for old in ({}, {"text": WORDS}):
                with self.subTest(style=style, old=bool(old)):
                    plan = self.plan(style, cfg | old | {"cover_has_title": True})
                    self.assertEqual(plan["environment"]["fonts"], [])
                    self.assertFalse({"keys", "ignition"} & plan["effects"].keys())
                    self.assertIn("gear", plan["effects"])
                    self.assertEqual(plan["mapping"]["voice"], style == "07")

    def test_unprinted_requires_title_and_keeps_typing(self):
        for style, cfg in self.configs.items():
            for flag in ({}, {"cover_has_title": False}):
                with self.subTest(style=style, flag=flag):
                    base = cfg | flag
                    for invalid in (
                        base,
                        base | {"text": WORDS | {"title": "  "}},
                        base | {"cover_has_title": "true"},
                    ):
                        with self.assertRaises(ValueError):
                            choices.style_paths(style, invalid)
                    plan = self.plan(style, base | {"text": WORDS})
                    self.assertTrue(plan["environment"]["fonts"])
                    self.assertEqual(plan["effects"]["keys"], [120, 150])
                    self.assertEqual(plan["effects"]["ignition"], 105)

    def test_reject_wrong_aspect_or_cropped_or_swapped_first_shot(self):
        portrait = self.configs["07"] | {"cover_has_title": True}
        curtain = self.configs["vlog-curtain"] | {"cover_has_title": True}
        with self.assertRaises(ValueError):
            self.plan("07", portrait | {"photo": "wide.png"})
        zoom = {"file": "wide.png", "zoom": 1.3}
        for replacements in (
            {"hero": "portrait.png", "shots": ["portrait.png"] * 9},
            {"shots": ["portrait.png"] + curtain["shots"][1:]},
            {"hero": zoom},
            {"shots": [zoom] + curtain["shots"][1:]},
        ):
            with self.subTest(replacements=replacements), self.assertRaises(ValueError):
                self.plan("vlog-curtain", curtain | replacements)

    def test_portrait_still_preserved_on_first_shot_and_after_reveal(self):
        still = poster((vertical.W, vertical.H))
        with patch.object(
            vertical, "titles", side_effect=AssertionError("extra title")
        ):
            for n in (0, 3, 97, 105, 120, 150, 194):
                with self.subTest(frame=n):
                    frame = vertical.frame(n, still, [], [], None)
                    self.assertIsNone(ImageChops.difference(frame, still).getbbox())

    def test_wide_still_preserved_on_first_shot_and_after_reveal(self):
        cfg = self.configs["vlog-curtain"] | {"cover_has_title": True, "text": WORDS}
        preset = choices.read(wide.PRESET) | {"width": 160, "height": 90}
        expected = poster((160, 90))
        with (
            patch.object(
                wide, "text_layers", side_effect=AssertionError("extra title")
            ),
            patch.object(
                wide, "type_title", side_effect=AssertionError("extra typing")
            ),
        ):
            frames = wide.frames(cfg, preset, self.root)
            seen = []
            for n, frame in enumerate(frames):
                if n in (0, 3, 97, 105, 120, 150, 194):
                    self.assertIsNone(ImageChops.difference(frame, expected).getbbox())
                    seen.append(n)
            self.assertEqual(seen, [0, 3, 97, 105, 120, 150, 194])

    def test_real_audio_suppresses_only_title_window(self):
        path = self.root / "effects.wav"
        for style in self.configs:
            for use_titles in (True, False):
                with self.subTest(style=style, use_titles=use_titles):
                    if style == "07":
                        vertical.sound(path, use_titles=use_titles)
                    else:
                        wide.effects(
                            path, choices.read(wide.PRESET), use_titles=use_titles
                        )
                    with wave.open(str(path), "rb") as wav:
                        step = wav.getframerate() // 30
                        pcm = np.frombuffer(
                            wav.readframes(wav.getnframes()), dtype="<i2"
                        )
                    self.assertTrue(pcm[: 36 * step].any())
                    self.assertTrue(pcm[195 * step :].any())
                    self.assertEqual(
                        bool(pcm[105 * step : 119 * step].any()), use_titles
                    )
                    self.assertEqual(
                        bool(pcm[120 * step : 155 * step].any()), use_titles
                    )

    def test_hero_candidate_limited_to_project_before_sampling(self):
        other = self.root.parent / "previous.png"
        poster((160, 90)).save(other)
        (self.root / "alias.png").symlink_to(other)
        self.assertEqual(
            hero_candidates.source(self.root, "wide.png"), self.root / "wide.png"
        )
        dest = self.root / "result"
        for cover in ("../previous.png", str(other), "alias.png"):
            args = [
                "hero_candidates.py",
                str(self.root),
                "--video",
                "voice.mp4",
                "--layout",
                "wide",
                "--cover",
                cover,
                "-o",
                str(dest),
            ]
            with (
                self.subTest(cover=cover),
                patch.object(sys, "argv", args),
                patch.object(hero_candidates, "sample") as sample,
            ):
                with self.assertRaisesRegex(ValueError, "本期"):
                    hero_candidates.main()
                sample.assert_not_called()
                self.assertFalse(dest.exists())
