#!/usr/bin/env python3
"""Jacob-Animation 四轨布局计算器。

输入 A-roll 源尺寸，输出 16:9、9:16、3:4 三种画布的四轨坐标。
四轨：① 上方内缩的进度条 ② A-roll ③ 线稿白板 ④ 台词。

用法：
  python layout_plan.py --aroll 1080x1920 --profile master
  python layout_plan.py --aroll 1440x1080 --canvas vertical
输出 JSON，可直接喂给合成脚本/特效表。
"""
import argparse
import json
from pathlib import Path

PREVIEW_CANVASES = {
    "horizontal": (1920, 1080),
    "vertical": (1080, 1920),
    "xiaohongshu": (1080, 1440),
}
MASTER_CANVASES = {
    "horizontal": (3840, 2160),
    "vertical": (2160, 3840),
    "xiaohongshu": (2880, 3840),
}
# Left, top, right, bottom as fractions of the video frame. Start here, then
# confirm with the real posting preview for the current platform and device.
SAFE_INSETS = {
    "horizontal": (0.035, 0.045, 0.045, 0.09),
    "vertical": (0.04, 0.075, 0.14, 0.22),
    "xiaohongshu": (0.04, 0.075, 0.14, 0.18),
}
BOARD_AR = 16/9          # 线稿画幅
FACE_ANCHOR = 0.28

# Legacy Cut templates in preview pixels, before mapping into the platform safe area.
# Order: bar height, A-roll, board, subtitles. Never use these as final coordinates.
def template(ar, name, bar, person, board, sub):
    width, height = PREVIEW_CANVASES[name]
    bottom = sub[1]+sub[3]
    def rect(values):
        return dict(zip(('x','y','w','h'),values))
    return {
        "canvas": f"{width}x{height}",
        "progress_bar": rect((0,0,width,bar)),
        "aroll": {**rect(person), **crop_window(ar,*person[2:])},
        "board": rect(board), "subtitle": rect(sub),
        "safe_bottom": {"y":bottom,"h":height-bottom},
        "layout":name, "stack":"left_to_right" if name=="horizontal" else "top_to_bottom",
        "order":["progress_bar","aroll","board","subtitle"]
    }


def vert(ar):
    return template(ar,"vertical",88,(0,104,1080,642),(0,762,1080,608),(40,1386,1000,150))


def horz(ar):
    return template(ar,"horizontal",72,(0,72,960,800),(960,202,960,540),(60,872,1800,120))


def xiaohongshu(ar):
    return template(ar,"xiaohongshu",76,(0,92,1080,582),(170,690,740,416),(40,1122,1000,102))


def vertical_layout(source, name, profile):
    """Map one Jacob-layout preview to Cut delivery pixels. Preserve shared edges."""
    data = json.loads(source.read_text())
    platform = {"vertical":"douyin", "xiaohongshu":"xiaohongshu"}.get(name)
    size = data["canvas"]
    if (not platform or data["platform"] != platform or data["profile"] != "preview"
            or (size["w"],size["h"]) != PREVIEW_CANVASES[name]):
        raise ValueError("请提供对应竖屏平台的 Jacob-layout preview JSON")
    width,height = (MASTER_CANVASES if profile=="master" else PREVIEW_CANVASES)[name]
    def edge(v):
        return round(v*width/size["w"])
    def rect(box):
        x,y = edge(box["x"]),edge(box["y"])
        w = edge(box["x"]+box["w"])-x
        h = edge(box["y"]+box["h"])-y
        result = dict(x=x,y=y,w=w,h=h)
        if "radius" in box:
            result["radius"]=edge(box["radius"])
        return result

    guard = rect(data["platform_guard"])
    def safe_row(box):
        row = rect(box)
        left = max(row["x"],guard["x"])
        right = min(row["x"]+row["w"],guard["x"]+guard["w"])
        return dict(x=left, y=row["y"], w=right-left, h=row["h"])

    b = data["b"]
    boxes = [rect(r) for r in data["a"]["boxes"]]
    # Round drawable extents inward for even-sized pencil/title layers.
    for box in boxes:
        for dim in ("w","h"):
            box[dim] -= box[dim] % 2
    if data["variant"] != ("b" if b else "a") or len(boxes) != (2 if b else 1):
        raise ValueError("A/B 版式与正文框不一致")
    return dict(canvas=f"{width}x{height}", layout=name, variant=data["variant"],
                stage=rect(data["stage"]), a={"boxes":boxes},
                b={**rect(b),"guard":rect(b["guard"])} if b else None,
                progress_bar=safe_row(data["progress"]), subtitle=safe_row(data["subtitle"]),
                safe_area=guard, safe_bottom=dict(y=guard["y"]+guard["h"],
                                                  h=height-guard["y"]-guard["h"]))


