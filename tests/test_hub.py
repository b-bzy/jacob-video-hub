"""No network, account, or existing project required."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("hub_entry", ROOT / "scripts" / "hub.py")
hub = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hub)


class HubTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.content = self.root / "我的 项目"
        self.state = self.root / "state"
        self.local = self.root / "hub"
        self.local.mkdir()
        (self.local / "VERSION").write_text("0.1.0\n")
        self.enterContext(patch.multiple(
            hub, HUB=self.local, CONFIG=self.root / "cfg/config.json", DEFAULT_STATE=self.state))
        self.enterContext(patch.dict(os.environ, {
            "JACOB_HUB_OFFLINE": "0", "JACOB_HUB_UPDATE_CHECKED": "0"}))
        self.connect = self.enterContext(patch.object(hub.http.client, "HTTPSConnection"))
        self.reply = self.connect.return_value.getresponse.return_value
        self.reply.status = 200
        self.version("v0.2.0")

    def version(self, tag, **flags):
        payload = {"tag_name": tag, "draft": False, "prerelease": False, **flags}
        self.reply.read.return_value = json.dumps(payload).encode()

    def cli(self, *args, expected=0):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            status = hub.main(args)
        self.assertEqual(status, expected, out.getvalue())
        return out.getvalue()

    def configure(self, *args, **options):
        return self.cli("setup", "--non-interactive", "--content-root",
                        str(self.content), *args, **options)

    def test_demo_and_decline_are_read_only(self):
        self.cli("setup", "--demo")
        with patch("builtins.input", return_value=""):
            self.cli("setup")
        self.assertFalse(hub.CONFIG.exists())
        self.connect.assert_not_called()

    def test_example_resolves_tilde_inside_selected_home(self):
        hub.CONFIG.parent.mkdir()
        hub.CONFIG.write_bytes((ROOT / "config.example.json").read_bytes())
        hub.CONFIG.chmod(0o600)
        with patch.dict(os.environ, {"HOME":str(self.root)}):
            data = hub.read_config()
        self.assertTrue(Path(data["state_root"]).is_relative_to(self.root))
        self.assertTrue(Path(data["content_root"]).is_relative_to(self.root))
        self.assertNotIn("backup_enabled", data)

    def test_interactive_setup_and_local_only_defaults(self):
        replies = ["y", str(self.content), "", "9:16，3:4", "平台甲,平台乙", "zh-CN", "教程", "off", "y"]
        with patch("builtins.input", side_effect=replies):
            self.cli("setup")
        data = hub.read_config()
        self.assertFalse(data["check_updates"])
        self.assertNotIn("backup_enabled", data)
        self.assertEqual(data["preferences"]["aspects"], ["9:16", "3:4"])
        self.assertEqual(data["preferences"]["platforms"], ["平台甲", "平台乙"])
        self.assertEqual(hub.CONFIG.stat().st_mode & 0o777, 0o600)
        self.assertEqual(hub.CONFIG.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(list(self.content.iterdir()), [])
        self.assertIn("关闭", self.cli("check-update"))
        self.connect.assert_not_called()

    def test_explicit_edit_preserves_other_settings_and_old_work(self):
        self.content.mkdir()
        lock = self.content / "versions.lock"
        lock.write_text("old-project")
        self.configure("--style", "简明", "--updates", "off")
        self.configure("--style", "新", expected=2)
        self.cli("setup", "--edit", "--non-interactive", "--updates", "on")
        data = hub.read_config()
        self.assertTrue(data["check_updates"])
        self.assertEqual(data["preferences"]["style"], "简明")
        self.assertEqual(data["state_root"], str(self.state))
        self.assertEqual(lock.read_text(), "old-project")
        self.connect.assert_not_called()

    def test_refuse_invalid_settings_without_creating_config(self):
        self.cli("setup", "--non-interactive", expected=2)
        self.configure("--state-root", str(self.content / "inside"), expected=2)
        self.configure("--aspects", "1:1", expected=2)
        self.cli("setup", "--non-interactive", "--content-root", str(self.local), expected=2)
        self.assertFalse(self.content.exists())
        self.assertFalse(hub.CONFIG.exists())

    def test_invalid_or_linked_config_prevents_network_or_overwrite(self):
        hub.CONFIG.parent.mkdir()
        original = self.root / "other.json"
        original.write_text("original")
        hub.CONFIG.symlink_to(original)
        self.assertEqual("", self.cli("check-update", "--quiet"))
        self.configure("--edit", expected=2)
        self.assertEqual(original.read_text(), "original")
        self.connect.assert_not_called()

    def test_semver_and_quiet_mode(self):
        for tag in ("0.1.0", "0.0.99", "v0.1.0+build.7", "0.2.0-rc.1", "v1.0.0-dev",
                    "01.8.1", "1.0", "1.0.0/path", "latest", None):
            self.version(tag)
            self.assertEqual(self.cli("check-update", "--quiet"), "")
        self.assertGreater(hub.semver("v1.10.0"), hub.semver("1.9.9"))
        for flag in ("draft", "prerelease"):
            self.version("v2.0.0", **{flag: True})
            self.assertEqual(self.cli("check-update", "--quiet"), "")

    def test_anonymous_single_get_notifies_without_writing(self):
        self.version("v1.0.0", body="ignored release text", html_url="https://invalid.invalid")
        out = self.cli("check-update", "--quiet")
        self.assertIn("0.1.0 → v1.0.0", out)
        self.assertIn(hub.RELEASES + "/tag/v1.0.0", out)
        self.assertNotIn("invalid.invalid", out)
        self.assertNotIn("ignored release text", out)
        self.assertEqual([p.name for p in self.local.iterdir()], ["VERSION"])
        self.assertEqual((self.local / "VERSION").read_text(), "0.1.0\n")
        self.assertFalse(hub.CONFIG.exists())
        self.connect.assert_called_once_with("api.github.com", timeout=2)
        rpc = self.connect.return_value.request
        rpc.assert_called_once_with("GET", "/repos/b-bzy/jacob-video-hub/releases/latest",
                                    headers={"Accept":"application/vnd.github+json",
                                             "User-Agent":"jacob-video-hub"})

    def test_repeated_invocation_and_offline_skip_network(self):
        self.cli("check-update", "--offline")
        for name in ("JACOB_HUB_OFFLINE", "JACOB_HUB_UPDATE_CHECKED"):
            with patch.dict(os.environ, {name: "1"}):
                self.assertEqual("", self.cli("check-update", "--quiet"))
        self.connect.assert_not_called()

    def test_errors_do_not_block(self):
        for status in (301, 403, 404, 429, 503):
            self.reply.status = status
            self.assertEqual("", self.cli("check-update", "--quiet"))
        self.reply.status = 200
        self.reply.read.return_value = b"invalid response"
        self.assertEqual("", self.cli("check-update", "--quiet"))
        self.connect.side_effect = TimeoutError("network unavailable")
        self.assertEqual("", self.cli("check-update", "--quiet"))

    def test_lookup_deadline_covers_slow_resolver(self):
        done = Event()
        with patch.object(hub, "latest", side_effect=lambda: done.wait(1)), patch.object(hub, "TIMEOUT", 0.02):
            try:
                self.assertEqual("", self.cli("check-update", "--quiet"))
            finally:
                done.set()

    def test_doctor_does_not_disclose_paths_or_trigger_network(self):
        self.configure()
        with patch.object(hub.subprocess, "run", side_effect=FileNotFoundError):
            out = self.cli("doctor", expected=1)
        self.assertIn("0.1.0", out)
        self.assertNotIn(str(self.root), out)
        self.connect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
