"""Exercise the public CLI with synthetic video, Studio art and an isolated local library."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from PIL import Image


COVER = Path(__file__).resolve().parents[1]
PRODUCTION = COVER.parent / "jacob-video-production/scripts"
CLI = COVER / "tools/cover_workshop.py"
CONTRACT = PRODUCTION / "cover_contract.py"
ROTATE = PRODUCTION / "cover_rotation.py"


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Workshop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.home = Path(cls.temp.name)
        cls.demo = cls.home/"short.mp4"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=duration=1:size=320x180:rate=15", "-threads", "2",
                        "-c:v", "libx264", cls.demo], check=True)

    def setUp(self):
        case = tempfile.TemporaryDirectory(dir=self.home)
        self.addCleanup(case.cleanup)
        self.root = Path(case.name)
        self.state = self.root/"state"
        self.packs = self.state/"cover/packs"
        self.src = self.root/"source"
        self.analysis = self.root/"analysis.json"
        save(self.analysis, {"board": load(COVER/"config.example.json")["board"]})
        self.common = ["--video", self.demo, "--analysis", self.analysis, "--title", "一起做", "小样片"]
        self.env = dict(os.environ, HOME=str(self.root), JACOB_STATE_ROOT=str(self.state),
                        JACOB_HUB_OFFLINE="1", JACOB_CONTENT_ROOT=str(self.root/"works"))
        shutil.copytree(COVER/"styles/studio", self.src)

    def call(self, *args, tool=CLI, ok=True):
        cmd = [sys.executable, "-B", tool, *args]
        result = subprocess.run(cmd, env=self.env, cwd=self.root, timeout=100,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0 if ok else 2, (cmd, result.stdout, result.stderr))
        if not ok:
            return result.stderr or result.stdout
        return json.loads(result.stdout) if tool == CLI else result.stdout

    def install(self, name="first", **kwargs):
        return self.call("import", self.src, "--name", name, "--authorized", **kwargs)

    def test_cv02_install_two_authorized_packs(self):
        self.call("import", self.src, "--name", "first", ok=False)
        self.assertFalse(self.packs.exists())
        (self.src/"notes.txt").write_text("unrelated")
        self.install()
        self.assertFalse((self.packs/"first/notes.txt").exists())
        self.install(ok=False)
        (self.src/"bg-9x16.png").unlink()
        Image.new("RGB", (960, 1280), "#abdfff").save(self.src/"bg-3x4.png")
        self.install("second")
        self.assertEqual(json.loads(self.call(self.demo, tool=ROTATE))["style"], "second")
        self.call("prepare", *self.common, "--style", "second", "--confirm-title", "--output", "final")
        self.call("render", "final", tool=CONTRACT)
        self.call("verify", "final", tool=CONTRACT)
        assets = load(self.root/"final/封面验收.json")["assets"]
        self.assertEqual(assets["3x4"], assets["9x16"])
        self.call(self.demo, "--covers", "final", "--record", "second", "--chosen", tool=ROTATE)
        self.assertEqual(json.loads(self.call(self.demo, tool=ROTATE))["style"], "second")
        self.call("import", self.src, "--name", "../bad", "--authorized", ok=False)
        (self.src/"portrait.png").unlink()
        (self.src/"portrait.png").symlink_to(COVER/"styles/studio/portrait.png")
        self.install("linked", ok=False)

    def test_cv02_only_studio_builtin_and_no_directory_links(self):
        # Exercise a copied tool directory, leaving the real library untouched.
        module = self.root/"bundle/skills/jacob-cover"
        shutil.copytree(COVER/"tools", module/"tools")
        scripts = module.parent/"jacob-video-production/scripts"
        scripts.mkdir(parents=True)
        shutil.copyfile(CONTRACT, scripts/CONTRACT.name)
        shutil.copytree(self.src, module/"styles/injected")
        tool = module/"tools/cover_workshop.py"
        def reject(style):
            result = self.call("preflight", "--video", self.demo, "--title", "第一行", "第二行",
                               "--style", style, tool=tool, ok=False)
            self.assertIn("风格", result)
        reject("injected")
        (module/"styles/studio").symlink_to(self.src, target_is_directory=True)
        reject("studio")
        (module/"styles/other").symlink_to(self.src, target_is_directory=True)
        reject("other")
        self.install()
        (self.packs/"copy").symlink_to(self.packs/"first", target_is_directory=True)
        reject("copy")
        shutil.copytree(self.src, self.packs/"unregistered")
        message = self.call("preflight", "--video", self.demo, "--title", "第一行", "第二行",
                            "--style", "unregistered", tool=tool, ok=False)
        self.assertIn("授权清单", message)
        self.packs.rename(self.packs.with_name("real"))
        self.packs.symlink_to(self.packs.with_name("real"), target_is_directory=True)
        reject("first")

    def test_cv06_compare_draft_only(self):
        self.install()
        Image.new("RGB", (1280, 960), "#cfddff").save(self.src/"bg-4x3.png")
        self.install("second")
        self.call("compare", *self.common, "--styles", "first", "first", "--output", "duplicates", ok=False)
        result = self.call("compare", *self.common, "--styles", "first", "second", "--output", "compare")
        self.assertFalse(result["recorded"])
        self.assertFalse((self.state/"cover/pipeline_styles.json").exists())
        self.assertFalse((self.state/"cover/style_rotation.json").exists())
        preview = self.root/"compare"
        self.assertTrue((preview/"compare.png").is_file())
        for style, i in zip(("first", "second"), ("1", "2")):
            cfg = load(preview/i/"config.json")
            self.assertEqual(cfg["style"], style)
            self.assertEqual(cfg["title_raw"], "一起做小样片")
            self.assertEqual(len(list((preview/i).glob("正式封面_*.png"))), 4)
            self.assertFalse((preview/i/"封面验收.json").exists())
            self.call("verify", preview/i, tool=CONTRACT, ok=False)
            self.call(self.demo, "--covers", preview/i, "--record", style, "--chosen", tool=ROTATE, ok=False)
        self.assertNotEqual(digest(preview/"1/正式封面_4x3.png"), digest(preview/"2/正式封面_4x3.png"))

    def test_cv07_preflight_collects_missing_and_invalid(self):
        (self.src/"font.ttf").unlink()
        (self.src/"bg-3x4.png").unlink()
        (self.src/"bg-4x3.png").write_bytes(b"bad")
        issues = self.call("preflight", "--from-pack", self.src, "--video", "missing.mp4", ok=False)
        for problem in ("原片", "标题", "bg-3x4.png", "bg-4x3.png", "font.ttf"):
            self.assertIn(problem, issues)
        result = self.call("preflight", "--video", self.demo, "--title", "想学", "配色")
        self.assertTrue(result["ready"])
        self.assertFalse(result["title_confirmed"])
        self.assertEqual(result["video"]["width"], 320)
        self.assertFalse(self.state.exists())

    def test_cv08_subtitle_or_topic_offline(self):
        (self.root/"demo.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\n演示画面\n", encoding="utf-8")
        for args in (("--topic", "演示画面"), ("--subtitle", "demo.srt")):
            result = self.call("titles", *args)
            self.assertTrue(result["draft"])
            self.assertEqual(len({tuple(x) for x in result["candidates"]}), 3)
            self.assertTrue(all(x[0] == "演示画面" and len(x) == 2 for x in result["candidates"]))
        self.call("prepare", *self.common, "--output", "draft")
        self.call("render", "draft", tool=CONTRACT, ok=False)
        self.assertFalse((self.root/"draft/封面验收.json").exists())

    def test_cv09_analysis_validation(self):
        self.call("prepare", *self.common, "--output", "valid")
        cfg = load(self.root/"valid/config.json")
        self.assertEqual(cfg["board"], load(self.analysis)["board"])
        self.assertEqual(set(cfg["aspects"]), {"4x3", "3x4", "16x9", "9x16"})
        self.assertEqual(cfg["video_sha256"], digest(self.demo))
        for invalid in ({"board": cfg["board"], "title_source": "author"},
                        {"board": dict(cfg["board"], rows=[["1", "太长了", "问题"]])},
                        {"board": dict(cfg["board"], background="untrusted")},
                        {"board": {"type": "diagram", "shape": "custom", "header": "禁止覆盖"}}):
            save(self.analysis, invalid)
            self.call("prepare", *self.common, "--output", "rejected", ok=False)
            self.assertFalse((self.root/"rejected").exists())

    def test_cv09_diagram_structure_and_real_render(self):
        def board(shape, content):
            return dict(type="diagram", header="流程示意", shape=shape, content=content)

        good = board("loopline", {"nodes": ["输入", "操作", "结果"]})
        save(self.analysis, {"board": good})
        self.call("prepare", *self.common, "--confirm-title", "--output", "diagram")
        spec = self.root/"diagram/config.json"
        cfg = load(spec)
        for malformed in (
            board("loopline", {"nodes": []}),
            board("loopline", {"nodes": ["输入", " "]}),
            board("loopline", {"nodes": "重复"}),
            board("loopline", {"nodes": ["词"]*7}),
            board("loopline", {"nodes": ["A","B","C","D","E"], "loop": {"from": 0, "to": 5}}),
            board("split", {"root": "起点", "lanes": [{"label": "一"}]}),
            board("arrows3", {"root": "起点", "lanes": [{"label": ""}]*3}),
            board("funnel", {"top": ["甲", "乙"], "bands": []}),
            board("balance", {"left": {"label": "甲"}, "right": {}}),
        ):
            save(self.analysis, {"board": malformed})
            self.call("prepare", *self.common, "--confirm-title", "--output", "invalid", ok=False)
            self.assertFalse((self.root/"invalid").exists())
        bad = board("loopline", {"nodes": []})
        save(spec, dict(cfg, board=bad))
        self.assertIn("关系图", self.call("render", "diagram", tool=CONTRACT, ok=False))
        self.assertFalse((self.root/"diagram/封面验收.json").exists())
        save(spec, cfg)
        self.call("render", "diagram", tool=CONTRACT)
        self.call("verify", "diagram", tool=CONTRACT)
        self.assertEqual(len(list((self.root/"diagram").glob("正式封面_*.png"))), 4)
        save(spec, dict(cfg, board=bad))
        self.assertIn("关系图", self.call("verify", "diagram", tool=CONTRACT, ok=False))

    def test_cv10_selection_record_and_pixel_binding(self):
        from PIL.PngImagePlugin import PngInfo

        self.call("evidence", "--video", self.demo, "--output", "selected",
                  "--at", "0.4", "--rect", "12", "16", "160", "80")
        save(self.analysis, {"board": {"type": "evidence", "header": "原片选区"}})
        args = [*self.common, "--confirm-title", "--evidence", "selected", "--confirm-crop"]
        stable = self.root/"selected/evidence.json"
        original = stable.read_bytes()
        selection = load(stable)
        bad = ({"seek_seconds": 12}, {"rect": [310, 170, 160, 80]},
               {"seek_seconds": 0.401}, {"rect": [14, 16, 160, 80]},
               {"frame_size": [320, 170]}, {"seek_seconds": True}, {"rect": [12, 16, 160.0, 80]})
        for patch in bad:
            save(stable, dict(selection, **patch))
            self.call("prepare", *args, "--output", "invalid", ok=False)
            self.assertFalse((self.root/"invalid").exists())
        stable.write_bytes(original)
        image = self.root/"selected/crop.png"
        data = image.read_bytes()
        # A replaced PNG can carry the original metadata and a refreshed file digest.
        with Image.open(image) as img:
            metadata = PngInfo()
            metadata.add_text("selection", img.info["selection"])
        Image.new("RGB", (160, 80), "blue").save(image, pnginfo=metadata)
        save(stable, dict(selection, crop_sha256=digest(image)))
        self.assertIn("像素", self.call("prepare", *args, "--output", "invalid", ok=False))
        image.write_bytes(data)
        stable.write_bytes(original)
        self.call("prepare", *args, "--output", "art")
        cfg_file = self.root/"art/config.json"
        cfg = load(cfg_file)
        for patch in bad[:4]:
            save(cfg_file, dict(cfg, board=dict(cfg["board"], **patch)))
            self.assertIn("裁区", self.call("render", "art", tool=CONTRACT, ok=False))
            self.assertFalse((self.root/"art/封面验收.json").exists())
        save(cfg_file, cfg)
        self.call("render", "art", tool=CONTRACT)
        self.call("verify", "art", tool=CONTRACT)
        record = load(self.root/"art/封面验收.json")["evidence"]
        for key in ("seek_seconds", "rect", "video_sha256", "crop_sha256", "frame_size"):
            self.assertEqual(record[key], selection[key])
        save(stable, dict(selection, seek_seconds=0.401))
        self.assertIn("裁区", self.call("verify", "art", tool=CONTRACT, ok=False))
        stable.write_bytes(original)
        save(cfg_file, dict(cfg, board=dict(cfg["board"], rect=[14, 16, 160, 80])))
        self.assertIn("裁区", self.call("verify", "art", tool=CONTRACT, ok=False))

    def test_cv10_candidate_and_explicit_crop(self):
        result = self.call("evidence", "--video", self.demo, "--output", "auto")
        self.assertGreater(len(result["samples"]), 1)
        self.assertFalse(result["confirmed"])
        self.call("evidence", "--video", self.demo, "--output", "bad", "--rect", "0", "0", "321", "80", ok=False)
        self.call("evidence", "--video", self.demo, "--output", "bad", "--at", "12", ok=False)
        cut = self.call("evidence", "--video", self.demo, "--output", "selected",
                        "--at", "0.4", "--rect", "12", "16", "160", "80")
        self.assertEqual(cut["seek_seconds"], .4)
        crop = self.root/"selected/crop.png"
        with Image.open(crop) as im:
            self.assertEqual(im.size, (160, 80))
        save(self.analysis, {"board": {"type": "evidence", "header": "原片节选"}})
        args = [*self.common, "--confirm-title", "--evidence", "selected"]
        self.call("prepare", *args, "--output", "bad", ok=False)
        self.call("prepare", *args, "--confirm-crop", "--output", "art")
        spec = self.root/"art/config.json"
        verified = load(spec)
        self.assertEqual(verified["board"]["rect"], [12, 16, 160, 80])
        for field in ("crop_confirmed", "evidence_sha256"):
            invalid = load(spec)
            del invalid["board"][field]
            save(spec, invalid)
            self.assertIn("裁区", self.call("render", "art", tool=CONTRACT, ok=False))
            self.assertFalse((self.root/"art/封面验收.json").exists())
            save(spec, verified)
        saved = crop.read_bytes()
        Image.new("RGB", (160, 80)).save(crop)
        self.assertIn("裁区", self.call("render", "art", tool=CONTRACT, ok=False))
        crop.write_bytes(saved)
        self.call("render", "art", tool=CONTRACT)
        Image.new("RGB", (160, 80)).save(crop)
        self.call("prepare", *args, "--confirm-crop", "--output", "swap", ok=False)
        self.call("verify", "art", tool=CONTRACT, ok=False)

    def test_cv16_icons_require_selection(self):
        self.assertEqual(self.call("icons", "--title", "一起做", "小样片")["suggestions"], [])
        (self.src/"icons").mkdir()
        keywords = {"a.png": ["小样片"], "b.png": ["小样片"]}
        for key, color in zip(keywords, ("red", "blue")):
            Image.new("RGBA", (36, 36), color).save(self.src/"icons"/key)
        save(self.src/"style.json", dict(load(self.src/"style.json"), icon_keywords=keywords))
        self.install()
        styles = ["--style", "first"]
        picks = self.call("icons", *styles, "--title", "一起做", "小样片")
        self.assertEqual(picks, {"suggestions": ["a.png", "b.png"], "confirmed": []})
        self.assertEqual(self.call("prepare", *self.common, *styles, "--output", "draft")["icons"], [])
        self.call("prepare", *self.common, *styles, "--output", "bad", "--confirm-icon", "missing.png", ok=False)
        out = self.call("prepare", *self.common, *styles, "--confirm-title", "--output", "final",
                        "--confirm-icon", "b.png")
        self.assertEqual(out["icons"], ["b.png"])
        self.assertEqual(out["title_raw"], "一起做小样片")
        self.call("render", "final", tool=CONTRACT)
        self.assertIn("icon-0", load(self.root/"final/封面验收.json")["assets"])

    def test_cv20_pre_render_and_post_receipt_changes(self):
        record = self.install()
        save(self.root/"check.json", dict(record["files"], **{"font.ttf": "invalid"}))
        self.call("import", self.src, "--name", "bad", "--authorized", "--manifest", "check.json", ok=False)
        self.call("prepare", *self.common, "--style", "first", "--confirm-title", "--output", "art")
        img = self.packs/"first/bg-4x3.png"
        original = img.read_bytes()
        Image.new("RGB", (1280, 960), "#123abc").save(img)
        self.assertIn("bg-4x3.png", self.call("render", "art", tool=CONTRACT, ok=False))
        self.assertFalse((self.root/"art/封面验收.json").is_file())
        img.write_bytes(original)
        self.call("render", "art", tool=CONTRACT)
        Image.new("RGB", (1280, 960), "#555555").save(img)
        self.assertIn("bg-4x3.png", self.call("verify", "art", tool=CONTRACT, ok=False))

    def test_cv23_tone_copy_and_contrast(self):
        self.install()
        original = self.packs/"first/bg-4x3.png"
        prior = digest(original)
        cmd = ("tone", "--style", "first", "--name", "lit", "--minimum", "3", "--authorized")
        result = self.call(*cmd)
        newer = self.packs/"lit/bg-4x3.png"
        self.assertTrue(all(x["after"] >= 3 for x in result["contrast"].values()))
        self.assertNotEqual(digest(newer), prior)
        with Image.open(original) as a, Image.open(newer) as b:
            self.assertEqual(a.getpixel((100, 800)), b.getpixel((100, 800)))
        self.call(*cmd, ok=False)
        self.assertEqual(digest(original), prior)
        self.assertEqual(digest(newer), result["files"]["bg-4x3.png"])
        self.assertEqual(digest(self.src/"bg-4x3.png"), prior)


if __name__ == "__main__":
    unittest.main()
