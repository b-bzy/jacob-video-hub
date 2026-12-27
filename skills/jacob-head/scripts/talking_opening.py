"""Render one or six vertical talking-head openings. Only local assets are used."""

import argparse
import json
import math
import subprocess
import tempfile
import wave
from functools import lru_cache
from pathlib import Path

import cv2 as cv
import numpy as np
from PIL import (
    Image as I,
)
from PIL import (
    ImageDraw as D,
)
from PIL import (
    ImageEnhance,
    ImageFilter,
    ImageFont,
    ImageOps,
)

W, H = 720, 1280
FPS = 30
SR = 48000
white = "#fffdf7"
yellow = "#ffcc22"
red = "#ff3227"
black = "#08090d"
DEFAULT_FONT = Path("/System/Library/Fonts/Hiragino Sans GB.ttc")
TEXT_FONT = DEFAULT_FONT
STYLES = {
    "01-slow-push": {"name": "缓慢放大", "lines": 3, "fx": [[0.2, "air"]]},
    "02-beat-morph": {
        "name": "节奏变形",
        "lines": 3,
        "fx": [[0.16, "thump"], [0.87, "air"], [1.41, "click"], [2.61, "thump"]],
    },
    "03-iris": {
        "name": "蒙版缩圈",
        "lines": 2,
        "fx": [[0.2, "air"], [0.7, "click"], [1.3, "thump"]],
    },
    "04-back-title": {
        "name": "背后大标题",
        "lines": 3,
        "fx": [[0, "air"], [0.66, "click"], [1.12, "thump"]],
    },
    "05-text-first": {
        "name": "文字先行",
        "lines": 4,
        "fx": [
            [0, "tick"],
            [0.72, "tick"],
            [1.45, "tick"],
            [1.89, "air"],
            [2.27, "tick"],
        ],
    },
    "06-flash": {
        "name": "闪现提示音",
        "lines": 4,
        "fx": [[0, "ding"], [1.28, "thump"]],
    },
}


def clamp(x):
    return max(0, min(1, x))


def ease(x):
    x = clamp(x)
    return x * x * (3 - 2 * x)


def pop(x):
    x = clamp(x) - 1
    return 1 + 2.45 * x**3 + 1.45 * x**2


def size(a):
    return max(1, round(a))


def resize(im, w, h=None):
    return im.resize(
        (size(w), size(h if h else w * im.height / im.width)), I.Resampling.BICUBIC
    )


def flat(color=black, wh=(W, H)):
    return I.new("RGB", wh, color)


def put(im, layer, x, y, scale=1, angle=0, alpha=1):
    if scale < 0.02 or alpha <= 0:
        return
    if scale != 1:
        layer = resize(layer, layer.width * scale)
    if angle:
        layer = layer.rotate(angle, resample=I.Resampling.BICUBIC, expand=True)
    if alpha < 1:
        layer = layer.convert("RGBA").copy()
        layer.putalpha(layer.getchannel("A").point(lambda v: round(v * alpha)))
    im.paste(
        layer,
        (round(x - layer.width * 0.5), round(y - layer.height * 0.5)),
        layer if layer.mode == "RGBA" else None,
    )


@lru_cache(120)
def font(sz, latin):
    if TEXT_FONT == DEFAULT_FONT:
        return ImageFont.truetype(
            "/System/Library/Fonts/"
            + ("Avenir Next" if latin else "Hiragino Sans GB")
            + ".ttc",
            sz,
            index=8 if latin else 2,
        )
    return ImageFont.truetype(str(TEXT_FONT), sz)


@lru_cache(220)
def label(s, sz, fg=white, stroke=3, edge=black, shadow=5, bold=None):
    latin = s.isascii()
    f = font(sz, latin)
    b = round(sz * (0.009 if latin else 0.021)) if bold is None else bold
    a0, b0, a1, b1 = f.getbbox(s, stroke_width=b)
    pad = stroke + abs(shadow) + 5
    im = I.new("RGBA", (a1 - a0 + pad * 2, b1 - b0 + pad * 2))
    draw = D.Draw(im)
    x, y = pad - a0, pad - b0
    if shadow:
        draw.text(
            (x + shadow * 0.46, y + shadow),
            s,
            font=f,
            fill=edge,
            stroke_width=b + stroke + 1,
            stroke_fill=edge,
        )
    draw.text((x, y), s, font=f, fill=fg, stroke_width=b + stroke, stroke_fill=edge)
    if b:
        draw.text((x, y), s, font=f, fill=fg, stroke_width=b, stroke_fill=fg)
    return im


