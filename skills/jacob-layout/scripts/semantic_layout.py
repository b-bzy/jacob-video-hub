"""Compile one reviewed composition per task into frame-aligned Cut layout tracks."""

import argparse
import hashlib
import json
from fractions import Fraction
from itertools import combinations, pairwise
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WALLS = ROOT / "assets" / "oil-video"


def read(path):
    return path.read_text(encoding="utf-8")


GEOMETRY = json.loads(read(ROOT / "presets/geometry.json"))
WALLPAPERS = {p["id"]: p for p in json.loads(read(WALLS / "index.json"))}
STYLES = ("freeform-canvas", "macos-desktop", "ios-mobile")
PRESET = json.loads(read(ROOT / "presets/style.json"))
DEFAULTS = PRESET["layouts"]
NAV_STYLES = ("slim", "line", "none")
# The template needs room for a character above all chapter labels. Coordinates
# are in the same preview units as the safe areas in geometry.json.
CHAPTER_NAV = {
    "vertical": [48, 282, 876, 122],
    "xiaohongshu": [53, 108, 870, 120],
    "horizontal": [100, 80, 1720, 132],
}
MODES = {
    "talk": "P1",
    "point": "P2R",
    "compare": "P2S",
    "phone": "P3M",
    "desktop": "P3D",
    "inspect": "P4",
    "chapter": "P5",
}


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def with_progress(settings, progress):
    out = dict(settings)
    if "style" in progress:
        out["nav_style"] = progress["style"]
    if "visibility" in progress:
        out["nav_visibility"] = progress["visibility"]
    if out.get("nav_style") == "none":
        out["nav_visibility"] = "never"
    return out


def validate_settings(view, settings):
    check(
        view in GEOMETRY and settings.get("strategy") == "semantic",
        "需要三画幅语义配置",
    )
    check(
        not set(settings) - set(DEFAULTS[view]) - {"nav_style", "nav_visibility"},
        "未知语义版式选项",
    )
    opts = {**DEFAULTS[view], **settings}
    style = opts.setdefault("nav_style", PRESET["progress"]["style"])
    check(style in NAV_STYLES, "本包不支持所选导航模板")
    visibility = opts.setdefault(
        "nav_visibility",
        "never" if style == "none" else "scene" if style == "slim" else "always",
    )
    check(
        visibility in ("always", "scene", "never")
        and (visibility == "never") == (style == "none"),
        "只有明确选择 none 才能整片隐藏导航",
    )
    check(opts["background"] in ("auto", *STYLES), "未知背景风格")
    check(opts["wallpaper"] in WALLPAPERS, "壁纸未收录")
    check(opts["palette"] in ("yellow-blue", "native"), "未知配色")
    check(opts["caption"] in ("shared", "separate"), "字幕位置无效")
    return opts


def backdrop(style, opts):
    wall = WALLPAPERS[opts["wallpaper"]] if style == "macos-desktop" else None
    dark = wall and wall["tone"].startswith(("dark", "rich"))
    result = {
        "style": style,
        "palette": opts["palette"],
        "ink": "#FFFFFF" if dark else "#101820",
        "accent": "#97C9FF" if dark else "#165ABC",
        "highlight": "#FFDA79" if opts["palette"] == "yellow-blue" else "#DAE9FF",
    }
    if wall:
        path = WALLS / wall["file"]
        check(
            hashlib.sha256(path.read_bytes()).hexdigest() == wall["sha256"],
            "壁纸校验失败",
        )
        result.update(wallpaper=wall["id"], sha256=wall["sha256"])
    return result


def box(rect, scale):
    """Map each boundary independently, inward, including 8/3 scale."""
    from math import ceil

    if rect is None:
        return None
    x, y, w, h = rect
    left, top = ceil(x * scale), ceil(y * scale)
    return {
        "x": left,
        "y": top,
        "w": int((x + w) * scale) - left,
        "h": int((y + h) * scale) - top,
    }


