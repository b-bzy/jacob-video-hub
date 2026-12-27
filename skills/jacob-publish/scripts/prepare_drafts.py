#!/usr/bin/env python3
"""Validate Jacob deliveries and prepare drafts. No publish or backup operation."""
import argparse
import fcntl
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import backup
import accounts
from accounts import ego_cli, ego_ready
import jacob_publish as release
import project as pr
import x_draft

OIL = Path(__file__).resolve().parents[1] / "vendor/oil"
STATE = Path.home() / ".local/state/jacob-publish"
# Explicit allowlist. A 3:4 local file may contain 小红书 in its name.
SLOTS = {
    "抖音": ("douyin", "9:16", ["3x4", "4x3"]),
    "视频号": ("wechat_channels", "3:4", ["3x4", "4x3"]),
    "B站": ("bilibili", "16:9", ["4x3", "16x9"]),
    "YouTube": ("youtube", "16:9", ["16x9"]),
    "X": ("x", "9:16", []),
}
COVER_KEYS = {"3x4": "vertical3x4Path", "4x3": "horizontal4x3Path", "16x9": "horizontal16x9Path"}
ERRORS = (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError,
          backup.BackupError, subprocess.SubprocessError, http.client.HTTPException)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def confirmed_options(label, options):
    """The example requires an explicit per-platform review. Legacy overrides remain valid."""
    release.reject_sample(options)
    if isinstance(options, dict) and "_confirmed" in options:
        required = {"text"} if label == "X" else {"title", "body", "tags"}
        if options["_confirmed"] is not True or not required <= options.keys():
            raise ValueError(f"{label} 示例须逐项填写并由本人确认 _confirmed 为 true")
        return {k: v for k, v in options.items() if k != "_confirmed"}
    return options


def platform_copy(work):
    overrides = pr.root_of(work) / pr.PACK.parent / "平台文案.json"
    settings = read(overrides) if overrides.exists() else {}
    if not isinstance(settings, dict) or set(settings) - SLOTS.keys():
        raise ValueError("平台文案仅支持抖音、视频号、B站、YouTube、X")
    return {label: confirmed_options(label, opts) for label, opts in settings.items()}


def inputs(work, inspect):
    folder = pr.root_of(work) / pr.PACK.parent
    path = folder / "上传清单.json"
    manifest = read(path) if path.is_file() else {}
    if not manifest.get("copy"):
        raise ValueError("缺少新版上传清单或 copy。请核对旧版画幅、定稿与文案后用 --manifest-only 刷新")
    if pr.parse_folder(work.name)[1] == "已发布" and not inspect:
        raise ValueError("已发布作品只允许复查")
    if (pr.finalization(work) or {}).get("schema") != 2:
        raise ValueError("缺少定稿首帧记录，请先用 finalize_media.py 定稿")
    files = release.file_list(work)
    current = release.make_manifest(work, files)
    for key in ("work", "files", "copy", "platforms", "platform_formats", "video_aspects"):
        if not current[key] or current[key] != manifest.get(key):
            raise ValueError(f"上传清单 {key} 已过期或不一致，请重新核对定稿")
    details = release.check_files(files)
    if any(item["codec"] != "h264" for item in details.values()):
        raise ValueError("成片应为 H.264，请核对定稿")
    fields, _ = release.copy_fields(work / pr.RELEASE, None, None, None)
    if release.EMPTY in fields:
        raise ValueError("标题、正文、关联词仍有待填项")
    settings = platform_copy(work)
    checklist = folder / pr.RELEASE
    done = set(re.findall(r"(?m)^- \[[xX]\] (.+?)\s*$", checklist.read_text())) if checklist.exists() else set()
    return manifest, fields, settings, done