def txt(im, s, x, y, sz, color=white, sc=1, rot=0, maxw=690, **kw):
    a = label(s, sz, color, **kw)
    put(im, a, x, y, min(sc, maxw / a.width), rot)


def rr(im, rect, r, fill, edge=None, width=1):
    D.Draw(im).rounded_rectangle(rect, r, fill=fill, outline=edge, width=width)


def rounded(im, r, edge=None, th=3):
    im = im.convert("RGBA")
    m = I.new("L", im.size)
    rect = (0, 0, im.width - 1, im.height - 1)
    rr(m, rect, r, 255)
    im.putalpha(m)
    if edge:
        rr(im, rect, r, None, edge, th)
    return im


def dim(im, v):
    return ImageEnhance.Brightness(im).enhance(v)


def check_crop(box, w, h):
    if (
        not isinstance(box, (list, tuple))
        or len(box) != 4
        or any(type(i) is not int for i in box)
    ):
        raise ValueError("取景框需要四个整数 x,y,w,h")
    x, y, cw, ch = box
    if min(x, y) < 0 or min(cw, ch) < 16 or x + cw > w or y + ch > h:
        raise ValueError(f"取景框 {box} 超出画面 {w}×{h} 或小于 16 像素")
    return x, y, x + cw, y + ch


def still_mask(path):
    """Explicit fixed cutouts, e.g. motionless synthetic silhouettes in fixtures."""
    with I.open(path) as mask:
        if mask.mode != "L" or mask.width != mask.height or mask.getextrema() != (0, 255):
            raise ValueError("固定蒙版须为同时包含黑白像素的正方形灰度图")
        return mask.copy()


