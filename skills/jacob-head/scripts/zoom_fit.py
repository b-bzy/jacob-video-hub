"""Test an existing full-frame zoom against the measured rectangles on an input frame."""

import argparse
from fractions import Fraction
import json
import math
from pathlib import Path

from opening_zoom import Camera
from trial_io import ROOT, need, read, sha, identity

ZOOMS = ("lock140-1.5s", "lock140-3s", "lock140")


def viewport(camera, t, w, h):
    scale, cx, cy = camera.at(t)
    return [
        (cx - 0.5 / scale) * w,
        (cy - 0.5 / scale) * h,
        (cx + 0.5 / scale) * w,
        (cy + 0.5 / scale) * h,
    ]


def clipping(rect, view):
    x, y, w, h = (rect[k] for k in ("x", "y", "w", "h"))
    need(
        all(type(v) is int for v in [x, y, w, h]) and min(x, y) >= 0 and min(w, h) > 0,
        "无效原画位置",
    )
    crop = [
        max(0, n) for n in (view[0] - x, view[1] - y, x + w - view[2], y + h - view[3])
    ]
    kept = max(0, w - crop[0] - crop[2]) * max(0, h - crop[1] - crop[3])
    return {
        "outside_px": [round(v, 3) for v in crop],
        "visible_fraction": round(kept / (w * h), 5),
    }


def check(track, preset, count):
    need(preset in ZOOMS, "不支持的变焦预设")
    fps = Fraction(str(track["fps"]))
    w, h = map(int, track["canvas"].split("x"))
    preset_file = ROOT / "presets" / (preset + ".json")
    camera = Camera(read(preset_file))
    need(
        0 < fps <= 120
        and w > 0
        and h > 0
        and type(count) is int
        and math.ceil(fps * Fraction(str(camera.duration))) <= count <= track["frames"],
        "检查时长未覆盖曲线或超过正文",
    )
    cursor = 0
    rows = track["scenes"]
    for row in rows:
        need(
            cursor == row["start_frame"] < row["end_frame"] <= track["frames"]
            and type(row["show_nav"]) is bool,
            "片头版式时钟不连续",
        )
        cursor = row["end_frame"]
    need(cursor == track["frames"], "版式与正文帧数不同")
    hits = {}
    idx = 0
    for frame in range(count):
        if frame >= rows[idx]["end_frame"]:
            idx += 1
        row = rows[idx]
        view = viewport(camera, float(frame / fps), w, h)
        regions = {
            "nav": track["progress_bar"] if row["show_nav"] else None,
            **{k: row[k] for k in ("presenter", "content", "subtitle")},
        }
        for key, rect in regions.items():
            if rect is None:
                continue
            need(
                rect["x"] + rect["w"] <= w and rect["y"] + rect["h"] <= h,
                "原框越出画面 " + key,
            )
            loss = clipping(rect, view)
            if max(loss["outside_px"]) > 0.5:
                issue = hits.setdefault(key, {"intervals": [], "worst": None})
                ranges = issue["intervals"]
                if not ranges or ranges[-1][1] != frame:
                    ranges.append([frame, frame + 1])
                else:
                    ranges[-1][1] += 1
                if (
                    issue["worst"] is None
                    or loss["visible_fraction"] < issue["worst"]["visible_fraction"]
                ):
                    issue["worst"] = {"frame": frame, "scene": row["id"], **loss}
    return {
        "schema": 1,
        "canvas": track["canvas"],
        "fps": str(fps),
        "frames": count,
        "preset": preset,
        "preset_sha256": sha(preset_file),
        "track": identity(track),
        "risk": hits,
        "suggestion": "keep_original_until_review" if hits else "review_zoom",
        "meaning": "outside_px = left,top,right,bottom in source pixels. Slots may include empty space.",
        "approval": False,
        "delivery": False,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("track", type=Path)
    p.add_argument("--view", required=True)
    p.add_argument("--preset", required=True, choices=ZOOMS)
    p.add_argument("--frames", required=True, type=int)
    a = p.parse_args()
    try:
        track = read(a.track)[a.view]
        need(track["layout"] == a.view, "画幅不符")
        print(json.dumps(check(track, a.preset, a.frames), ensure_ascii=False))
    except (ValueError, TypeError, ArithmeticError, OSError, KeyError, IndexError) as e:
        p.exit(2, "片头取景退回 " + str(e) + "\n")


if __name__ == "__main__":
    main()
