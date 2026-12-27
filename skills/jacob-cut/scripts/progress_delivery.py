"""Match the actual lossless chapter overlay to the project's clock, person and lettering."""

import math
import hashlib
import json
from contextlib import ExitStack, contextmanager
from pathlib import Path
import subprocess
from fractions import Fraction

from check_plan import require


def frame_points(clock):
    """Select frames on both sides of each change and halfway through each chapter."""
    n = clock["frames"]
    fps = Fraction(str(clock["fps"]))
    changes = [
        math.ceil(float(c["start"]) * float(fps) - 1e-7) for c in clock["chapters"]
    ]
    points = {0, n - 1}
    for a, b in zip(changes, changes[1:] + [n]):
        points.update({a - 1, a, (a + b - 1) // 2})
    return sorted(p for p in points if 0 <= p < n)


def expected_bar(bar, clock, settings, semantic):
    from progress_bar import make_overlay, check_plan_visibility, PEOPLE, STYLES

    require(
        bar["chapters"] == clock["chapters"]
        and bar["frames"] == clock["frames"]
        and Fraction(str(bar["fps"])) == Fraction(str(clock["fps"])),
        "进度条与本期正文不一致",
    )

    opts = bar.get("render_options", {})
    require(
        set(opts) == {"style", "motion", "interactive", "large_labels"}
        and type(opts.get("interactive")) is bool
        and type(opts.get("large_labels")) is bool
        and type(bar.get("clear")) is bool,
        "缺进度轨渲染参数",
    )
    for name in ("motion", "interactive", "large_labels", "clear"):
        if name in settings:
            require(
                (bar if name == "clear" else opts)[name] == settings[name],
                "进度轨样式配置不符 " + name,
            )
    fps = Fraction(str(clock["fps"]))
    n = clock["frames"]
    duration = float(n / fps)
    require(bar["duration"] == duration, "进度轨时长不符")
    require(opts["style"] in (*STYLES, "auto", "line", "slim", "none"), "未知进度模板")
    wanted = settings.get("style", opts["style"])
    if wanted == "auto":
        require(
            bar["style"] in PEOPLE
            or (semantic is None and opts["style"] in ("line", "raccoon")),
            "个人模板不能降级为无人物导航",
        )
    else:
        require(bar["style"] == wanted, "进度条与本期选款不一致")
    if bar["style"] in ("slim", "none"):
        require(
            opts
            == dict(
                style=bar["style"], motion="none", interactive=False, large_labels=False
            )
            and bar["clear"],
            "简版或隐藏导航设置不符",
        )
    if semantic:
        require(
            semantic["progress_bar"] == bar["overlay"]
            and semantic["canvas"] == bar["canvas"]
            and semantic["frames"] == n
            and Fraction(semantic["fps"]) == fps,
            "进度轨与版式时钟或位置不一致",
        )
        check_plan_visibility(semantic, opts["style"], settings)
    expected = make_overlay(
        bar["overlay"],
        clock["chapters"],
        duration,
        bar["font"],
        seed=bar["binding"]["seed"],
        highlights=clock.get("highlights", []),
        clear=bar["clear"],
        **opts,
        semantic=semantic,
        fps=fps,
        frames=n,
    )
    require(
        expected.style == bar["style"] and expected.plan == bar["choreography"],
        "进度轨人物或动作与种子和章节不符",
    )
    return expected


def check_render(movie, bar, clock, digest, settings, *, semantic=None):
    """Hash the complete file and reconstruct key RGBA frames independently of the .mov."""
    from progress_bar import render_frame

    require(bar.get("render_sha256") == digest(movie), "进度轨文件与生成记录不符")
    expected = expected_bar(bar, clock, settings, semantic)
    n = clock["frames"]
    fps = Fraction(str(clock["fps"]))
    w, h = bar["overlay"]["w"], bar["overlay"]["h"]
    points = frame_points(clock)
    if semantic is not None:
        points = sorted(
            set(points)
            | {
                frame
                for row in semantic["scenes"] + semantic["backgrounds"]
                for frame in (
                    row["start_frame"],
                    row["end_frame"] - 1,
                    (row["start_frame"] + row["end_frame"] - 1) // 2,
                )
            }
        )
    expr = "+".join(f"eq(n\\,{k})" for k in points)
    proc = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-i",
            movie,
            "-map",
            "0:v:0",
            "-vf",
            "select=" + expr,
            "-fps_mode",
            "passthrough",
            "-pix_fmt",
            "rgba",
            "-f",
            "rawvideo",
            "-",
        ],
        capture_output=True,
        check=False,
    )
    require(
        proc.returncode == 0,
        "进度轨解码失败 " + proc.stderr.decode(errors="replace")[:200],
    )
    size = w * h * 4
    require(len(proc.stdout) == size * len(points), "进度轨解码检查点不全")
    for i, f in enumerate(points):
        require(
            proc.stdout[i * size : (i + 1) * size]
            == render_frame(expected, f, fps, n, semantic).tobytes(),
            f"进度轨人物、文字或亮起时点与实际帧不符 @{f}",
        )
    return points


