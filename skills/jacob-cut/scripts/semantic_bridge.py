"""Bind reviewed editorial data to a pinned layout trial. Never grant approval."""

import importlib.util
import shutil
import tempfile
from pathlib import Path
from scene_words import evidence

from check_plan import require, verify
from partner_trial import RELEASES, layout_plan, launch, package
from workflow_dependencies import fingerprint
from workflow_project import is_semantic, load, save

ARCHIVE = "版式复现"


def engine():
    home, _ = package("layout")
    path = home / "scripts/semantic_layout.py"
    spec = importlib.util.spec_from_file_location("jacob_semantic_layout", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def ledger(clock, brief):
    return [evidence(clock, t) for t in brief["segments"]]


def request(project, style, clock, view, brief, rows):
    require(is_semantic(style, view), "该画幅未启用语义构图，固定版沿用原入口")
    require(brief["timeline"]["file"] == "正文.json", "必须使用本期正文时钟")
    scenes = []
    for task, row in zip(brief["segments"], rows, strict=True):
        c = row.get("composition")
        require(
            task["id"] == row["id"]
            and isinstance(c, dict)
            and set(c) <= {"mode", "exit", "presenter_size", "group"}
            and c.get("mode")
            and c.get("exit"),
            f"{row['id']} 缺或错填 composition.mode、exit 或人像比例",
        )
        scenes.append(
            {
                "id": row["id"],
                "span": task["span"],
                "cue": evidence(clock, task)["actual"],
                **c,
            }
        )
    req = {
        "schema": 1,
        "case": project["id"],
        "reason": "按本期原话、观看任务与退出条件试排，保留本版人像比例。",
        "clock": {
            "fps": clock["fps"],
            "frames": clock["frames"],
            "chapters": [
                {"start": c["start"], "name": c["name"]} for c in clock["chapters"]
            ],
        },
        "scenes": scenes,
        "view": view,
        "profile": project["profile"],
        "settings": engine().with_progress(style["layouts"][view], style["progress"]),
    }
    if "presenter_size" in style["broll"]:
        req["presenter_size"] = style["broll"]["presenter_size"]
    return req


def build(root, project, style, clock, view, verified=None):
    if verified is None:
        verified = verify(root / "任务.json", root / "分镜.json")
    brief, rows, _, _ = verified
    return layout_plan(request(project, style, clock, view, brief, rows))


def folder(root, req, quotes):
    return root / req["view"] / ARCHIVE / fingerprint([RELEASES["layout"], req, quotes])


def dependency(root, project, style, clock, view):
    """Bind only actual layout inputs and the wallpapers used on this canvas."""
    req = request(
        project, style, clock, view, load(root / "任务.json"), load(root / "分镜.json")
    )
    return fingerprint(
        [
            req,
            RELEASES["layout"],
            layout_plan(req),
            ledger(clock, load(root / "任务.json")),
        ]
    )


def inspect(root, project, style, clock, view, digest):
    brief, rows, _, _ = verify(root / "任务.json", root / "分镜.json")
    req = request(project, style, clock, view, brief, rows)
    home = folder(root, req, ledger(clock, brief))
    path = root / view / "版式.json"
    require(
        home.is_dir() and home.resolve().is_relative_to(root.resolve()),
        "缺本版运行记录，请归档后执行 layout",
    )
    require(load(home / "request.json") == req, "本次分镜原话、人像比例或风格已变化")
    result = launch("layout", "verify", home)["response"]
    require(
        digest(path) == result["asset_sha256"] == digest(home / "版式.json")
        and result["layout"] == view
        and result["phone_review"] == "待真机复核",
        "版式与本次运行不同或冒用真机结论",
    )
    source = load(home / "来源.json")
    require(
        source["project"] == project["id"]
        and source["release"] == RELEASES["layout"]
        and source["request"] == fingerprint(req)
        and source["cues"] == ledger(clock, brief)
        and source["record"] == digest(home / "record.json")
        and isinstance(source.get("storyboard_version"), str)
        and len(source["storyboard_version"]) == 64,
        "版式来源或分镜版本记录不全",
    )
    return [
        str((home / n).relative_to(root))
        for n in (
            "来源.json",
            "record.json",
            "request.json",
            "result.json",
            "版式.json",
        )
    ]


def generate(flow, view):
    views = flow.project["canvases"] if view == "all" else [view]
    require(
        all(
            v in flow.project["canvases"]
            and "layout:" + v in flow.graph
            and is_semantic(flow.style, v)
            for v in views
        ),
        "工程未启用该画幅的语义合成",
    )
    require(
        flow.status()["stages"]["storyboard"]["status"] == "passed",
        "先完成分镜结构检查与登记",
    )
    root = flow.root
    clock = load(root / "正文.json")
    brief, rows, version, _ = verify(root / "任务.json", root / "分镜.json")
    pending = []
    for v in views:
        path = root / v / "版式.json"
        req = request(flow.project, flow.style, clock, v, brief, rows)
        track = layout_plan(req)
        home = folder(root, req, ledger(clock, brief))
        require(
            (root / v).resolve().is_relative_to(root.resolve())
            and home.resolve().is_relative_to(root.resolve()),
            "画幅目录越出本期工程",
        )
        if path.exists():
            require(load(path) == {v: track}, f"{path} 已有其他版本，请先归档再生成")
            inspect(root, flow.project, flow.style, clock, v, flow.digest)
        else:
            pending.append((path, req, track, home))
    for path, req, track, home in pending:
        home.parent.mkdir(parents=True, exist_ok=True)
        if not home.exists():
            with tempfile.TemporaryDirectory(dir=home.parent) as tmp:
                temp = Path(tmp)
                save(temp / "request.json", req)
                stage = temp / "run"
                launch("layout", "run", temp / "request.json", stage, root=root)
                require(
                    load(stage / "版式.json") == {req["view"]: track},
                    "独立与嵌套计算不同",
                )
                save(
                    stage / "来源.json",
                    {
                        "project": flow.project["id"],
                        "storyboard_version": version,
                        "cues": ledger(clock, brief),
                        "request": fingerprint(req),
                        "record": flow.digest(stage / "record.json"),
                        "release": RELEASES["layout"],
                    },
                )
                stage.rename(home)
        require(
            load(home / "request.json") == req
            and load(home / "版式.json") == {req["view"]: track},
            "旧版记录变化，另开试排目录",
        )
        launch("layout", "verify", home)
        require(
            load(home / "来源.json")["record"] == flow.digest(home / "record.json"),
            "旧运行记录损坏",
        )
        with (home / "版式.json").open("rb") as src, path.open("xb") as out:
            shutil.copyfileobj(src, out)
        inspect(root, flow.project, flow.style, clock, req["view"], flow.digest)
        print("已写入", path)
    if not pending:
        print("版式与当前分镜一致")
