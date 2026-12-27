"""只读续剪。按原工程版本选择本地引擎并报告缺项，不升级、不登记。"""

import argparse
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import subprocess
import sys

from check_plan import ERRORS, require
from project_source import sha256
from workflow_dependencies import BASE, fingerprint, lock
from workflow_project import load

P0 = "5b459aa100796d0ce66fdb86fa924a4b3f1d4cbc"
P0_EXTENDED = "e0e9539c6e343e905fd5953a6136c00ce75c3fdc"


def legacy_selection(root, explicit=None):
    """Both releases wrote schema 1 without a lock. Never claim a historical commit."""
    style = load(root / "style.json")
    settings = style.get("layouts", {})
    require(isinstance(settings, dict), "旧工程 style.json 格式异常")
    newer = any(
        isinstance(s, dict) and s.get("strategy") == "semantic"
        for s in settings.values()
    )
    if newer:
        return P0_EXTENDED, "feature"
    if explicit is not None and clean(explicit, P0_EXTENDED):
        return P0_EXTENDED, "explicit"
    return P0, "explicit" if explicit is not None else "compatible"


def selection(root, explicit=None):
    project = load(root / "project.json")
    schema = project["schema"]
    require(
        type(schema) is int and schema in (1, 2), "未知工程版本，请核对 project.json"
    )
    path = root / "versions.lock"
    require(not path.is_symlink(), "请恢复工程内的原始版本锁")
    if schema == 1:
        require(
            not path.exists()
            and not {"id", "source_sha256"}.intersection(project)
            and not any(
                (root / n).exists()
                for n in ("口播导入.json", "试剪导入.json", "source.local.json")
            ),
            "旧工程标记和版本锁冲突，请找回原记录",
        )
        code, basis = legacy_selection(root, explicit)
        return (
            project,
            dict(
                release="v9.0.0-p0" if code == P0 else "schema1-e0e9539",
                commit=code,
                content=None,
            ),
            basis,
        )
    pin = load(path)
    require(
        set(pin) == {"release", "commit", "content"}
        and re.fullmatch("[0-9a-f]{64}", pin["content"])
        and (pin["commit"] is None or re.fullmatch("[0-9a-f]{40}", pin["commit"])),
        "工程锁格式异常，请恢复原件",
    )
    return project, pin, "versions.lock"


def desired(root, explicit=None):
    return selection(root, explicit)[:2]


def git(here, *args):
    return subprocess.check_output(
        ["git", "-C", str(here), *args], stderr=subprocess.DEVNULL
    )


def common_directory(here):
    # --git-common-dir may return either an absolute path or one relative to -C.
    return (
        here / os.fsdecode(git(here, "rev-parse", "--git-common-dir").strip())
    ).resolve()


def checkouts(commit):
    """Return working trees, never the submodule's .git/modules administration directory."""
    if not (BASE / ".git").exists():
        return
    # An installed submodule may be the right version even when worktree list only
    # knows its admin path. choose() still checks its root, commit and clean state.
    yield BASE
    try:
        common = common_directory(BASE)
        raw = git(BASE, "worktree", "list", "--porcelain", "-z")
    except (OSError, subprocess.CalledProcessError):
        return
    for block in raw.split(b"\0\0"):
        lines = block.split(b"\0")
        if (
            not lines[0].startswith(b"worktree ")
            or ("HEAD " + commit).encode() not in lines
        ):
            continue
        here = Path(os.fsdecode(lines[0][len(b"worktree ") :]))
        try:
            if here.samefile(common):
                # From an older linked tree, recover the main submodule using
                # Git's own core.worktree, independently of the project.
                here = Path(
                    os.fsdecode(git(here, "rev-parse", "--show-toplevel").strip())
                )
            if not here.samefile(BASE) and common_directory(here).samefile(common):
                yield here
        except (OSError, subprocess.CalledProcessError):
            continue


def clean(path, commit):
    try:
        return (
            (path / "scripts/workflow.py").is_file()
            and Path(
                os.fsdecode(git(path, "rev-parse", "--show-toplevel").strip())
            ).samefile(path)
            and git(path, "rev-parse", "HEAD").decode().strip() == commit
            and not git(path, "status", "--porcelain", "--untracked-files=normal")
        )
    except (OSError, subprocess.CalledProcessError):
        return False


