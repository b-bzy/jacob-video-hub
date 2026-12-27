"""Only install into disposable directories, never the user's skill folder."""
import contextlib
import importlib.util
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ENTRY = Path(__file__).resolve().parents[1] / "scripts" / "install.py"
spec = importlib.util.spec_from_file_location("hub_installer", ENTRY)
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class InstallTests(unittest.TestCase):
    def setUp(self):
        temp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = temp / "user"
        self.dest = self.home / ".agents" / "skills"
        self.other = temp / "other"
        self.hub = temp / "视频 Hub"
        self.enterContext(patch.object(installer, "HUB", self.hub))
        self.enterContext(patch.object(Path, "home", return_value=self.home))
        self.targets = installer.targets()
        for name, path in self.targets.items():
            path.mkdir(parents=True, exist_ok=True)
            (path / "SKILL.md").write_text(name)

    def cli(self, *args, expected=0):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            status = installer.main(args)
        self.assertEqual(status, expected, out.getvalue())
        return out.getvalue()

    def test_preview_does_not_create_directory(self):
        self.assertIn("13", self.cli())
        self.assertIn("1 个", self.cli("--entry-only"))
        self.assertFalse(self.dest.exists())

    def test_full_roundtrip_and_repeated_operation(self):
        self.cli("--apply")
        links = [p for p in self.dest.iterdir() if p.is_symlink()]
        self.assertEqual(len(links), 13)
        self.assertFalse((self.dest / "jacob-video-hub").exists())
        self.assertEqual(installer.receipt_path(self.dest).stat().st_mode & 0o777, 0o600)
        for link in links:
            self.assertEqual(link.resolve(), self.targets[link.name])
        self.assertIn("无需变更", self.cli("--apply"))
        self.assertIn("仅预览", self.cli("--uninstall"))
        self.assertTrue(all(p.is_symlink() for p in links))
        self.cli("--uninstall", "--apply")
        self.assertEqual(list(self.dest.iterdir()), [])
        self.assertTrue(all((t / "SKILL.md").exists() for t in self.targets.values()))
        self.assertIn("无需变更", self.cli("--uninstall", "--apply"))

    def test_entry_only_and_custom_destination(self):
        self.cli("--entry-only", "--dest", str(self.other), "--apply")
        link = self.other / "jacob-video-hub"
        self.assertTrue(link.is_symlink())
        self.assertEqual(link.resolve(), self.hub)
        self.assertFalse(self.dest.exists())
        self.cli("--dest", str(self.other), "--apply")
        self.cli("--dest", str(self.other), "--entry-only", "--uninstall", "--apply")
        self.assertFalse(link.is_symlink())
        self.assertTrue((self.other / "jacob-cut").is_symlink())
        self.cli("--dest", str(self.other), "--uninstall", "--apply")
        self.assertEqual(list(self.other.iterdir()), [])

    def test_partial_installation_refused_on_conflict(self):
        self.dest.mkdir(parents=True)
        existing = self.dest / "jacob-head"
        existing.write_text("preserve")
        (self.dest / "jacob-audio").symlink_to(self.other)
        (self.dest / "jacob-layout").mkdir()
        self.cli("--apply", expected=2)
        self.assertEqual(len(list(self.dest.iterdir())), 3)
        self.assertEqual(existing.read_text(), "preserve")

    def test_uninstall_only_owns_created_unchanged_links(self):
        self.dest.mkdir(parents=True)
        existing = self.dest / "jacob-head"
        existing.symlink_to(self.targets[existing.name])
        self.cli("--apply")
        changed = self.dest / "jacob-cut"
        changed.unlink()
        changed.symlink_to(self.other)
        replaced = self.dest / "jacob-layout"
        replaced.unlink()
        replaced.write_text("mine")
        self.cli("--uninstall", "--apply")
        self.assertTrue(existing.is_symlink())
        self.assertEqual(changed.readlink(), self.other)
        self.assertEqual(replaced.read_text(), "mine")
        self.assertFalse((self.dest / "jacob-cover").exists())

    def test_other_release_does_not_own_installed_links(self):
        self.cli("--apply")
        with patch.object(installer, "HUB", self.other):
            self.assertIn("无需变更", self.cli("--uninstall", "--apply"))
        self.assertTrue((self.dest / "jacob-publish").is_symlink())

    def test_reject_modified_manifest_and_linked_receipt(self):
        self.cli("--apply")
        path = installer.receipt_path(self.dest)
        path.write_text('{"schema": 1, "links": {"../external": []}}')
        self.cli("--uninstall", "--apply", expected=2)
        path.unlink()
        path.symlink_to(self.other)
        self.cli("--uninstall", "--apply", expected=2)
        self.assertTrue((self.dest / "jacob-cut").is_symlink())

    def test_missing_source_and_unsafe_destination(self):
        self.cli("--dest", str(self.hub / "inside"), "--apply", expected=2)
        (self.targets["jacob-audio"] / "SKILL.md").unlink()
        self.cli("--apply", expected=2)
        self.assertFalse(self.dest.exists())

    def test_error_writing_receipt_undoes_only_new_links(self):
        self.dest.mkdir(parents=True)
        existing = self.dest / "jacob-broll"
        existing.symlink_to(self.targets[existing.name])
        with patch.object(installer, "save", side_effect=OSError("test")):
            self.cli("--apply", expected=2)
        self.assertEqual(list(self.dest.iterdir()), [existing])


if __name__ == "__main__":
    unittest.main()
