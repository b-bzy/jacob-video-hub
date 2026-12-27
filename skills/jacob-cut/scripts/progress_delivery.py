"""Match the actual lossless chapter overlay to the project's clock, person and lettering."""

import math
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


def check_render(movie, bar, clock, digest, settings, *, semantic=None):
    """Hash the complete file and reconstruct key RGBA frames independently of the .mov."""
    require(bar.get("render_sha256") == digest(movie), "进度轨文件与生成记录不符")
    from progress_bar import ChapterOverlay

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
    w, h = (bar["overlay"][k] for k in ("w", "h"))
    if semantic is not None:
        from progress_bar import SlimOverlay

        require(
            opts
            == {
                "style": "slim",
                "motion": "none",
                "interactive": False,
                "large_labels": False,
            }
            and bar["clear"],
            "语义导航设置不符",
        )
        expected = SlimOverlay(semantic, clock["chapters"], bar["font"])
    else:
        expected = ChapterOverlay(
            w,
            h,
            clock["chapters"],
            duration,
            bar["font"],
            seed=bar["binding"]["seed"],
            highlights=clock.get("highlights", []),
            clear=bar["clear"],
            **opts,
        )
    require(
        expected.style == bar["style"] and expected.plan == bar["choreography"],
        "进度轨人物或动作与种子和章节不符",
    )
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
        t = duration if f == n - 1 else float(f / fps)
        require(
            proc.stdout[i * size : (i + 1) * size]
            == (
                expected.at_frame(f) if semantic is not None else expected.frame(t)
            ).tobytes(),
            f"进度轨人物、文字或亮起时点与实际帧不符 @{f}",
        )
    return points