def choose(pin, explicit=None):
    rev = pin["commit"]
    if explicit is not None:
        explicit = explicit.resolve(strict=True)
    if rev:
        try:
            trees = [explicit] if explicit else list(checkouts(rev))
        except (OSError, subprocess.CalledProcessError):
            trees = []
        for p in trees:
            if clean(p, rev):
                return p.resolve(), "commit"
    # Loose exports can use only the current skill's code, never a path in project.json.
    if pin.get("content") and explicit in (None, BASE):
        actual = lock()
        if (
            actual["content"] == pin["content"]
            and actual["release"] == pin["release"]
            and (not rev or (not (BASE / ".git").exists() and not actual["commit"]))
        ):
            return BASE, "content"
    expected = rev or pin["content"]
    if rev in (P0, P0_EXTENDED) and pin.get("content") is None:
        raise ValueError(
            f"旧工程未锁版，本次需要干净的兼容程序 {rev}。请检查工作树或 --engine 参数。未改动工程。"
        )
    raise ValueError(
        "未找到干净的锁定版本 "
        + expected
        + "。按原提交另建工作树，或用 --engine 指定同版目录。未改动工程。"
    )


def scan_source(root, p, status):
    """Older projects may have no source digest until the first rough cut."""
    if "source" in status:
        return status["source"]
    path = root / p["source"]
    if not path.is_file() or path.stat().st_size == 0:
        return dict(
            status="unavailable",
            path=str(path),
            reason="旧工程原片缺失，请恢复原路径或另建待核工程",
        )
    key = sha256(path)
    expected = (
        load(root / "state.json")["stages"]
        .get("roughcut", {})
        .get("snapshot", {})
        .get("files", {})
        .get("原片")
    )
    if not expected and (root / "试剪导入.json").is_file():
        imported = load(root / "试剪导入.json")
        require(
            p.get("id")
            and p["id"] == imported["project"]
            and imported.get("approval") is False,
            "试剪摘要不属于这份工程",
        )
        expected = imported["source"]
    if (
        not expected
        and (root / "current.json").is_file()
        and (root / "versions.lock").is_file()
    ):
        current = load(root / "current.json")
        rid = current["run"]
        require(Path(rid).name == rid and rid.startswith("run-"), "旧快照编号不符")
        info = load(root / "runs" / rid / "index.json")
        require(
            current["digest"] == fingerprint(info) and info["id"] == rid,
            "旧快照索引不符",
        )
        require(
            info["files"]["project.json"] == sha256(root / "project.json")
            and info["lock"] == load(root / "versions.lock"),
            "快照不属于这份工程",
        )
        expected = info["source"]
    if expected and key != expected:
        return dict(
            status="unavailable", path=str(path), reason="旧工程原片内容与历史不符"
        )
    return dict(
        status="verified" if expected else "present_unverified",
        path=str(path),
        sha256=key,
    )


