"""Pinned, non-approving calls to the two separately installable creative skills."""

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from check_plan import require, ERRORS
from workflow_dependencies import BASE, fingerprint
from workflow_project import save


RELEASES = {
    "head": {
        "name": "jacob-head",
        "entry": "scripts/choices.py",
        "version": "0.2.0-rc.2",
        "commit": "bf4b844a27a6d91e0b21717dfba3376a4c66886b",
        "content": "18de83fc5e7d160ecc3e4c392fecda2fb93af8342c29c5beb0f5783d07397ad0",
    },
    "layout": {
        "name": "jacob-layout",
        "entry": "scripts/run.py",
        "version": "2.1.0-rc.2",
        "commit": "2e3d7dad1de6271f7d8d431cceced695a8b29d3f",
        "content": "f2fa57e9565eb10c18056e63b44779bcd1a4d83b969f9499f75073ded546044a",
    },
}
MASKS = (
    "scripts/*.py",
    "presets/*.json",
    "schemas/*.json",
    "references/*.md",
    "manifest.json",
    "SKILL.md",
    "examples/index.json",
    "examples/local.json",
    "assets/*/index.json",
)
COMMANDS = ("validate", "run", "verify", "compare", "replay", "check-review")


def package(kind, repo=None):
    release = RELEASES[kind]
    home = (Path(repo) if repo is not None else BASE.parent / release["name"]).resolve()
    title = "片头包" if kind == "head" else "版式包"
    need = f"{title} 缺失或内容不符。请独立恢复 {release['name']} {release['commit']}"
    inventory = {}
    for mask in MASKS:
        for p in sorted(home.glob(mask)):
            require(p.is_file() and p.resolve().is_relative_to(home), need)
            inventory[str(p.relative_to(home))] = hashlib.sha256(
                p.read_bytes()
            ).hexdigest()
    require(fingerprint(inventory) == release["content"], need)
    return home, inventory


def invoke(kind, *args, repo=None, python=None, zoom=False):
    home, inventory = package(kind, repo)
    require(args and args[0] in COMMANDS, "只能执行只读核对或新目录试验")
    require(not zoom or kind == "head", "锁场仅用于片头")
    entry = "scripts/run.py" if zoom else RELEASES[kind]["entry"]
    proc = subprocess.run(
        [python or sys.executable, home / entry, *args], capture_output=True, text=True
    )
    require(
        proc.returncode == 0,
        RELEASES[kind]["name"] + " 退回 " + (proc.stderr or proc.stdout)[-720:],
    )
    require(inventory == package(kind, home)[1], "调用中模块发生变化")
    response = json.loads(proc.stdout)
    require(
        isinstance(response, dict)
        and response.get("approval", False) is False
        and response.get("delivery", False) is False,
        "试验不允许签发成片",
    )
    return response


def layout_plan(req):
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "request.json"
        save(path, req)
        return invoke("layout", "validate", path)["plan"]["track"]


def launch(kind, action, first, second=None, root=None, repo=None, python=None):
    args = [action, first]
    if second is not None:
        args.append(second)
    if root is not None:
        args.extend(["--root", root])
    reply = invoke(kind, *args, repo=repo, python=python)
    if action in ("run", "replay"):
        result = invoke(
            kind,
            "verify",
            second,
            *(["--root", root] if root is not None else []),
            repo=repo,
            python=python,
        )
        require(
            result["status"] == "awaiting_review"
            and result["approval"] is False
            and result["delivery"] is False,
            "必须保留待审状态",
        )
        reply = {"run": reply, "result": result}
    return {
        "release": RELEASES[kind],
        "action": action,
        "response": reply,
        "approval": False,
        "delivery": False,
    }


def availability(project, style):
    """Report missing extensions without taking away independent editing or subtitle work."""
    needed = {}
    if project["goal"] in ("compose", "review", "storyboard") and any(
        style["layouts"].get(v, {}).get("strategy") == "semantic"
        for v in project["canvases"]
    ):
        needed["layout"] = None
    if (
        project["goal"] in ("compose", "review")
        and style.get("head")
        and style["head"].get("mode") == "lock_zoom"
    ):
        needed["head"] = style["head"]["directory"]
    result = {}
    for name, repo in needed.items():
        release = RELEASES[name]
        state = {"release": release, "path": str(repo or BASE.parent / release["name"])}
        try:
            package(name, repo)
            state["available"] = True
        except ERRORS as e:
            state.update(available=False, reason=str(e))
        result[name] = state
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("kind", choices=tuple(RELEASES))
    p.add_argument("--engine", type=Path, help="单独检出的指定版本。默认同级安装。")
    p.add_argument(
        "--python", type=Path, help="可选的本地 Python，适用于拥有 OpenCV 的片头环境"
    )
    cmds = p.add_subparsers(dest="action", required=True)
    cmds.add_parser("version")
    for action in COMMANDS:
        q = cmds.add_parser(action)
        q.add_argument("first", type=Path)
        if action in ("run", "replay", "compare", "check-review"):
            q.add_argument("second", type=Path)
        q.add_argument("--root", type=Path)
    a = p.parse_args()
    try:
        if a.action == "version":
            home, inventory = package(a.kind, a.engine)
            answer = {
                "directory": str(home),
                "files": len(inventory),
                **RELEASES[a.kind],
                "approval": False,
            }
        else:
            answer = launch(
                a.kind,
                a.action,
                a.first,
                getattr(a, "second", None),
                a.root,
                a.engine,
                a.python,
            )
        print(json.dumps(answer, ensure_ascii=False))
    except ERRORS as e:
        p.exit(2, "退回 " + str(e) + "\n")


if __name__ == "__main__":
    main()