def build_package(work, manifest, fields, label, options):
    release.reject_sample(fields)
    options = confirmed_options(label, options)
    platform, aspect, slots = SLOTS[label]
    allowed = {"title", "body", "tags", "covers"}
    if label == "X":
        allowed = {"text"}
    elif label == "YouTube":
        allowed |= {"audience", "visibility", "paidPromotion", "alteredContent", "category", "language"}
    if not isinstance(options, dict) or set(options) - allowed:
        raise ValueError(f"{label} 平台字段错误，仅接受 {sorted(allowed)}")
    title, body, tags = fields
    title, body = options.get("title", title), options.get("body", body)
    tags = options.get("tags", [s.lstrip("#") for s in tags.split()])
    if any(not isinstance(v, str) or not v.strip() or release.EMPTY in v for v in (title, body)) or "\n" in title:
        raise ValueError("请填写单行标题和非空正文")
    if not isinstance(tags, list) or any(not isinstance(t, str) or not re.fullmatch(r"[^#\s]+", t) for t in tags):
        raise ValueError("tags 应为不带 # 的字符串数组")
    if len(tags) != len(set(tags)):
        raise ValueError("话题重复，请核对 tags")
    video, *primary = manifest["platforms"][label]
    covers = pr.delivery_names(work)[1]
    if manifest["video_aspects"][video] != aspect or primary != [covers[s] for s in slots[:1]]:
        raise ValueError("视频或主封面与平台规格不符")
    pkg = {"videoPath": str(work / video), "title": title}
    hashtags = " ".join("#" + t for t in tags)
    if label == "X":
        text = options.get("text", f"{title}\n\n{body}\n\n{hashtags}")
        if not isinstance(text, str) or not text.strip() or release.EMPTY in text:
            raise ValueError("X 文案为空或未定稿")
        # Conservative local budget. Do not shorten user copy or silently remove links.
        if sum(1 if ord(ch) < 128 else 2 for ch in text) > 280:
            raise ValueError("X 文案超出默认预算，请在平台文案.json 的 X.text 提供短版")
        return {"videoPath": pkg["videoPath"], "text": text}
    pkg["cover"] = {"uploadCustomCover": True, **{COVER_KEYS[s]: str(work / covers[s]) for s in slots}}
    custom = options.get("covers", {})
    if not isinstance(custom, dict) or set(custom) - set(slots):
        raise ValueError("自定义封面槽位不符合平台要求")
    for ratio, asset in custom.items():
        filename = asset["file"]
        if not filename.endswith("_" + ratio + ".png") or Path(filename).name != filename:
            raise ValueError("平台封面只接受同画幅定稿 PNG 文件名")
        path = pr.root_of(work) / pr.PACK.parent / "平台封面" / filename
        release.check_files([path])
        if pr.sha256(path) != asset["sha256"]:
            raise ValueError("平台专用封面与确认版本不符")
        pkg["cover"][COVER_KEYS[ratio]] = str(path)
    if label == "抖音":
        pkg.update(douyinDescription=body, douyinTopics=tags)
    elif label == "视频号":
        if len(tags) > 5 or "#" in body:
            raise ValueError("视频号请将话题独立放在 tags，最多 5 个")
        pkg.update(wechatDescription=f"{title}\n\n{body}\n\n{hashtags}", wechatTags=tags)
    elif label == "B站":
        pkg.update(bilibiliDescription=body, bilibiliTags=tags, bilibiliAllowedAutoTags=[])
    elif label == "YouTube":
        if options.get("audience") not in ("made_for_kids", "not_made_for_kids"):
            raise ValueError("请在平台文案.json 确认 YouTube.audience 儿童受众设置")
        pkg.update(youtubeDescription=body, youtubeTags=tags, youtubeVisibility="private")
        for key, value in options.items():
            if key in ("title", "body", "tags", "covers"):
                continue
            if type(value) is not (bool if key in ("paidPromotion", "alteredContent") else str):
                raise ValueError("YouTube 字段类型错误 " + key)
            pkg["youtube" + key[0].upper() + key[1:]] = value
    return pkg


def oil_env(directory, platform, work):
    config = directory / "config.json"
    pr.write(config, pr.json_text({
        "schemaVersion": 2, "onboarding": {"completed": True}, "sourceDirectory": str(work),
        "availablePlatforms": [platform], "defaultPlatforms": [platform],
        "declarations": {"originalityPolicy": "ask_each_run"},
    }))
    env = {k: v for k, v in os.environ.items() if not k.startswith(("VIDEO_PUBLISHER_", "X_", "JACOB_"))}
    env["VIDEO_PUBLISHER_CONFIG"] = str(config)
    if ego_cli():
        env["VIDEO_PUBLISHER_V2_EGO_COMMAND"] = ego_cli()
    return env