def fit(slot, source, anchor):
    check(
        isinstance(source, list)
        and len(source) == 2
        and all(type(n) is int and n > 0 for n in source),
        "按独立人像窗口填写 presenter_size=[宽,高]",
    )
    sw, sh = source
    scale = min(slot["w"] / sw, slot["h"] / sh)
    w, h = round(sw * scale), round(sh * scale)
    check(w > 0 and h > 0, "人像宽高比异常")
    dx, dy = slot["w"] - w, slot["h"] - h
    x = slot["x"] + (dx // 2 if anchor == "center" else dx if "right" in anchor else 0)
    y = slot["y"] + (dy // 2 if anchor == "center" else dy if "bottom" in anchor else 0)
    return {
        "x": x,
        "y": y,
        "w": w,
        "h": h,
        "anchor": anchor,
        "source": source,
        "fit": "contain",
        "mask": "none",
    }


def validate_boxes(guard, boxes, margin):
    for b in boxes:
        for pos, size in (("x", "w"), ("y", "h")):
            check(
                guard[pos] <= b[pos] < b[pos] + b[size] <= guard[pos] + guard[size],
                "关键元素越界",
            )
    for a, b in combinations(boxes, 2):
        check(
            any(
                l[pos] + l[size] + margin <= r[pos]
                for l, r in ((a, b), (b, a))
                for pos, size in (("x", "w"), ("y", "h"))
            ),
            "人像、内容、字幕或导航相撞",
        )


def comparison_groups(scenes, default_size):
    """Only a reviewed, continuous explanation can borrow the comparison slot."""
    groups = {}
    for i, scene in enumerate(scenes):
        if "group" not in scene:
            continue
        key = scene["group"]
        check(
            type(key) is str and 0 < len(key) <= 80 and key.strip() == key,
            "连续任务需要有效的 group",
        )
        mode = MODES.get(scene["mode"], scene["mode"])
        check(mode in ("P2R", "P2S"), f"{key} 只允许提示与关系图共用人窗")
        size = scene.get("presenter_size", default_size)
        members = groups.setdefault(key, [])
        if members:
            prev, _, last_size = members[-1]
            check(i == prev + 1, f"{key} 已退出，不能跨镜头重用")
            check(last_size == size, f"{key} 人像源尺寸变化，请拆开观看任务")
        members.append((i, mode, size))
    for key, members in groups.items():
        check(
            len(members) >= 2 and any(m == "P2S" for _, m, _ in members),
            f"{key} 至少两镜，含一个关系图",
        )


def legend_slot(view, geometry, scale):
    """Use only spare space around the allocated P2S portrait, never the source crop."""
    x, y, w, h = geometry["presenter"]
    if view == "horizontal":
        top = geometry["content"][1]
        rect = [x, top, w, y - top - 24]
    else:
        cx, _, cw, _ = geometry["content"]
        edge = x + w + 28
        bottom = min(y + h, geometry["subtitle"][1] - 20)
        rect = [edge, y, cx + cw - edge, bottom - y]
    return box(rect, scale)


def compile_track(clock, scenes, view, profile, settings, presenter_size=None):
    opts = validate_settings(view, settings)
    spec = GEOMETRY[view]
    check(profile in ("master", "preview"), "画布档位错误")
    width, height = spec[profile]
    scale = Fraction(width, spec["preview"][0])
    fps, frames = Fraction(str(clock["fps"])), clock["frames"]
    check(fps > 0 and type(frames) is int and frames > 0, "正文时钟错误")
    guard = box(spec["guard"], scale)
    nav_style, visibility = opts["nav_style"], opts["nav_visibility"]
    nav_rect = spec["nav"] if nav_style in ("slim", "none") else CHAPTER_NAV[view]
    nav = box(nav_rect, scale)
    floor = nav_rect[1] + nav_rect[3] + 20
    # "scene" may hide P4/P5 only as a local transition. If the whole piece
    # consists of such shots, retain the rail rather than export an empty strip.
    all_detail = all(MODES.get(s["mode"], s["mode"]) in ("P4", "P5") for s in scenes)

    def below_bar(rect):
        if not rect or rect[1] >= floor:
            return rect
        x, y, w, h = rect
        check(y + h > floor, "当前版式没有足够的导航空间")
        return [x, floor, w, y + h - floor]

    starts = [Fraction(str(c["start"])) for c in clock["chapters"]]
    check(starts and starts[0] == 0, "正文第一章应从零开始")
    chapters = [round(x * fps) for x in starts]
    check(
        chapters
        and chapters[0] == 0
        and all(a < b for a, b in zip(chapters, chapters[1:] + [frames])),
        "章节须从第 0 帧开始，严格递增且不越界",
    )
    comparison_groups(scenes, presenter_size)
    result = []
    cursor = 0
    for s in scenes:
        check(isinstance(s.get("id"), str) and s["id"].strip(), "缺镜头编号")
        check(isinstance(s["span"], list) and len(s["span"]) == 2, "缺正确的入出时刻")
        start, stop = [Fraction(str(x)) for x in s["span"]]
        check(0 <= start < stop, f"{s['id']} 时间负值或逆序")
        lo, hi = round(start * fps), round(stop * fps)
        check(cursor == lo < hi <= frames, f"第 {cursor} 帧处有缺口、重叠或空段")
        cursor = hi
        mode = MODES.get(s["mode"], s["mode"])
        check(mode in spec["layouts"], "未知构图 " + str(mode))
        check(
            all(isinstance(s.get(k), str) and s[k].strip() for k in ("cue", "exit")),
            "缺原话或退出条件",
        )
        grouped = "group" in s
        if grouped:
            mode = "P2S"
        layout = spec["layouts"][mode]
        geometry = (
            layout.get("separate", layout) if opts["caption"] == "separate" else layout
        )
        presenter_slot = geometry["presenter"]
        if mode == "P2R" and presenter_slot[1] < floor:
            # Shift the side-by-side camera window as a unit where space permits.
            x, _, w, h = presenter_slot
            presenter_slot = [x, floor, w, h]
        geometry = {
            **geometry,
            "presenter": below_bar(presenter_slot),
            "content": below_bar(geometry["content"]),
        }
        presenter = box(geometry["presenter"], scale)
        if presenter:
            presenter = fit(
                presenter, s.get("presenter_size", presenter_size), layout["anchor"]
            )
        content = box(geometry["content"], scale)
        subtitle = box(geometry.get("subtitle", spec["subtitle"]), scale)
        legend = legend_slot(view, geometry, scale) if grouped else None
        validate_boxes(
            guard,
            [b for b in (nav, presenter, content, subtitle, legend) if b],
            int(20 * scale),
        )
        result.append(
            {
                "id": s["id"],
                "start_frame": lo,
                "end_frame": hi,
                "mode": mode,
                **({"group": s["group"], "legend": legend} if grouped else {}),
                "cue": s["cue"],
                "exit": s["exit"],
                "presenter": presenter,
                "content": content,
                "subtitle": subtitle,
                "show_nav": visibility == "always"
                or (visibility == "scene" and (all_detail or mode not in ("P4", "P5"))),
            }
        )
    check(cursor == frames, "分镜未覆盖全部正文")
    check(len({s["id"] for s in result}) == len(result), "镜头编号重复")
    # Keep a whole chapter on one surface. Crossing a chapter never forces a camera cut.
    backgrounds = []
    for a, b in zip(chapters, chapters[1:] + [frames]):
        modes = [
            s["mode"] for s in result if a < s["end_frame"] and s["start_frame"] < b
        ]
        changes = sum(x != y for x, y in pairwise(modes))
        check(changes <= 6, "单章构图变化超过六次，请合并相邻观看任务")
        style = opts["background"]
        if style == "auto":
            # Give ties and non-demo chapters to the neutral board.
            totals = {k: 0 for k in STYLES}
            for row in result:
                overlap = min(b, row["end_frame"]) - max(a, row["start_frame"])
                if overlap > 0 and row["mode"] not in ("P4", "P5"):
                    key = {"P3M": "ios-mobile", "P3D": "macos-desktop"}.get(
                        row["mode"], "freeform-canvas"
                    )
                    totals[key] += overlap
            style = max(totals, key=totals.get)
        backgrounds.append(dict(start_frame=a, end_frame=b, **backdrop(style, opts)))
    return {
        "strategy": "semantic",
        "version": 2,
        "layout": view,
        "profile": profile,
        "canvas": f"{width}x{height}",
        "frames": frames,
        "fps": str(fps),
        "progress_bar": nav,
        "navigation": {"style": nav_style, "visibility": visibility},
        "safe_area": guard,
        "subtitle": box(spec["subtitle"], scale),
        "caption_font": round(spec["captionFont"] * scale),
        "backgrounds": backgrounds,
        "scenes": result,
        "phone_review": "待真机复核",
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "input", type=Path, help="含 fps、frames、chapters 和 scenes 的试排 JSON"
    )
    cli.add_argument("--canvas", choices=(*GEOMETRY, "all"), default="all")
    cli.add_argument("--profile", choices=("preview", "master"), default="preview")
    cli.add_argument("--style", type=Path, default=ROOT / "presets/style.json")
    args = cli.parse_args()
    data, style = json.loads(read(args.input)), json.loads(read(args.style))
    names = GEOMETRY if args.canvas == "all" else [args.canvas]
    plans = {
        v: compile_track(
            data,
            data["scenes"],
            v,
            args.profile,
            with_progress(style["layouts"][v], style.get("progress", {})),
            data.get("presenter_size", style["broll"].get("presenter_size")),
        )
        for v in names
    }
    print(json.dumps(plans, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
