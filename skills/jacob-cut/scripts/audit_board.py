"""Compare the encoded A board, role marks and caption cells with the matching source layers in a rehearsal."""

import argparse
import subprocess
from contextlib import contextmanager
from pathlib import Path

import numpy as np
from PIL import Image

from check_plan import require
from workflow_project import load, save
from shadow import sha


@contextmanager
def planes(path, width, height):
    cmd = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-i",
        path,
        "-map",
        "0:v:0",
        "-an",
        "-vf",
        f"scale={width}:{height}:flags=area,format=gray",
        "-fps_mode",
        "passthrough",
        "-f",
        "rawvideo",
        "-",
    ]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as reader:

        def frame():
            raw = reader.stdout.read(width * height)
            require(len(raw) == width * height, "解码缺帧 " + path.name)
            return (
                np.frombuffer(raw, dtype=np.uint8)
                .reshape(height, width)
                .astype(np.int16)
            )

        try:
            yield frame
            require(
                not reader.stdout.read(1) and reader.wait() == 0,
                "解码多帧或失败 " + path.name,
            )
        finally:
            if reader.poll() is None:
                reader.terminate()


def inspect(view, cues, overlay, focus=None):
    movie = view / "审看.mp4"
    p = load(view / "版式.json")[view.name]
    sheets = load(view / "主板排版.json")
    n = cues[-1][2]
    start, end = overlay
    focus = cues[5][1] if focus is None else focus
    sequence = focus if isinstance(focus, list) else [[0, 1], [focus, 2]]
    require(sequence and sequence[0][0] == 0, "缺正文起始重点")
    w, h = map(int, p["canvas"].split("x"))
    portrait = view.name != "horizontal"
    scale = (540 if portrait else 960) / w
    W, H = round(w * scale), round(h * scale)

    def region(box):
        x, y, r, b = [
            round(n * scale)
            for n in (box["x"], box["y"], box["x"] + box["w"], box["y"] + box["h"])
        ]
        return (slice(y, b), slice(x, r))

    sub = region(p["subtitle"])
    sw, sh = sub[1].stop - sub[1].start, sub[0].stop - sub[0].start
    lower = region(p["a"]["boxes"][1] if portrait else p["board"])
    if portrait:
        upper = region(p["a"]["boxes"][0])
    reference = {}
    for plate in sheets:
        with Image.open(view / plate["file"]) as image:
            reference[plate["span"][0]] = np.asarray(
                image.convert("L").resize((W, H), Image.Resampling.BOX), dtype=np.int16
            )
    bad = []
    marks, switches, sub_changes = [], [], []
    sub_prev, last = None, None
    previous = None
    changes = [0]
    upper_errors, lower_errors, cap_errors, amounts, visible = [], [], [], [], []
    with planes(movie, W, H) as get, planes(view / "字幕.mov", sw, sh) as subtitle:
        for i in range(n):
            im, actual_sub = get(), subtitle()
            at = max(t for t in reference if t <= i)
            target = reference[at]
            area = im[lower]
            errors = []
            if previous is not None:
                motion = np.sum(abs(area - previous) > 32)
                if motion >= max(12, round(area.size * 0.0003)):
                    changes.append(i)
            previous = area.copy()
            delta = abs(area - target[lower])
            count = int(np.sum(delta > 38))
            clean = delta.copy()
            # Remove expected glyphs on the question and conclusion plates, independently
            # of the planned line-art interval. A forgotten last frame must be observable.
            for _, (x, y, r, b) in next(
                s["content"] for s in sheets if s["span"][0] == at
            ):
                x, r = (
                    round(x * scale) - lower[1].start - 3,
                    round(r * scale) - lower[1].start + 3,
                )
                y, b = (
                    round(y * scale) - lower[0].start - 3,
                    round(b * scale) - lower[0].start + 3,
                )
                clean[max(0, y) : max(0, b), max(0, x) : max(0, r)] = 0
            if np.sum(clean[3:-3, 3:-3] > 55) >= 12:
                visible.append(i)
            if start <= i < end:
                amounts.append(count)
                if count < 12:
                    errors.append("线稿未显示")
            else:
                lower_errors.append(float(delta.mean()))
                if visible and visible[-1] == i:
                    errors.append("主板残留未安排的图形")
                if delta.mean() > 5:
                    errors.append("提问或结论错位")
            if portrait:
                upper_delta = float(abs(im[upper] - target[upper]).mean())
                upper_errors.append(upper_delta)
                if upper_delta > 6:
                    errors.append("上方岗位与主板不匹配")
                boxes = sheets[0]["focus"]
                values = [
                    im[region(dict(zip(("x", "y", "w", "h"), r)))].mean() for r in boxes
                ]
                role = int(np.argmin(values)) + 1 if min(values) < 165 else 0
                expected = next(k for t, k in reversed(sequence) if t <= i)
                if role != last:
                    switches.append([i, role])
                    last = role
                if role != expected or sum(v < 165 for v in values) > 1:
                    errors.append("岗位高亮错误")
            window = (slice(3, -3), slice(12, -12))
            cap = im[sub][window]
            cap_error = float(abs(cap - actual_sub[window]).mean())
            cap_errors.append(cap_error)
            if cap_error > 13:
                errors.append("字幕与校对轨不一致")
            if sub_prev is None or abs(cap - sub_prev).mean() > 8:
                sub_changes.append(i)
            sub_prev = cap.copy()
            if i in {f for c in cues for f in (c[1], c[2] - 1)}:
                marks.append(
                    {
                        "frame": i,
                        "plate": at,
                        "caption_mae": round(cap_error, 2),
                        "delta_in_lower": count,
                    }
                )
            if errors:
                bad.append([i, errors])
    if visible != list(range(start, end)):
        bad.append(
            [
                "可见区间",
                sorted(set(visible).symmetric_difference(range(start, end)))[:30],
            ]
        )

    def longest(a, b):
        times = [a] + [v for v in changes if a < v < b] + [b]
        f, g = max(zip(times, times[1:]), key=lambda pair: pair[1] - pair[0])
        return {"frames": [f, g], "length": g - f}

    if sub_changes != [s[1] for s in cues]:
        bad.append(["字幕换句", sub_changes])
    if portrait and switches != sequence:
        bad.append(["交接时刻", switches])
    return {
        "movie": sha(movie),
        "frames": n,
        "canvas": [w, h],
        "scaled_check": [W, H],
        "caption_changes": sub_changes,
        "focus_changes": switches,
        "evidence": marks,
        "overlay_window": [start, end],
        "frames_with_art": len(visible),
        "measured_window": [visible[0], visible[-1] + 1] if visible else None,
        "motion_frames": changes,
        "longest_board_hold": longest(0, n),
        "longest_art_hold": longest(start, end),
        "motion_method": "检查解码后下方主板或横版右板。缩放后亮度差大于 32 的像素达到区域的 0.03% 且至少 12 个，视为画面变化。排除进度条、字幕、人物和上区，单独核主板停留。",
        "min_changed_pixels_in_window": min(amounts),
        "max_caption_mae": round(max(cap_errors), 3),
        "max_upper_mae": round(max(upper_errors, default=0), 3),
        "max_lower_mae_outside_window": round(max(lower_errors), 3),
        "bad_frames": bad,
        "scope": "逐帧缩小比对编码后 A 区、字幕轨和高亮。帧点来源见稿件核对记录。",
    }


def audit(root, profile):
    checked = load(root / "稿件核对.json")
    for name in ("horizontal", "vertical", "xiaohongshu"):
        v = root / profile / name
        r = inspect(
            v, checked["cues"], checked["illustration"], checked.get("focus_frame")
        )
        save(v / "主板实测.json", r)
        print(
            name,
            {
                k: v
                for k, v in r.items()
                if k
                not in (
                    "evidence",
                    "scope",
                    "movie",
                    "bad_frames",
                    "motion_frames",
                    "motion_method",
                )
            },
            r["bad_frames"][:4],
            flush=True,
        )
        require(not r["bad_frames"], f"{name} 主板或字幕错位，查主板实测.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--profile", choices=["preview", "master"], default="preview")
    args = parser.parse_args()
    audit(args.root, args.profile)
