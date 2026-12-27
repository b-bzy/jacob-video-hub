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


def audit(req, root, path, plan):
    mapping = plan["mapping"]
    style = req["style"]
    source = root / req["config"]["video"] if "video" in req["config"] else None
    visual = visuals(path, source, style, plan["frames"])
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
