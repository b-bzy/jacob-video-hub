"""Render the supplied layout and measure the encoded regions and original audio."""

import hashlib
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from fractions import Fraction
from pathlib import Path

from check_plan import require
from partner_trial import package
from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageOps, ImageStat
from semantic_inputs import digest, subtitle_rect
from workflow_checks import media
from workflow_project import load


def active(rows, i):
    return next((r for r in rows if r["start_frame"] <= i < r["end_frame"]), None)


def tile(box):
    return box["x"], box["y"], box["x"] + box["w"], box["y"] + box["h"]


def place(base, layer, slot, person=False):
    w, h = slot["w"], slot["h"]
    if person:
        sw, sh = slot["source"]
        require(
            layer.width * sh == layer.height * sw
            and slot["mask"] == "none"
            and slot["fit"] == "contain",
            "人像比例与本镜原窗不符",
        )
        cooked = layer.resize((w, h), Image.Resampling.LANCZOS)
    else:
        cooked = ImageOps.contain(layer, (w, h), Image.Resampling.LANCZOS)
    xy = (slot["x"] + (w - cooked.width) // 2, slot["y"] + (h - cooked.height) // 2)
    base.paste(cooked, xy, cooked if cooked.mode == "RGBA" else None)


def label(base, area, text, font, palette):
    x, y, pad = subtitle_rect(text, font, area)
    draw = ImageDraw.Draw(base)
    if palette["style"] == "macos-desktop":
        half = round(font.getlength(text) / 2) + pad
        draw.rounded_rectangle(
            (x - half, area["y"], x + half, area["y"] + area["h"] - 1),
            radius=area["h"] // 7,
            fill="#122038" if palette["ink"] == "#FFFFFF" else "#F6FAFF",
        )
    draw.text((x, y), text, font=font, anchor="mm", fill=palette["ink"])


def title(base, area, labels, font, palette):
    # Short supplied labels only. Never infer a fact, number, or new reveal time.
    w, h = area["w"], area["h"]
    x, y = area["x"] + w // 2, area["y"] + h // 2
    draw = ImageDraw.Draw(base)
    for i, text in enumerate(labels):
        pt = min(
            round(w * (0.081 if i == 0 else 0.114)),
            round(h * (0.105 if i == 0 else 0.14)),
        )
        face = ImageFont.truetype(str(font), pt)
        require(face.getlength(text) <= w * 0.95, "缩短本期提示语 " + text)
        pos = y + (1 if i else -1) * round(h * 0.098)
        draw.text(
            (x, pos),
            text,
            font=face,
            fill=palette["ink" if i == 0 else "accent"],
            anchor="mm",
        )


@contextmanager
def decode(source, size, filters=None, rgba=True):
    channels = 4 if rgba else 3
    pixel = "rgba" if rgba else "rgb24"
    args = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-xerror",
        "-i",
        source,
        "-map",
        "0:v:0",
        "-an",
    ]
    if filters:
        args += ["-vf", filters]
    args += ["-fps_mode", "passthrough", "-pix_fmt", pixel, "-f", "rawvideo", "-"]
    with subprocess.Popen(args, stdout=subprocess.PIPE) as proc:

        def get():
            raw = proc.stdout.read(size[0] * size[1] * channels)
            require(
                len(raw) == size[0] * size[1] * channels,
                "视频实际帧不足 " + source.name,
            )
            return Image.frombytes("RGBA" if rgba else "RGB", size, raw)

        try:
            yield get
            require(
                not proc.stdout.read(1) and proc.wait() == 0,
                "视频实际帧数或解码结果异常 " + source.name,
            )
        finally:
            if proc.poll() is None:
                proc.kill()


def backgrounds(root, view, track, folder):
    home, _ = package("layout")
    plates = []
    for i, style in enumerate(track["backgrounds"]):
        dest = folder / f"plate-{i}.png"
        subprocess.run(
            [
                sys.executable,
                home / "scripts/layout_preview.py",
                root / view / "版式.json",
                "--canvas",
                view,
                "--frame",
                str(style["start_frame"]),
                "--background-only",
                "--output",
                dest,
            ],
            check=True,
        )
        with Image.open(dest) as im:
            plates.append(im.convert("RGB"))
    return plates


@contextmanager
def encode(path, canvas, fps, audio):
    args = [
        "ffmpeg",
        "-nostdin",
        "-n",
        "-v",
        "error",
        "-f",
        "rawvideo",
        "-pixel_format",
        "rgb24",
        "-video_size",
        canvas,
        "-framerate",
        fps,
        "-i",
        "-",
        "-i",
        audio,
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-map_chapters",
        "-1",
        "-c:v",
        "libx264",
        "-threads",
        "5",
        "-crf",
        "15",
        "-preset",
        "veryfast",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        path,
    ]
    with subprocess.Popen(args, stdin=subprocess.PIPE) as proc:
        try:
            yield lambda im: proc.stdin.write(im.tobytes())
            proc.stdin.close()
            require(proc.wait() == 0, "试排合成失败")
        finally:
            if proc.poll() is None:
                proc.kill()