def decode(args, cfg, count, mask_needed):
    # Decode by timestamp. Never sample variable-rate clips by frame index.
    cap = cv.VideoCapture(str(args.input))
    width, height = (
        int(cap.get(k)) for k in (cv.CAP_PROP_FRAME_WIDTH, cv.CAP_PROP_FRAME_HEIGHT)
    )
    cap.release()
    if not width or not height:
        raise ValueError("读不到输入视频")
    side = min(width, height)
    box = check_crop(
        args.crop
        or cfg.get("crop", [(width - side) // 2, (height - side) // 2, side, side]),
        width,
        height,
    )
    bg_box = check_crop(cfg.get("background", [0, 0, width, height]), width, height)
    skip = cfg.get("skip_cover_frames", 0)
    if type(skip) is not int or not 0 <= skip < count:
        raise ValueError("skip_cover_frames 应为小于总帧数的非负整数")
    frames = []
    last = None
    alpha = None
    supplied = still_mask(args.mask) if getattr(args, "mask", None) else None
    if mask_needed and supplied is None:
        if not args.model.is_file():
            raise ValueError(
                "此样式需要本地 U²-Net 模型，请指定 --model，或改用 02、03、05"
            )
        net = cv.dnn.readNetFromONNX(str(args.model))
        output = net.getUnconnectedOutLayersNames()[0]
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-ss",
        str(args.start),
        "-i",
        str(args.input),
        "-map",
        "0:v:0",
        "-an",
        "-vf",
        "fps=30",
        "-frames:v",
        str(count),
        "-pix_fmt",
        "rgb24",
        "-f",
        "rawvideo",
        "-",
    ]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        try:
            for i in range(count):
                raw = proc.stdout.read(width * height * 3)
                if len(raw) != width * height * 3:
                    raise ValueError(
                        f"素材从指定起点只解出 {i} 帧，需 {count} 帧，请调整起点或时长"
                    )
                if i < skip:
                    continue
                src = I.frombytes("RGB", (width, height), raw)
                if i == max(skip, 4):
                    back = dim(
                        ImageOps.fit(src.crop(bg_box), (W, H)).filter(
                            ImageFilter.GaussianBlur(21)
                        ),
                        0.29,
                    )
                face = ImageOps.fit(
                    src.crop(box), (min(720, box[2] - box[0], box[3] - box[1]),) * 2
                )
                if mask_needed and supplied is not None:
                    alpha = supplied.resize(face.size, I.Resampling.LANCZOS)
                elif mask_needed:
                    thumb = np.asarray(resize(face, 320))
                    if last is None or cv.absdiff(thumb, last).mean() > 1.8:
                        x = (
                            thumb.astype("float32") / 255
                            - np.float32([0.485, 0.456, 0.406])
                        ) / np.float32([0.229, 0.224, 0.225])
                        net.setInput(x.transpose(2, 0, 1)[None])
                        y = net.forward(output)[0, 0]
                        m = (y - y.min()) / (y.max() - y.min() + 1e-6)
                        alpha = make_mask(m, face.width, cfg.get("weekly_matte", False))
                        last = thumb
                frames.append((face, alpha))
        finally:
            proc.stdout.close()
        if proc.wait():
            raise ValueError("ffmpeg 解码失败")
    return [frames[0]] * skip + frames, back


def make_mask(m, side, weekly):
    m = cv.resize(m, (side, side))
    m = np.clip((m - 0.36) * 2.85, 0, 1)
    if weekly:
        if side != 248:
            raise ValueError(
                "weekly_matte 仅用于旧版 248 像素小窗，换素材时请移除该字段"
            )
        # Correct the example's black coat and the clipped hairline only.
        yy, xx = np.ogrid[:248, :248]
        ys = [135, 144, 155, 165, 182, 190, 208, 226, 248]
        left = np.interp(yy, ys, [82, 70, 61, 57, 56, 35, 15, 3, -1])
        right = np.interp(yy, [135, 145, 157, 166, 248], [221, 236, 244, 248, 248])
        a = np.clip((yy - 135) / 13, 0, 1)
        m = m * (1 - a) + np.clip(np.minimum(xx - left, right - xx), 0, 1) * a
        c = np.flatnonzero(m[2] > 0.5)
        mid = (c[0] + c[-1]) / 2 if len(c) else 140
        m = np.minimum(m, np.clip(yy - ((xx - mid) / 68) ** 2 * 22 + 0.8, 0, 1))
    return I.fromarray(cv.GaussianBlur((m * 255).astype("uint8"), (3, 3), 0.5))


def actor(im, face, mask, w, bottom, offset):
    layer = face.convert("RGBA")
    layer.putalpha(mask)
    put(im, resize(layer, w), 360 - w * offset, bottom - w / 2)


def gradient(im, y, height, alpha):
    shade = I.new("RGBA", (im.width, height), "#090a0e")
    shade.putalpha(
        I.fromarray(
            np.broadcast_to(
                np.clip(alpha, 0, 255).astype("uint8")[:, None], (height, im.width)
            ).copy()
        )
    )
    im.paste(shade, (0, y), shade)


def scene(back, face, mask, offset, ratio):
    im = back.copy()
    actor(im, face, mask, 827 * ratio, 1040 + 405 * (ratio - 1), offset)
    gradient(im, 780, 500, (np.arange(500) - 55) * 1.45)
    return im


@lru_cache(1)
def texture():
    noise = np.random.default_rng(83).normal(0, 4, (H, W, 1))
    return I.fromarray(
        np.clip(20 + noise + np.array([0, 1, 4]), 0, 255).astype("uint8")
    )


def fit_line(s, sz, col, max_width, *args):
    a = label(s, sz, col, *args)
    return resize(a, max_width) if a.width > max_width else a


def arc(im, s, cx, cy, r, sz):
    for i, char in enumerate(s):
        theta = (i / (len(s) - 1) - 0.5) * 1.63
        txt(
            im,
            char,
            cx + r * math.sin(theta),
            cy - r * math.cos(theta),
            sz,
            rot=-math.degrees(theta),
            stroke=4,
            shadow=5,
        )


def slow_push(n, face, mask, back, lines, title, offset):
    im = scene(back, face, mask, offset, 1 + 0.17 * ease(n / 99))
    for line, (s, begin, y, col) in enumerate(
        [
            (lines[0], 0, 893, white),
            (lines[1], 21, 1006, white),
            (lines[2], 41, 1122, yellow),
        ]
    ):
        sz = 77 if line < 2 else 69
        line_image = fit_line(s, sz, col, 618, 2, black, 3, 0)
        k = clamp((n - begin) / (19 if line < 2 else 46))
        if k:
            reveal = line_image.copy()
            mask = (
                np.asarray(line_image.getchannel("A"))
                * np.clip(
                    (k * (line_image.width + 52) - np.arange(line_image.width)) / 52,
                    0,
                    1,
                )[None, :]
            )
            reveal.putalpha(I.fromarray(mask.astype(np.uint8)))
            put(im, reveal, 51 + line_image.width / 2, y)
    return im


def beat_morph(n, face, mask, back, lines, title, offset):
    f = ImageEnhance.Sharpness(face).enhance(1.35)
    im = back.copy()
    v = ease((n - 4) / 20)
    u = ease((n - 25) / 16)
    w = round(392 + 122 * v + 74 * u)
    h = round(392 + 145 * v + 337 * u)
    scale = (
        1
        + 0.065 * math.sin(math.pi * clamp((n - 41) / 9))
        + 0.04 * math.sin(math.pi * clamp((n - 65) / 9))
    )
    r = round(196 - 133 * v + 4 * u)
    # Move continuously from a circular to a tall rounded frame.
    card = flat("#10131b", (w, h))
    put(card, resize(f, w), w / 2, w / 2)
    if h > w + 3:
        shade = I.new("RGBA", (w, 300), "#090a0e")
        shade.putalpha(
            I.fromarray(
                np.broadcast_to(
                    np.clip(
                        (np.arange(300) - (300 - (h - w) - 100)) * 2.6, 0, 255
                    ).astype("uint8")[:, None],
                    (300, w),
                ).copy()
            )
        )
        card.paste(shade, (0, h - 300), shade)
    put(im, rounded(card, r, white, 3), 360, 612, scale)
    if n < 31:
        for k, s in enumerate(title):
            txt(
                im,
                s,
                156 + k % 2 * 408,
                278 + k // 2 * 667,
                131,
                yellow,
                pop((n - k * 2 + 2) / 7) * (1 - ease((n - 23) / 8)),
                stroke=5,
            )
    else:
        txt(
            im,
            lines[0] if n < 56 else (lines[1] if n < 79 else lines[2]),
            360,
            891,
            87,
            yellow if n >= 79 else white,
            pop((n - (30 if n < 56 else 55 if n < 79 else 78)) / 7),
            stroke=4,
            maxw=546,
        )
    return im


def iris(n, face, mask, back, lines, title, offset):
    f = ImageEnhance.Sharpness(face).enhance(1.35)
    v = ease((n - 5) / 16)
    im = texture().copy()

    rad = round(246 + 526 * (1 - v))
    # Circular iris around the moving speaker
    c = I.new("L", (720, 1280), 0)
    D.Draw(c).ellipse((360 - rad, 600 - rad, 360 + rad, 600 + rad), fill=255)
    if n < 21:
        side = round(780 - 288 * v)
        f1 = back.copy()
        put(f1, resize(f, side), 360, 600 - 42 * (1 - v))
        im.paste(f1, (0, 0), c)
    else:
        put(im, rounded(resize(f, 492), 246), 360, 600)
    if v > 0.4:
        for a in range(0, 360, 12):
            D.Draw(im).arc(
                (354 - rad, 594 - rad, 366 + rad, 606 + rad),
                a,
                a + 6,
                fill="#ff9fae",
                width=8,
            )
    if v > 0.78:
        arc(im, title, 360, 600, 322, 97)
    if n >= 39:
        txt(im, lines[0], 360, 979, 94, yellow, pop((n - 38) / 8), stroke=4)
        txt(im, lines[1], 360, 1099, 79, white, pop((n - 67) / 7))
    return im


def back_title(n, face, mask, back, lines, title, offset):
    im = back.copy()
    q = pop(n / 10)
    u = ease((n - 50) / 19)
    txt(im, title, 360, round(-150 + 388 * q), 197, "#fff27b", stroke=3, shadow=9)
    actor(im, face, mask, 709 + 72 * u, 1000 + 54 * u, offset)
    gradient(im, 840, 440, (np.arange(440) - 4) * 1.7)
    if n >= 19:
        txt(
            im,
            "!!",
            84,
            494,
            158,
            red,
            pop((n - 19) / 6),
            rot=20,
            edge="#590000",
            stroke=3,
        )
    s = lines[0] if n < 32 else (lines[1] if n < 78 else lines[2])
    txt(im, s, 360, 990, 80, yellow if n >= 78 else white, stroke=5, shadow=6)
    return im


def text_first(n, face, mask, back, lines, title, offset):
    f = ImageEnhance.Sharpness(face).enhance(1.35)
    im = texture().copy()
    rows = zip(
        lines, [white, red, white, "#ff4b3a"], [0, 21, 43, 68], [102, 122, 121, 114]
    )
    dy = sum(148 * ease((n - k) / 6) for k in [21, 43, 68])
    for k, (s, col, b, sz) in enumerate(rows):
        if n < b:
            continue
        lay = fit_line(s, sz, col, 578, 0, black, 0, 2)
        p = pop((n - b + 1) / 6)
        put(im, lay, 60 + lay.width / 2 - (1 - p) * 170, 607 + 152 * k - dy, 1)
    if n >= 66:
        p = pop((n - 66) / 11)
        put(im, rounded(resize(f, 360), 180, white, 6), 366, 1010 + 270 * (1 - p), p)
    return im


def flash(n, face, mask, back, lines, title, offset):
    im = scene(back, face, mask, offset, 1 + 0.045 * ease(n / 80))
    if n < 5:
        im = I.blend(im, flat("white"), 0.94 * (1 - n / 5) ** 2)
    if round(n) in [0, 1, 2, 3, 12, 13, 38, 39, 40, 67, 68]:
        im = im.filter(ImageFilter.GaussianBlur(1.2))
    if n < 39:
        txt(im, lines[0], 360, 963, 96, yellow, pop(n / 6))
        txt(im, lines[1], 360, 1100, 116, white, pop((n - 15) / 6))
    else:
        txt(im, lines[2], 360, 923, 82, white, pop((n - 37) / 5))
        txt(im, lines[3], 360, 1050, 94, yellow, pop((n - 68) / 5))

    return im


RENDERERS = dict(
    zip(
        STYLES,
        [slow_push, beat_morph, iris, back_title, text_first, flash],
        strict=True,
    )
)


def effect(x, start, kind, rng, gain):
    duration = {
        "ding": 0.28,
        "click": 0.067,
        "air": 0.19,
        "thump": 0.16,
        "tick": 0.045,
    }[kind]
    t = np.arange(int(SR * duration)) / SR
    u = t / duration
    noise = rng.normal(0, 1, len(t))
    if kind == "ding":
        s = (
            np.sin(t * 2 * np.pi * 1665) + 0.32 * np.sin(t * 2 * np.pi * 3011)
        ) * np.exp(-16 * t)
    if kind == "click":
        s = (0.6 * noise + np.sin(t * 2 * np.pi * 910)) * (
            np.exp(-t * 215) + 0.6 * np.exp(-np.abs(t - 0.028) * 300)
        )
    if kind == "tick":
        s = (0.7 * noise + np.sin(t * 2 * np.pi * 1900)) * np.exp(-t * 145)
    if kind == "thump":
        s = np.sin(2 * np.pi * (140 * t - 270 * t * t)) * np.exp(-27 * t)
    if kind == "air":
        s = np.convolve(noise, np.ones(34) / 5, "same") * np.sin(np.pi * u) ** 2
    s *= np.minimum(1, t * 1500) * np.minimum(1, (duration - t) * 100)
    k = round(start * SR)
    end = min(len(x), k + len(s))
    x[k:end] += gain * s[: end - k] / max(0.001, np.max(abs(s)))


def soundtrack(args, style, count, wav_path):
    samples = count * (SR // FPS)
    probe = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=index",
            "-of",
            "csv=p=0",
            str(args.input),
        ]
    )
    mix = np.zeros(samples, np.float32)
    if probe.strip():
        audio = subprocess.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                "-ss",
                str(args.start),
                "-i",
                str(args.input),
                "-map",
                "0:a:0",
                "-t",
                str(count / FPS),
                "-ac",
                "1",
                "-ar",
                str(SR),
                "-f",
                "f32le",
                "-",
            ]
        )
        pcm = np.frombuffer(audio, dtype="<f4")[:samples]
        mix[: len(pcm)] = pcm
    if not args.no_sfx:
        rng = np.random.default_rng(83)
        for t, k in STYLES[style]["fx"]:
            effect(mix, t * count / 100, k, rng, 0.115 if k == "ding" else 0.23)
    mix *= min(1, 0.95 / max(0.001, np.max(abs(mix))))
    with wave.open(str(wav_path), "wb") as stream:
        stream.setparams((1, 2, SR, 0, "NONE", "NONE"))
        stream.writeframes((mix * 32767).astype("<i2").tobytes())


