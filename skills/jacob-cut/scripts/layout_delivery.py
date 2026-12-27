"""Apply the same Jacob-layout checks to project handoffs and independent reference renders."""

import argparse
import json
from fractions import Fraction
from pathlib import Path

from check_plan import ERRORS, require
from layout_plan import MASTER_CANVASES, PREVIEW_CANVASES
from layout_render import geometry, inside
from workflow_project import load


def rect(box, name, frame):
    for key in ("x", "y", "w", "h"):
        require(type(box[key]) is int, name + " 必须用整数像素")
    require(
        box["w"] > 0 and box["h"] > 0 and inside(box, frame), name + " 越界或尺寸无效"
    )


def check_layout(view, profile, plan, expected=None):
    require(profile in ("preview", "master"), "请指定清晰度")
    w, h = (MASTER_CANVASES if profile == "master" else PREVIEW_CANVASES)[view]
    require(plan["canvas"] == f"{w}x{h}" and plan["layout"] == view, "版式和本画幅不符")
    frame = {"x": 0, "y": 0, "w": w, "h": h}
    for key in ("progress_bar", "subtitle", "safe_area"):
        rect(plan[key], key, frame)
    bar, caption = plan["progress_bar"], plan["subtitle"]
    require(bar["y"] + bar["h"] <= caption["y"], "进度条与字幕重叠")
    require(
        inside(bar, plan["safe_area"]) and inside(caption, plan["safe_area"]),
        "进度条或字幕超出正文预留",
    )
    variant = plan.get("variant")
    if expected in ("a", "b"):
        require(variant == expected, "本期指定的 A/B 版式与交付不同")
    if variant is None:
        require(not any(k in plan for k in ("a", "b", "stage")), "双区版式缺少类型")
        for key in ("aroll", "board"):
            rect(plan[key], key, frame)
        return
    require(
        view in ("vertical", "xiaohongshu") and variant in ("a", "b"),
        "不支持的竖版类型",
    )
    stage = plan["stage"]
    rect(stage, "主板", frame)
    require(
        bar["y"] + bar["h"] <= stage["y"] and stage["y"] + stage["h"] <= caption["y"],
        "进度条或字幕侵入主板",
    )
    for zone in plan["a"]["boxes"]:
        rect(zone, "正文", stage)
        require(inside(zone, plan["safe_area"]), "正文超出可读范围")
    if variant == "a":
        require(
            plan.get("b") is None and len(plan["a"]["boxes"]) == 1,
            "A 型不能携带独立人物窗",
        )
    else:
        require(isinstance(plan.get("b"), dict), "B 型缺少人物窗")
        rect(plan["b"], "人物窗", stage)
        require(type(plan["b"]["radius"]) is int, "人物圆角应为整数像素")
        # Clearance may extend slightly beyond the stage, but never beyond the canvas.
        rect(plan["b"]["guard"], "人物窗净空", frame)
        geometry(plan)


def inspect_placement(view, folder, source, plan, digest):
    from workflow_checks import streams

    loc = folder / "局部.json"
    require(loc.is_file(), view + " 缺合成时的局部.json，无法核对同步人物")
    actual = load(loc)
    window = geometry(plan)
    require(
        actual["avatar"] == list(window[:4])
        and actual.get("radius") == window[4]
        and actual.get("guard") == plan["b"]["guard"],
        view + " 合成人物窗、圆角或净空与计划不符",
    )
    require(actual["source"] == digest(source), view + " 局部记录使用了另一版同步底片")
    box = actual["regions"]["face"]
    metadata = next((s for s in streams(source) if s["codec_type"] == "video"), None)
    require(
        metadata
        and isinstance(box, list)
        and len(box) == 4
        and all(type(n) is int for n in box),
        "来源缺画面或裁窗坐标",
    )
    x, y, w, h = box
    require(
        0 < w == h
        and 0 <= x <= metadata["width"] - w
        and 0 <= y <= metadata["height"] - h,
        "人物源必须是底片内的正方形",
    )
    for x, y, w, h in actual.get("focus", []):
        rect({"x": x, "y": y, "w": w, "h": h}, "岗位高亮", plan["a"]["boxes"][0])
    return actual


def decoded(view, folder, source, plan, fps, frames, digest):
    from layout_render import audit_portrait
    from workflow_checks import media

    require(plan.get("variant") == "b", "人物实测仅供 A+B 版式")
    loc = inspect_placement(view, folder, source, plan, digest)
    movie = folder / "审看.mp4"
    size = tuple(map(int, plan["canvas"].split("x")))
    media(movie, fps, frames, size=size)
    media(source, fps, frames, audio=False)
    paths = [source, movie, folder / "版式.json", folder / "局部.json"]
    before = [digest(p) for p in paths]
    points = {0, frames // 2, frames - 1}
    t = loc.get("handoff_frame")
    if t is not None:
        require(type(t) is int and 0 <= t < frames, "角色切换超出正文")
        points.update([max(0, t - 1), t])
    actual = audit_portrait(movie, source, plan, loc["regions"]["face"], frames, points)
    require(
        actual["frames"] == frames and not actual["bad_frames"],
        f"{view} 解码人物与底片或圆角不符，问题帧 {actual['bad_frames'][:12]}",
    )
    require(before == [digest(p) for p in paths], "核查期间素材已变更")
    return {
        "view": view,
        "source": before[0],
        "media": before[1],
        "plan": before[2],
        "placement": before[3],
        "measured": actual,
        "approval": False,
        "device_checked": False,
    }


def check_movie(folder, source, profile, fps, frames, digest):
    view = folder.name
    plan = load(folder / "版式.json")[view]
    check_layout(view, profile, plan)
    return decoded(view, folder, source, plan, fps, frames, digest)


def main():
    from shadow import sha

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("view", type=Path)
    parser.add_argument("source", type=Path)
    parser.add_argument("--profile", choices=("preview", "master"), required=True)
    parser.add_argument("--fps", type=Fraction, required=True)
    parser.add_argument("--frames", type=int, required=True)
    a = parser.parse_args()
    try:
        data = check_movie(a.view, a.source, a.profile, a.fps, a.frames, sha)
        print(json.dumps(data, ensure_ascii=False, indent=2))
    except ERRORS as e:
        parser.exit(2, "退回 " + str(e) + "\n")


if __name__ == "__main__":
    main()
