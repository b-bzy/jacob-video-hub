from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import jacob_publish as cli
import backup
import full_backup
import project as pr
import zlib


def chunk(tag, data):
    return (len(data).to_bytes(4, 'big') + tag + data
            + zlib.crc32(tag + data).to_bytes(4, 'big'))


class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.work = self.root / "2026-12-20|制作中-示例"
        self.proc = self.work / pr.PROCESS
        self.proc.mkdir(parents=True)
        (self.proc / "00_作品说明.md").write_text("录制说明")
        self.note = self.proc / "01_稿件/剪辑稿.md"
        self.note.parent.mkdir()
        self.note.write_text("分镜记录 " + str(self.work) + "/发布材料.md")
        raw = self.proc / "05_过程素材/原片/拍摄.mp4"
        raw.parent.mkdir(parents=True)
        raw.write_bytes(b"original-video")
        (self.proc / ".env").write_text("private")
        for name in pr.COVERS.values():
            (self.work / name).write_bytes(
                b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", bytes.fromhex("00000003000000040802000000"))
                + chunk(b"tEXt", b"Author\x00private-name")
                + chunk(b"IDAT", zlib.compress(bytes(40))) + chunk(b"IEND", b"")
            )
        for name in pr.videos("示例"):
            (self.work / name).write_bytes(b"final-video")
        self.wid = "1" * 32
        self.release = "## 推荐标题\n\n示例\n\n## 正文\n\n演示\n\n## 关联词\n\n#产品\n"
        (self.work / pr.RELEASE).write_text(self.release)
        self.manifest = cli.make_manifest(self.work, cli.file_list(self.work))

    def test_configured_repo_accepts_public_or_private(self):
        args = [(self.work, self.manifest, self.release, self.wid)]
        remote = self.root / "public.git"
        remote.mkdir()
        backup.git(remote, "init", "--bare", "--quiet")
        with (patch.object(backup, "configured", return_value="example/sample"),
              patch.object(backup, "scope", return_value="selected"),
              patch.object(backup, "remote", return_value=str(remote)),
              patch("http.client.HTTPSConnection", side_effect=AssertionError("visibility lookup"))):
            with self.assertRaises(backup.BackupError):
                full_backup.upload_many(args, public_target="someone/else")
            self.assertIn("已同步", full_backup.upload_many(args))
            self.assertIn("内容一致", full_backup.upload_many(args, public_target="example/sample"))

    def test_scope_config_and_preserve_previous_initial(self):
        args = [(self.work, self.manifest, self.release, self.wid)]
        remote = self.root / "scopes.git"
        remote.mkdir()
        backup.git(remote, "init", "--bare", "--quiet")
        with patch.object(backup, "CONFIG", self.root / "config/github.json"), \
                patch.object(backup, "remote", return_value=str(remote)):
            backup.save("example/sample", "selected")
            self.assertEqual(backup.scope(), "selected")
            full_backup.upload_many(args)
            old = backup.git(remote, "rev-parse", backup.BRANCH)
            raw = self.proc / "05_过程素材/原片"
            (raw / "拍摄.mp4").write_bytes(b"new")
            (raw / "another.mp4").write_bytes(b"extra")
            backup.save("example/sample", "finals")
            self.assertIn("内容一致", full_backup.upload_many(args))
            self.assertEqual(old, backup.git(remote, "rev-parse", backup.BRANCH))
            self.assertIn("已同步", full_backup.upload_many(args, include_initial=True))
            self.assertEqual("finals", backup.scope())
            with self.assertRaises(backup.BackupError):
                backup.save("example/sample", "everything")

    def test_initial_scope(self):
        src = self.proc / "初始文件"
        src.mkdir()
        (src / "原稿.md").write_text("初始文案")
        cache = self.proc / "05_过程素材/原片/装配缓存"
        cache.mkdir()
        (cache / "预览.mp4").write_bytes(b"intermediate")
        full_backup.stage(self.work, self.root / "payload", self.manifest, self.release, self.wid)
        work = self.root / "payload/works" / self.wid
        self.assertEqual({f.name for f in (work / "初始文件").iterdir()}, {"拍摄.mp4", "原稿.md"})
        self.assertFalse((work / pr.PROCESS).exists())
        for bad in ("password=private", "/" + "Users" + "/foo/test", "test@example.org"):
            (src / "原稿.md").write_text(bad)
            with TemporaryDirectory() as tmp, self.assertRaises(backup.BackupError):
                full_backup.stage(self.work, Path(tmp), self.manifest, self.release, self.wid)
        (src / "原稿.md").unlink()
        (src / "alias.mp4").symlink_to(cache / "预览.mp4")
        with self.assertRaisesRegex(ValueError, "含链接"):
            full_backup.stage(self.work, self.root / "links", self.manifest, self.release, self.wid)

    def test_copy(self):
        doc = self.root / "copy.md"
        doc.write_text("## 标题\n旧题\n## 正文\n原文\n## 标签\n#甲 #乙\n## 文件\n")
        old, _ = cli.copy_fields(doc, None, None, None)
        self.assertEqual(old, ["旧题", "原文", "#甲 #乙"])
        body = "文" * 798 + "\n！"
        v, _ = cli.copy_fields(doc, None, body, "工作流，剪辑 #工作流")
        self.assertEqual(v[2], "#工作流 #剪辑")
        with self.assertRaisesRegex(ValueError, "801"):
            cli.copy_fields(doc, None, body + "。", None)
        local, remote = cli.render(self.work, v, "", "", [])
        doc.write_text(local)
        self.assertEqual(cli.copy_fields(doc, None, None, None)[0], v)
        self.assertEqual(
            [s for s in remote.splitlines() if s.startswith("## ")],
            ["## 推荐标题", "## 正文", "## 关联词"],
        )

    def test_filter_and_lfs(self):
        with patch.object(full_backup, "LIMIT", 8):
            files = full_backup.stage(
                self.work, self.root / "payload", self.manifest, self.release, self.wid
            )
        folder = self.root / "payload/works" / self.wid
        packet = (folder / pr.videos("示例")[0]).read_text()
        self.assertIn(hashlib.sha256(b"final-video").hexdigest(), packet)
        self.assertIn("filter=lfs", (folder / ".gitattributes").read_text())
        self.assertEqual(
            {p.name for p in folder.iterdir()},
            set(pr.videos("示例")) | set(pr.COVERS.values()) | {pr.RELEASE, ".gitattributes", "初始文件"},
        )
        self.assertIn("分镜记录", self.note.read_text())
        self.assertFalse((folder / pr.PROCESS).exists())
        self.assertTrue((folder / "初始文件/拍摄.mp4").exists())
        self.assertIn(hashlib.sha256(b"final-video").hexdigest(), files)
        self.assertFalse(any(source.name == "剪辑稿.md" for source in files.values()))
        self.assertIn("初始文件/拍摄.mp4", (folder / ".gitattributes").read_text())
        picture = pr.COVERS["3x4"]
        self.assertNotIn(b"private-name", (folder / picture).read_bytes())
        self.assertIn(b"private-name", (self.work / picture).read_bytes())
        self.assertEqual(
            "## 推荐标题", (folder / "发布材料.md").read_text().splitlines()[0]
        )

    def test_block(self):
        self.release += "password=do-not-ship"
        (self.work / pr.RELEASE).write_text(self.release)
        with self.assertRaises(backup.BackupError):
            full_backup.stage(
                self.work, self.root / "payload", self.manifest, self.release, self.wid
            )

    def test_full_round_trip(self):
        remote = self.root / "remote.git"
        remote.mkdir()
        backup.git(remote, "init", "--bare", "--quiet")
        args = [(self.work, self.manifest, self.release, self.wid)]
        with (
            patch.object(backup, "configured", return_value="example/sample"),
            patch.object(backup, "scope", return_value="selected"),
            patch.object(backup, "remote", return_value=str(remote)),
        ):
            # Seed a remote from the older workflow, including project files and an LFS pointer.
            root = self.root / "previous"
            with patch.object(full_backup, "LIMIT", 8):
                full_backup.stage(self.work, root, self.manifest, self.release, self.wid)
                old = root / "works" / self.wid / "过程文件/剪辑稿.md"
                old.parent.mkdir(parents=True, exist_ok=True)
                old.write_text("older process file")
                other = root / "works" / ("2" * 32) / pr.RELEASE
                other.parent.mkdir()
                other.write_text("another work")
                tmp = self.root / "seed.git"
                tmp.mkdir()
                backup.git(tmp, "init", "--bare", "--quiet")
                backup.git(tmp, "remote", "add", "origin", remote)
                full_backup.commit(tmp, root, "example/sample", [self.wid, "2" * 32])
                with patch.object(full_backup, "put_lfs") as transfer:
                    self.assertIn("已同步", full_backup.upload_many(args))
                    transfer.assert_not_called()
                    self.note.unlink()
                    transfer.reset_mock()
                    self.assertIn("内容一致", full_backup.upload_many(args))
                    transfer.assert_not_called()
        files = backup.git(
            remote,
            "-c",
            "core.quotePath=false",
            "ls-tree",
            "--name-only",
            "-r",
            backup.BRANCH,
        )
        self.assertNotIn("剪辑稿.md", files)
        self.assertIn("初始文件/拍摄.mp4", files)
        self.assertIn("示例_竖屏版.mp4", files)
        self.assertNotIn(pr.PROCESS, files)
        self.assertIn("works/" + "2" * 32 + "/" + pr.RELEASE, files)


if __name__ == "__main__":
    unittest.main()
