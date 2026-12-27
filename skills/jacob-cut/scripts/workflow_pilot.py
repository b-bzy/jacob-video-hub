"""One controller-to-module seam. Never create an approval or certify creative work."""

import os
import shutil
import sys
import tempfile
from fractions import Fraction
from pathlib import Path

from check_plan import require, verify
from workflow_dependencies import BASE
from workflow_project import load


def module():
    sys.path.insert(0, str(BASE / "modules/jacob-broll/scripts"))
    import run

    return run


def preview(flow, args):
    root = flow.root
    x = load(args.input)
    require(Fraction(x["fps"]) == Fraction(flow.project["fps"]), "本镜与工程帧率不符")
    frames = load(root / "正文.json")["frames"]
    require(0 <= x["start"] and x["start"] + x["frames"] <= frames, "镜头超出正文")
    runner = module()
    rid = runner.run(
        root / "pilot",
        x,
        args.font,
        args.dialogue,
        origin={"project": flow.project["name"], "lock": flow.pin, "scope": "preview"},
    )
    run = runner.history(root / "pilot", rid)
    return {
        "run": rid,
        "status": "preview",
        "input": run["input"],
        "overlay": run["outputs"]["overlay.mov"],
        "keys": run["outputs"]["keys.wav"],
        "paper": run["outputs"]["paper.wav"],
        "sample": run["outputs"]["preview.mp4"],
    }


def check_shot(row, record, x, project_fps, anchors=None):
    """Check timing and artifacts without granting approval or materializing outputs."""
    from workflow_dependencies import fingerprint

    require(
        row and row["id"] == x["shot"] and row["pick"] == "line_art",
        "找不到同编号的已选线稿镜头",
    )
    require(record["input"] == fingerprint(x), "单镜输入与本次运行不符")
    if anchors is not None:
        project_rate = Fraction(project_fps)
        require(
            len(anchors) == len(x["beats"])
            and all(
                term == event["word"]
                and round(Fraction(str(second)) * project_rate)
                == x["start"] + event["spoken"]
                for (second, term), event in zip(anchors, x["beats"])
            ),
            "原话帧或触发词与任务不符，请回查词序和时间",
        )
    require(
        row["pilot"]
        == {
            "input": record["input"],
            "overlay": record["outputs"]["overlay.mov"],
            "keys": record["outputs"]["keys.wav"],
            "paper": record["outputs"]["paper.wav"],
            "sample": record["outputs"]["preview.mp4"],
        },
        "样片、输入或声音未经本版确认",
    )
    fps = Fraction(x["fps"])
    a, b = [round(Fraction(str(t)) * fps) for t in row["range"]]
    require(
        fps == Fraction(project_fps) and a == x["start"] and b - a == x["frames"],
        "时间窗口不符",
    )
    beats = next(o["beats"] for o in row["options"] if o["type"] == "line_art")
    require(
        len(beats) == len(x["beats"])
        and all(
            key == cue["word"] and abs(round(t * float(fps)) - a - cue["frame"]) <= 1
            for (t, key, _), cue in zip(beats, x["beats"])
        ),
        "分镜动作或原话不符",
    )


def bind(flow, rid):
    """Materialize only a reviewed preview, without touching state or replacing assets."""
    root = flow.root
    require(
        flow.status()["stages"].get("approval", {}).get("status") == "passed",
        "先复核当前版本并登记 approval",
    )
    flow.validate_stage("approval")
    runner = module()
    record = runner.history(root / "pilot", rid)
    folder = runner.folder_for(root / "pilot", rid)
    x = load(folder / "input.json")
    task, rows, version, _ = verify(
        root / "任务.json", root / "分镜.json", root / "确认.json"
    )
    row = next(
        (r for r in rows if r["id"] == x["shot"] and r["pick"] == "line_art"), None
    )
    expected = next((s for s in task["segments"] if s["id"] == x["shot"]), None)
    require(expected is not None, "单镜没有对应的任务")
    check_shot(row, record, x, flow.project["fps"], expected["anchors"])
    items = [row["asset"], *row["sounds"]]
    require(len(items) == 3 and len(set(items)) == 3, "需要独立的透明轨、键音与纸声")
    for name, src in zip(items, ("overlay.mov", "keys.wav", "paper.wav")):
        path = (root / name).resolve()
        require(
            path.is_relative_to(root) and path.suffix == Path(src).suffix,
            "输出路径或格式无效",
        )
        if path.exists():
            require(
                flow.digest(path) == record["outputs"][src],
                "已存在不同资产，换版本路径",
            )
        else:
            path.parent.mkdir(exist_ok=True, parents=True)
            with path.open("xb") as out, (folder / src).open("rb") as inp:
                shutil.copyfileobj(inp, out)
    return {
        "shot": x["shot"],
        "version": version,
        "files": items,
        "next": "check broll",
    }


def impact(flow, proposal):
    """A read-only forecast. Replace complete files only in a disposable shadow directory."""
    from workflow_state import Workflow

    root = flow.root
    files = [p for p in proposal.rglob("*") if p.is_file()]
    require(
        proposal.is_dir() and files and not proposal.is_relative_to(root),
        "使用工程外的非空候选目录",
    )
    names = {p.relative_to(proposal) for p in files}
    require(
        not names.intersection(map(Path, ["state.json", "versions.lock", "source.local.json"])),
        "不可预填状态或替换工程锁",
    )
    with tempfile.TemporaryDirectory(dir=root.parent) as td:
        shadow = Path(td)
        for src in root.rglob("*"):
            rel = src.relative_to(root)
            if rel.parts[0] in ("pilot", "runs") or rel in names or not src.is_file():
                continue
            dest = shadow / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            os.link(src, dest)
        for src in files:
            dest = shadow / src.relative_to(proposal)
            dest.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(src, dest)
        old = flow.status()["stages"]
        rows = Workflow(shadow).status()["stages"]
        return {
            "proposed": sorted(map(str, names)),
            "recheck": {
                k: v["reason"]
                for k, v in rows.items()
                if v["status"] != "passed" and old.get(k, {}).get("status") == "passed"
            },
            "preserved": [
                k
                for k, v in rows.items()
                if v["status"] == "passed" and old.get(k, {}).get("status") == "passed"
            ],
            "removed": sorted(set(old) - set(rows)),
            "added": sorted(set(rows) - set(old)),
            "pending": [k for k, v in old.items() if v["status"] != "passed"],
        }