def oil_run(directory, platform, env, inspect, original):
    job = "jacob-" + digest([str(directory), platform])[:20]
    state = directory / job / "state.json"
    check_only = inspect or (directory / "ready").exists()
    if state.exists() and read(state).get("status") == "ready":
        check_only = True
    if state.exists() and not check_only and env.get("JACOB_RESUME") != "1":
        old = read(state)
        previous = old.get("platforms", {}).get(platform, {})
        if previous.get("taskSpaceId") is not None or previous.get("history"):
            return {"status":"BLOCKED", "code":"EXISTING_TASK", "job":job,
                    "space":previous.get("taskSpaceId"),
                    "reason":"已有任务，请先 --inspect。本人明确继续后用单平台 --resume-interrupted，勿重复传片"}
    if check_only and not state.exists():
        raise ValueError("未找到原任务，禁止新建草稿")
    if not check_only and platform in ("bilibili", "wechat_channels") and not original:
        raise ValueError("需本人确认本期原创后加 --confirm-original-rights")
    if not ego_ready():
        raise ValueError("Ego Lite 运行时尚未就绪，请完成欢迎页设置并检查浏览器权限")
    accounts.require_match(next(label for label, config in SLOTS.items() if config[0] == platform))
    if not check_only:
        pr.write(directory.parent / "active", directory.name)
    args = ["node", str(OIL / "v2/publisher.mjs"), "--package", str(directory / "package.json"),
            "--platform", platform, "--state-root", str(directory), "--job-id", job,
            "--keep-space", "--no-cleanup-stale-spaces"]
    if state.exists():
        args.append("--reuse-space")
    if check_only:
        args.append("--inspect-only")
    elif original:
        args.append("--confirm-original-rights")
    env["JACOB_INSPECT_ONLY"] = "1" if check_only else "0"
    result = subprocess.run(args, env=env, capture_output=True, text=True)
    pr.write(directory / "engine.log", result.stderr)
    try:
        summary = json.loads(result.stdout)
        item = summary["platforms"][platform]
        if (not isinstance(item, dict) or
                not {"ready", "missing", "taskSpaceId", "evidencePath"} <= item.keys() or
                not isinstance(summary.get("ready"), bool) or not isinstance(item["ready"], bool) or
                not isinstance(item["missing"], list) or
                not isinstance(item.get("blocker") or {}, dict)):
            raise ValueError("invalid observation")
    except (ValueError, TypeError, KeyError):
        return {"status": "BLOCKED", "code": "INPUT_CHANNEL_BROKEN", "job": job,
                "reason": "发布引擎未返回有效报告。请检查当前窗口及本机 engine.log 后再续接"}
    blocker = item.get("blocker") or {}
    # A late verifier may report only missing fields. Preserve terminal signals
    # from the controller even when a platform's last observation is incomplete.
    paused = {"paused_user":"USER_CONTROL", "paused_input":"INPUT_CHANNEL_BROKEN"}
    if summary.get("status") in paused:
        code = paused[summary["status"]]
        return {"status":"BLOCKED", "code":code, "job":job, "space":item["taskSpaceId"],
                "reason":blocker.get("message") or ("本人已接管" if code == "USER_CONTROL" else "输入通道异常"),
                "missing":item["missing"], "evidence":item["evidencePath"]}
    ok = (result.returncode == 0 and summary["ready"] is True and item["ready"] is True
          and not item["missing"] and not blocker and item["taskSpaceId"] is not None)
    if ok:
        pr.write(directory / "ready", job)
    return {"status": "READY" if ok else "BLOCKED", "space": item["taskSpaceId"],
            "code": blocker.get("code"), "reason": blocker.get("message"),
            "missing": item["missing"], "evidence": item["evidencePath"], "job": job}


def prepare_one(work, base, data, label, mode, original, resume=False, repair_slot=None):
    manifest, fields, options, done = data
    if label in done and mode == "upload":
        raise ValueError("平台清单已标记发布，禁止重复上传")
    platform = SLOTS[label][0]
    pkg = build_package(work, manifest, fields, label, options.get(label, {}))
    paths = [pkg["videoPath"]] + [v for k, v in pkg.get("cover", {}).items() if k.endswith("Path")]
    custom = options.get(label, {}).get("covers", {})
    hashes = {s: (manifest["files"][Path(s).name]["sha256"] if Path(s).parent == work
                  else custom[Path(s).stem.split("_")[-1]]["sha256"]) for s in paths}
    fingerprint = digest([pkg, hashes])
    folder = base / platform
    directory = folder / fingerprint
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    active = folder / "active"
    if active.exists() and active.read_text() != fingerprint and mode != "plan":
        raise ValueError("已存在另一版草稿，请先核对旧稿，禁止自动另建")
    if (mode == "inspect" or resume) and not active.exists():
        raise ValueError("尚无任务可复查")
    if label == "X":
        if mode != "inspect" and not (directory / "x-receipt.json").exists():
            x_draft.convert(Path(pkg["videoPath"]), directory)
        pkg["videoPath"] = str(directory / "X-720x1280.mp4")
    target = directory / "package.json"
    pr.write(target, pr.json_text(pkg))
    if label != "X":
        env = oil_env(directory, platform, work)
        if resume:
            job = directory / ("jacob-" + digest([str(directory), platform])[:20]) / "state.json"
            if not job.is_file():
                raise ValueError("续接缺少原任务记录")
            prior = read(job).get("platforms", {}).get(platform, {})
            if not prior.get("taskSpaceId") or not prior.get("taskSpaceName"):
                raise ValueError("续接缺少可核对的原窗口")
            env["JACOB_RESUME"] = "1"
            env["JACOB_REPAIR_SLOT"] = repair_slot or ""
        check = subprocess.run(["node", str(OIL / "check-package.mjs"), platform, str(target)],
                               capture_output=True, text=True, env=env)
        if check.returncode:
            reason = "; ".join(json.loads(check.stdout)["errors"]) if check.stdout else "请检查 Node.js 18+"
            raise ValueError(reason)
    if mode == "plan":
        return {"status": "VALIDATED", "package": str(target), "video": Path(pkg["videoPath"]).name,
                "covers": [Path(s).name for s in paths[1:]]}
    if any(pr.sha256(Path(name)) != expected for name, expected in hashes.items()):
        raise ValueError("执行前素材发生变化")
    if label == "X":
        if not os.getenv("X_ACCESS_TOKEN") or not os.getenv("X_USER_ID"):
            raise ValueError("需配置 X_ACCESS_TOKEN 和 X_USER_ID，本机副本已准备")
        try:
            return x_draft.prepare(directory, pkg, mode == "inspect")
        finally:
            if (directory / "x-receipt.json").exists():
                pr.write(active, fingerprint)
    return oil_run(directory, platform, env, mode == "inspect", original)