def export(args, style, copy, frames, back, output, offset):
    # Never replace an existing source, preview or user edit.
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        wav = Path(temp) / "audio.wav"
        file = Path(temp) / "clip.mp4"
        soundtrack(args, style, len(frames), wav)
        cmd = [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            "720x1280",
            "-r",
            "30",
            "-i",
            "-",
            "-i",
            str(wav),
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "15",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(file),
        ]
        with subprocess.Popen(cmd, stdin=subprocess.PIPE) as proc:
            for i, (face, mask) in enumerate(frames):
                n = i * 99 / (len(frames) - 1)
                image = RENDERERS[style](
                    n, face, mask, back, copy["lines"], copy.get("title", ""), offset
                )
                proc.stdin.write(image.tobytes())
            proc.stdin.close()
            if proc.wait():
                raise ValueError("编码失败")
        output.hardlink_to(file)
    print(output, flush=True)


def main():
    global TEXT_FONT
    parser = argparse.ArgumentParser(
        description="jacob-head 六种竖屏口播开场。编号 01–06 或 all。"
    )
    parser.add_argument("input", nargs="?", type=Path)
    parser.add_argument("--list", action="store_true", help="查看样式和文字数量")
    parser.add_argument("--style", help="编号、目录名或 all")
    parser.add_argument("-o", "--out", type=Path, help="输出目录，自动生成 样式名.mp4")
    parser.add_argument("--config", type=Path, help="本期取景与文字 JSON")
    parser.add_argument("--lines", nargs="+", help="单个样式的分段文案，每段一个参数")
    parser.add_argument("--title", help="02、03 用四字主题，04 用短标题")
    parser.add_argument(
        "--crop",
        type=int,
        nargs=4,
        metavar=("X", "Y", "W", "H"),
        help="人像区域，原画像素，居中取正方形",
    )
    parser.add_argument("--start", type=float, default=0, help="视频起点，秒")
    parser.add_argument(
        "--duration",
        type=float,
        default=100 / FPS,
        help="输出时长 1–8 秒，只缩放动画时间轴",
    )
    parser.add_argument("--no-sfx", action="store_true", help="关闭点缀音效")
    parser.add_argument("--mask", type=Path, help="已确认的固定剪影，仅限静止素材")
    parser.add_argument("--font", type=Path, default=DEFAULT_FONT, help="中文字体文件")
    parser.add_argument(
        "--model",
        type=Path,
        default=Path.home() / ".u2net/u2net.onnx",
        help="01/04/06 的 U²-Net 模型",
    )
    args = parser.parse_args()
    if args.list:
        for key, val in STYLES.items():
            print(
                key,
                val["name"],
                str(val["lines"]) + " 段",
                {"02": "四字主题", "03": "四字主题", "04": "短标题"}.get(key[:2], ""),
            )
        return
    if not args.input or not args.input.is_file() or not args.style or not args.out:
        parser.error("需要输入视频、--style 和 -o 输出目录")
    if not 1 <= args.duration <= 8 or not math.isfinite(args.start) or args.start < 0:
        parser.error("请检查起点与时长")
    if not args.font.is_file():
        parser.error("找不到中文字体，请用 --font 指定")
    TEXT_FONT = args.font
    names = [s for s in STYLES if args.style in (s, s[:2], s[1], "all")]
    if not names:
        parser.error("未知样式。用 --list 查看可用编号")
    if len(names) > 1 and (args.lines or args.title):
        parser.error("all 请用 --config 分别提供文案")
    cfg = json.loads(args.config.read_text(encoding="utf-8")) if args.config else {}
    offset = float(cfg.get("offset", 0))
    if abs(offset) > 0.5 or not math.isfinite(offset):
        parser.error("offset 需要在 -0.5 到 0.5 之间")
    items = {}
    for name in names:
        data = cfg.get("styles", {}).get(name, {}).copy()
        if args.lines:
            data["lines"] = args.lines
        if args.title:
            data["title"] = args.title
        lines = data.get("lines", [])
        k = STYLES[name]["lines"]
        if (
            not isinstance(lines, list)
            or len(lines) != k
            or not all(isinstance(x, str) and x.strip() for x in lines)
        ):
            parser.error(f"{name} 需要 {k} 段非空文字")
        title = data.get("title", "").strip()
        if name[:2] in ("02", "03") and (
            len(title) != 4 or any(c.isspace() for c in title)
        ):
            parser.error(f"{name} 需要四字主题 --title")
        if name.startswith("04") and not title:
            parser.error("04 需要短标题 --title")
        data["title"] = title
        output = args.out / (name + ".mp4")
        if output.exists():
            parser.error(f"{output} 已存在，换一个输出目录")
        items[name] = (data, output)
    args.out.mkdir(parents=True, exist_ok=True)
    cv.setNumThreads(3)
    needs_mask = any(name[:2] in ("01", "04", "06") for name in names)
    frames, back = decode(args, cfg, round(args.duration * FPS), needs_mask)
    for style, (data, output) in items.items():
        export(args, style, data, frames, back, output, offset)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, cv.error, subprocess.CalledProcessError) as exc:
        raise SystemExit(str(exc))
