"""Check frame presentation, beat boundaries and sync separately from human taste."""

import subprocess

from trial_io import need


def decode(path, options, flags):
    return subprocess.check_output(
        ["ffmpeg", "-v", "error", *options, "-i", path, *flags, "-"],
        stderr=subprocess.PIPE,
    )


def pcm(path, start, frames):
    import numpy as np

    buf = decode(
        path,
        ["-ss", str(start)],
        [
            "-map",
            "0:a:0",
            "-t",
            str(frames / 30),
            "-ar",
            "48000",
            "-ac",
            "1",
            "-f",
            "f32le",
        ],
    )
    return np.frombuffer(buf, dtype="<f4").astype(float)


def sync(source, output):
    import numpy as np

    need(len(source) == len(output) and len(source) > 0, "原声或试听采样不足")
    scale = float(np.linalg.norm(source) * np.linalg.norm(output))
    if np.linalg.norm(source) / np.sqrt(len(source)) < 0.0005:
        return {"status": "quiet-review"}
    need(scale > 0, "试听未保留原声")
    n = len(source)
    corr = np.fft.irfft(
        np.fft.rfft(output, 2 * n) * np.conj(np.fft.rfft(source, 2 * n)), 2 * n
    )
    k = int(np.argmax(corr))
    lag = k if k < n else k - 2 * n
    score = float(corr[k] / scale)
    # A pure tone can have many equal maxima. Accept zero only if it is itself a strong peak.
    need(
        abs(lag) <= 48 or (score > 0.9 and corr[0] / scale >= score - 0.001),
        "人声偏移超过 1 ms，请复核开口与接缝",
    )
    need(score >= 0.55, "原声相关性不足，检查声效遮蔽、重播或错轨")
    return {"status": "measured", "lag_samples": lag, "correlation": round(score, 6)}


def grey(path, filters, count, w, h):
    import numpy as np

    raw = decode(
        path,
        [],
        [
            "-an",
            "-vf",
            filters + f",scale={w}:{h}",
            "-frames:v",
            str(count),
            "-pix_fmt",
            "gray",
            "-f",
            "rawvideo",
        ],
    )
    need(len(raw) == w * h * count, "画面不足，无法核对接回")
    return np.frombuffer(raw, np.uint8).reshape(count, h, w).astype(float)


def visuals(path, source, style, count):
    import numpy as np

    if style not in ("07", "vlog-curtain"):
        return {"framing": "review-required"}
    w, h = (54, 96) if style == "07" else (96, 54)
    out = grey(path, "null", count, w, h)
    need(out[36:57].mean() < 3, "黑场或开幕起点变化")
    bars = []
    for n, fraction in [(65, 1 / 3), (81, 2 / 3), (97, 1)]:
        margin = round(h * (1 - fraction) / 2)
        if margin > 1:
            need(
                max(out[n, : margin - 1].mean(), out[n, -margin + 1 :].mean()) < 4,
                f"第 {n} 帧遮幅过早打开",
            )
        bars.append(
            {
                "frame": n,
                "intended_fraction": round(fraction, 4),
                "center_luma": round(float(out[n, margin : h - margin].mean()), 2),
            }
        )
    result = {"black": [36, 56], "curtain": bars, "framing": "review-required"}
    if style == "07":
        src = grey(
            source,
            "fps=30,scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,trim=start_frame=139",
            count - 209,
            w,
            h,
        )
        err = np.abs(out[209:] - src).mean(axis=(1, 2))
        need(np.max(err) < 8, "接回段存在错画面，核对第 209 帧与原片第 139 帧")
        result["clean_tail"] = {
            "start": 209,
            "source_start": 139,
            "frames": len(err),
            "max_luma_error": round(float(np.max(err)), 4),
        }
    return result


