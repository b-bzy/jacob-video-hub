#!/usr/bin/env python3
"""Jacob-layout — 竖屏双区版式的坐标计算器。

只做版式计算，不改素材、不渲染成片。所有坐标单位为像素。

用法:
    python3 jacob_layout.py --platform douyin --variant b
    python3 jacob_layout.py --platform xiaohongshu --variant a --profile master
    python3 jacob_layout.py --all --format table
"""
from __future__ import annotations

import argparse
import json
from typing import Any


SKILL_VERSION = "1.1.0-rc.1"

# 画布以 1080 宽为基准；按交付宽度换算共享边界。
# 小红书用 3:4（1080×1440），不使用 9:16 的 1080×1920。
PLATFORMS: dict[str, dict[str, Any]] = {
    "douyin": {
        "label": "抖音",
        "aspect": "9:16",
        "w": 1080,
        "h": 1920,
        "safe_bottom_fraction": 0.22,
    },
    "xiaohongshu": {
        "label": "小红书",
        "aspect": "3:4",
        "w": 1080,
        "h": 1440,
        "safe_bottom_fraction": 0.18,
    },
}

# 经过标注图归一后的竖屏骨架。宽度决定 B 的尺寸，不随画幅高度拉伸。
FRAME_INSET = 0.04          # 左右构图边框
TOP_SAFE = 0.075            # Jacob-cut 竖屏顶部安全线（按 H）
RIGHT_SAFE = 0.14           # Jacob-cut 竖屏右侧安全线（按 W）
PROGRESS_HEIGHT = 0.12      # 顶部进度条区（按 W）
GAP = 0.016                 # 区与区的基本间距（按 W）
SUBTITLE_HEIGHT = 0.10      # 底部台词带（按 W）
CONTENT_PAD = 0.028         # stage 内的内容内边距（按 W）
B_SIDE = 0.40               # B 方正段：按 W，不许按 H
B_TOP = 0.30                # B 顶边距画布顶：按 W
B_RADIUS = 0.12             # B 圆角相对 B 边长
B_GUARD = 0.024             # B 周围净空（按 W）
STAGE_RADIUS = 0.03         # A 主板圆角（按 W）


def _px(value: float) -> int:
    return int(round(value))


def _box(x: int, y: int, w: int, h: int, **extra: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"x": x, "y": y, "w": w, "h": h}
    out.update(extra)
    return out


def _master(p: dict[str, Any]) -> dict[str, Any]:
    """Map shared pixel boundaries once, then recompute content areas."""
    width = {"douyin": 2160, "xiaohongshu": 2880}[p["platform"]]

    def edge(n: int) -> int:
        return round(n * width / 1080)

    def scale_box(box: dict[str, Any]) -> None:
        for axis, dimension in (("x", "w"), ("y", "h")):
            a, b = box[axis], box[axis] + box[dimension]
            box[axis], box[dimension] = edge(a), edge(b) - edge(a)
        if "radius" in box:
            box["radius"] = edge(box["radius"])

    p["profile"] = "master"
    p["canvas"] = {"w": width, "h": edge(p["canvas"]["h"])}
    for name in ("progress", "stage", "subtitle", "platform_guard"):
        scale_box(p[name])
    a = p["a"]
    for rect in a["boxes"]:
        scale_box(rect)
    for name in ("content_x", "content_right", "content_top", "content_bottom", "inner_pad",
                 "b_guard_left", "b_guard_bottom"):
        if name in a:
            a[name] = edge(a[name])
    a["content_w"] = a["content_right"] - a["content_x"]
    a["content_h"] = a["content_bottom"] - a["content_top"]
    b = p["b"]
    if b:
        scale_box(b)
        scale_box(b["guard"])
    limits = p["third_party_safe_check"]["insets_px"]
    p["third_party_safe_check"]["insets_px"] = {k: edge(v) for k, v in limits.items()}
    total = a["content_w"] * a["content_h"]
    used = sum(r["w"] * r["h"] for r in a["boxes"])
    area = b["w"] * b["h"] if b else 0
    p["capacity"] = {
        "a_only_area_px2": total,
        "a_with_b_area_px2": used,
        "b_area_px2": area,
        "b_share_of_canvas": round(area / (width * p["canvas"]["h"]), 4),
        "b_share_of_stage": round(area / (p["stage"]["w"] * p["stage"]["h"]), 4),
        "a_usage_vs_a_only": round(used / total, 4),
    }
    return p


