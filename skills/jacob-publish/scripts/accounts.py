#!/usr/bin/env python3
"""Read-only browser login checks and local account pinning. Never handle credentials."""
import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys

import project as pr

HERE = Path(__file__).resolve().parent
STATE = Path.home() / ".local/state/jacob-publish"
BINDINGS = Path.home() / ".config/jacob-publish/accounts.json"
SITES = {
    "抖音": ("douyin", "https://creator.douyin.com/creator-micro/home"),
    "视频号": ("wechat_channels", "https://channels.weixin.qq.com/platform"),
    "B站": ("bilibili", "https://account.bilibili.com/account/home"),
    "YouTube": ("youtube", "https://studio.youtube.com/"),
    "X": ("x", "https://x.com/home"),
}
ACTIONS = {
    "ONBOARDING": "请本人完成 Ego Lite 欢迎页",
    "EGO_UNAVAILABLE": "请检查 Ego Lite 安装与运行状态",
    "LOGIN_REQUIRED": "请本人扫码或登录",
    "VERIFY_REQUIRED": "请本人处理平台安全验证",
    "USER_CONTROL": "等待本人完成操作并明确交还控制",
    "SPACE_CHANGED": "原检查窗口已关闭或变化，请本人核对后重新检查",
    "PAGE_MISSING": "登录页已关闭，请重新检查",
    "PAGE_UNAVAILABLE": "页面加载失败，请检查网络或登录重定向",
    "UNKNOWN_ORIGIN": "页面来源变化，请人工核对",
    "UNKNOWN": "未发现完整后台证据，请人工核对",
    "IDENTITY_UNKNOWN": "已见后台，未能确定当前账号",
    "UNBOUND": "账号可见，待本人核对并绑定",
    "MISMATCH": "与已绑定账号不一致，请切回本人账号",
    "MATCH": "本次读取与已绑定标识一致",
}


def ego_cli():
    bundled = Path("/Applications/ego lite.app/Contents/Frameworks/ego Framework.framework/Helpers/ego-browser")
    return shutil.which("ego-browser") or (str(bundled) if os.access(bundled, os.X_OK) else None)


