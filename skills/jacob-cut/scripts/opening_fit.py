"""Preflight a full-frame opening against the actual semantic layout before choosing a take."""

import argparse
import json
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

from check_plan import require, ERRORS
from head_delivery import ZOOMS, visual_only
from partner_trial import RELEASES, package
from workflow_dependencies import fingerprint
from workflow_project import load, is_semantic


def project_track(track_file, view, preset, count, repo=None):
    home, prior = package("head", repo)
    p = subprocess.run(
        [
            sys.executable,
            home / "scripts/zoom_fit.py",
            track_file,
            "--view",
            view,
            "--preset",
            preset,
            "--frames",
            str(count),
        ],
        capture_output=True,
        text=True,
    )
    require(p.returncode == 0, "取景检查失败 " + (p.stderr or p.stdout)[-420:])
    require(prior == package("head", home)[1], "检查期间 Head 变化")
    res = json.loads(p.stdout)
    require(
        res["approval"] is False
        and res["delivery"] is False
        and res["frames"] == count
        and res["preset"] == preset,
        "取景报告与请求不符",
    )
    return res


def report(flow, views, preset, count):
    status = flow.status()["stages"]
    rows = {}
    for v in views:
        require(
            is_semantic(flow.style, v)
            and status.get("layout:" + v, {}).get("status") == "passed",
            "请先核对本期语义布局 " + v,
        )
        rows[v] = project_track(flow.root / v / "版式.json", v, preset, count)
    return {
        "release": RELEASES["head"],
        "project": flow.project["id"],
        "views": rows,
        "approval": False,
        "delivery": False,
    }


def compose_check(root, p, style, clock, view, digest):
    """No blanket waiver or inherited decisions. A clipped slot needs this view's visual evidence."""
    if not is_semantic(style, view) or not visual_only(style["head"]):
        return []
    plan = load(root / "片头.json")
    count = round(Fraction(str(plan["out"])) * Fraction(str(clock["fps"])))
    folder = root / view
    audition = project_track(
        folder / "版式.json",
        view,
        style["head"]["preset"],
        count,
        style["head"]["directory"],
    )
    from workflow_checks import media

    asset = root / plan["asset"]
    media(
        asset,
        Fraction(str(clock["fps"])),
        count,
        size=tuple(map(int, audition["canvas"].split("x"))),
    )
    if not audition["risk"]:
        return []
    for key, item in audition["risk"].items():
        worst = item["worst"]
        require(
            worst["visible_fraction"] > 0,
            f"变焦使 {view} 的 {key} 整区消失 @{worst['frame']}，保留原画或另做开场",
        )
    receipt = folder / "变焦取景复核.json"
    require(
        receipt.is_file(),
        "整帧变焦存在裁切风险 " + view + "。保留原画，或回看本版风险帧后提交取景复核",
    )
    decision = load(receipt)
    required = {
        "project": p["id"],
        "layout_sha256": digest(folder / "版式.json"),
        "asset_sha256": digest(asset),
        "view": view,
        "check": fingerprint(audition),
        "decision": "visible",
    }
    require(
        all(decision.get(k) == value for k, value in required.items()),
        "取景复核对应了另一版画面",
    )
    from workflow_state import evidence

    require(
        evidence(decision.get("reviewer"))
        and set(decision.get("observations", {})) == set(audition["risk"]),
        "缺本画幅的取景核对人或区域",
    )
    for key, risk in audition["risk"].items():
        item = decision["observations"][key]
        require(
            type(item.get("frame")) is int
            and item["frame"] == risk["worst"]["frame"]
            and evidence(item.get("observed")),
            f"未核实最差帧 {key}",
        )
    return [view + "/" + receipt.name]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("project", type=Path)
    p.add_argument("--preset", choices=ZOOMS, required=True)
    p.add_argument("--frames", type=int, required=True)
    p.add_argument(
        "--view",
        choices=("all", "vertical", "xiaohongshu", "horizontal"),
        default="all",
    )
    a = p.parse_args()
    try:
        from workflow_state import Workflow

        flow = Workflow(a.project)
        data = report(
            flow,
            flow.project["canvases"] if a.view == "all" else [a.view],
            a.preset,
            a.frames,
        )
        data["check"] = {
            key: fingerprint(value) for key, value in data["views"].items()
        }
        print(json.dumps(data, ensure_ascii=False, indent=2))
    except ERRORS as e:
        p.exit(2, "退回 " + str(e) + "\n")


if __name__ == "__main__":
    main()