def points(track, text, overlay, review=None):
    n = track["frames"]
    positions = {0, n // 2, n - 1}
    if review is not None:
        positions.update(review["captions"])
        for row in review["shots"].values():
            positions.update(row["frames"])
        require(
            all(type(k) is int and 0 <= k < n for k in positions), "复核点超出本版正文"
        )
    for row in [*track["scenes"], *track["backgrounds"], *text]:
        a, b = row["start_frame"], row["end_frame"]
        positions.update((a - 1, a, (a + b - 1) // 2, b - 1, b))
    for file, _ in overlay.values():
        data = load(file.parent / "input.json")
        for e in data["beats"]:
            t = data["start"] + e["frame"]
            positions.update((t - 1, t, t + 1))
    return sorted(k for k in positions if 0 <= k < n)


def frames(root, view, font, prepared, folder):
    from contextlib import nullcontext

    body, req, track, text, overlays, audio = prepared
    plates = backgrounds(root, view, track, folder)
    ft = ImageFont.truetype(str(font), track["caption_font"])
    bar = track["progress_bar"]
    x, y, w, h = req["presenter"]
    with (
        decode(
            root / "底片.mp4", (w, h), f"crop={w}:{h}:{x}:{y}:exact=1", False
        ) as human,
        decode(root / view / "进度条.mov", (bar["w"], bar["h"])) as nav,
    ):
        for row in track["scenes"]:
            item = req["scenes"][row["id"]]
            graph = overlays.get(row["id"])
            with decode(*graph) if graph else nullcontext() as get:
                for i in range(row["start_frame"], row["end_frame"]):
                    person, progress = human(), nav()
                    bg = active(track["backgrounds"], i)
                    im = plates[track["backgrounds"].index(bg)].copy()
                    if row["presenter"]:
                        place(im, person, row["presenter"], True)
                    if graph:
                        place(im, get(), row["content"])
                    elif row["content"]:
                        title(im, row["content"], item["labels"], font, bg)
                    caption = active(text, i)
                    if caption:
                        label(im, row["subtitle"], caption["text"], ft, bg)
                    require(
                        bool(progress.getbbox()) == row["show_nav"],
                        f"导航隐藏区间错误 @{i}",
                    )
                    if row["show_nav"]:
                        im.paste(progress, (bar["x"], bar["y"]), progress)
                    yield i, im


def encoded_audio(movie, source):
    def stream(path, cmd):
        return hashlib.sha256(
            subprocess.check_output(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-i",
                    path,
                    "-map",
                    "0:a:0",
                    *cmd,
                    "-f",
                    "adts",
                    "-",
                ]
            )
        ).hexdigest()

    actual = stream(movie, ["-c:a", "copy"])
    require(
        actual == stream(source, ["-c:a", "aac", "-b:a", "192k"]),
        "成片音轨与指定人声或技术混音不符",
    )
    return actual


def regions(track, frame):
    scene = active(track["scenes"], frame)
    return {
        k: v
        for k, v in [
            ("nav", track["progress_bar"]),
            *((k, scene[k]) for k in ("content", "subtitle", "presenter")),
        ]
        if v
    }


def compare_pixels(track, frame, reference, decoded):
    errors = {}
    for key, area in regions(track, frame).items():
        rect = tile(area)
        delta = ImageChops.difference(reference.crop(rect), decoded.crop(rect))
        mean = sum(ImageStat.Stat(delta).mean) / 3
        require(mean <= 6, f"{key} 编码后抽检不符 @{frame} 误差 {mean:.2f}")
        errors[key] = round(mean, 4)
    return errors


def audit(root, view, font, prepared, movie, *, writing):
    body, req, track, text, overlay, audio = prepared
    size = tuple(map(int, track["canvas"].split("x")))
    keys = points(track, text, overlay, body["review_points"])
    expr = "+".join(f"eq(n\\,{n})" for n in keys)
    audit = []
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        if writing:
            with encode(movie, track["canvas"], track["fps"], audio) as put:
                for i, im in frames(root, view, font, prepared, tmp):
                    put(im)
                    if i in keys:
                        for k, area in regions(track, i).items():
                            im.crop(tile(area)).save(
                                tmp / f"{i}-{k}.png", compress_level=1
                            )
        media(movie, Fraction(track["fps"]), track["frames"], size=size)
        with decode(movie, size, "select=" + expr, False) as read:
            if writing:

                def refs():
                    for i in keys:
                        im = Image.new("RGB", size)
                        for k, area in regions(track, i).items():
                            with Image.open(tmp / f"{i}-{k}.png") as layer:
                                im.paste(layer, (area["x"], area["y"]))
                        yield i, im

                iterator = refs()
            else:
                iterator = frames(root, view, font, prepared, tmp)
            for i, reference in iterator:
                if i in keys:
                    audit.append(
                        {"frame": i, "mae": compare_pixels(track, i, reference, read())}
                    )
    require([x["frame"] for x in audit] == keys, "关键时刻不完整")
    return {
        "audio": encoded_audio(movie, audio),
        "decoded": audit,
        "captions": text,
        "asset_sha256": digest(movie),
    }