def _sha(file):
    with Path(file).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _compare_area(decoded, expected, area, paper, label, frame, *, stride, limit):
    """Use template ink only. A large empty lane cannot hide a missing actor or word."""
    import numpy as np

    x0, y0, x1, y1 = area
    region = np.s_[y0:y1:stride, x0:x1:stride]
    rgba = expected[region]
    rgb = rgba[:, :, :3].astype("int16")
    actual = decoded[region].astype("int16")
    mask = rgba[:, :, 3] >= 235
    if paper is not None:
        mask &= np.max(np.abs(rgb - paper), axis=2) > 65
    require(np.any(mask), f"没有可核实的{label} @{frame}")
    err = np.abs(actual[mask] - rgb[mask])
    mean = float(err.mean())
    require(
        mean < limit and float((err.mean(axis=1) > 80).mean()) < 0.23,
        f"实际视频的{label}与原始模板不符 @{frame}，误差 {mean:.1f}",
    )
    # White glyphs on a white surface (or black on black) are effectively invisible.
    require(
        int(np.ptp(actual, axis=(0, 1)).max()) > 42,
        f"实际视频的{label}对比度过低 @{frame}",
    )
    return mean


def _check_visible(raw, expected, overlay, n, fps, count):
    import numpy as np
    from PIL import ImageColor
    from progress_bar import chapter_position

    h, w = expected.height, expected.width
    pixels = np.asarray(expected)
    decoded = np.frombuffer(raw, np.uint8).reshape(h, w, 3)
    stride = max(1, h // 105)
    if overlay.style == "slim":
        # Validate the label and the advancing solid portion independently.
        left = overlay.left
        text = _compare_area(
            decoded,
            pixels,
            (0, 0, left, h),
            None,
            "当前章名",
            n,
            stride=stride,
            limit=51,
        )
        bar = _compare_area(
            decoded, pixels, (left, 0, w, h), None, "当前章进度", n, stride=1, limit=61
        )
        return max(text, bar)
    t = float(count / fps) if n == count - 1 else float(n / fps)
    chapter, progress = chapter_position(overlay.starts, overlay.duration, t)
    if overlay.skin:
        paper = None if overlay.clear else ImageColor.getrgb(overlay.skin["paper"])
    else:
        paper = ImageColor.getrgb("#fff9ef")
    at = round(overlay.character_position(t, progress))
    l = max(0, at - h // 2)
    r = min(w, at + h // 2)
    bottom = overlay.rail_y - max(3, round(0.04 * h))
    # Exclude the card's border from the legacy line-art template.
    inset = 0 if overlay.skin else round(0.08 * h)
    actor = _compare_area(
        decoded,
        pixels,
        (max(l, inset), inset, min(w - inset, r), bottom),
        paper,
        "进度人物动作",
        n,
        stride=stride,
        limit=42,
    )
    score = actor
    for i in range(len(overlay.names)):
        x0 = round(overlay.pad + i * overlay.width_per_chapter)
        x1 = round(overlay.pad + (i + 1) * overlay.width_per_chapter)
        score = max(
            score,
            _compare_area(
                decoded,
                pixels,
                (x0, overlay.rail_y + round(h * 0.04), x1, h - inset),
                paper,
                "第 " + str(i + 1) + " 章高亮"
                if i == chapter
                else "第 " + str(i + 1) + " 章文字",
                n,
                stride=stride,
                limit=39 if i == chapter else 48,
            ),
        )
    return score


def _video_size(movie, canvas, count, fps, cover_frames, label):
    require(type(cover_frames) is int and cover_frames in (0, 1), f"{label}封面偏移应为 0 或 1")
    v = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height,nb_frames,avg_frame_rate,r_frame_rate:stream_side_data=rotation",
                "-of",
                "json",
                movie,
            ]
        )
    )["streams"][0]
    require(
        f"{v['width']}x{v['height']}" == canvas
        and v.get("nb_frames") == str(count + cover_frames)
        and Fraction(v["avg_frame_rate"]) == Fraction(v["r_frame_rate"]) == fps
        and not any(d.get("rotation") for d in v.get("side_data_list", [])),
        f"{label}章节验收的画布、帧数或帧率变化",
    )
    return v["width"], v["height"]