def ego_ready():
    command = ego_cli()
    if not command:
        return False
    try:
        probe = subprocess.run([command, "nodejs", "-e",
            'console.log("JACOB_EGO_OK",typeof createTaskSpace,typeof useTaskSpace,typeof listTaskSpaces)'],
            capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return probe.returncode == 0 and "JACOB_EGO_OK function function function" in probe.stdout


def read_local(path):
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError("不读取链接形式的账号状态")
    if not path.exists():
        return {}
    if path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077:
        raise ValueError("账号状态文件应仅供本人读取")
    data = json.loads(path.read_text())
    if not isinstance(data, dict):
        raise ValueError("账号状态文件格式无效")
    return data


def execute(mode, labels, session):
    command = ego_cli()
    if not command:
        return {"error":"EGO_UNAVAILABLE"}
    config = dict(mode=mode, targets=dict(SITES[k] for k in labels),
                  spaceName=session["name"], expectedSpace=session.get("space"),
                  pageLabels=session.get("pages", {}), keepLabels=session.get("keep", []))
    script = "const {mode,targets,spaceName,expectedSpace,pageLabels,keepLabels}=" + json.dumps(config) + ";\n"
    for file in ["account_page.mjs", "account_session.mjs"]:
        script += (HERE / file).read_text(encoding="utf-8") + "\n"
    try:
        result = subprocess.run([command, "nodejs"], input=script, text=True, capture_output=True,
                                timeout=45 + 35 * len(labels))
    except (OSError, subprocess.TimeoutExpired):
        return {"error":"EGO_UNAVAILABLE"}
    combined = result.stdout + "\n" + result.stderr
    # Never persist raw browser output, DOM, login fields, cookies or URLs.
    for line in reversed(combined.splitlines()):
        if line.startswith("JACOB_ACCOUNTS:"):
            return json.loads(line.split(":", 1)[1])
    if "onboarding" in combined.lower():
        return {"error":"ONBOARDING"}
    if "user_control" in combined.lower() or "taken control" in combined.lower():
        return {"error":"USER_CONTROL"}
    return {"error":"EGO_UNAVAILABLE"}


def inspect(labels, mode="check", bind=None):
    if mode not in ("check", "login", "resume") or not labels or set(labels) - SITES.keys():
        raise ValueError("只允许检查指定五个平台")
    if bind is not None and (len(labels) != 1 or mode != "check"):
        raise ValueError("每次绑定一个平台，请提供本次核对的标识码")
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (STATE / "accounts.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return _inspect(labels, mode, bind)


def _inspect(labels, mode, bind):
    pins = read_local(BINDINGS)
    pending = STATE / "login-window.json"
    session = read_local(pending)
    if session and mode != "resume":
        raw = {"error":"USER_CONTROL"}
    else:
        if mode == "resume":
            if not session or session["labels"] != labels:
                raise ValueError("须在本人交还控制后，使用原平台列表复查登录窗口")
        else:
            session = {"name":"Jacob 账号检查 " + secrets.token_hex(6), "labels":labels}
        raw = execute(mode, labels, session)
        if raw.get("space"):
            session.update(space=raw["space"], pages=raw["pages"])
            if raw["handoff"]:
                pr.write(pending, pr.json_text(session))
            else:
                if mode == "resume":
                    session["keep"] = [page for site, page in raw["pages"].items()
                                       if raw["results"][site]["status"] != "SIGNED_IN"]
                finished = execute("finish", [], session)
                if not finished.get("finished"):
                    raw = {"error":finished.get("error", "EGO_UNAVAILABLE")}
                else:
                    pr.write(pending, "{}\n")
        elif raw.get("error") == "SPACE_CHANGED":
            pr.write(pending, "{}\n")
    report = {}
    for label in labels:
        key = SITES[label][0]
        result = raw.get("results", {}).get(key, {})
        code = raw.get("error") or result.get("status", "UNKNOWN")
        info = {}
        if code == "SIGNED_IN":
            identity = result.get("identity")
            if not identity:
                code = "IDENTITY_UNKNOWN"
            else:
                fingerprint = hashlib.sha256((key + "/" + identity).encode()).hexdigest()
                info["identityType"] = identity.split(":", 1)[0] if ":" in identity else "handle"
                value = identity.partition(":")[2] or identity
                info["hint"] = value[:1] + "…" + (value[-2:] if len(value)>3 else "")
                info["checkCode"] = fingerprint[:12]
                if bind:
                    if bind != info["checkCode"]:
                        raise ValueError("账号标识变化或核对码不符，未绑定")
                    if key in pins and pins[key] != fingerprint:
                        raise ValueError("已绑定其他账号，禁止自动替换")
                    BINDINGS.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    pins[key] = fingerprint
                    pr.write(BINDINGS, pr.json_text(pins))
                code = "UNBOUND" if key not in pins else "MATCH" if pins[key] == fingerprint else "MISMATCH"
        if code not in ACTIONS:
            code = "UNKNOWN"
        if label == "X":
            info["draftAPI"] = ("CONFIGURED_NOT_VERIFIED" if os.getenv("X_ACCESS_TOKEN") and
                                os.getenv("X_USER_ID") else "NOT_CONFIGURED")
        report[label] = dict(status=code, action=ACTIONS[code], **info)
    pr.write(STATE / "account-status.json", pr.json_text({
        "checkedAt":datetime.now(timezone.utc).isoformat(), "platforms":report}))
    return report


class AccountBlocked(ValueError):
    def __init__(self, label, item):
        self.code = item["status"]
        super().__init__(f'{label} {self.code} · {item["action"]}')


def require_match(label):
    item = inspect([label])[label]
    if item["status"] != "MATCH":
        raise AccountBlocked(label, item)


def interactive():
    """Run in the user's terminal. Never ask for a password or a verification code."""
    print("Jacob 账号检查 · 只检查登录，不上传作品。仅在浏览器内输入登录信息。")
    pending = STATE / "login-window.json"
    while True:
        previous = read_local(pending)
        if previous:
            print("请在 Ego Lite 窗口完成登录或扫码。仅在你操作完毕后交还控制。")
            if input("按回车复查，输入 q 保留窗口并退出 ").strip():
                return 1
            results = inspect(previous["labels"], "resume")
        else:
            results = inspect(list(SITES), "login")
        for name, item in results.items():
            print(name, item["action"], item.get("hint", ""))
        if read_local(pending):
            if any(v["status"] in ("USER_CONTROL", "EGO_UNAVAILABLE") for v in results.values()):
                return 1
            continue
        if any(v["status"] == "ONBOARDING" for v in results.values()):
            if input("请完成 Ego Lite 首次设置后按回车，输入 q 退出 ").strip():
                return 1
            continue
        break
    for name, item in results.items():
        if item["status"] == "UNBOUND":
            print(name, "当前账号标识", item["hint"], "识别依据", item["identityType"])
            if input("确认这是要使用的账号？输入 y 绑定，回车跳过 ").strip().lower() == "y":
                results[name] = inspect([name], bind=item["checkCode"])[name]
                print(name, results[name]["action"])
    print("X 网页登录与草稿 API 单独检查。", results.get("X", {}).get("draftAPI", ""))
    if any(item["status"] != "MATCH" for item in results.values()):
        print("有账号仍待核对，已绑定的账号保持不变。可单独运行 accounts.py --login --platform 平台名。")
    return int(any(v["status"] != "MATCH" for v in results.values()))


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--platform", action="append", choices=SITES)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--interactive", action="store_true", help="本人在终端逐步操作登录和绑定")
    group.add_argument("--login", action="store_true", help="打开后台并交给本人手动登录")
    group.add_argument("--resume", action="store_true", help="仅在本人确认已完成操作后读取原窗口")
    group.add_argument("--bind", metavar="CHECK_CODE", help="本人确认后按核对码绑定单个账号")
    a = parser.parse_args()
    try:
        if a.interactive:
            if a.platform:
                raise ValueError("交互入口一次检查五个平台，指定平台请用 --login")
            return interactive()
        labels = list(dict.fromkeys(a.platform or SITES))
        if a.resume and not a.platform:
            labels = read_local(STATE / "login-window.json").get("labels", labels)
        result = inspect(labels, "login" if a.login else "resume" if a.resume else "check", a.bind)
        print(pr.json_text(result))
        return int(any(item["status"] != "MATCH" for item in result.values()))
    except (OSError, KeyError, ValueError, TypeError, EOFError) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
