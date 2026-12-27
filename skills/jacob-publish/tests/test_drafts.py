"""Offline media and orchestration tests. Never start Ego or contact X."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import prepare_drafts as drafts
import intake_check
import jacob_publish as release
import project as pr
import x_draft


class DraftTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        work = cls.work = cls.root / "2026-12-26|制作中-示例 空格"
        pack = cls.pack = work / pr.PROCESS / pr.PACK.parent
        pack.mkdir(parents=True)
        opening = {}
        covers = pr.named_covers("测试")
        for name, (suffix, (w, h), cover, _) in pr.VIDEO_FORMATS.items():
            video = "测试" + suffix
            size = [w*24, h*24]
            subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                            f"color=red:s={size[0]}x{size[1]}:r=30:d=0.3", "-c:v", "libx264",
                            str(work / video)], check=True)
            opening[name] = dict(video=video, cover=covers[cover], size=size)
        for ratio, name in covers.items():
            w, h = map(int, ratio.split("x"))
            subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                            f"color=blue:s={w*24}x{h*24}", "-frames:v", "1", str(work/name)], check=True)
        media = list(work.glob("*.*"))
        pr.write(work / pr.PROCESS / pr.FINALIZATION, pr.json_text(dict(
            schema=2, opening=opening, cover_title="测试",
            files={p.name: dict(bytes=p.stat().st_size, sha256=pr.sha256(p)) for p in media})))
        pr.write(work / pr.RELEASE, "## 推荐标题\n\n测试\n\n## 正文\n\n两行\n正文\n\n## 关联词\n\n#示例 #工具\n")
        cls.manifest = release.make_manifest(work, media)
        cls.settings = {"YouTube": {"audience": "not_made_for_kids"},
                        "X": {"text": "另写 X"}, "B站": {"title": "横版标题"}}
        pr.write(pack / "平台文案.json", pr.json_text(cls.settings))

    def setUp(self):
        pr.write(self.pack / "上传清单.json", pr.json_text(self.manifest))
        change = patch.object(drafts, "STATE", self.root / self._testMethodName)
        change.start()
        self.addCleanup(change.stop)

    def test_intake_offline_and_read_only(self):
        def snapshot():
            return {p.relative_to(self.root): (pr.sha256(p), p.stat().st_mtime_ns)
                    for p in self.root.rglob("*") if p.is_file()}

        before = snapshot()
        real = subprocess.run

        def local_probe(args, **kwargs):
            if args[0] == "node":
                self.assertEqual(Path(args[1]).name, "intake_rules.mjs")
                self.assertIn(args[2], {"douyin", "bilibili", "wechat_channels", "youtube"})
                self.assertEqual(set(kwargs["env"]), {"PATH", "LANG"})
                return real(args, **kwargs)
            self.assertEqual(args[0], "ffprobe")
            self.assertIn("-protocol_whitelist", args)
            self.assertEqual(args[args.index("-protocol_whitelist")+1], "file")
            return real(args, **kwargs)

        with patch("socket.socket.connect", side_effect=AssertionError), \
                patch.object(drafts, "prepare_one", side_effect=AssertionError), \
                patch.object(pr, "write", side_effect=AssertionError), \
                patch.object(subprocess, "run", local_probe):
            result = intake_check.check(self.work)
        self.assertEqual(result["status"], "LOCAL_ONLY")
        self.assertEqual(list(result["platforms"]), list(drafts.SLOTS))
        for label, (_, aspect, covers) in drafts.SLOTS.items():
            item = result["platforms"][label]
            self.assertEqual(item["video"], aspect)
            self.assertEqual(list(item["covers"]), covers)
        self.assertNotIn("另写 X", json.dumps(result, ensure_ascii=False))
        self.assertFalse(result["uploaded"] or result["published"] or drafts.STATE.exists())
        self.assertEqual(before, snapshot())

    def test_intake_reuses_adapter_rules_without_spooling(self):
        path = self.pack / "平台文案.json"
        self.addCleanup(path.write_bytes, path.read_bytes())
        for platform, bad, expected in (
            ("YouTube", {"audience":"not_made_for_kids","visibility":"privte"}, "visibility"),
            ("视频号", {"tags":[]}, "tags"),
            ("YouTube", {"audience":"not_made_for_kids","body":"https://example.com"}, "links"),
        ):
            with self.subTest(platform=platform, key=expected):
                pr.write(path, pr.json_text({platform:bad}))
                with patch.object(pr, "write", side_effect=AssertionError):
                    r = intake_check.check(self.work, [platform])
                self.assertEqual(r["status"],"BLOCKED")
                self.assertIn(expected,r["platforms"][platform]["reason"].lower())
                self.assertFalse(drafts.STATE.exists())

    def test_intake_template_blocked_before_state_or_platform(self):
        example = Path(__file__).resolve().parents[1] / "references/平台文案.示例.json"
        template = drafts.read(example)
        self.assertEqual(set(template), set(drafts.SLOTS))
        path = self.pack / "平台文案.json"
        self.addCleanup(path.write_bytes, path.read_bytes())
        path.write_bytes(example.read_bytes())
        with patch.object(drafts, "prepare_one", side_effect=AssertionError):
            with self.assertRaisesRegex(ValueError, "虚构样例"):
                drafts.run(self.work, ["抖音"], "upload")
        self.assertFalse(drafts.STATE.exists())
        for label, sample in template.items():
            with self.assertRaisesRegex(ValueError, "虚构样例"):
                drafts.build_package(self.work, self.manifest, ("标题", "正文", "#词"),
                                     label, dict(sample, _confirmed=True))
        with self.assertRaisesRegex(ValueError, "虚构样例"):
            release.copy_fields(self.work / pr.RELEASE, None, template["抖音"]["body"], None)

    def test_intake_reviewed_template_and_custom_cover(self):
        path = self.pack / "平台文案.json"
        self.addCleanup(path.write_bytes, path.read_bytes())
        folder = self.pack / "平台封面"
        if not folder.exists():
            folder.mkdir()
            self.addCleanup(folder.rmdir)
        cover = folder / "仅供合成核验_3x4.png"
        self.addCleanup(cover.unlink)
        cover.write_bytes((self.work / pr.named_covers("测试")["3x4"]).read_bytes())
        options = dict(title="本期", body="本期正文", tags=["本期"],
                       covers={"3x4": {"file": cover.name, "sha256": pr.sha256(cover)}})
        for confirmation in (False, "true", 1, True):
            pr.write(path, pr.json_text({"抖音": dict(options, _confirmed=confirmation)}))
            if confirmation is not True:
                with self.assertRaisesRegex(ValueError, "_confirmed"):
                    intake_check.check(self.work, ["抖音"])
        report = intake_check.check(self.work, ["抖音"])
        self.assertEqual(report["platforms"]["抖音"]["covers"]["3x4"], "专用")
        options["covers"]["3x4"]["sha256"] = "0"*64
        pr.write(path, pr.json_text({"抖音": dict(options, _confirmed=True)}))
        self.assertEqual(intake_check.check(self.work, ["抖音"])["status"], "BLOCKED")

    def test_intake_cli_stale_missing_and_forbidden(self):
        script = Path(intake_check.__file__)
        for flags, code in (([], 0), (["--upload"], 2), (["--platform", "小红书"], 2)):
            p = subprocess.run([sys.executable, "-B", script, self.work, *flags],
                               capture_output=True, text=True)
            self.assertEqual(p.returncode, code, p.stderr + p.stdout)
        pr.write(self.pack / "上传清单.json", "{}")
        p = subprocess.run([sys.executable, "-B", script, self.work], capture_output=True, text=True)
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual(json.loads(p.stdout)["status"], "BLOCKED")

    def test_local_five(self):
        results = drafts.run(self.work, list(drafts.SLOTS), "plan")
        self.assertTrue(all(v["status"] == "VALIDATED" for v in results.values()), results)
        data = {k: drafts.read(Path(v["package"])) for k, v in results.items()}
        self.assertIn("小红书3x4版", data["视频号"]["videoPath"])
        self.assertIn("竖屏版", data["抖音"]["videoPath"])
        self.assertEqual(data["B站"]["videoPath"], data["YouTube"]["videoPath"])
        self.assertEqual(data["B站"]["title"], "横版标题")
        self.assertEqual(data["抖音"]["douyinTopics"], ["示例", "工具"])
        self.assertEqual(data["视频号"]["wechatDescription"], "测试\n\n两行\n正文\n\n#示例 #工具")
        self.assertEqual(data["YouTube"]["youtubeVisibility"], "private")
        self.assertEqual(data["X"]["text"], "另写 X")
        self.assertEqual(x_draft.probe(data["X"]["videoPath"])["streams"][0]["width"], 720)
        for label, slots in {"视频号": ["3x4", "4x3"], "抖音": ["3x4", "4x3"],
                             "B站": ["4x3", "16x9"], "YouTube": ["16x9"], "X": []}.items():
            self.assertEqual(results[label]["covers"], [pr.named_covers("测试")[r] for r in slots])

    def test_custom_slot_is_scoped(self):
        path = self.pack / "平台封面" / "专用_4x3.png"
        path.parent.mkdir()
        path.write_bytes((self.work / pr.named_covers("测试")["4x3"]).read_bytes())
        asset = {"file": path.name, "sha256": pr.sha256(path)}
        args = (self.work, self.manifest, ("标题", "正文", "#标签"))
        opts = {"covers": {"4x3": asset}}
        self.assertEqual(drafts.build_package(*args, "视频号", opts)["cover"]["horizontal4x3Path"], str(path))
        with self.assertRaisesRegex(ValueError, "槽位"):
            drafts.build_package(*args, "YouTube", opts)
        asset["sha256"] = "0"*64
        with self.assertRaisesRegex(ValueError, "版本"):
            drafts.build_package(*args, "视频号", opts)

    def test_refuse_xhs_and_legacy(self):
        for label in ["小红书", "xiaohongshu", "xhs", "快手"]:
            with self.assertRaises(ValueError):
                drafts.run(self.work, ["抖音", label], "upload")
        pr.write(self.pack / "上传清单.json", "{}")
        with self.assertRaisesRegex(ValueError, "新版"):
            drafts.run(self.work, ["抖音"], "plan")

    def test_manifest_drift(self):
        for key in ("copy", "files", "platforms", "video_aspects", "platform_formats"):
            pr.write(self.pack / "上传清单.json", pr.json_text({**self.manifest, key: {}}))
            with self.assertRaisesRegex(ValueError, key):
                drafts.run(self.work, ["抖音"], "plan")

    def test_declarations_and_invalid_copy(self):
        results = drafts.run(self.work, ["B站", "视频号"], "upload")
        for v in results.values():
            self.assertIn("原创", v["reason"])
        for label, opts in [("YouTube", {}), ("X", {"text": "字"*141}),
                            ("抖音", {"videoPath": "bad"}), ("视频号", {"body": "#bad"})]:
            with self.assertRaises(ValueError):
                drafts.build_package(self.work, self.manifest, ("标题", "文案", "#标签"), label, opts)

    def test_production_orchestrator_with_mock_page(self):
        real_env = drafts.oil_env
        log = self.root / "mock.jsonl"

        def mock_env(*args):
            return dict(real_env(*args),
                        VIDEO_PUBLISHER_V2_RUNNER=str(drafts.OIL / "v2/tests/mock-runner.mjs"),
                        VIDEO_PUBLISHER_V2_MOCK_LOG=str(log),
                        VIDEO_PUBLISHER_V2_MOCK_EXISTING_READY="1" if log.exists() and
                        (args[0] / "ready").exists() else "0")
        labels = list(drafts.SLOTS)[:-1]
        with patch.object(drafts, "oil_env", mock_env), patch.object(drafts, "ego_ready", return_value=True), \
                patch.object(drafts.accounts, "require_match") as identity:
            result = drafts.run(self.work, labels, "upload", True)
            self.assertTrue(all(v["status"] == "READY" for v in result.values()), result)
            count = len(log.read_text().splitlines())
            again = drafts.run(self.work, labels, "upload", True)
            self.assertTrue(all(v["status"] == "READY" for v in again.values()), again)
            phases = [json.loads(line)["phase"] for line in log.read_text().splitlines()[count:]]
            self.assertEqual(set(phases), {"inspect"})
            self.assertEqual(identity.call_count, 8)

    def test_post_timeout_no_late_verify_or_next_site(self):
        real_env = drafts.oil_env
        log = self.root / "timeout.jsonl"
        def mock_env(*args):
            return dict(real_env(*args), VIDEO_PUBLISHER_V2_RUNNER=str(drafts.OIL/"v2/tests/mock-runner.mjs"),
                        VIDEO_PUBLISHER_V2_MOCK_LOG=str(log),
                        VIDEO_PUBLISHER_V2_MOCK_BROKEN_CHANNEL="douyin:mutate")
        with patch.object(drafts,"oil_env",mock_env), patch.object(drafts,"ego_ready",return_value=True), \
                patch.object(drafts.accounts,"require_match"):
            result=drafts.run(self.work,["抖音","B站"],"upload",True)
        self.assertEqual(result["抖音"]["code"],"INPUT_CHANNEL_BROKEN")
        self.assertEqual(result["B站"]["status"],"BLOCKED")
        logrows=[json.loads(t) for t in log.read_text().splitlines()]
        self.assertEqual(set(v["platform"] for v in logrows),{"douyin"})
        self.assertEqual(logrows[-1]["phase"],"mutate")

    def test_resume_needs_existing_original_job(self):
        with self.assertRaises(ValueError):
            drafts.run(self.work,["抖音","B站"],"upload",True,True)
        with self.assertRaises(ValueError):
            drafts.run(self.work,["抖音"],"upload",True,False,"portrait")
        with patch.object(drafts, "oil_run") as runner:
            result=drafts.run(self.work,["抖音"],"upload",True,True,"landscape")
            self.assertEqual(result["抖音"]["status"],"BLOCKED")
            runner.assert_not_called()

    def test_confirmed_publication_and_existing_task_cannot_upload_again(self):
        checklist = self.pack / "发布材料.md"
        self.addCleanup(checklist.unlink, missing_ok=True)
        checklist.write_text("## 平台清单\n\n- [x] YouTube\n", encoding="utf8")
        with patch.object(drafts, "oil_run") as engine:
            result = drafts.run(self.work, ["YouTube"], "upload")
            self.assertIn("重复", result["YouTube"]["reason"])
            engine.assert_not_called()
        folder = self.root / "already-started"
        job = "jacob-" + drafts.digest([str(folder), "douyin"])[:20]
        (folder / job).mkdir(parents=True)
        pr.write(folder / job / "state.json", pr.json_text({
            "status": "paused_input", "platforms": {"douyin": {"taskSpaceId": 11, "history": [{}]}}
        }))
        with patch.object(drafts, "ego_ready") as browser:
            result = drafts.oil_run(folder, "douyin", {}, False, False)
            self.assertEqual(result["code"], "EXISTING_TASK")
            browser.assert_not_called()

    def test_pause_code_survives_missing_fields_and_invalid_runner_output(self):
        folder = self.root / "interrupted"
        folder.mkdir()
        response = {"status":"paused_input","ready":False,"platforms":{"douyin":{
            "taskSpaceId":11,"ready":False,"evidencePath":"test","missing":["tags","cover"],
            "blocker":{"code":"STATE_AMBIGUOUS"}}}}
        with patch.object(drafts,"ego_ready",return_value=True), \
                patch.object(drafts.accounts,"require_match"), \
                patch.object(drafts.subprocess,"run") as runner:
            for output in [json.dumps(response), "", "bad response", "{}"]:
                runner.return_value=subprocess.CompletedProcess([],10,output,"")
                item=drafts.oil_run(folder,"douyin",{},False,False)
                self.assertEqual(item["code"], "INPUT_CHANNEL_BROKEN")
                self.assertEqual(item["status"],"BLOCKED")

    def test_stop_control(self):
        with patch.object(drafts, "prepare_one", return_value={"status":"BLOCKED","code":"USER_CONTROL"}) as mock:
            result = drafts.run(self.work, list(drafts.SLOTS), "upload")
            self.assertEqual(mock.call_count, 1)
            self.assertEqual(result["X"]["status"], "BLOCKED")

    def test_x_draft_only_and_uncertain_result(self):
        directory = self.root / "x"
        directory.mkdir()
        package = {"videoPath": str(self.work / "测试_竖屏版.mp4"), "text": "草稿"}
        calls = []

        def api(route, body=None):
            calls.append((route, body))
            if route == "users/me":
                return {"id": "1"}
            if route == "posts/drafts":
                if body:
                    raise TimeoutError("lost response")
                return [{"id":"33","text":"草稿","media":{"media_ids":["22"]}}]
            if route.endswith("/initialize"):
                return {"id":"22"}
            if route.endswith("/append"):
                return None
            if route.endswith("/finalize"):
                return {"id":"22","processing_info":{"state":"pending"}}
            if route == "media/upload?media_id=22":
                return {"id":"22","processing_info":{"state":"succeeded"}}
            self.fail(route)
        with patch.dict(os.environ, X_USER_ID="1", X_ACCESS_TOKEN="test"), patch.object(
                x_draft, "request", api), patch.object(x_draft.time, "sleep"):
            with self.assertRaises(TimeoutError):
                x_draft.prepare(directory, package)
            self.assertEqual(x_draft.prepare(directory, package)["draftId"], "33")
            self.assertEqual(sum(route == "posts/drafts" and bool(body) for route, body in calls), 1)
            with self.assertRaises(ValueError):
                x_draft.prepare(directory, dict(package, text="改稿"), True)
        with self.assertRaises(ValueError):
            x_draft.request("tweets", {})


if __name__ == "__main__":
    unittest.main()