def environment():
    d = {"python": platform.python_version()}
    for cmd in ("ffmpeg", "ffprobe"):
        exe = shutil.which(cmd)
        d[cmd] = (
            subprocess.check_output([exe, "-version"], text=True).splitlines()[0]
            if exe
            else None
        )
    for package in ("numpy", "Pillow"):
        try:
            d[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            d[package] = None
    return d


def reference(root, project, pin, file):
    """Bind an older unregistered project to an explicit trial receipt, never to an arbitrary sibling."""
    first = sha256(file)
    doc = load(file)
    require(
        doc["lock"] == pin and re.fullmatch("[a-f0-9]{64}", doc["source"]),
        "旧记录与本期引擎不一致",
    )
    if doc.get("scope") == "single-shot":
        rid = doc["pilot"]
        require(
            re.fullmatch(r"run-\d{8}T\d{6}-[0-9a-f]{8}", rid)
            and doc["case"] == project["name"]
            and doc["approval"] is False
            and doc["golden"] is False,
            "不是本期未签收的单镜",
        )
        folder = (root / "pilot" / "runs" / rid).resolve()
        require(folder.is_relative_to(root), "单镜路径不在工程内")
        rec = load(folder / "run.json")
        q = load(folder / "input.json")
        require(
            rec["id"] == rid
            and rec["status"] == "verified-preview"
            and rec["confirmation"] is None
            and rec["origin"]
            == {"project": project["name"], "scope": "preview", "lock": pin}
            and rec["input"] == fingerprint(q)
            and [q["start"], q["start"] + q["frames"]] == doc["span"]
            and rec["objects"]["dialogue"] == doc["dialogue"]
            and doc["comparison"]["after"] == rec["outputs"],
            "单镜输入、时间、原话或结果与旧档不同",
        )
        for name, key in rec["outputs"].items():
            path = (folder / name).resolve()
            require(
                path.is_relative_to(folder) and sha256(path) == key,
                "单镜文件变化 " + name,
            )
        kind = "single-shot"
    else:
        rid = doc["id"]
        require(
            Path(rid).name == rid
            and rid.startswith("run-")
            and file.parent.name == rid,
            "旧快照编号不符",
        )
        expected = {"run": rid, "digest": fingerprint(doc)}
        stamp = file.with_name("receipt.json")
        pointer = stamp if stamp.is_file() else file.parents[2] / "current.json"
        require(
            load(pointer) == expected
            and doc["files"]["project.json"] == sha256(root / "project.json")
            and doc["files"]["versions.lock"] == sha256(root / "versions.lock"),
            "快照与本工程不匹配",
        )
        kind = "snapshot"
    require(first == sha256(file), "旧记录在核对期间发生变化")
    return dict(kind=kind, run=rid, file=str(file), digest=first, source=doc["source"])


def missing_assets(root, stages):
    """Preflight only the dependencies declared by stages inside this project's scope."""
    issues = []

    def check(step, field, ref, external=False, expected=None):
        if step not in stages or not isinstance(ref, str):
            return
        p = (root / ref).resolve()
        msg = None
        if not external and not p.is_relative_to(root):
            msg = "需工程内的资源"
        elif not p.is_file() or p.stat().st_size == 0:
            msg = "文件缺失或为空"
        elif expected and sha256(p) != expected:
            msg = "内容与记录不符"
        if msg:
            issues.append(dict(stage=step, field=field, path=str(p), reason=msg))

    def walk(prefix, step, node):
        if isinstance(node, dict):
            for k, v in node.items():
                name = prefix + "." + k
                if k in ("file", "font", "sample", "palette_file") and isinstance(
                    v, str
                ):
                    check(step, name, v)
                else:
                    walk(name, step, v)
        elif isinstance(node, list):
            for n, v in enumerate(node):
                walk(f"{prefix}[{n}]", step, v)

    style = load(root / "style.json")
    for key, step in [
        ("subtitle", "subtitle"),
        ("broll", "storyboard"),
        ("audio", "audio"),
        ("head", "head"),
    ]:
        section = style.get(key)
        if isinstance(section, dict):
            for name in ("sound", "mix"):
                if key in ("broll", "audio") and name in section:
                    walk("style." + key + "." + name, "mix", section.pop(name))
            walk("style." + key, step, section)
    for view, section in style.get("layouts", {}).items():
        walk("style.layouts." + view, "layout:" + view, section)
    for step in stages:
        if step.startswith("progress:"):
            view = step.split(":", 1)[1]
            walk("style.progress", "progress:" + view, style.get("progress", {}))
            bar = root / view / "进度条.json"
            if bar.is_file():
                try:
                    meta = load(bar)
                    check(
                        step,
                        view + "/进度条.json.font",
                        meta.get("font"),
                        True,
                        meta.get("font_sha256"),
                    )
                except ERRORS as exc:
                    issues.append(
                        dict(stage=step, field="font", path=str(bar), reason=str(exc))
                    )
    return issues


def inspect(root, explicit=None, evidence=None):
    root = root.resolve(strict=True)
    style_before = sha256(root / "style.json")
    project, pin, basis = selection(root, explicit)
    legacy = project["schema"] == 1
    engine, match = choose(pin, explicit)
    cmd = [
        sys.executable,
        "-B",
        str(engine / "scripts/workflow.py"),
        str(root),
        "status",
        "--json",
    ]
    raw = subprocess.run(cmd, cwd=engine, capture_output=True, text=True)
    require(raw.returncode == 0, raw.stderr.strip() or "请检查锁定引擎或缺失的依赖")
    status = json.loads(raw.stdout)
    require(
        selection(root, explicit) == (project, pin, basis)
        and style_before == sha256(root / "style.json"),
        "检查期间项目、配置或版本发生变化，请重试",
    )
    if project["schema"] == 2:
        require(status.get("version") == pin, "引擎返回的工程版本不一致")
    source = scan_source(root, project, status)
    if evidence:
        documented = reference(root, project, pin, evidence.resolve(strict=True))
        require(
            source["status"] != "unavailable"
            and documented["source"] == source["sha256"],
            "原片与历史证据不符",
        )
        source = {**source, "status": "verified", "evidence": documented}
    from dialogue_import import listen_targets

    listen = listen_targets(root, project, source)
    history = load(root / "state.json")["history"]
    valid = source["status"] != "unavailable"
    todo = status["next"] if valid else ["找回同版原片"]
    next_steps = []
    for stage in status["next"] if valid else []:
        row = status["stages"][stage]
        next_steps.append(
            dict(
                stage=stage,
                status=row["status"],
                reason=row["reason"],
                requires=row["requires"],
                guide=str(engine / row["guide"]),
            )
        )
    return dict(
        engine=str(engine),
        match=match,
        version=pin,
        basis=basis,
        version_locked=not legacy,
        command=cmd,
        source=source,
        environment=environment(),
        project=project["name"],
        goal=project["goal"],
        profile=project["profile"],
        last={k: history[-1].get(k) for k in ("time", "stage", "action", "note")}
        if history
        else None,
        passed=[k for k, row in status["stages"].items() if row["status"] == "passed"]
        if valid
        else [],
        next=todo,
        actions=next_steps,
        listening=listen,
        partners=status.get("partners", {}),
        resource_issues=missing_assets(root, status["stages"])
        + [
            dict(
                stage="storyboard" if key == "layout" else "head",
                field=info["release"]["name"],
                path=info["path"],
                reason=info["reason"],
            )
            for key, info in status.get("partners", {}).items()
            if not info["available"]
        ],
        recorded_complete=bool(valid and status.get("complete")),
        approval=False,
        registered=False,
    )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("project", type=Path)
    cli.add_argument(
        "--engine", type=Path, help="可信的本机 Cut 检出目录，仅在与工程锁相符时使用"
    )
    cli.add_argument("--json", action="store_true")
    cli.add_argument(
        "--evidence",
        type=Path,
        help="同次单镜记录.json 或同工程快照 index.json，核对旧版原片身份",
    )
    args = cli.parse_args()
    result = inspect(args.project, args.engine, args.evidence)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("工程", result["project"], "委托到", result["goal"])
        version = result["version"]["commit"] or result["version"]["content"]
        if result["version_locked"]:
            print("锁定版本", version)
        else:
            print("旧工程未记录程序版本，以下是本次兼容检查使用的提交", version)
            print(
                {
                    "feature": "工程要求较新的 schema 1 程序。",
                    "compatible": "未发现区分两版的配置，默认按 P0 兼容检查。",
                    "explicit": "按指定的同格式程序检查。",
                }[result["basis"]]
            )
        print("状态命令", shlex.join(result["command"]))
        if result["last"]:
            print(
                "上次记录",
                result["last"]["stage"],
                result["last"]["action"],
                result["last"]["note"],
            )
        if result["source"]["status"] == "present_unverified":
            print("历史未存原片摘要，需先核对原片身份。")
        if result["source"]["status"] == "unavailable":
            print(result["source"]["reason"])
        for issue in result["resource_issues"]:
            print(
                "缺项", issue["stage"], issue["field"], issue["reason"], issue["path"]
            )
        for a in result["actions"]:
            print("待办", a["stage"], a["reason"], "、".join(a["requires"]), a["guide"])
        listen = result["listening"]
        if listen and listen["status"] == "listen":
            print("复听", listen["media"])
            for item in listen["points"]:
                a, b = item["listen_seconds"]
                print(
                    item["kind"],
                    f"{item['seconds']:.3f} 秒",
                    f"复听 {a:.3f}–{b:.3f} 秒",
                    item["text"],
                )
        elif listen:
            print(listen["reason"])
        print("只读检查结束，不授予交付或发布权限。")
    return 2 if result["source"]["status"] == "unavailable" else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ERRORS as exc:
        raise SystemExit("无法续剪 " + str(exc))