def run(work, labels, mode, original=False, resume=False, repair_slot=None):
    if resume and (mode not in ("upload", "inspect") or len(labels) != 1 or labels[0] == "X"):
        raise ValueError("续接只支持单个已有网页任务")
    if repair_slot and (not resume or mode != "upload" or labels != ["抖音"]
                        or repair_slot not in ("portrait", "landscape")):
        raise ValueError("补封面仅用于已核对的抖音原窗口")
    if not labels or set(labels) - SLOTS.keys() or mode not in ("plan", "upload", "inspect"):
        raise ValueError("仅支持五个指定平台的预检、准备和复查")
    work = pr.safe_work(work)
    platform_copy(work)  # Reject copied examples before creating a draft state directory.
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    base = STATE / digest(str(work))[:20]
    base.mkdir(mode=0o700, exist_ok=True)
    with (STATE / "draft.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        data = inputs(work, mode == "inspect")
        results = {}
        stop = False
        for label in dict.fromkeys(labels):
            try:
                if stop:
                    raise ValueError("用户接管或输入通道中断，暂停余下平台")
                item = prepare_one(work, base, data, label, mode, original, resume, repair_slot)
                stop = item.get("code") in ("USER_CONTROL", "INPUT_CHANNEL_BROKEN")
            except accounts.AccountBlocked as exc:
                stop = exc.code in ("USER_CONTROL", "EGO_UNAVAILABLE")
                item = {"status": "BLOCKED", "code": exc.code, "reason": str(exc)}
            except ERRORS as exc:
                item = {"status": "BLOCKED", "reason": str(exc)}
            results[label] = item
            pr.write(base / (mode + ".json"), pr.json_text(results))
        return results


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("work", type=Path, nargs="?")
    parser.add_argument("--platform", action="append", choices=SLOTS)
    parser.add_argument("--confirm-original-rights", action="store_true")
    parser.add_argument("--resume-interrupted", action="store_true", help="本人明确要求后复查同一账号、素材与原窗口")
    parser.add_argument("--repair-cover-slot", choices=["portrait","landscape"], help="仅修正已核对差异的单个抖音封面")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--upload", action="store_true", help="仅准备草稿，平台最终按钮由本人点击")
    mode.add_argument("--inspect", action="store_true")
    mode.add_argument("--doctor", action="store_true")
    args = parser.parse_args()
    if args.doctor:
        checks = {key: shutil.which(key) for key in ("node", "ffmpeg", "ffprobe", "ego-browser")}
        checks["ego-browser"] = ego_cli()
        checks["Ego runtime ready"] = ego_ready()
        checks["X credentials present"] = all(os.getenv(k) for k in ("X_ACCESS_TOKEN", "X_USER_ID"))
        print(pr.json_text(checks))
        return 0 if all(checks.values()) else 1
    if not args.work:
        parser.error("请指定单个作品目录")
    try:
        results = run(args.work, args.platform or list(SLOTS),
                      "upload" if args.upload else "inspect" if args.inspect else "plan",
                      args.confirm_original_rights, args.resume_interrupted, args.repair_cover_slot)
    except ERRORS as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(pr.json_text(results))
    return int(any(item["status"] == "BLOCKED" for item in results.values()))


if __name__ == "__main__":
    sys.exit(main())
