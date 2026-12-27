import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import accounts
import prepare_drafts as drafts


class AccountTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for key, value in {"STATE":self.root / "state", "BINDINGS":self.root / "cfg/accounts.json"}.items():
            swap = patch.object(accounts, key, value)
            swap.start()
            self.addCleanup(swap.stop)

    def test_binding_changes_and_missing(self):
        identity = {"identity":"uid:123456789", "status":"SIGNED_IN"}
        with patch.object(accounts, "execute", return_value={"results":{"bilibili":identity}}):
            item = accounts.inspect(["B站"])["B站"]
            self.assertEqual(item["status"], "UNBOUND")
            with self.assertRaises(ValueError):
                accounts.require_match("B站")
            self.assertFalse(accounts.BINDINGS.exists())
            accounts.inspect(["B站"], bind=item["checkCode"])
            accounts.require_match("B站")
            identity["identity"] = "uid:987654321"
            other = accounts.inspect(["B站"])["B站"]
            self.assertEqual(other["status"], "MISMATCH")
            with self.assertRaises(ValueError):
                accounts.inspect(["B站"], bind=other["checkCode"])
            with self.assertRaises(ValueError):
                accounts.require_match("B站")
            identity["status"] = "LOGIN_REQUIRED"
            with self.assertRaisesRegex(ValueError, "LOGIN_REQUIRED"):
                accounts.require_match("B站")
        for path in [accounts.BINDINGS, accounts.STATE / "account-status.json"]:
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertNotIn("123456789", path.read_text())

    def test_browser_login_does_not_authorize_x_api(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(accounts, "execute", return_value={
                "results":{"x":{"identity":"@sample_user", "status":"SIGNED_IN"}}}):
            item = accounts.inspect(["X"])["X"]
            self.assertEqual(item["status"], "UNBOUND")
            self.assertEqual(item["draftAPI"], "NOT_CONFIGURED")

    def test_login_resume_requires_matching_handoff(self):
        with patch.object(accounts, "execute", side_effect=[
                {"space":1, "pages":{"youtube":"p1"}, "handoff":True,
                 "results":{"youtube":{"status":"VERIFY_REQUIRED"}}},
                {"space":1, "pages":{"youtube":"p1"}, "handoff":False,
                 "results":{"youtube":{"status":"SIGNED_IN", "identity":"channel:UC" + "a"*22}}},
                {"finished":True}]) as call:
            self.assertEqual(accounts.inspect(["YouTube"], "login")["YouTube"]["status"], "VERIFY_REQUIRED")
            self.assertEqual(accounts.inspect(["抖音"])["抖音"]["status"], "USER_CONTROL")
            self.assertEqual(call.call_count, 1)
            with self.assertRaises(ValueError):
                accounts.inspect(["抖音"], "resume")
            self.assertEqual(accounts.inspect(["YouTube"], "resume")["YouTube"]["status"], "UNBOUND")
            self.assertEqual([c.args[0] for c in call.call_args_list], ["login", "resume", "finish"])

    def test_partial_login_keeps_only_unfinished_tabs(self):
        pages = {"douyin":"p1","youtube":"p2"}
        with patch.object(accounts, "execute", side_effect=[
            {"space":8, "pages":pages, "handoff":True,
             "results":{"youtube":{"status":"LOGIN_REQUIRED"}}},
            {"space":8, "pages":pages, "handoff":False,
             "results":{"douyin":{"status":"SIGNED_IN","identity":"id:abc"},
                        "youtube":{"status":"VERIFY_REQUIRED"}}},
            {"finished":True}]) as call:
            accounts.inspect(["抖音","YouTube"], "login")
            result = accounts.inspect(["抖音","YouTube"], "resume")
            self.assertEqual(result["抖音"]["status"], "UNBOUND")
            self.assertEqual(call.call_args.args[2]["keep"], ["p2"])
            self.assertFalse(accounts.read_local(accounts.STATE / "login-window.json"))

    def test_onboarding_and_forbidden_platform(self):
        with patch.object(accounts, "ego_cli", return_value="/fake"), patch.object(
                accounts.subprocess, "run", return_value=subprocess.CompletedProcess(
                    [], 0, "Please complete the onboarding process first", "")) as proc:
            with self.assertRaises(ValueError):
                accounts.inspect(["抖音", "小红书"])
            proc.assert_not_called()
            results = accounts.inspect(list(accounts.SITES))
            self.assertTrue(all(v["status"] == "ONBOARDING" for v in results.values()))
            script = proc.call_args.kwargs["input"]
            for forbidden in ["xiaohongshu", ".click(", ".fill(", "setInputFiles", "document.cookie", "localStorage"]:
                self.assertNotIn(forbidden, script)

    def test_blocked_identity_never_enters_oil(self):
        with patch.object(drafts, "ego_ready", return_value=True), patch.object(
                accounts, "execute", return_value={"error":"USER_CONTROL"}), patch.object(
                drafts.subprocess, "run") as runner:
            with self.assertRaisesRegex(ValueError, "USER_CONTROL"):
                drafts.oil_run(self.root / "draft", "douyin", {}, False, False)
            runner.assert_not_called()
            self.assertFalse((self.root / "active").exists())
