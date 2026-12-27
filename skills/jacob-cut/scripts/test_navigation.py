"""Real alpha layer, encoded composite and legacy all-hidden counterexample."""

import copy
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import numpy as np
from PIL import Image, ImageDraw

import progress_bar as pb
import progress_delivery as pd

CUT = Path(__file__).resolve().parents[1]
LAYOUT = CUT.parent / "jacob-layout/scripts/semantic_layout.py"


def tool():
    spec = importlib.util.spec_from_file_location("test_nav_layout", LAYOUT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@unittest.skipUnless(LAYOUT.is_file(), "requires sibling layout package")
class NavGate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.clock = {
            "fps": "30",
            "frames": 45,
            "chapters": [
                {"name": n, "start": i / 2}
                for i, n in enumerate(["开场", "视频", "结尾"])
            ],
        }
        self.source = self.root / "正文.json"
        self.source.write_text(json.dumps(self.clock))
        self.engine = tool()

    def make(self, view, settings, tag, modes=("inspect", "chapter", "inspect")):
        scenes = [
            dict(
                id=str(i), span=[i / 2, (i + 1) / 2], mode=mode, cue="test", exit="end"
            )
            for i, mode in enumerate(modes)
        ]
        layout = self.engine.compile_track(
            self.clock,
            scenes,
            view,
            "preview",
            self.engine.with_progress(self.engine.DEFAULTS[view], settings),
            [320, 180],
        )
        name = self.root / tag
        name.mkdir()
        spec = name / "版式.json"
        spec.write_text(json.dumps({view: layout}))
        overlay = name / "进度条.mov"
        cmd = [
            sys.executable,
            "-B",
            CUT / "scripts/progress_bar.py",
            self.source,
            "--canvas",
            view,
            "--profile",
            "preview",
            "--aroll",
            "320x180",
            "--duration",
            "1.5",
            "--semantic-layout",
            spec,
            "--output",
            overlay,
        ]
        subprocess.run(cmd, capture_output=True, text=True, check=True)
        bar = json.loads(overlay.with_suffix(".json").read_text())
        pd.check_render(overlay, bar, self.clock, pd._sha, settings, semantic=layout)
        return overlay, bar, layout

    def compose(self, path, bar, cover=0, *, clean=False):
        dest = path.parent / ("empty.mp4" if clean else "movie.mp4")
        box = bar["overlay"]
        base = f"color=c=white:s={bar['canvas']}:r=30:d=2"
        cmd = ["ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi", "-i", base]
        if not clean:
            cmd += [
                "-i",
                path,
                "-filter_complex",
                f"[1:v]setpts=PTS+{cover}/30/TB[nav];[0:v][nav]overlay={box['x']}:{box['y']}:format=yuv444,format=yuv420p[out]",
                "-map",
                "[out]",
            ]
        subprocess.run(
            [
                *cmd,
                "-frames:v",
                str(45 + cover),
                "-c:v",
                "libx264",
                "-threads",
                "3",
                "-preset",
                "veryfast",
                "-crf",
                "16",
                dest,
            ],
            check=True,
        )
        return dest

    def test_default_three_views_and_cover(self):
        styles = self.engine.PRESET["progress"]
        chosen = set()
        for view in self.engine.GEOMETRY:
            path, bar, layout = self.make(view, styles, view)
            chosen.add(bar["style"])
            if pb.PEOPLE:
                self.assertIn(bar["style"], pb.PEOPLE)
                self.assertEqual(bar["choreography"]["motions"], ["box"] * 3)
                self.assertEqual(
                    bar["binding"]["seed"],
                    self.source.with_suffix(".ip-seed").read_text().strip(),
                )
            else:
                self.assertEqual(bar["style"], "slim")
            for scene in layout["scenes"]:
                self.assertTrue(scene["show_nav"])
            if view == "horizontal":
                out = self.compose(path, bar, 1)
                res = pd.check_movie(
                    out,
                    path,
                    bar,
                    self.clock,
                    cover_frames=1,
                    semantic=layout,
                    settings=styles,
                )
                self.assertEqual(res["visible_frames"], 45)
                with self.assertRaises(ValueError):
                    pd.check_movie(
                        self.compose(path, bar, 1, clean=True),
                        path,
                        bar,
                        self.clock,
                        cover_frames=1,
                        semantic=layout,
                        settings=styles,
                    )
                with self.assertRaises(ValueError):
                    pd.check_movie(
                        out, path, bar, self.clock, semantic=layout, settings=styles
                    )
        self.assertEqual(len(chosen), 1)

    def test_requested_alternatives_and_active_frames(self):
        choices = [("slim", 15), ("none", 0), ("line", 15)]
        if pb.PEOPLE:
            choices.extend((key, 15) for key in pb.PEOPLE)
        for key, n in choices:
            settings = {"style": key, "visibility": "scene"}
            path, bar, layout = self.make(
                "vertical", settings, key, ["P4", "talk", "P5"]
            )
            self.assertEqual(bar["style"], key)
            clean = self.compose(path, bar, clean=True)
            result = pd.check_movie(
                self.compose(path, bar),
                path,
                bar,
                self.clock,
                settings=settings,
                semantic=layout,
                reference=clean,
                reference_sha256=pd._sha(clean),
            )
            self.assertEqual(result["visible_frames"], n)

    def variant(self, movie, name, graph, extra=(), frames=45):
        """Encode a real MP4 counterexample, leaving both reference files intact."""
        out = movie.with_name(name + ".mp4")
        subprocess.run(
            [
                "ffmpeg", "-v", "error", "-nostdin", "-i", movie, *extra,
                "-filter_complex", graph + ",format=yuv420p[v]", "-map", "[v]",
                "-frames:v", str(frames), "-c:v", "libx264", "-threads", "3",
                "-preset", "veryfast", "-crf", "15", out,
            ],
            check=True,
        )
        return out

    def test_reference_provenance_and_independent_cover_clocks(self):
        settings = dict(style="none", visibility="always")
        path, bar, layout = self.make("horizontal", settings, "offset")
        clean = self.compose(path, bar, clean=True)
        # This blue area belongs to the source, not a chapter layer. It only
        # appears during chapter 2, so even a one-frame shift would be detected.
        body = self.variant(
            clean, "moving",
            "[0:v]drawbox=x=132:y=90:w=540:h=72:t=fill:color=blue:"
            "enable='between(n,15,29)'",
        )
        covered = self.variant(
            body, "cover", "[0:v]tpad=start=1:start_mode=add:color=black", frames=46,
        )

        def check(movie, cover, ref, offset, digest):
            return pd.check_movie(
                movie, path, bar, self.clock, semantic=layout, settings=settings,
                cover_frames=cover, reference=ref, reference_sha256=digest,
                reference_cover_frames=offset,
            )

        for movie, cover, ref in ((covered, 1, body), (body, 0, covered)):
            result = check(movie, cover, ref, 1 - cover, pd._sha(ref))
            self.assertEqual(result["reference_checked_frames"], 45)
            self.assertEqual(result["visible_frames"], 0)
        with self.assertRaisesRegex(ValueError, "无轨底片"):
            check(covered, 1, body, 1, pd._sha(body))
        with self.assertRaisesRegex(ValueError, "待核"):
            check(covered, 1, body, 0, None)
        alias = self.root / "alias.mp4"
        alias.hardlink_to(body)
        with self.assertRaisesRegex(ValueError, "待核"):
            check(body, 0, alias, 0, pd._sha(alias))

    def test_production_manifest_binds_reference_to_view_and_clock(self):
        import production_check as production

        view = "vertical"
        settings = dict(style="none", visibility="always")
        overlay, bar, _ = self.make(view, settings, view, ("talk", "P4", "P5"))
        (self.root / "style.json").write_text(json.dumps({
            "progress": settings, "layouts": self.engine.DEFAULTS,
        }))
        clean = self.compose(overlay, bar, clean=True)
        movie = self.compose(overlay, bar, cover=1)
        item = {"navigation_reference": {
            "file": str(clean.relative_to(self.root)), "sha256": pd._sha(clean),
            "cover_offset": 0,
        }}

        def check(delivery):
            return production.verify_navigation(
                self.root, movie, view, self.clock, 1,
                **production.navigation_reference(self.root, delivery),
            )

        observed = check(item)
        self.assertEqual(observed["reference_sha256"], pd._sha(clean))
        self.assertEqual(observed["reference_checked_frames"], 45)
        for delivery in [{}, {"navigation_reference": {"file": clean.name}}]:
            with self.assertRaisesRegex(ValueError, "待核"):
                check(delivery)
        clean.write_bytes(movie.read_bytes())
        with self.assertRaisesRegex(ValueError, "待核.*摘要"):
            check(item)

    def decoded_ink(self, movie, box):
        # The fixtures have a white backing. Decode independently of check_movie
        # to prove the negative actually contains a rail at the intended time.
        x, y, w, h = (box[k] for k in ("x", "y", "w", "h"))
        raw = subprocess.check_output(
            [
                "ffmpeg", "-v", "error", "-i", movie,
                "-vf", f"crop={w}:{h}:{x}:{y}:exact=1,format=gray",
                "-f", "rawvideo", "-",
            ]
        )
        pixels = np.frombuffer(raw, np.uint8).reshape(45, h, w)
        return np.flatnonzero((pixels < 160).any(axis=(1, 2))).tolist()

    def test_hidden_and_visible_composites_all_views(self):
        for view in self.engine.GEOMETRY:
            with self.subTest(view=view):
                self.check_composites(view)

    def check_composites(self, view):
        fixtures = {}
        for name, style, visibility in (
            ("on", "line", "always"),
            ("slim", "slim", "always"),
            ("scene", "line", "scene"),
            ("off", "none", "always"),
            ("detail", "line", "scene"),
        ):
            settings = dict(style=style, visibility=visibility)
            modes = ("P4" if name == "detail" else "talk", "P4", "P5")
            track, bar, layout = self.make(view, settings, view + name, modes)
            fixtures[name] = (self.compose(track, bar), track, bar, layout, settings)
        person, overlay, bar, layout, settings = fixtures["on"]
        plain = self.compose(overlay, bar, clean=True)
        trusted = dict(reference=plain, reference_sha256=pd._sha(plain))
        report = dict(view=view, canvas=bar["canvas"], reference_sha256=pd._sha(plain))
        shape = pd.expected_bar(bar, self.clock, settings, layout)
        box = bar["overlay"]
        x, y, w, h = (box[k] for k in ("x", "y", "w", "h"))

        def check(name, movie=None, reference=trusted, failure=None, tag=None):
            original, track, meta, plan, policy = fixtures[name]
            movie = movie or original
            evidence = dict(sha256=pd._sha(movie))
            report[tag or name] = evidence
            try:
                result = pd.check_movie(
                    movie, track, meta, self.clock,
                    settings=policy, semantic=plan, **reference,
                )
            except ValueError as exc:
                if not failure:
                    raise
                self.assertRegex(str(exc), failure)
                evidence.update(passed=False, reason=str(exc))
                return
            self.assertIsNone(failure, f"{view} {tag} unexpectedly passed")
            self.assertTrue(result["passed"])
            self.assertEqual(result["checked_frames"], 45)
            expected = {"scene": 15, "off": 0}.get(name, 45)
            self.assertEqual(result["visible_frames"], expected)
            self.assertEqual(result["hidden_frames"], 45 - expected)
            self.assertEqual(result["reference_checked_frames"], 45 - expected)
            evidence.update(
                passed=True,
                visible=result["visible_frames"],
                hidden=result["hidden_frames"],
                reference_checked=result["reference_checked_frames"],
                peak_hidden_mae=result["peak_hidden_mae"],
            )

        for name, (movie, _, meta, _, _) in fixtures.items():
            ink = self.decoded_ink(movie, meta["overlay"])
            self.assertEqual(ink, list(range({"scene": 15, "off": 0}.get(name, 45))))
            check(name)
            report[name]["decoded_ink_frames"] = len(ink)

        slim = fixtures["slim"][0]
        check("on", plain, failure="人物", tag="missing")
        check("on", slim, failure="人物", tag="forced_slim")
        check("off", person, failure="残留.*0", tag="person_when_off")
        check("off", slim, failure="残留.*0", tag="slim_when_off")
        check("scene", person, failure="残留.*15", tag="person_in_hidden_scene")
        check("off", reference={}, failure="待核", tag="missing_reference")
        check("scene", reference={}, failure="待核", tag="scene_missing_reference")
        check("off", reference=dict(trusted, reference_sha256="0" * 64),
              failure="待核", tag="wrong_digest")
        check("off", person, reference=dict(reference=person, reference_sha256=pd._sha(person)),
              failure="待核", tag="self_reference")

        # Force the first chapter to remain highlighted, without changing the
        # actor's animation, its position or the underlying chapter timing.
        top = shape.rail_y + 6
        stale = self.variant(
            person, "stale",
            f"[0:v]split[base][source];[source]crop={w}:{h-top}:{x}:{y+top}:exact=1,"
            f"trim=end_frame=1,setpts=PTS-STARTPTS[still];"
            f"[base][still]overlay={x}:{y+top}:format=yuv444",
        )
        check("on", stale, failure="章.*15", tag="wrong_chapter")

        # From frame 15 replace only the actor with a yellow dot. Keep the
        # correct chapter names, highlight and advancing line in the movie.
        dot = Image.new("RGBA", (16, 16))
        ImageDraw.Draw(dot).ellipse((0, 0, 15, 15), fill="#FFCD00")
        dot_file = person.with_name("dot.png")
        dot.save(dot_file)
        replaced = self.variant(
            person, "yellow",
            f"[0:v]drawbox=x={x+5}:y={y+5}:w={w-10}:h={shape.rail_y-7}:"
            "t=fill:color=0xfff9ef:enable='gte(t,0.5)'[erased];"
            f"[erased][1:v]overlay=x='{x+shape.pad-8}+{shape.rail_length}*t/1.5':"
            f"y={y+shape.rail_y-9}:format=yuv444:enable='gte(t,0.5)'",
            extra=["-i", dot_file],
        )
        check("on", replaced, failure="人物.*15", tag="yellow_dot")

        # A line-only remnant may sit outside the 44 px slim slot. Test the
        # whole old actor lane and the very last frame, not just an average.
        slim_box = fixtures["slim"][2]["overlay"]
        for tag, at, enable in [
            ("line_only", slim_box["y"] + 20, "1"),
            ("last_frame", y + h - 8, "eq(n,44)"),
        ]:
            marked = self.variant(
                plain, tag, f"[0:v]drawbox=x={x+40}:y={at}:w={w-80}:"
                f"h=2:color=0x164472:t=fill:enable='{enable}'",
            )
            ink = self.decoded_ink(marked, box)
            self.assertEqual(ink, [44] if tag == "last_frame" else list(range(45)))
            check("off", marked, failure=f"残留.*{ink[0]}", tag=tag)
            report[tag]["decoded_ink_frames"] = len(ink)
        if os.environ.get("JACOB_NAV_REPORT") == "1":
            print(json.dumps(report, ensure_ascii=False), flush=True)

    def test_tampered_template_and_hidden_track(self):
        style = "pixel" if pb.PEOPLE else "line"
        settings = {"style": style, "visibility": "always"}
        path, bar, layout = self.make("horizontal", settings, "bad")
        for visibility in ("always", "scene"):
            altered = copy.deepcopy(layout)
            for scene in altered["scenes"]:
                scene["show_nav"] = False
            altered["navigation"]["visibility"] = visibility
            with self.assertRaises(ValueError):
                pd.check_render(
                    path,
                    bar,
                    self.clock,
                    pd._sha,
                    dict(settings, visibility=visibility),
                    semantic=altered,
                )
        with self.assertRaises(ValueError):
            pd.check_render(
                path,
                bar,
                self.clock,
                pd._sha,
                dict(settings, style="slim"),
                semantic=layout,
            )
        with self.assertRaises(ValueError):
            pd.check_render(
                path,
                dict(bar, style="none"),
                self.clock,
                pd._sha,
                settings,
                semantic=layout,
            )

    def test_swapped_movie_rejected_even_with_valid_overlay(self):
        keys = pb.PEOPLE[:2] if pb.PEOPLE else ("line", "slim")
        samples = []
        for key in keys:
            settings = dict(style=key, visibility="always")
            path, bar, track = self.make("horizontal", settings, key)
            samples.append((self.compose(path, bar), path, bar, track, settings))
        first = samples[0][0]
        _, path, bar, track, settings = samples[1]
        with self.assertRaises(ValueError):
            pd.check_movie(
                first, path, bar, self.clock, settings=settings, semantic=track
            )

    def test_nearest_frame_highlight_and_readability(self):
        from fractions import Fraction

        name = pb.PEOPLE[0] if pb.PEOPLE else "line"
        self.clock["chapters"][1]["start"] = 0.51
        self.source.write_text(json.dumps(self.clock))
        conf = dict(style=name, visibility="always")
        _, bar, track = self.make("vertical", conf, "aligned")
        shape = pd.expected_bar(bar, self.clock, conf, track)
        edge = track["backgrounds"][1]["start_frame"]
        self.assertEqual(
            pb.chapter_position(
                shape.starts, shape.duration, float(edge / Fraction(30))
            )[0],
            1,
        )
        self.assertGreaterEqual(shape.labels[0][1].size, 18)
