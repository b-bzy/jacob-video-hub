"""Offline integration tests, including a real Git push to an ephemeral bare repository."""
import contextlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import assets
import backup
import jacob_publish as publish
import project as pr



def cli(*args):
    buf = io.StringIO()
    with patch.object(sys, "argv", ["publish", *map(str, args)]), contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        code = publish.main()
    return code, buf.getvalue()


def tree(work):
    return [(p.relative_to(work), p.stat().st_mtime_ns, pr.sha256(p) if p.is_file() else None)
            for p in sorted(work.rglob("*"))]


def command(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT).strip()


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        cfg = patch.object(backup, "CONFIG", self.root / "config/github.json")
        cfg.start()
        self.addCleanup(cfg.stop)
        self.run_ok("--root", self.root, "--new", "测试", "--date", "2026-01-01")
        self.work = self.root / "2026-01-01|制作中-测试"
        self.base = self.work / pr.PROCESS

    def run_ok(self, *args):
        status, message = cli(*args)
        self.assertEqual(status, 0, message)
        return message

    def test_read_only_and_drafts(self):
        (self.work / "小样_竖屏版-旧.mp4").write_bytes(b"bad")
        before = tree(self.root)
        self.run_ok(self.work)
        self.assertEqual(before, tree(self.root))
        self.run_ok(self.work, "--local-only", "--apply", "--title", "标题", "--body", "第一段\n\n第二段", "--tags", "甲，#乙,甲")
        self.assertEqual(set(self.work.iterdir()), {self.base, self.work / pr.RELEASE})
        path = self.base / pr.PACK
        text = path.read_text().replace("[ ] B站", "[x] B站")
        path.write_text(text)
        self.run_ok(self.work, "--apply", "--local-only")
        self.assertEqual(path.read_text(), text)
        self.assertIn("#甲 #乙", text)
        self.assertNotIn("小样", text)
        self.assertEqual(cli(self.work, "--publish", "--local-only")[0], 1)
        self.assertTrue(self.work.exists())
        self.assertEqual(cli("--new", "测试", "--root", self.root)[0], 1)
        self.assertEqual(cli(self.root, "--apply", "--local-only")[0], 1)

    def test_conflicts_and_links(self):
        (self.work / "01_稿件").mkdir()
        (self.work / "01_稿件/分镜.md").touch()
        (self.base / "01_稿件/分镜.md").touch()
        self.assertEqual(cli(self.work, "--apply", "--local-only")[0], 1)
        (self.work / "01_稿件/分镜.md").unlink()
        self.run_ok(self.work, "--apply", "--local-only")
        self.assertFalse((self.work / "01_稿件").exists())
        (self.base / "链接").symlink_to(self.root)
        self.assertEqual(cli(self.work, "--apply", "--local-only")[0], 1)
        for bad in ("../file", "abc|def", "a/b"):
            self.assertEqual(cli("--new", bad, "--root", self.root)[0], 1)

    def test_github_setup_and_redaction(self):
        self.assertEqual(backup.repository("https://github.com/example/videos.git"), "example/videos")
        self.assertEqual(backup.repository("git@github.com:example/videos.git"), "example/videos")
        for url in ("http://github.com/a/b", "https://evil.org/a/b", "https://" + "demo@github.com/a/b",
                    "a/b/extra", "a/b?secret=x", "file:///test", "a/.."):
            with self.assertRaises(backup.BackupError):
                backup.repository(url)
        backup.save("example/video")
        self.assertEqual(backup.configured(), "example/video")
        self.assertEqual(backup.CONFIG.stat().st_mode & 0o777, 0o600)
    def test_preserve_old_project_manifest_only(self):
        legacy = self.root / "制作中|旧项目-2026-01-01"
        (legacy / "04_发布材料").mkdir(parents=True)
        draft = legacy / pr.PACK
        text = "## 标题\n标题\n## 正文\n请保留我的稿件\n## 标签\n#剪辑\n## 文件\n"
        draft.write_text(text)
        self.run_ok(legacy, "--manifest-only")
        self.assertFalse((legacy / pr.PROCESS).exists())
        self.assertTrue(draft.with_name("上传清单.json").exists())
        self.assertEqual(draft.read_text(), text)
        self.assertIn("请保留我的稿件", (legacy / pr.RELEASE).read_text())
        self.assertNotIn("## 文件", (legacy / pr.RELEASE).read_text())
        self.assertTrue(legacy.exists())

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires ffmpeg and ffprobe")
    def test_offline_backup_and_retry(self):
        remote = self.root / "remote.git"
        command("git", "init", "--bare", str(remote))
        command("git", "init", str(self.root))
        (self.root / "unrelated.txt").write_text("must not ship")
        command("git", "-C", self.root, "add", "unrelated.txt")
        staged = command("git", "-C", self.root, "ls-files", "--stage")
        (self.base / "01_稿件" / "剪辑稿.md").write_text("分镜")
        (self.base / ".env").write_text("secret")
        with patch("sys.stdin.isatty", return_value=False):
            with patch.object(backup, "inspect", side_effect=AssertionError("network access")):
                self.assertEqual(cli(self.work, "--apply")[0], 0)
        for name, dimensions in zip((*pr.videos("测试"), *pr.COVERS.values()),
                                    ("640x360", "360x640", "300x400", "400x300", "640x360")):
            command("ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=red:s="+dimensions,
                    "-frames:v", "1", self.work / name)
        backup.save("example/backup", "selected")
        with patch.object(backup, "remote", return_value=str(remote)):
            self.run_ok(self.work, "--title", "本地测试", "--body", "正文", "--tags", "剪辑")
            check = ["git", "-C", remote]
            def head():
                return command(*check, "rev-parse", backup.BRANCH)
            first = head()
            self.assertIn("远端内容一致", self.run_ok(self.work, "--apply"))
            self.assertEqual(first, head())
            incoming = self.base / "01_稿件" / "新增分镜.md"
            incoming.write_text("画面安排")
            self.assertIn("远端内容一致", self.run_ok(self.work, "--apply"))
            self.assertEqual(first, head())
            (self.base / "初始文件").mkdir()
            (self.base / "初始文件/起始稿.md").write_text("演讲提纲")
            self.assertIn("已同步", self.run_ok(self.work, "--apply"))
            second = head()
            self.assertNotEqual(first, second)
            self.run_ok(self.work, "--body", "更新")
            self.assertNotEqual(second, head())
            names = command(*check, "-c", "core.quotePath=false", "ls-tree", "-r", "--name-only", backup.BRANCH)
            paths = [Path(n) for n in names.splitlines()]
            self.assertEqual({p.name for p in paths if len(p.parts) == 3},
                             {pr.RELEASE, *pr.videos("测试"), *pr.COVERS.values()})
            self.assertFalse(any(pr.PROCESS in p.parts for p in paths))
            self.assertTrue(any(str(p).endswith("初始文件/起始稿.md") for p in paths))
            self.assertFalse(any(p.name in {".env", "unrelated.txt"} for p in paths))
            self.assertEqual(staged, command("git", "-C", self.root, "ls-files", "--stage"))
            with patch.object(backup, "inspect", side_effect=backup.BackupError("SSH unavailable")):
                status, _ = cli(self.work, "--body", "重试")
                self.assertEqual(status, 2)
            self.assertIn("已同步", self.run_ok(self.work, "--apply"))

    def test_new_work_and_catalogue(self):
        self.run_ok("--root", self.root, "--new", "新作品", "--date", "2026-01-02")
        work = self.root / "2026-01-02|制作中-新作品"
        self.assertEqual(list(work.iterdir()), [work / pr.PROCESS])
        rel = "过程文件/01_稿件/分镜.md"
        (work / rel).write_text("演示")
        lib = self.root / assets.LIB
        # Like "assets.py suggest", collect before querying the read-only catalogue.
        self.assertFalse(assets.search(lib, "分镜", work))
        assets.collect(work)
        self.assertFalse(assets.search(lib, "分镜", self.work))
        self.assertTrue(assets.search(lib, "分镜", work))
        assets.collect(work, picks=[rel], tags="排版")
        self.assertEqual(len(assets.search(lib, "排版", self.work)), 1)
        (work / rel).unlink()
        self.assertTrue(Path(assets.search(lib, "排版", self.work)[0]["file"]).exists())
        (self.base / "01_稿件" / "password.txt").write_text("test")
        assets.collect(self.work)
        self.assertEqual(len(assets.index_at(lib)), 1)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires ffmpeg and ffprobe")
    def test_three_canvas_delivery(self):
        from PIL import Image

        covers = self.base / "03_封面文件"
        for cover_ratio, shape in (("4x3", (128, 96)), ("3x4", (96, 128)), ("16x9", (128, 72)), ("9x16", (90, 160))):
            Image.new("RGB", shape, "blue" if cover_ratio=="9x16" else "coral").save(covers / f"正式封面_{cover_ratio}.png")
        args = [sys.executable, str(ROOT / "scripts/finalize_media.py"), str(self.work),
                "--cover-title", "三个画幅", "--covers", str(covers),
                "--approved-vertical-sha256", pr.sha256(covers / "正式封面_9x16.png")]
        inputs = {}
        for direction, shape in (("horizontal", "160x90"), ("vertical", "90x160"),
                                 ("xiaohongshu", "96x128")):
            source = self.root / f"{direction}.mp4"
            command("ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    f"testsrc2=size={shape}:rate=25", "-t", "0.4", "-c:v", "libx264", str(source))
            inputs[direction] = source
            args.extend([f"--{direction}", str(source)])
        mistaken_file = self.root / "误放_小红书3x4版.mp4"
        shutil.copyfile(inputs["vertical"], mistaken_file)
        with self.assertRaises(ValueError):
            publish.check_files([mistaken_file])
        command(*args)
        saved = pr.finalization(self.work)["opening"]["vertical"]
        self.assertEqual(saved["frame_source"],"正式封面_9x16.png")
        self.assertTrue(saved["cover"].endswith("_3x4.png"))
        self.assertEqual(saved["artwork_sha256"], pr.sha256(covers/"正式封面_9x16.png"))
        self.run_ok(self.work, "--manifest-only")
        manifest = json.loads((self.base / pr.PACK.with_name("上传清单.json")).read_text())
        self.assertEqual(len(manifest["files"]), 6)
        self.assertEqual(len(manifest["platforms"]), 6)
        portrait = manifest["platforms"]["小红书"][0]
        detail = manifest["video_details"][portrait]
        self.assertEqual((detail["width"], detail["height"], detail["fps"]), (96, 128, "25/1"))
        self.assertFalse(detail["meets_canvas_target"])
        locked, message = cli(self.work, "--manifest-only", "--require-uhd")
        self.assertEqual(locked, 1)
        self.assertIn("目标 3840×2160", message)
        for platform, ratio in (("小红书", "3:4"), ("视频号", "3:4"), ("抖音", "9:16"),
                                ("B站", "16:9"), ("YouTube", "16:9"), ("X", "9:16")):
            self.assertEqual(manifest["video_aspects"][manifest["platforms"][platform][0]], ratio)
        self.assertEqual(manifest["platforms"]["视频号"], manifest["platforms"]["小红书"])
        self.assertEqual(manifest["platforms"]["X"], manifest["platforms"]["抖音"][:1])
        self.assertEqual(manifest["platform_formats"]["X"]["cover_source"], "video_first_frame")
        self.assertEqual(manifest["platform_formats"]["X"]["web_upload_copy"],
                         {"width": 720, "height": 1280, "fps": 30})
        self.assertNotIn("快手", manifest["platforms"])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires ffmpeg and ffprobe")
    def test_legacy_migration_replace_publish(self):
        for sub in self.base.iterdir():
            sub.rename(self.work / sub.name)
        self.base.rmdir()
        legacy = self.root / "制作中|测试-2026-01-01"
        self.work.rename(legacy)
        covers = legacy / "03_封面文件"
        def render(path, dims, color="red"):
            command("ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color="+color+":s="+dims, "-frames:v", "1", path)
        for aspect, dims in zip(pr.COVERS, ("300x400", "400x300", "640x360")):
            render(covers / f"正式封面_{aspect}.png", dims)
        for v, dims in zip(pr.videos("测试"), ("640x360", "360x640")):
            render(legacy / v, dims)
        self.run_ok(legacy, "--apply", "--title", "测试", "--body", "保留", "--tags", "教程", "--local-only")
        self.assertEqual(len(list(self.work.iterdir())), 7)
        platforms = json.loads((self.base / pr.PACK.with_name("上传清单.json")).read_text())["platforms"]
        self.assertEqual(len(platforms), 4)
        self.assertNotIn("小红书", platforms)
        self.assertNotIn("视频号", platforms)
        self.run_ok(self.work, "--apply", "--local-only")
        before = tree(self.work)
        self.run_ok(self.work, "--apply", "--local-only")
        self.assertEqual(tree(self.work), before)
        change = self.root / pr.COVERS["3x4"]
        render(change, "300x400", "blue")
        for _ in range(2):
            self.run_ok(self.work, "--replace", change, "--local-only")
        self.assertEqual(len(list((self.base/pr.ARCHIVE).glob("*.png"))), 1)
        self.run_ok(self.work, "--publish", "--date", "2026-01-20", "--local-only")
        published = self.root / "2026-01-20|已发布-测试"
        self.run_ok(published, "--publish", "--date", "2026-01-21", "--local-only")
        self.assertIn("**状态**：已发布", (published/pr.PROCESS/pr.NOTE).read_text())
        self.assertIn("保留", (published/pr.PROCESS/pr.PACK).read_text())


if __name__ == "__main__":
    unittest.main()
