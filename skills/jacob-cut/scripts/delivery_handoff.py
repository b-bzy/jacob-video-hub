"""Read-only Cut → Cover → Publish plan. No renderer, network, account or release action."""

import hashlib
import json
import runpy
import sys
from pathlib import Path

from check_plan import require
from workflow_dependencies import BASE, fingerprint

# The owners remain independent skills. Pin only shared rules and program files.
PACKAGES = {
    "cover": {
        "commit": "b232660171e5c31e1cafaa14ae11cb9a7152784c",
        "content": "b75bc5687e391e96f3621f72764f00c1dd01c2204e09ecebcae21dc5e9a39637",
        "entry": "tools/board_check.py",
        "files": ("SKILL.md", "layout.py", "diagram.py", "tools/*.py", "references/*.md"),
    },
    "publish": {
        "commit": "4248b0d07ac96cdfda985401d430267d8488fce9",
        "content": "4f3496d8df3c9e01030d88745441cab770dbc739e4f3618ae2b9bf195a1ea694",
        "entry": "scripts/jacob_publish.py",
        "files": ("SKILL.md", "scripts/*.py", "references/*.md"),
    },
}


def partners(parent=None):
    result = {}
    for name, spec in PACKAGES.items():
        home = ((parent or BASE.parent) / ("jacob-" + name)).resolve()
        inventory = {}
        for pattern in spec["files"]:
            for path in home.glob(pattern):
                require(path.resolve().is_relative_to(home), "交接文件越出技能目录")
                inventory[path.relative_to(home).as_posix()] = hashlib.sha256(
                    path.read_bytes()
                ).hexdigest()
        require(
            spec["entry"] in inventory and fingerprint(inventory) == spec["content"],
            f"请在 Cut 同级恢复 jacob-{name} {spec['commit']}，剪辑可单独继续",
        )
        result[name] = {
            "directory": str(home),
            "entry": str(home / spec["entry"]),
            "commit": spec["commit"],
            "content": spec["content"],
        }
    return result


def png(path, ratio, digest):
    from PIL import Image

    require(path.is_file() and not path.is_symlink(), "缺定稿封面 " + str(path))
    w, h = map(int, ratio.split("x"))
    with Image.open(path) as image:
        require(
            image.format == "PNG" and abs(image.width * h - image.height * w) <= max(w, h),
            "封面格式或比例有误 " + path.name,
        )
        image.verify()
    return {"path": str(path), "sha256": digest(path)}


def plan(flow, work, covers=None, title=None):
    tools = partners()
    owner = Path(tools["publish"]["directory"]) / "scripts"
    # Use Publish's own path, title and ratio rules. Do not import its command line.
    rules = runpy.run_path(str(owner / "project.py"))
    work = rules["safe_work"](work)
    process = work / rules["PROCESS"]
    require(process.is_dir(), "请先由 Publish 建项或整理过程文件目录")
    require(flow.root.is_relative_to(work), "剪辑工程与所选作品目录不一致")
    status = flow.status()
    source = status["source"]
    todo = []
    if source["status"] != "verified":
        todo.append("按版本锁重连原片")
    if status["profile"] != "master" or status["goal"] != "review":
        todo.append("当前范围未覆盖母版验收，不能把试排当定稿")
    if not title or not title.strip():
        todo.append("缺定稿封面标题")
    else:
        rules["title_stem"](title)
    media = {}
    artwork = {}
    if covers is not None:
        covers = covers.resolve(strict=True)
        require(covers.is_dir(), "指定存放四种画幅封面图的目录")
    for ratio in (*rules["COVERS"], "9x16"):
        name = f"正式封面_{ratio}.png"
        if covers is None or not (covers / name).is_file():
            todo.append("缺 " + name)
            continue
        artwork[ratio] = png(covers / name, ratio, flow.digest)
    for view, (_, shape, ratio, _) in rules["VIDEO_FORMATS"].items():
        movie = flow.root / view / "审看.mp4"
        review = status["stages"].get("review:" + view, {}).get("status")
        record = {
            "video_ratio": list(shape), "first_frame_source": "9x16" if view == "vertical" else ratio,
            "review": review or "absent",
        }
        if review != "passed" or not movie.is_file() or not movie.resolve().is_relative_to(flow.root):
            todo.append("缺已复核母版 " + view)
        else:
            record.update(path=str(movie), sha256=flow.digest(movie))
        media[view] = record
    result = {
        "schema": 1, "project": flow.project["id"], "work": str(work),
        "partners": tools, "source": source, "title": title, "covers": artwork,
        "videos": media, "missing": todo,
        "next": "补齐交接材料" if todo else "人工核对封面与标题后交给 Publish",
        "approval": False, "delivery": False, "published": False,
    }
    if not todo:
        # Only return arguments. Publish owns finalization and the user controls release.
        cmd = [sys.executable, str(owner / "finalize_media.py"), str(work),
               "--cover-title", title, "--covers", str(covers)]
        for view, movie in media.items():
            cmd.extend(["--" + view, movie["path"]])
        result["local_plan"] = {
            "finalize": cmd,
            "refresh_manifest": [
                sys.executable, tools["publish"]["entry"], str(work),
                "--manifest-only", "--require-uhd",
            ],
        }
    return result


if __name__ == "__main__":
    try:
        print(json.dumps(partners(), ensure_ascii=False, indent=2))
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