@contextmanager
def _decode_lane(movie, region, offset, label):
    """Stream in presentation order. Keep independent cover clocks for the two files."""
    import numpy as np

    x, y, w, h = region
    ff = [
        "ffmpeg",
        "-v",
        "error",
        "-nostdin",
        "-xerror",
        "-threads",
        "4",
        "-i",
        movie,
        "-map",
        "0:v:0",
        "-filter_threads",
        "2",
        "-vf",
        f"crop={w}:{h}:{x}:{y}:exact=1,format=rgb24",
        "-fps_mode",
        "passthrough",
        "-f",
        "rawvideo",
        "-",
    ]
    with subprocess.Popen(
        ff, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
    ) as proc:
        def take():
            raw = proc.stdout.read(w * h * 3)
            require(len(raw) == w * h * 3, f"{label}进度条解码缺帧")
            return np.frombuffer(raw, np.uint8).reshape(h, w, 3)

        try:
            for _ in range(offset):
                take()
            yield take
            require(not proc.stdout.read(1) and proc.wait() == 0, f"{label}进度条解码失败")
        finally:
            if proc.poll() is None:
                proc.terminate()
            proc.stdout.close()


def _check_hidden(actual, clean, n, offset):
    """Detect narrow horizontal rails and local glyphs without averaging them away."""
    import numpy as np

    delta = np.abs(actual.astype(np.int16) - clean).mean(axis=2)
    mean = float(delta.mean())
    # Allow normal re-encoding noise. Count locally concentrated contrast, even
    # if a one-pixel rail or one small actor occupies very little of the crop.
    changed = delta > 32
    blocks = np.add.reduceat(changed, np.arange(0, changed.shape[0], 16), axis=0)
    blocks = np.add.reduceat(blocks, np.arange(0, changed.shape[1], 16), axis=1)
    require(
        mean <= 6 and int(blocks.max()) < 48
        and int(changed.sum(axis=1).max()) < max(20, changed.shape[1] // 20),
        f"隐藏区有导航残留或底片不符 @{n}，成片帧 {n + offset}，平均误差 {mean:.2f}",
    )
    return mean


def check_movie(
    movie, overlay, bar, clock, *, cover_frames=0, semantic=None, settings=None,
    reference=None, reference_sha256=None, reference_cover_frames=0,
):
    """Compare visible frames to the overlay and hidden frames to a pinned clean render."""
    from progress_bar import render_frame

    if settings is None:
        settings = semantic.get("navigation", {}) if semantic else {}
    require(
        bar["style"] != "none" or settings.get("style") == "none",
        "整片隐藏需要明确设置",
    )
    if settings.get("style") == "auto":
        from progress_bar import PEOPLE

        require(bar["style"] in PEOPLE, "成片未使用选定的人物模板")
    require(_sha(bar["font"]) == bar["font_sha256"], "章节字体已变更")
    points = check_render(overlay, bar, clock, _sha, settings, semantic=semantic)
    shape = expected_bar(bar, clock, settings, semantic)
    fps = Fraction(str(clock["fps"]))
    count = clock["frames"]
    width, height = _video_size(movie, bar["canvas"], count, fps, cover_frames, "成片")
    x, y, w, h = [bar["overlay"][k] for k in ("x", "y", "w", "h")]
    require(min(x, y) >= 0 and min(w, h) > 0 and x + w <= width and y + h <= height,
            "章节区域越界")
    hidden_planned = bar["style"] == "none" or (
        semantic is not None and any(not s["show_nav"] for s in semantic["scenes"])
    )
    region = (x, y, w, h)
    if semantic:
        guard = semantic["safe_area"]
        gx, gy, gw, gh = (guard[k] for k in ("x", "y", "w", "h"))
        require(0 <= gx <= x and 0 <= gy <= y and x + w <= gx + gw <= width
                and y + h <= gy + gh <= height, "章节区域越出安全区")
        if hidden_planned:
            # The off/slim lane is shorter and narrower than the portrait lane.
            # Include both slots, up to the top 14% of the canvas's short edge.
            region = (gx, gy, gw, min(gh, max(y + h - gy, math.ceil(min(width, height) * 0.14))))

    if hidden_planned:
        require(reference and reference_sha256, "导航隐藏待核，缺已核对的无轨底片或摘要")
        reference = Path(reference)
        require(reference.is_file() and not reference.is_symlink()
                and not reference.samefile(movie), "导航隐藏待核，需要独立无轨底片")
        require(_sha(reference) == reference_sha256, "导航隐藏待核，无轨底片摘要不符")
        _video_size(reference, bar["canvas"], count, fps, reference_cover_frames, "无轨底片")

    visible = hidden = 0
    worst = worst_hidden = 0.0
    dx, dy = x - region[0], y - region[1]
    with ExitStack() as decoders:
        take = decoders.enter_context(_decode_lane(movie, region, cover_frames, "成片"))
        take_clean = None
        if hidden_planned:
            take_clean = decoders.enter_context(
                _decode_lane(reference, region, reference_cover_frames, "无轨底片")
            )
        for n in range(count):
            frame = take()
            clean = take_clean() if take_clean else None
            ref = render_frame(shape, n, fps, count, semantic)
            if ref.getbbox() is None:
                require(clean is not None, f"导航隐藏待核，缺无轨底片 @{n}")
                worst_hidden = max(worst_hidden, _check_hidden(frame, clean, n, cover_frames))
                hidden += 1
            else:
                raw = frame[dy:dy + h, dx:dx + w].tobytes()
                worst = max(worst, _check_visible(raw, ref, shape, n, fps, count))
                visible += 1
    if hidden_planned:
        require(_sha(reference) == reference_sha256, "导航隐藏待核，核验期间无轨底片已变化")
    require(visible > 0 or bar["style"] == "none", "不允许进度条全程隐藏")
    return dict(
        passed=True,
        style=bar["style"],
        checked_frames=count,
        visible_frames=visible,
        hidden_frames=hidden,
        reference_checked_frames=hidden,
        reference_sha256=reference_sha256 if hidden_planned else None,
        peak_hidden_mae=round(worst_hidden, 3) if hidden_planned else None,
        cover_frames=cover_frames,
        reference_samples=points,
        peak_ink_error=round(worst, 3),
    )