def verify_hero(path, original, style):
    """Trace all unmasked artwork frames, including short edits between keyframes."""
    import numpy as np
    from PIL import Image, ImageOps

    # Both engines show one unchanged cover at 0..3 and 97..194. Exclude the
    # moving shutters, nine-shot montage and intentional film burn from this check.
    points = [*range(4), *range(97, 195)]
    portrait = style == "07"
    w, h = (360, 640) if portrait else (640, 360)
    canvas = (1080, 1920) if portrait else (1280, 720)
    scale = f"scale={w}:{h}:flags=area"
    size = w * h * 3 // 2
    with Image.open(original) as img:
        rgb = ImageOps.exif_transpose(img).convert("RGB")
        artwork = rgb.resize(canvas, Image.Resampling.BICUBIC if portrait else Image.Resampling.LANCZOS)
    # Match the actual 4:2:0 colorspace before downsampling. The comparison is
    # against the bound image, never the potentially modified movie's first frame.
    ref = subprocess.run(
        ["ffmpeg", "-v", "error", "-nostdin", "-f", "rawvideo", "-pix_fmt", "rgb24",
         "-s", f"{canvas[0]}x{canvas[1]}", "-i", "-", "-vf", "format=yuv420p," + scale,
         "-frames:v", "1", "-pix_fmt", "yuv420p", "-f", "rawvideo", "-"],
        input=artwork.tobytes(), capture_output=True, check=True,
    ).stdout
    need(len(ref) == size, "主图参考像素不足")
    expected = np.frombuffer(ref, np.uint8).astype(np.int16)
    cmd = [
        "ffmpeg", "-v", "error", "-nostdin", "-xerror", "-i", path, "-an",
        "-vf", "select='between(n,0,3)+between(n,97,194)'," + scale,
        "-fps_mode", "passthrough", "-frames:v", str(len(points)),
        "-pix_fmt", "yuv420p", "-f", "rawvideo", "-",
    ]
    # A small missing word can leave whole-frame error below one. Check
    # non-overlapping local blocks on each plane as well as the overall image.
    def check_plane(plane, width, threshold, frame):
        blocks = plane.reshape(-1, 4, width // 4, 4)
        peak = blocks.sum(axis=(1, 3), dtype=np.int32).max()
        need(plane.mean() < 10 and peak < threshold * 16,
             f"第 {frame} 帧主图局部或边界变化，请复核裁切、题字和来源")

    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        for frame in points:
            data = proc.stdout.read(size)
            need(len(data) == size, f"缺少第 {frame} 帧主图")
            delta = np.abs(np.frombuffer(data, np.uint8) - expected)
            check_plane(delta[:w*h], w, 22, frame)
            check_plane(delta[w*h:w*h*5//4], w//2, 26, frame)
            check_plane(delta[w*h*5//4:], w//2, 26, frame)
        need(proc.wait() == 0, "主图视频无法完整解码")
    return points


def audit(req, root, path, plan):
    mapping = plan["mapping"]
    style = req["style"]
    source = root / req["config"]["video"] if "video" in req["config"] else None
    visual = visuals(path, source, style, plan["frames"])
    if req["config"].get("cover_has_title"):
        from hero_candidates import check_artwork
        name = check_artwork(root, req["config"], style)
        visual["hero_frames"] = verify_hero(path, root / name, style)
    if not mapping["voice"]:
        return visual, []
    delay = mapping["voice_delay_frames"]
    count = plan["frames"] - delay
    voice = pcm(source, mapping["source_start_seconds"], count)
    out = pcm(path, 0, plan["frames"])[delay * 1600 :]
    checks = []
    points = (
        [0, 50, 125, 139, 200, 295]
        if style == "07"
        else [0, count // 3, 2 * count // 3, count - 1]
    )
    for a, b in zip(points, points[1:]):
        samples = slice(a * 1600, b * 1600)
        checks.append(
            {"start": delay + a, "end": delay + b, **sync(voice[samples], out[samples])}
        )
    return visual, checks
