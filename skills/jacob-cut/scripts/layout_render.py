"""Respect the Jacob-layout portrait allocation in composition and inspect the encoded result."""

import subprocess
from PIL import Image, ImageChops, ImageDraw, ImageStat
from check_plan import require


def inside(a, b):
    return all(
        b[k] <= a[k] and a[k] + a[d] <= b[k] + b[d] for k, d in (("x", "w"), ("y", "h"))
    )


def intersects(a, b):
    return all(
        a[k] < b[k] + b[d] and b[k] < a[k] + a[d] for k, d in (("x", "w"), ("y", "h"))
    )


def geometry(plan):
    """platform_guard protects text. It must never resize or reposition the camera."""
    width, height = map(int, plan["canvas"].split("x"))
    stage = plan["stage"]
    require(
        plan["variant"] == "b" and len(plan["a"]["boxes"]) == 2,
        "请为人物窗提供双区版式",
    )
    box = plan["b"]
    guard = box["guard"]
    row = [box[k] for k in ("x", "y", "w", "h", "radius")]
    expected = [round(n * width / 1080) for n in (605, 324, 432, 432, 52)]
    require(row == expected, f"人物窗偏离按宽度锁定的坐标 {row} 应为 {expected}")
    require(
        inside(box, stage) and box["x"] + box["w"] == stage["x"] + stage["w"],
        "人物窗应与舞台右侧齐平",
    )
    require(inside(stage, dict(x=0, y=0, w=width, h=height)), "舞台越界")
    pad = round(width * 26 / 1080)
    for k, d in (("x", "w"), ("y", "h")):
        require(
            abs(box[k] - guard[k] - pad) <= 1
            and abs(guard[k] + guard[d] - box[k] - box[d] - pad) <= 1,
            "人物窗净空错误",
        )
    first, lower = plan["a"]["boxes"]
    require(
        first["x"] + first["w"] <= guard["x"] and lower["y"] >= guard["y"] + guard["h"],
        "主内容绕排顺序错误",
    )
    for region in (first, lower):
        require(
            inside(region, stage)
            and inside(region, plan["safe_area"])
            and not intersects(region, guard),
            "正文侵入人物窗净空或越界",
        )
    require(not intersects(first, lower), "两块正文相交")
    require(
        plan["progress_bar"]["y"] + plan["progress_bar"]["h"] <= stage["y"]
        and stage["y"] + stage["h"] <= plan["subtitle"]["y"],
        "进度条或字幕侵入主板",
    )
    return tuple(row)


def rounded_mask(dest, side, radius):
    """Single static alpha plane for a square video. Keep the camera source intact."""
    scale = 4
    w = side * scale
    mask = Image.new("L", (w, w))
    ImageDraw.Draw(mask).rounded_rectangle(
        (0, 0, w - 1, w - 1), radius=radius * scale, fill=255
    )
    mask.resize((side, side), Image.Resampling.LANCZOS).save(dest)


def audit_portrait(movie, base, plan, face, count, points):
    """Decode every B frame and compare the actual aperture with the matching source crop."""
    return audit_aperture(movie, base, geometry(plan), face, count, points)


def audit_aperture(movie, base, window, face, count, points, *, hidden=None):
    """Verify an already validated target aperture against the source camera."""
    x, y, w, h, r = window
    require(w == h and 4 < r < w / 2 and x >= 0 and y >= 0, "人物方窗参数不正确")
    sx, sy, sw, sh = face
    require(sw == sh, "人像源必须是正方形")

    def open_luma(src, filters):
        return subprocess.Popen(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-i",
                src,
                "-map",
                "0:v:0",
                "-an",
                "-vf",
                filters + ",extractplanes=y",
                "-fps_mode",
                "passthrough",
                "-f",
                "rawvideo",
                "-",
            ],
            stdout=subprocess.PIPE,
        )

    inner = Image.new("L", (w, h))
    ImageDraw.Draw(inner).rounded_rectangle(
        (4, 4, w - 5, h - 5), radius=r - 4, fill=255
    )
    outer = Image.new("L", (w, h), 255)
    ImageDraw.Draw(outer).rounded_rectangle(
        (-3, -3, w + 2, h + 2), radius=r + 3, fill=0
    )
    stats = []
    with (
        open_luma(
            base,
            f"crop={sw}:{sh}:{sx}:{sy}:exact=1,scale={w}:{h}:flags=lanczos,format=yuv444p",
        ) as source,
        open_luma(movie, f"crop={w}:{h}:{x}:{y}:exact=1") as actual,
    ):
        for i in range(count):

            def read(proc):
                payload = proc.stdout.read(w * h)
                require(len(payload) == w * h, f"人物窗解码缺帧 @{i}")
                return Image.frombytes("L", (w, h), payload)

            a, b = read(source), read(actual)
            mae = ImageStat.Stat(ImageChops.difference(a, b), inner).mean[0]
            corners = ImageStat.Stat(b, outer)
            stats.append((i, mae, corners.mean[0], corners.stddev[0]))
        require(
            not source.stdout.read(1)
            and not actual.stdout.read(1)
            and source.wait() == 0
            and actual.wait() == 0,
            "人物窗额外帧或解码失败",
        )
    if hidden is not None:
        a, b = hidden
        require(0 < a < b < count, "空白或越界的图解区间")
        stats = [row for row in stats if not a <= row[0] < b]
    bad = [i for i, mae, light, sd in stats if mae > 5 or light < 208 or sd > 8]
    return {
        **({"visible_frames": len(stats), "hidden": hidden} if hidden is not None else {}),
        "window": [x, y, w, h],
        "radius": r,
        "frames": count,
        "bad_frames": bad,
        "worst_luma_mae": round(max(a[1] for a in stats), 3),
        "corners_min_luma": round(min(a[2] for a in stats), 3),
        "worst_corner_std": round(max(a[3] for a in stats), 3),
        "samples": [
            {"frame": i, "mae": round(error, 3)}
            for i, error, l, sd in stats
            if i in points
        ],
        "scope": "核对已编码人物窗与原素材同帧亮度、圆角留底。头顶、眼位和平台遮挡另核。",
    }
