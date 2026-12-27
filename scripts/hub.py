#!/usr/bin/env python3
"""Jacob Video Hub · 本机引导、环境检查和只读版本提醒。"""
import argparse
import http.client
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from threading import Thread

HUB = Path(__file__).resolve().parents[1]
CONFIG = Path.home() / ".config" / "jacob-video-hub" / "config.json"
DEFAULT_STATE = Path.home() / ".local" / "state" / "jacob-video-hub"
REPO = "b-bzy/jacob-video-hub"
RELEASES = f"https://github.com/{REPO}/releases"
ASPECTS = ("16:9", "9:16", "3:4")
TIMEOUT = 2


def read_config():
    if CONFIG.is_symlink() or CONFIG.parent.is_symlink():
        raise ValueError("不读取链接形式的配置。")
    if not CONFIG.exists():
        return {}
    info = CONFIG.stat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & 0o077 or info.st_size > 65536):
        raise ValueError("请确认配置归本人所有，文件权限为 0600，大小不超过 64 KiB。")
    data = json.loads(CONFIG.read_text(encoding="utf-8"))
    if (not isinstance(data, dict) or data.get("schema") != 1
            or not isinstance(data.get("check_updates"), bool)
            or not isinstance(data.get("preferences"), dict)):
        raise ValueError("配置格式或版本不符，已保留原文件。")
    for key in ("content_root", "state_root"):
        raw = data.get(key)
        if not isinstance(raw, str) or not (Path(raw).is_absolute() or raw.startswith("~/")):
            raise ValueError("需要绝对路径或以 ~/ 开头的用户路径。")
        data[key] = str(Path(raw).expanduser())
    return data


def store(data, previous):
    CONFIG.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder = CONFIG.parent.stat()
    if CONFIG.parent.is_symlink() or folder.st_uid != os.getuid() or folder.st_mode & 0o022:
        raise ValueError("需使用本人所有且其他用户不可写的本机配置目录。")
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=CONFIG.parent,
                                     delete=False) as temp:
        json.dump(data, temp, indent=2, ensure_ascii=False)
        temp.write("\n")
    try:
        if read_config() != previous:
            raise ValueError("配置已变化，请重新检查。")
        if previous:
            os.replace(temp.name, CONFIG)
        else:
            os.link(temp.name, CONFIG)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def values(text):
    return list(dict.fromkeys(t.strip() for t in re.split("[,，]", text) if t.strip()))


def setup(args):
    if args.demo:
        print("仅体验示例。请按 README 运行合成样例，无需配置或账号。")
        return 0
    previous = read_config()
    if previous and not args.edit:
        print("已有本机设置，未覆盖。修改时请使用 setup --edit。")
        return 0 if not args.non_interactive else 2
    if not args.non_interactive:
        if not previous and not args.content_root:
            if input("只试示例按回车，设置自己的工作区输入 y  ").strip().lower() != "y":
                print("已跳过设置，按 README 试跑即可。")
                return 0
        print("只保存本机设置。请勿填写密码、令牌、Cookie 或 SSH 私钥。")

    def field(option, question, default=""):
        supplied = getattr(args, option)
        if supplied is not None:
            return supplied.strip()
        if args.non_interactive:
            return default
        return input(f"{question} [{default}]  ").strip() or default

    content = field("content_root", "作品目录（已有作品保留原位置）", previous.get("content_root", ""))
    state = field("state_root", "个人运行状态目录", previous.get("state_root", str(DEFAULT_STATE)))
    if not content or not state:
        raise ValueError("制作自己的内容时请指定作品目录和本机状态目录。")
    content, state = (Path(p).expanduser().resolve() for p in (content, state))
    if content.is_relative_to(state) or state.is_relative_to(content):
        raise ValueError("作品和个人状态应分开存放，请选择互不包含的目录。")
    for path in (content, state):
        if path.is_relative_to(HUB) or path.is_relative_to(CONFIG.parent.resolve()):
            raise ValueError("请将工作区和状态放在工具包与配置目录之外。")
        if path.exists() and (not path.is_dir() or not os.access(path, os.W_OK)):
            raise ValueError("目标目录不可写。")

    prefs = dict(previous.get("preferences", {}))
    aspects = values(field("aspects", "常用画幅，逗号分隔", ",".join(prefs.get("aspects", ASPECTS))))
    if not aspects or not set(aspects).issubset(ASPECTS):
        raise ValueError("请选择 16:9、9:16、3:4 中的一项或多项。")
    prefs.update(
        aspects=aspects,
        platforms=values(field("platforms", "常用平台，可跳过", ",".join(prefs.get("platforms", [])))),
        language=field("language", "字幕语言", prefs.get("language", "zh-CN")),
        style=field("style", "常用风格", prefs.get("style", "通用")),
    )
    updates = field("updates", "启动时查询 GitHub 公开稳定版，只提醒不安装（on/off）",
                    "on" if previous.get("check_updates", True) else "off")
    if updates not in ("on", "off"):
        raise ValueError("版本提醒只接受 on 或 off。")
    data = dict(previous, schema=1, content_root=str(content), state_root=str(state),
                preferences=prefs, check_updates=updates == "on")
    if previous == data:
        print("设置未变化。")
        return 0
    if not args.non_interactive:
        print("将保存以下设置。不会迁移工程、切换账号或更改原有 Publish 配置。")
        for key, value in data.items():
            if key in ("content_root", "state_root", "preferences", "check_updates"):
                print(key, json.dumps(value, ensure_ascii=False))
        if input("确认保存输入 y，其余取消  ").strip().lower() != "y":
            print("已取消。")
            return 0
    for path in (content, state):
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    store(data, previous)
    print("已保存到 ~/.config/jacob-video-hub/config.json。未启用新备份，已有 Publish 配置独立保留。")
    return 0


