"""Portable CLI regression. All material and approvals are test-only fixtures."""
from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from hub_v2 import intake
from hub_v2.common import ROOT, VIEWS, digest, fingerprint, read, save
from hub_v2.tests.sample import fixture


def sandbox(root):
    """Create an isolated test package, never a release manifest or installation."""
    root.mkdir(mode=0o755)
    for name in ("LICENSE", "THIRD_PARTY_NOTICES.md", "requirements.txt"):
        shutil.copyfile(ROOT/name, root/name)
    (root/"VERSION").write_text("0.3.0\n")
    (root/"hub_v2").mkdir()
    for path in (ROOT/"hub_v2").glob("*.py"):
        shutil.copyfile(path, root/"hub_v2"/path.name)
    files = {}
    for path in root.rglob("*"):
        if path.is_file():
            path.chmod(0o644)
            files[path.relative_to(root).as_posix()] = digest(path)
        else:
            path.chmod(0o755)
    root.chmod(0o755)
    manifest = root/"modules.lock.json"
    save(manifest, dict(version="0.3.0", algorithm="sha256", files=files,
                        modes=dict.fromkeys(files, "100644")))
    manifest.chmod(0o644)
    return digest(manifest)


class Workflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = Path(cls.enterClassContext(TemporaryDirectory())).resolve()
        cls.src = cls.base/"input"
        fixture(cls.src)
        cls.source = read(cls.src/"source.json")
        cls.package = cls.base/"bare"
        cls.pin = sandbox(cls.package)

    def setUp(self):
        self.workspace = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.project = self.workspace/"project"

    def cli(self, *args, failure=None, pin=None, path=None):
        r = subprocess.run([sys.executable, "-I", "-B", self.package/"hub_v2/run.py",
                            "--lock-sha256", pin or self.pin, *args], text=True, capture_output=True,
                           cwd=self.workspace, env=dict(HOME=str(self.workspace),
                                                        PATH=path or os.environ["PATH"]))
        if failure is not None:
            self.assertNotEqual(r.returncode, 0, args)
            self.assertIn(failure, r.stderr)
            return
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def review(self, stage, previous, failure=None):
        path = self.workspace/"decision.json"
        save(path, dict(schema="review-v1", stage=previous["stage"], receipt=previous["receipt"],
                        reviewer="Regression", decision="approve", evidence="Synthetic sample"))
        return self.cli(stage, self.project, *([] if stage == "review" else ["--review"]),
                        path, "--approved", digest(path), failure=failure)

    def init(self):
        source = self.src/"source.json"
        return self.cli("init", self.project, source, "--authorized", digest(source))

    def test_fresh_tree_and_dependency(self):
        self.assertEqual(self.cli("verify")["version"], "0.3.0")
        self.cli("verify", pin="0"*64, failure="Untrusted")
        self.cli("verify", path=str(self.workspace), failure="Missing external")
        self.assertFalse((self.package/".git").exists())

    def test_added_empty_dir_and_hidden_files(self):
        p = self.package/"hub_v2/.other"
        p.mkdir()
        try:
            self.cli("verify", failure="Unexpected directory")
        finally:
            p.rmdir()
        p.write_text("unlisted")
        try:
            self.cli("verify", failure="Unexpected file")
        finally:
            p.unlink()

    def test_links_mode_missing_and_tampering(self):
        p = self.package/"hub_v2/common.py"
        backup = self.workspace/"safe"
        p.rename(backup)
        try:
            self.cli("verify", failure="Incomplete package")
            p.symlink_to(backup)
            self.cli("verify", failure="Unexpected file")
            p.unlink()
            p.hardlink_to(backup)
            self.cli("verify", failure="Unexpected file")
            p.unlink()
            shutil.copyfile(backup, p)
            p.chmod(0o755)
            self.cli("verify", failure="Unexpected file")
            p.chmod(0o644)
            p.write_text("raise RuntimeError()")
            self.cli("verify", failure="Unexpected file")
        finally:
            backup.replace(p)

    def test_preserve_old_project(self):
        self.project.mkdir(mode=0o700)
        old = self.project/"versions.lock"
        old.write_bytes(b"older")
        self.cli("status", self.project, failure="Unexpected project")
        self.cli("init", self.project, self.src/"source.json", failure="new, unoccupied")
        self.assertEqual(list(self.project.iterdir()), [old])
        self.assertEqual(old.read_bytes(), b"older")

    def test_sources_and_empty_results(self):
        self.init()
        for subject, window, purpose, expected in (
                ("weight", [47, 61], "Read the label", (1, 1)),
                ("weight", [0, 25], "Read the label", (1, 0)),
                ("weight", [47, 61], "Other", (1, 0)),
                ("other", [47, 61], "Read the label", (0, 0))):
            doc = dict(read(self.src/"query.json"), subject=subject,
                       source_frames=window, purpose=purpose)
            save(self.workspace/"request.json", doc)
            response = self.cli("query", self.project, self.workspace/"request.json")
            self.assertEqual((len(response["original"]), len(response["library"])), expected)
        doc["subject"] = "weight"
        found = intake.query(dict(self.source, index=[]), doc)
        self.assertEqual((len(found["original"]), len(found["library"])), (0, 1))

    def test_invalid_approval_expiry_and_origin(self):
        path = self.src/"source.json"
        self.cli("init", self.project, path, failure="authorized")
        self.cli("init", self.project, path, "--authorized", "f"*64, failure="approval")
        for key, value in [("project", "other"), ("scope", "another"), ("asset", "0"*64),
                           ("source_sha256", "1"*64), ("provider", "other"),
                           ("expires", datetime(2001, 1, 1, tzinfo=timezone.utc).isoformat())]:
            grant = dict(read(self.src/"permit.json"), **{key: value})
            changed = deepcopy(self.source)
            save(self.src/"other.json", grant)
            changed["assets"][0]["permit"] = dict(file="other.json", sha256=digest(self.src/"other.json"))
            with self.subTest(key=key), self.assertRaises(ValueError):
                intake.load(self.src, changed, True)
        self.assertFalse(self.project.exists())

    def test_missing_location_subjects_and_wrong_paths(self):
        for field in ("subjects", "data", "region", "asset_subjects", "third", "link", "escape"):
            changed = deepcopy(self.source)
            if field in ("subjects", "data"):
                del changed[field]
            elif field == "region":
                del changed["events"][1]["region"]
            elif field == "asset_subjects":
                del changed["assets"][0]["subjects"]
            elif field == "third":
                changed["subjects"][0]["visible"].extend(["host", "diagram"])
            elif field == "link":
                (self.src/"alias.mov").symlink_to(self.src/"source.mov")
                changed["file"] = "alias.mov"
            else:
                changed["file"] = "../input/source.mov"
            with self.subTest(field=field), self.assertRaises(ValueError):
                intake.load(self.src, changed, True)

    def test_input_replacement_and_stage_change(self):
        home = self.workspace/"copy"
        shutil.copytree(self.src, home, symlinks=True)
        path = home/"source.json"
        self.cli("init", self.project, path, "--authorized", digest(path))
        for name in ("screen.mp4", "source.mov", "permit.json", "source.json"):
            data = (home/name).read_bytes()
            (home/name).write_bytes(data + b"\n")
            self.cli("status", self.project, failure="chang")
            (home/name).write_bytes(data)
        stage = Path(self.cli("status", self.project)["path"])
        (stage/"source.json").write_text("{}")
        self.cli("status", self.project, failure="Changed")

    def test_h264_absent_square_and_anamorphic_aspect(self):
        for index, (vf, aspect) in enumerate([("null", "assumed-square-h264"),
                                               ("setsar=1", "1:1"), ("setsar=4/3", None)]):
            path = self.workspace/f"{index}.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-f", "rawvideo", "-pix_fmt",
                            "rgb24", "-s", "96x64", "-r", "30", "-i", "pipe:0", "-vf", vf,
                            "-c:v", "libx264", "-pix_fmt", "yuv420p", path],
                           input=bytes(96*64*3*4), check=True)
            info = dict(size=[96, 64], frames=4, sha256=digest(path))
            if aspect is None:
                with self.assertRaisesRegex(ValueError, "pixel aspect"):
                    intake._probe(path, info, False)
            else:
                self.assertEqual(intake._probe(path, info, False)["pixel_aspect"], aspect)

    def test_embedded_capture_rounding_in_both_directions(self):
        from hub_v2.framing import _screen_rect
        for sw, sh, w, h in [(1920, 1080, 548, 308), (548, 308, 1920, 1080)]:
            src = dict(size=[1920, 1080])
            asset = dict(id="screen", kind="screen", original=[0, 0, w, h], size=[sw, sh])
            self.assertEqual(_screen_rect(src, asset), (0, 0, w, h))
            with self.assertRaisesRegex(ValueError, "stretched"):
                _screen_rect(src, dict(asset, original=[0, 0, w, h-4]))

    def test_pixel_examples(self):
        from hub_v2.framing import _geometry
        for (w, h), (dw, dh) in [((194, 194), (758, 758)), ((548, 54), (2286, 225))]:
            region = [0, 0, w, h]
            pose = dict(crop=region, box=[0, 0, dw, dh])
            measured = _geometry("horizontal", dict(size=[3840, 2160], avoid=[]),
                                 dict(body=[1, 2]), dict(size=[w, h]), {}, pose, "detail",
                                 [region], [region] if w == 548 else [])
            self.assertEqual(measured["effective_pixels"], [w, h])
            self.assertEqual(measured["scale"], [dw/w, dh/h])

    def test_mixed_purposes_and_visual_handoff(self):
        from hub_v2.story import selection
        changed = deepcopy(self.source)
        asset = changed["assets"][0]
        asset.update(id="external", kind="visual", original=None, purposes=["Diagram"])
        path = self.src/"visual.json"
        save(path, dict(read(self.src/"permit.json"), provider="lemo-opuscar",
                        asset=fingerprint({k: v for k, v in asset.items() if k != "permit"})))
        asset["permit"] = dict(file=path.name, sha256=digest(path))
        changed["data"] = changed["data"][:1]
        intake.load(self.src, changed, True)
        clock = dict(source_frames=list(range(115)), events=changed["events"])
        shot = dict(id="D", body=[83, 115], asset="external", purpose="Diagram")
        self.assertEqual(selection(changed, clock, "vertical", shot)[1], list(range(40, 72)))
        with self.assertRaises(ValueError):
            selection(changed, clock, "vertical", dict(shot, purpose="Demo"))
        with self.assertRaises(ValueError):
            selection(changed, clock, "vertical", dict(shot, body=[61, 63]))

    def test_real_delivery_and_retired_reviews(self):
        self.init()
        p = self.cli("pace", self.project, self.src/"pace.json")
        self.assertFalse(list(self.project.rglob("*.mp4")))
        self.review("cut", dict(p, receipt="0"*64), "Stale")
        self.cli("cut", self.project, "--review", self.workspace/"decision.json",
                 "--approved", "a"*64, failure="digest")
        c = self.review("cut", p)
        clock = read(Path(c["path"])/"clock.json")
        self.assertEqual(clock["samples"], 184000)
        self.assertEqual(clock["source_frames"][43:75], list(range(83, 115)))
        s = self.cli("story", self.project, self.src/"story.json")
        board = read(Path(s["path"])/"result.json")
        self.assertEqual([len(board["views"][v]) for v in VIEWS], [2, 4, 3])
        self.cli("framing", self.project, self.src/"framing.json", failure="prerequisite")
        self.review("review", s)
        f = self.cli("framing", self.project, self.src/"framing.json")
        r = self.review("render", f)
        result = read(Path(r["path"])/"result.json")
        for view in VIEWS:
            self.assertEqual(result["views"][view]["audio"]["samples"], 184000)
        t = self.cli("readback", self.project)
        frames = read(Path(t["path"])/"result.json")["frames"]
        checks = []
        for row in frames:
            self.assertNotIn("fields", row)
            fields = None if row["frame"] < 43 else dict(object="BOX", value="24",
                                                         unit="kg", constraint="MAX")
            checks.append(dict(file=row["file"], sha256=row["sha256"], seen=True, result="pass",
                               observation="Synthetic check", fields=fields))
        doc = dict(schema="reading-v1", receipt=t["receipt"], reviewer="Regression", role="agent",
                   checks=checks)
        path = self.workspace/"reading.json"
        for unit in ("", "lb", "kg"):
            checks[-1]["fields"]["unit"] = unit
            save(path, doc)
            self.cli("readback", self.project, "--record", path, "--approved", digest(path),
                     failure=None if unit == "kg" else "Recheck")
        self.assertEqual(self.cli("status", self.project)["device"], "unverified")
        change = read(self.src/"story.json")
        change["views"]["vertical"][-1]["asset"] = "original"
        save(self.workspace/"edit.json", change)
        updated = self.cli("story", self.project, self.workspace/"edit.json")
        self.assertEqual(updated["active"]["cut"], c["active"]["cut"])
        self.assertEqual(read(Path(updated["path"])/"changes.json"),
                         [dict(view="vertical", shot="V4", body=[95, 115])])
        self.review("review", s, "Stale")
        self.review("review", updated)
        wrong = read(self.src/"framing.json")
        wrong["views"]["vertical"]["items"][1]["reason"] = "unrelated"
        save(self.workspace/"wrong.json", wrong)
        self.cli("framing", self.project, self.workspace/"wrong.json", failure="unrelated")
        refreshed = self.cli("framing", self.project, self.src/"framing.json")
        self.assertNotEqual(refreshed["receipt"], f["receipt"])
        self.review("render", f, "Stale")
        updated_pace = read(self.src/"pace.json")
        updated_pace["mode"] = "original"
        updated_pace["sections"][1:] = updated_pace["sections"][1:][::-1]
        save(self.workspace/"original.json", updated_pace)
        reset = self.cli("pace", self.project, self.workspace/"original.json")
        self.assertEqual(set(reset["active"]), {"init", "pace"})
        self.review("cut", p, "Stale")
        self.review("render", f, "prerequisite")
