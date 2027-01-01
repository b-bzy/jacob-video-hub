"""Validate switching and recovery against disposable installation roots."""

from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import install
import upgrade
import verify_package


class Switching(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.old = root / "旧版本"
        self.new = root / "新版本"
        self.dest = root / "skills"
        self.dest.mkdir(mode=0o700)
        self.token_old = self.package(self.old, "0.2.0")
        self.token = self.package(self.new, "0.3.0")
        self.enterContext(patch.object(install, "HUB", self.new))
        self.enterContext(patch.object(upgrade, "PREVIOUS", self.token_old))
        self.journal = self.dest / ".jacob-video-hub-upgrade.json"

    def package(self, folder, version):
        folder.mkdir(mode=0o755)
        (folder / "VERSION").write_text(version + "\n")
        for target in install.targets(folder).values():
            target.mkdir(parents=True, exist_ok=True)
            (target / "SKILL.md").write_text(version)
        for path in folder.rglob("*"):
            path.chmod(0o755 if path.is_dir() else 0o644)
        files, _ = verify_package.inventory(folder)
        lock = {"algorithm": "sha256", "version": version,
                "files": {key: verify_package.file_hash(folder / key) for key in files}}
        if version != "0.2.0":
            lock["modes"] = files
        manifest = folder / "modules.lock.json"
        manifest.write_text(json.dumps(lock))
        manifest.chmod(0o644)
        return verify_package.file_hash(manifest)

    def activate(self, *options):
        with patch.object(install, "HUB", self.old), redirect_stdout(io.StringIO()):
            self.assertEqual(install.main(["--dest", str(self.dest), "--apply", *options]), 0)

    def upgrade(self, *options, status=0):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            result = upgrade.main(["--dest", str(self.dest), "--from", str(self.old),
                                   "--lock-sha256", self.token, *options])
        self.assertEqual(result, status, out.getvalue())

    def test_switch_and_reverse(self):
        self.activate()
        before = upgrade.inspect(self.old, self.dest)
        self.upgrade()
        self.assertEqual(before, upgrade.inspect(self.old, self.dest))
        self.upgrade("--apply")
        self.assertEqual(set(upgrade.inspect(self.new, self.dest)), set(before))
        self.assertFalse(install.receipt_path(self.dest, self.old).exists())
        self.upgrade("--rollback", "--apply")
        self.assertEqual(set(upgrade.inspect(self.old, self.dest)), set(before))
        self.assertFalse(self.journal.exists())

    def test_entry_only_and_unrelated_link(self):
        self.activate("--entry-only")
        own = self.dest / "jacob-cover"
        own.symlink_to(self.old / "skills/jacob-cover")
        self.upgrade("--apply")
        self.assertEqual(set(upgrade.inspect(self.new, self.dest)), {"jacob-video-hub"})
        self.assertEqual(own.readlink(), self.old / "skills/jacob-cover")
        self.upgrade("--rollback", "--apply")

    def test_foreign_link_blocks_entire_switch(self):
        self.activate()
        foreign = self.dest / "jacob-audio"
        foreign.unlink()
        foreign.symlink_to(self.old / "skills/jacob-head")
        self.upgrade("--apply", status=2)
        self.assertEqual(foreign.readlink(), self.old / "skills/jacob-head")
        self.assertEqual((self.dest / "jacob-cut").readlink(), self.old / "skills/jacob-cut")
        self.assertFalse(self.journal.exists())

    def test_interruption_restores_all_links_and_receipt(self):
        self.activate()
        before = upgrade.inspect(self.old, self.dest)
        real = upgrade.move
        failed = False

        def fail_once(link, *args):
            nonlocal failed
            real(link, *args)
            if not failed:
                failed = True
                raise OSError("test")
        with patch.object(upgrade, "move", side_effect=fail_once):
            self.upgrade("--apply", status=2)
        self.assertEqual(set(upgrade.inspect(self.old, self.dest)), set(before))
        self.assertFalse(self.journal.exists())

    def test_recover_interrupted_switch(self):
        self.activate()
        saved = upgrade.inspect(self.old, self.dest)
        old, new = install.targets(self.old), install.targets(self.new)
        tx = {"from": str(self.old), "to": str(self.new), "links": saved, "moved": {}, "restored": {}}
        upgrade.write_record(self.journal, tx, create=True)
        for name in list(saved)[:2]:
            upgrade.move(self.dest / name, old[name], new[name], saved[name], self.journal, tx, "moved")
        self.upgrade("--apply", status=2)
        self.upgrade("--recover", "--apply")
        self.assertFalse(self.journal.exists())
        self.assertEqual(set(upgrade.inspect(self.old, self.dest)), set(saved))

    def switched_with_journal(self):
        self.activate()
        before = upgrade.inspect(self.old, self.dest)
        pending = {"from": str(self.old), "to": str(self.new), "links": before,
                   "moved": {}, "restored": {}}
        upgrade.write_record(self.journal, pending, create=True)
        for name, identity in before.items():
            upgrade.move(self.dest / name, install.targets(self.old)[name],
                         install.targets(self.new)[name], identity, self.journal, pending, "moved")
        install.save(install.receipt_path(self.dest, self.new), {}, pending["moved"])
        return before

    def test_interrupted_recovery_after_new_receipt(self):
        before = self.switched_with_journal()
        real = upgrade.move

        def interrupted(*args):
            real(*args)
            raise OSError("test")

        with patch.object(upgrade, "move", side_effect=interrupted):
            self.upgrade("--recover", "--apply", status=2)
        self.assertTrue(self.journal.exists())
        self.upgrade("--recover", "--apply")
        self.assertEqual(set(upgrade.inspect(self.old, self.dest)), set(before))
        self.assertFalse(self.journal.exists())

    def test_interrupted_after_restoring_receipt(self):
        before = self.switched_with_journal()
        real = install.save

        def interrupted(path, prior, owned):
            real(path, prior, owned)
            if path == install.receipt_path(self.dest, self.old) and owned:
                raise OSError("test")

        with patch.object(install, "save", side_effect=interrupted):
            self.upgrade("--recover", "--apply", status=2)
        self.assertTrue(self.journal.exists())
        self.upgrade("--recover", "--apply")
        self.assertEqual(set(upgrade.inspect(self.old, self.dest)), set(before))
        self.assertFalse(self.journal.exists())

    def test_reject_recreated_link_even_at_same_target(self):
        self.activate()
        before = upgrade.inspect(self.old, self.dest)
        record = {"from": str(self.old), "to": str(self.new), "links": before,
                  "moved": {}, "restored": {}}
        upgrade.write_record(self.journal, record, create=True)
        link = self.dest / "jacob-cut"
        target = link.readlink()
        other = self.dest / "different-owner"
        other.symlink_to(target)
        os.replace(other, link)
        self.upgrade("--recover", "--apply", status=2)
        self.assertTrue(self.journal.exists())
        self.assertEqual(link.readlink(), target)

    def test_reject_tampered_package_and_modes(self):
        self.activate()
        for name in ("extra", ".git", ".venv", "__pycache__"):
            extra = self.new / name
            extra.mkdir()
            self.upgrade("--apply", status=2)
            extra.rmdir()
        item = self.new / "skills/jacob-cut/SKILL.md"
        item.chmod(0o755)
        self.upgrade("--apply", status=2)
        item.chmod(0o644)
        item.parent.chmod(0o700)
        self.upgrade("--apply", status=2)
        item.parent.chmod(0o755)
        item.write_text("unexpected")
        self.upgrade("--apply", status=2)
        self.assertEqual(len(upgrade.inspect(self.old, self.dest)), 13)

    def test_untrusted_manifest_is_rejected_even_if_content_matches(self):
        self.activate()
        lock = self.new / "modules.lock.json"
        data = json.loads(lock.read_text())
        edited = self.new / "SKILL.md"
        edited.write_text("a different release")
        data["files"]["SKILL.md"] = hashlib.sha256(edited.read_bytes()).hexdigest()
        lock.write_text(json.dumps(data))
        self.upgrade("--apply", status=2)
        self.assertEqual(len(upgrade.inspect(self.old, self.dest)), 13)


if __name__ == "__main__":
    unittest.main()