def crop_window(ar, tw, th):
    """把源画面裁成 tw:th 的窗口（等比裁、不拉伸），人脸偏上。"""
    aw, ah = ar
    scale = max(tw / aw, th / ah)          # cover
    cw, ch = tw / scale, th / scale        # 源上的裁切窗口
    cx = (aw - cw) / 2
    top = (ah - ch) * FACE_ANCHOR
    return {"crop_src": [round(cx), round(top), round(cw), round(ch)],
            "scale": round(scale, 4)}


LAYOUTS = {"vertical": vert, "horizontal": horz, "xiaohongshu": xiaohongshu}


def plan_layout(ar, name, profile="preview"):
    reference = LAYOUTS[name](ar)
    ref_width, ref_height = PREVIEW_CANVASES[name]
    width, height = MASTER_CANVASES[name] if profile == "master" else (ref_width, ref_height)
    left_frac, top_frac, right_frac, bottom_frac = SAFE_INSETS[name]

    def even(value):
        return 2 * round(value / 2)

    left, right = even(width * left_frac), even(width * (1 - right_frac))
    top, bottom = even(height * top_frac), even(height * (1 - bottom_frac))
    bar_height = even(width * (0.078 if name == "horizontal" else 0.19))
    body_top = top + bar_height + even(width * 0.018)
    ref_body_top = reference["aroll"]["y"]
    ref_body_height = reference["safe_bottom"]["y"] - ref_body_top

    def x_edge(value):
        return even(left + value * (right - left) / ref_width)

    def y_edge(value):
        return even(body_top + (value - ref_body_top) * (bottom - body_top) / ref_body_height)

    plan = reference.copy()
    # Center on the canvas, retaining the larger of the two UI margins.
    margin = max(left, width - right)
    plan["progress_bar"] = {"x": margin, "y": top, "w": width - 2*margin, "h": bar_height}
    plan["safe_area"] = {"x": left, "y": top, "w": right - left, "h": bottom - top}
    plan["safe_bottom"] = {"y": bottom, "h": height - bottom}
    for layer in ("aroll", "board", "subtitle"):
        box = reference[layer]
        x, y = x_edge(box["x"]), y_edge(box["y"])
        w, h = x_edge(box["x"] + box["w"]) - x, y_edge(box["y"] + box["h"]) - y
        if layer == "board":
            # Use the allocated rectangle as a viewport for the intact board.
            fitted_w = even(min(w, h * BOARD_AR))
            fitted_h = even(min(h, fitted_w / BOARD_AR))
            x += even((w - fitted_w) / 2)
            y += even((h - fitted_h) / 2)
            w, h = fitted_w, fitted_h
        plan[layer] = {"x": x, "y": y, "w": w, "h": h}

    aroll = plan["aroll"]
    aroll.update(crop_window(ar, aroll["w"], aroll["h"]))
    plan["canvas"] = f"{width}x{height}"
    return plan


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--aroll", required=True, help="A-roll 源尺寸，如 1080x1920")
    p.add_argument("--canvas", choices=["vertical", "horizontal", "xiaohongshu", "all", "both"], default="all")
    p.add_argument("--profile", choices=["preview", "master"], default="preview",
                   help="preview 使用排版基准，master 使用高清交付画布")
    p.add_argument("--layout-json", type=Path, help="单个竖版 Jacob-layout preview JSON")
    a = p.parse_args()
    ar = tuple(int(x) for x in a.aroll.lower().split("x"))
    if a.canvas == "all":
        names = LAYOUTS
    elif a.canvas == "both":
        names = ("vertical", "horizontal")
    else:
        names = (a.canvas,)
    if a.layout_json:
        out = {a.canvas: vertical_layout(a.layout_json, a.canvas, a.profile)}
    else:
        out = {name: plan_layout(ar, name, a.profile) for name in names}
    print(json.dumps(out, ensure_ascii=False, indent=2))