def semver(value):
    if not isinstance(value, str) or len(value) > 96:
        return None
    part = r"(0|[1-9][0-9]*)"
    match = re.fullmatch("v?" + r"\.".join([part] * 3)
                         + r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?", value)
    return tuple(map(int, match.groups())) if match else None


def version():
    current = (HUB / "VERSION").read_text(encoding="utf-8").strip()
    if semver(current) is None:
        raise ValueError("无法识别本地稳定版本。")
    return current


def latest():
    # Anonymous fixed destination. No git remote, local path, project, OAuth or redirects.
    conn = http.client.HTTPSConnection("api.github.com", timeout=TIMEOUT)
    try:
        conn.request("GET", f"/repos/{REPO}/releases/latest", headers={
            "Accept": "application/vnd.github+json", "User-Agent": "jacob-video-hub"})
        response = conn.getresponse()
        if response.status != 200:
            return None
        payload = response.read(524289)
        if len(payload) > 524288:
            return None
        release = json.loads(payload)
        if (not isinstance(release, dict) or release.get("draft") is not False
                or release.get("prerelease") is not False):
            return None
        tag = release.get("tag_name")
        return tag if semver(tag) is not None else None
    finally:
        conn.close()


def check_update(args):
    def message(note):
        if not args.quiet:
            print(note)
        return 0
    if args.offline or os.getenv("JACOB_HUB_OFFLINE") == "1":
        return message("离线模式，跳过版本检查。")
    if os.getenv("JACOB_HUB_UPDATE_CHECKED") == "1":
        return message("本次流程已检查，跳过重复查询。")
    try:
        if not read_config().get("check_updates", True):
            return message("已关闭联网检查。")
        current = version()
    except (ValueError, OSError):
        return message("本地配置或版本不可用，跳过联网检查。")
    results = Queue(maxsize=1)

    # A socket timeout alone does not bound DNS resolution or slow replies.
    def lookup():
        try:
            results.put(latest())
        except (OSError, ValueError, http.client.HTTPException, RecursionError):
            results.put(None)

    try:
        Thread(target=lookup, daemon=True).start()
        tag = results.get(timeout=TIMEOUT)
    except (Empty, RuntimeError):
        tag = None
    if not tag:
        return message("未取得有效稳定版信息，继续使用本地版本。")
    if semver(tag) > semver(current):
        print(f"Jacob Video Hub 有新版本 {current} → {tag}。查看变更 {RELEASES}/tag/{tag}")
        print("可稍后处理，或确认后单独安装。当前文件和工程版本锁保持不变。")
        return 0
    return message(f"本机 {current}，未发现更新的稳定版本。")


def doctor(_args):
    current = version()
    config = read_config()
    print("Jacob Video Hub", current)
    print("本地工作区", "已配置" if config else "未配置，可直接试跑示例")
    print("启动提醒", "开启" if config.get("check_updates", True) else "关闭")
    base = {"Python 3.11+": sys.version_info >= (3, 11), "ffprobe": bool(shutil.which("ffprobe"))}
    try:
        encoders = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], timeout=5,
                                  capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        encoders = ""
    base["FFmpeg libx264 + AAC"] = " libx264 " in encoders and " aac " in encoders
    for package, minimum in (("Pillow", 10), ("numpy", 1)):
        try:
            base[package] = int(importlib.metadata.version(package).split(".")[0]) >= minimum
        except (importlib.metadata.PackageNotFoundError, ValueError):
            base[package] = False
    if config:
        for key in ("content_root", "state_root"):
            path = Path(config[key])
            base[key] = path.is_dir() and os.access(path, os.R_OK | os.W_OK)
    for name, ready in base.items():
        print(name, "可用" if ready else "待配置")
    print("OpenCV（片头样例需要）", "已找到" if importlib.util.find_spec("cv2") else "待配置")
    return int(not all(base.values()))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = ap.add_subparsers(required=True)
    commands.add_parser("doctor", help="离线检查环境，输出中不含实际路径").set_defaults(run=doctor)
    config = commands.add_parser("setup", help="首次配置或编辑偏好，保留旧工程", allow_abbrev=False)
    config.set_defaults(run=setup)
    mode = config.add_mutually_exclusive_group()
    mode.add_argument("--demo", action="store_true", help="只体验示例，不写入用户配置")
    mode.add_argument("--edit", action="store_true", help="修改现有设置，未指定的偏好保持原值")
    config.add_argument("--non-interactive", action="store_true", help="不提问，使用给定参数或默认值")
    config.add_argument("--content-root", help="用户的作品目录")
    config.add_argument("--state-root", help="本地状态目录")
    config.add_argument("--language", help="常用字幕语言")
    config.add_argument("--style", help="风格描述")
    config.add_argument("--aspects", help="画幅，以逗号分隔")
    config.add_argument("--platforms", help="常用平台，以逗号分隔，仅用于偏好")
    config.add_argument("--updates", choices=["on", "off"], help="启动时检查公开稳定版")
    update = commands.add_parser("check-update", help="仅查询稳定版，离线不会阻止工作", allow_abbrev=False)
    update.set_defaults(run=check_update)
    update.add_argument("--offline", action="store_true", help="本次不联网")
    update.add_argument("--quiet", action="store_true", help="只在发现新版时提醒")
    args = ap.parse_args(argv)
    try:
        return args.run(args)
    except (OSError, ValueError, RuntimeError, EOFError, TypeError):
        print("请检查目录权限、配置格式和输入参数。未覆盖原配置。", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