def plan(platform: str, variant: str, profile: str = "preview") -> dict[str, Any]:
    """返回一个平台的完整版式计划。

    variant:
      a = 只有 A 主区（无 B 方窗）
      b = A 主区 + 右上 B 方窗，A 的文案区绕开 B
    profile:
      preview = 1080 宽；master = 按目标宽度映射（2160 / 2880 宽）
    """
    if platform not in PLATFORMS:
        raise ValueError(f"unknown platform: {platform}")
    if variant not in ("a", "b"):
        raise ValueError("variant must be 'a' or 'b'")
    if profile not in ("preview", "master"):
        raise ValueError("profile must be 'preview' or 'master'")
    if profile == "master":
        return _master(plan(platform, variant, "preview"))

    spec = PLATFORMS[platform]
    scale = 1
    W = spec["w"] * scale
    H = spec["h"] * scale

    side = _px(W * FRAME_INSET)
    stage_x = side
    stage_w = W - 2 * side

    safe_top = _px(H * TOP_SAFE)
    progress_h = _px(W * PROGRESS_HEIGHT)
    gap = _px(W * GAP)
    subtitle_h = _px(W * SUBTITLE_HEIGHT)

    safe_right_x = _px(W * (1 - RIGHT_SAFE))
    bottom_safe = _px(H * spec["safe_bottom_fraction"])
    subtitle_y = H - bottom_safe - subtitle_h
    stage_top = safe_top + progress_h + gap
    stage_bottom = subtitle_y - gap
    stage_h = stage_bottom - stage_top

    progress = _box(side, safe_top, stage_w, progress_h, name="top_progress",
                    role="章节进度条区；不放正文")
    stage = _box(stage_x, stage_top, stage_w, stage_h, name="a_stage",
                 radius=_px(W * STAGE_RADIUS),
                 role="A 主板的可见外框；背景可延伸，正文走 a.boxes")
    subtitle = _box(side, subtitle_y, stage_w, subtitle_h, name="subtitle",
                    role="底部台词/字幕区；不放正文")

    # 正文本应落在 Jacob-cut 的竖屏安全区右侧以内；外框仍保留参考图的宽度。
    pad = _px(W * CONTENT_PAD)
    content_x = _px(W * FRAME_INSET) + pad
    content_right = safe_right_x - pad
    content_w = content_right - content_x
    content_top = stage_top + pad
    content_bottom = stage_bottom - pad
    content_h = content_bottom - content_top

    b = _box(
        W - side - _px(W * B_SIDE),
        _px(W * B_TOP),
        _px(W * B_SIDE),
        _px(W * B_SIDE),
        name="b_square",
        radius=_px(W * B_SIDE * B_RADIUS),
        role="右上角方窗，默认人物头像/半身；可替换为一张证据特写",
    )
    b["guard"] = _box(
        b["x"] - _px(W * B_GUARD),
        b["y"] - _px(W * B_GUARD),
        b["w"] + 2 * _px(W * B_GUARD),
        b["h"] + 2 * _px(W * B_GUARD),
        name="b_guard",
        role="B 的净空区；A 的正文不得进入",
    )

    a: dict[str, Any] = {
        "name": "a_main",
        "content_x": content_x,
        "content_right": content_right,
        "content_w": content_w,
        "content_top": content_top,
        "content_bottom": content_bottom,
        "content_h": content_h,
        "inner_pad": pad,
        "boxes": [],
    }

    if variant == "a":
        a["boxes"] = [_box(content_x, content_top, content_w, content_h,
                            name="a_full", role="A 独占的有效正文区")]
        b_out: dict[str, Any] | None = None
    else:
        guard = _px(W * B_GUARD)
        top_left_right = b["x"] - guard
        top_left_y = content_top
        top_left_w = top_left_right - content_x
        top_left_h = (b["y"] + b["h"] + guard) - top_left_y
        below_y = b["y"] + b["h"] + guard
        below_h = content_bottom - below_y
        a["boxes"] = [
            _box(content_x, top_left_y, top_left_w, top_left_h,
                 name="a_top_left", role="B 左侧的首段正文区"),
            _box(content_x, below_y, content_w, below_h,
                 name="a_below_b", role="B 下方的正文区"),
        ]
        # 这些字段方便排版器直接取用。
        a["b_guard_left"] = top_left_right
        a["b_guard_bottom"] = below_y
        b_out = b

    a_only_area = content_w * content_h
    a_flow_area = sum(box["w"] * box["h"] for box in a["boxes"])
    b_area = b_out["w"] * b_out["h"] if b_out else 0
    capacity: dict[str, Any] = {
        "a_only_area_px2": a_only_area,
        "a_with_b_area_px2": a_flow_area,
        "b_area_px2": b_area,
        "b_share_of_canvas": round(b_area / (W * H), 4) if b_out else 0,
        "b_share_of_stage": round(b_area / (stage_w * stage_h), 4) if b_out else 0,
        "a_usage_vs_a_only": round(a_flow_area / a_only_area, 4),
    }

    # 供验收使用的 Jacob-cut 竖屏安全区；仅供叠加 UI 时避让，不是参考构图的裁剪框。
    guard = _box(
        _px(W * 0.04),
        _px(H * 0.075),
        _px(W * (1 - 0.04 - 0.14)),
        _px(H * (1 - 0.075 - spec["safe_bottom_fraction"])),
        name="platform_guard",
        role="平台 UI 初版安全区；发布前用真机预览复核",
    )

    return {
        "skill": "jacob-layout",
        "version": SKILL_VERSION,
        "platform": platform,
        "platform_label": spec["label"],
        "aspect": spec["aspect"],
        "variant": variant,
        "profile": profile,
        "canvas": {"w": W, "h": H},
        "progress": progress,
        "stage": stage,
        "a": a,
        "b": b_out,
        "subtitle": subtitle,
        "capacity": capacity,
        "platform_guard": guard,
        "third_party_safe_check": {
            "insets_px": {
                "left": _px(W * 0.04),
                "top": safe_top,
                "right": W - safe_right_x,
                "bottom": bottom_safe,
            },
            "note": "参考图的框线不是手机 UI 安全区；正文越界要先避让，B 的位置以真机预览为准。",
        },
    }


