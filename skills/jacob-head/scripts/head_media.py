"""Check a zoom window without editing the master or deciding whether to use it."""

import hashlib
import json
import subprocess
from fractions import Fraction
from pathlib import Path


def need(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def probe(path, *args):
    return json.loads(
        subprocess.check_output(
            ["ffprobe", "-v", "error", *args, "-of", "json", path],
            stderr=subprocess.PIPE,
        )
    )


def check_master(path, req, *, output=False):
    data = probe(path, "-show_streams", "-show_chapters")
    meta = data["streams"]
    kinds = [s["codec_type"] for s in meta]
    need(
        kinds.count("video") == 1 and kinds.count("audio") == 1,
        "需要已选轨的同步母版，一条视频和一条音频",
    )
    if output:
        need(len(meta) == 2 and not data.get("chapters"), "片头带入额外轨道或章节")
    video = next(s for s in meta if s["codec_type"] == "video")
    audio = next(s for s in meta if s["codec_type"] == "audio")
    fps = Fraction(req["fps"])
    frames = req["frames"] if output else req["body_frames"]
    need(
        Fraction(video["avg_frame_rate"]) == Fraction(video["r_frame_rate"]) == fps
        and int(video["nb_frames"]) == frames,
        "正文帧数或帧率与实片不符，先核定剪时间轴",
    )
    need(
        Fraction(video["start_time"]) == 0
        and abs(Fraction(audio["start_time"]) * fps) <= 1,
        "音视频没有共同零点",
    )
    for stream in (video, audio):
        end = Fraction(stream["start_time"]) + Fraction(stream["duration"])
        need(abs(end * fps - frames) <= Fraction(1001, 1000), "音视频结束偏差超过一帧")
    tick = Fraction(video["time_base"])
    # Probe only the opening on a long input. Sort by presentation time, not codec order.
    extra = (
        [] if output else ["-read_intervals", f"%+{float(req['frames'] / fps) + 2:.6f}"]
    )
    pts = sorted(
        int(p["pts"])
        for p in probe(
            path,
            *extra,
            "-select_streams",
            "v:0",
            "-show_packets",
            "-show_entries",
            "packet=pts",
        )["packets"]
    )
    need(
        len(pts) >= req["frames"] and (not output or len(pts) == frames),
        "片头少帧或多帧",
    )
    for i, t in enumerate(pts[: req["frames"]]):
        need(
            abs(t * tick - i / fps) <= tick / 2,
            f"第 {i} 帧时点变化，检查可变帧率与起点",
        )
    return video, audio


def packets(path, stream, seconds):
    raw = probe(
        path,
        "-read_intervals",
        f"%+{float(seconds) + 2:.6f}",
        "-select_streams",
        "a:0",
        "-show_packets",
        "-show_data_hash",
        "sha256",
        "-show_entries",
        "packet=pts,dts,duration,data_hash",
    )["packets"]
    unit = Fraction(stream["time_base"])
    return [
        (
            int(p["pts"]) * unit,
            int(p["dts"]) * unit,
            int(p["duration"]) * unit,
            p["data_hash"],
        )
        for p in raw
    ]


def confirm_audio(source, a, movie, b, seconds, fps):
    need(
        all(a.get(k) == b.get(k) for k in ("codec_name", "sample_rate", "channels")),
        "片头音轨格式改变",
    )
    before, after = packets(source, a, seconds), packets(movie, b, seconds)
    need(0 < len(after) <= len(before), "片头声音为空或多出音频包")
    for n, actual in enumerate(after):
        expected = before[n]
        need(
            expected[:2] == actual[:2] and expected[-1] == actual[-1],
            f"第 {n} 个音频包或时点变化，恢复原声直拷",
        )
        need(
            actual[2] == expected[2]
            or n == len(after) - 1
            and 0 < actual[2] <= expected[2],
            f"第 {n} 个音频包时长变化",
        )
    end = after[-1][0] + after[-1][2]
    need(abs((end - seconds) * fps) <= Fraction(1001, 1000), "片头音轨结尾超出一帧")
    return len(after)


def validate_clip(source, movie, req):
    fps = Fraction(req["fps"])
    original, a = check_master(source, req)
    rendered, b = check_master(movie, req, output=True)
    need(
        rendered["codec_name"] == "h264"
        and not rendered.get("disposition", {}).get("attached_pic"),
        "片头需可解码的 H.264 视频",
    )
    need(
        all(original[k] == rendered[k] for k in ("width", "height")), "片头改变了分辨率"
    )
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-xerror",
            "-i",
            movie,
            "-map",
            "0:v:0",
            "-map",
            "0:a:0",
            "-f",
            "null",
            "-",
        ],
        check=True,
    )
    return confirm_audio(source, a, movie, b, req["frames"] / fps, fps)


def verify_picture(source, movie, preset, fps, points):
    """Re-evaluate the trajectory on sampled RGB frames, independent of the MP4 sidecar."""
    from contextlib import contextmanager
    from PIL import Image, ImageChops, ImageStat
    from opening_zoom import Camera

    info = probe(
        movie, "-select_streams", "v:0", "-show_entries", "stream=width,height"
    )["streams"][0]
    w, h = info["width"], info["height"]
    camera = Camera(json.loads(preset.read_text()))
    expr = "+".join(f"eq(n\\,{i})" for i in points)

    @contextmanager
    def frames(path):
        cmd = [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-xerror",
            "-i",
            path,
            "-map",
            "0:v:0",
            "-an",
            "-vf",
            "select=" + expr,
            "-frames:v",
            str(len(points)),
            "-fps_mode",
            "passthrough",
            "-pix_fmt",
            "rgb24",
            "-f",
            "rawvideo",
            "-",
        ]
        with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:

            def get():
                data = proc.stdout.read(w * h * 3)
                need(len(data) == w * h * 3, "缺片头画面抽查帧")
                return Image.frombytes("RGB", (w, h), data)

            try:
                yield get
                need(proc.wait() == 0, "片头抽帧失败")
            finally:
                if proc.poll() is None:
                    proc.kill()

    errors = []
    with frames(source) as src, frames(movie) as out:
        for i in points:
            s, cx, cy = camera.at(float(i / fps))
            matrix = (1 / s, 0, (cx - 0.5 / s) * w, 0, 1 / s, (cy - 0.5 / s) * h)
            expected = src().transform(
                (w, h),
                Image.Transform.AFFINE,
                matrix,
                resample=Image.Resampling.BICUBIC,
            )
            actual = out()
            error = (
                sum(ImageStat.Stat(ImageChops.difference(expected, actual)).mean) / 3
            )
            need(error <= 8, f"第 {i} 帧变焦轨迹或源画面不符，RGB 平均误差 {error:.2f}")
            errors.append(round(error * 1000))
    return errors