def all_plans(profile: str = "preview") -> dict[str, Any]:
    return {
        "skill": "jacob-layout",
        "version": SKILL_VERSION,
        "profile": profile,
        "plans": {
            f"{p}:{v}": plan(p, v, profile)
            for p in ("douyin", "xiaohongshu")
            for v in ("a", "b")
        },
    }


def _table(p: dict[str, Any]) -> str:
    a = p["a"]
    rows = [
        ("canvas", p["canvas"]["w"], p["canvas"]["h"]),
        ("progress", p["progress"]["x"], p["progress"]["y"], p["progress"]["w"], p["progress"]["h"]),
        ("stage", p["stage"]["x"], p["stage"]["y"], p["stage"]["w"], p["stage"]["h"]),
        ("subtitle", p["subtitle"]["x"], p["subtitle"]["y"], p["subtitle"]["w"], p["subtitle"]["h"]),
    ]
    if p["b"]:
        b = p["b"]
        rows.append(("b", b["x"], b["y"], b["w"], b["h"]))
    for i, box in enumerate(a["boxes"], 1):
        rows.append((f"a.boxes[{i}] {box['name']}", box["x"], box["y"], box["w"], box["h"]))
    out = [f"## {p['platform_label']} {p['aspect']} · {p['variant'].upper()} · {p['canvas']['w']}x{p['canvas']['h']}"]
    out.append("| 区域 | x | y | w | h |")
    out.append("|---|---:|---:|---:|---:|")
    for row in rows:
        out.append("| " + " | ".join(str(x) for x in row) + " |")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--platform", choices=["douyin", "xiaohongshu"])
    ap.add_argument("--variant", choices=["a", "b"])
    ap.add_argument("--profile", choices=["preview", "master"], default="preview")
    ap.add_argument("--all", action="store_true", help="输出所有平台与版式")
    ap.add_argument("--format", choices=["json", "table"], default="json")
    args = ap.parse_args()

    if args.all:
        data: Any = all_plans(args.profile)
    else:
        if not args.platform or not args.variant:
            ap.error("--platform 和 --variant 必填；或者用 --all")
        data = plan(args.platform, args.variant, args.profile)

    if args.format == "json":
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        if args.all:
            for p in data["plans"].values():
                print(_table(p))
                print()
        else:
            print(_table(data))


if __name__ == "__main__":
    main()
