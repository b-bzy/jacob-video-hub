"""Render a two-level handwritten thought card with quiet key hits and marker reveal."""

import argparse
import os
import itertools
import json
import math
import re
import subprocess
import sys
import tempfile
import wave
from array import array
from fractions import Fraction
from functools import lru_cache
from pathlib import Path

from engine import broll_title as title
from PIL import Image, ImageDraw, ImageFont

PAPER = "#EFF5F6"
INK = "#102F46"
BLUE = "#1466B2"
GOLD = "#FFDC71"
RATE = title.SAMPLE_RATE
DEFAULT_GAIN = -8.0
FONT_ROOT = Path(
    "plugins/excalidraw-editor/spike/node_modules/@excalidraw/excalidraw/dist/prod/fonts"
)


def find_fonts(folder):
    if folder:
        return folder
    for workspace in (
        Path.cwd(),
        *Path.cwd().parents,
        Path(os.getenv("JACOB_CONTENT_ROOT") or Path.cwd()).expanduser(),
    ):
        path = workspace / FONT_ROOT
        if path.is_dir():
            return path
    # Cover and Cut share the same OFL-licensed font in portable Hub builds.
    fallback = Path(__file__).resolve().parents[4] / "jacob-cover/styles/studio/font.ttf"
    if fallback.is_file():
        return fallback
    raise ValueError("请用 --fonts 指定字体文件或含 Xiaolai 和 Excalifont 的字体目录")


def fonts_for(text, root):
    # Use the locally installed WOFF2 shards in Excalidraw's fallback order.
    missing = set(title.characters(text))
    found = {}
    paths = [root] if root.is_file() else (
        path for family in ("Excalifont", "Xiaolai")
        for path in sorted((root / family).glob("*.woff2"))
    )
    for path in paths:
        if not missing:
            return found
        face = ImageFont.truetype(str(path), 40)
        tofu = bytes(face.getmask(chr(0x10FFFF)))
        for char in sorted(missing):
            if char.isspace() or (
                bytes(face.getmask(char)) != tofu and face.getmask(char).getbbox()
            ):
                found[char] = path
                missing.remove(char)
    if missing:
        raise ValueError("手写字体缺字 " + "".join(sorted(missing)))
    return found


@lru_cache(maxsize=180)
def face(path, size):
    return ImageFont.truetype(str(path), size)


def shape(line, fonts, size, weight):
    x = 0
    glyphs = []
    for unit in title.characters(line):
        f = face(fonts[unit], size)
        if not unit.isspace():
            left, top, right, bottom = f.getbbox(unit, anchor="ls", stroke_width=weight)
            glyphs.append((unit, round(x + left), top, right - left, bottom - top, f))
        x += f.getlength(unit) + size * 0.012
    return glyphs, x


def pop(age, fps):
    # Snap to the extrema even when the frame rate is fractional.
    peak = max(1, round(0.067 * fps))
    end = max(peak + 1, round(0.2 * fps))
    if age <= peak:
        return 0.85 + 0.23 * (1 - (1 - age / peak) ** 2)
    u = min(1, (age - peak) / (end - peak))
    return 1.08 - 0.08 * (u * u * (3 - 2 * u))


def deflection(age, fps, col):
    """A single damped upward pulse per arrival. No looping bounce at rest."""
    u = max(0, age / float(fps))
    if u >= 0.20:
        return 0
    return (
        0.075
        * math.exp(-0.14 * col)
        * math.exp(-6 * u)
        * math.sin(math.tau * 5 * u)
        * math.cos(math.pi * u / 0.4) ** 2
    )


class Card:
    def __init__(self, spec, fonts, *, glyphs=None):
        self.width, self.height = spec["size"]
        self.fps = Fraction(str(spec["fps"]))
        self.count = spec["frames"]
        self.style = spec.get("style", "classic")
        if self.style not in ("wave", "classic"):
            raise ValueError("文字板样式可用 wave 或 classic")
        ripple = self.style == "wave"
        self.paper = spec.get("paper", "#F6F2E9" if ripple else PAPER)
        lines = spec["lines"]
        header = spec.get("header", "")
        if not isinstance(self.paper, str) or not re.fullmatch(
            "#[0-9a-fA-F]{6}", self.paper
        ):
            raise ValueError("纸底需为六位十六进制颜色")
        if not isinstance(header, str) or (header and not header.isprintable()):
            raise ValueError("请使用单行眉题")
        if (
            not isinstance(lines, list)
            or not 1 <= len(lines) <= 2
            or not all(
                isinstance(line, str) and line.isprintable() and line.strip()
                for line in lines
            )
        ):
            raise ValueError("正文应有一到两行非空文字")
        if not all(
            isinstance(n, int) and n >= 200 and n % 2 == 0
            for n in (self.width, self.height)
        ):
            raise ValueError("请使用宽高至少 200 的偶数画布")
        if not 10 <= self.fps <= 120 or type(self.count) is not int or self.count <= 0:
            raise ValueError("帧率或总帧数无效")
        letters = header + "".join(lines)
        self.fonts = (fonts_for(letters, fonts) if glyphs is None else
                      {char:glyphs[char] for char in title.characters(letters)})
        self.events = []
        self.layers = []
        self.base = Image.new("RGBA", (self.width, self.height))
        margin = round(self.width * (0.084 if ripple else 0.065))
        max_width = self.width - 2 * margin
        scale = 3.92 if header else 3.05
        if len(lines) == 1:
            scale -= 1.12
        size = round(min(self.width * 0.157, self.height / scale))
        while size >= max(20, self.width * 0.052):
            weight = max(1, round(size * 0.012))
            shaped = [shape(line, self.fonts, size, weight) for line in lines]
            if max(w for _, w in shaped) <= max_width:
                break
            size -= 2
        else:
            raise ValueError("标题太长，请按语义分行或拆镜")
        self.size = size
        start_y = round(
            (
                self.height
                - size * ((len(lines) - 1) * 1.30 + 0.95 + (0.93 if header else 0))
            )
            / 2
        )
        if header:
            hs = round(size * (0.399 if ripple else 0.45))
            header_shape, hw = shape(header, self.fonts, hs, max(1, round(hs * 0.012)))
            if hw > max_width:
                raise ValueError("眉题太长，超出安全区")
            self.header = self.row(
                header_shape, margin, start_y + round(size * 0.38), hs, BLUE
            )
        else:
            self.header = []
        cues = spec.get("line_starts")
        if cues is not None and (not isinstance(cues, list) or len(cues) != len(lines)):
            raise ValueError("每行需要一个镜内起始帧")
        schedule = spec.get("char_frames")
        if schedule is not None and (
            type(schedule) is not list
            or len(schedule) != sum(len(g) for g, _ in shaped)
            or any(type(t) is not int or t < 0 for t in schedule)
            or any(a >= b for a, b in itertools.pairwise(schedule))
        ):
            raise ValueError("逐字触发帧应与非空格字符一一对应且严格递增")
        next_frame = round(self.fps * (0.30 if header else 0.10))
        interval = max(1, round(self.fps * 0.10))
        for number, (glyphs, width) in enumerate(shaped):
            if schedule is not None:
                next_frame = schedule[len(self.events)]
                if cues is not None and next_frame != cues[number]:
                    raise ValueError("逐字触发帧与行入点冲突")
            elif cues is not None:
                next_frame = cues[number]
            if (
                type(next_frame) is not int
                or next_frame < 0
                or (self.events and next_frame <= self.events[-1]["frame"])
            ):
                raise ValueError("各行触发帧应按语序排列，且逐字不重叠")
            baseline = start_y + round(
                size * (0.82 + (0.93 if header else 0) + 1.30 * number)
            )
            indent = (
                min(max(0, max_width - round(width)), round(size * 0.24))
                if ripple and number
                else 0
            )
            placed = self.row(
                glyphs, margin + indent, baseline, size, "#272924" if ripple else INK
            )
            for column, (char, x, y, tile) in enumerate(placed):
                if schedule is not None:
                    next_frame = schedule[len(self.events)]
                self.events.append({"char": char, "frame": next_frame, "row": number})
                self.layers.append((next_frame, column, x, y, tile))
                next_frame += interval
            next_frame += max(1, round(0.10 * self.fps))
        self.marker_start = self.events[-1]["frame"] + round(0.20 * self.fps) + 1
        self.marker_end = self.marker_start + max(3, round(0.34 * self.fps))
        if "underline" in spec:
            at, end = spec["underline"]
            if (
                type(at) is not int
                or type(end) is not int
                or at < self.marker_start
                or end - at < 2
            ):
                raise ValueError("划线须在末字落稳后开始，至少两帧")
            self.marker_start, self.marker_end = at, end
        if self.marker_end + math.ceil(0.55 * self.fps) > self.count:
            raise ValueError("镜内时间不足，请缩短标题或提前触发，保留划线后的阅读时间")
        self.left = margin
        self.span = round(width)
        if "mark" in spec or ripple:
            mark = spec.get("mark", lines[-1])
            if (
                not isinstance(mark, str)
                or not mark.strip()
                or lines[-1].count(mark) != 1
            ):
                raise ValueError("重点词须在最后一行唯一出现")
            start = lines[-1].index(mark)

            def visible(text):
                return sum(not c.isspace() for c in title.characters(text))

            u = visible(lines[-1][:start])
            last = placed[u + visible(mark) - 1]
            self.left = placed[u][1] + 3
            self.span = last[1] + last[3].width - 3 - self.left
        self.line_y = baseline + round(size * (0.062 if ripple else 0.019))
        self.radius = max(3, round(size * (0.045 if ripple else 0.077)))
        if self.line_y + self.radius * 2 >= self.height:
            raise ValueError("下划线越出画布")

    @staticmethod
    def row(glyphs, origin, baseline, size, color):
        parts = []
        weight = max(1, round(size * 0.012))
        for char, x, y, w, h, f in glyphs:
            tile = Image.new("RGBA", (w + 6, h + 6))
            left, top, *_ = f.getbbox(char, anchor="ls", stroke_width=weight)
            ImageDraw.Draw(tile).text(
                (3 - left, 3 - top),
                char,
                font=f,
                anchor="ls",
                stroke_width=weight,
                stroke_fill=color,
                fill=color,
            )
            parts.append((char, origin + x - 3, baseline + y - 3, tile))
        return parts

    def frame(self, n):
        im = self.base.copy()
        if n >= self.marker_start:
            u = min(
                1, (n - self.marker_start + 1) / (self.marker_end - self.marker_start)
            )
            reach = 1 - (1 - u) ** 2
            width = max(1, round(self.span * reach))
            x = self.left
            r = self.radius
            points = [
                (
                    x + i,
                    self.line_y
                    + round(
                        r * (0.16 * math.sin(4 * i / self.span) - 0.44 * i / self.span)
                    ),
                )
                for i in [*range(0, width, max(1, r // 3)), width]
            ]
            pen = ImageDraw.Draw(im)
            pen.line(points, fill=GOLD, width=2 * r, joint="curve")
            for xx, yy in (points[0], points[-1]):
                pen.ellipse((xx - r, yy - r, xx + r, yy + r), fill=GOLD)
        for _, x, y, tile in self.header:
            u = min(1, (n + 1) / max(1, round(0.20 * self.fps)))
            im.alpha_composite(tile, (x, y + round((1 - u) ** 2 * 0.08 * self.size)))
        for at, column, x, y, tile in self.layers:
            if n < at:
                break
            scale = pop(n - at, self.fps)
            lift = (
                deflection(n - at, self.fps, column)
                if self.style == "wave"
                else max(scale - 1, 0) * 0.6
            )
            w, h = round(tile.width * scale), round(tile.height * scale)
            art = (
                tile
                if tile.size == (w, h)
                else tile.resize((w, h), Image.Resampling.LANCZOS)
            )
            im.alpha_composite(
                art,
                (
                    x + (tile.width - w) // 2,
                    y + (tile.height - h) // 2 - round(lift * self.size),
                ),
            )
        return im


def render(spec, folder, fonts, voice=None, start=0, *, glyphs=None, preview=True):
    card = Card(spec, find_fonts(fonts), glyphs=glyphs)
    gain = float(spec.get("key_db", DEFAULT_GAIN))
    if not -40 <= gain <= 0:
        raise ValueError("键声相对增益应在 -40 到 0 dB 之间")
    length = Fraction(card.count, 1) / card.fps
    dialogue = title.read_dialogue(voice, start, length)
    if voice and len(dialogue) < round((length - 1 / card.fps) * RATE):
        raise ValueError("口播素材短于镜头，检查起点")
    keys = title.keyboard_track(card.events, card.fps, card.count, dialogue)
    samples = array("h", keys)
    if sys.byteorder != "little":
        samples.byteswap()
    attenuation = 10 ** (gain / 20)
    reduced = array("h", (round(x * attenuation) for x in samples))
    peak = max(map(abs, reduced))
    if sys.byteorder != "little":
        reduced.byteswap()
    folder.parent.mkdir(exist_ok=True, parents=True)
    if folder.exists() or folder.is_symlink():
        raise ValueError("输出目录已存在，请另选版本")
    with tempfile.TemporaryDirectory(dir=folder.parent) as temp:
        dest = Path(temp)
        with wave.open(str(dest / "keys.wav"), "wb") as wav:
            wav.setparams((1, 2, RATE, 0, "NONE", ""))
            wav.writeframes(reduced.tobytes())
        title.write_video(dest / "overlay.mov", card, card.count)
        details = {
            "spec": spec,
            "events": card.events,
            "underline": [card.marker_start, card.marker_end],
            "key_db": gain,
            "keys_peak_dbfs": round(20 * math.log10(max(1, peak) / 32768), 2),
            "font_size": card.size,
            "style": card.style,
            "marked_span": [card.left, card.left + card.span],
            "voice_start": float(start),
            "voice": str(voice) if voice else None,
            "fonts": sorted({p.name for p in card.fonts.values()}),
        }
        (dest / "events.json").write_text(
            json.dumps(details, ensure_ascii=False, indent=2) + "\n"
        )
        if not preview:
            dest.rename(folder)
            return details
        bg = Image.new("RGBA", (card.width, card.height), card.paper)
        bg.alpha_composite(card.frame(card.count - 1))
        bg.convert("RGB").save(dest / "still.png")
        inputs = [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-i",
            dest / "overlay.mov",
            "-i",
            dest / "keys.wav",
        ]
        filters = (
            f"color=c={card.paper}:s={card.width}x{card.height}:r={card.fps}:d={float(length):.9f}[paper];"
            "[paper][0:v]overlay=shortest=1,format=yuv420p[v]"
        )
        audio = "1:a"
        if voice:
            inputs += ["-ss", str(float(start)), "-t", str(float(length)), "-i", voice]
            filters += ";[2:a:0][1:a]amix=inputs=2:duration=first:normalize=0[a]"
            audio = "[a]"
        cmd = inputs + [
            "-filter_complex",
            filters,
            "-map",
            "[v]",
            "-map",
            audio,
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "15",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-movflags",
            "+faststart",
            dest / "preview.mp4",
        ]
        subprocess.run(cmd, check=True)
        dest.rename(folder)
    return details


def arguments(cli):
    cli.add_argument("request", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--fonts", type=Path)
    cli.add_argument("--voice", type=Path)
    cli.add_argument("--voice-start", type=Fraction, default=Fraction(0))


def run_request(args):
    if args.voice_start < 0 or (args.voice_start and not args.voice):
        raise ValueError("请核对原声与镜内起点")
    spec = json.loads(args.request.read_text(encoding="utf-8"))
    if not isinstance(spec, dict):
        raise TypeError("请提供文字白板配置对象")
    info = render(spec, args.output, args.fonts, args.voice, args.voice_start)
    return {
        "preview": str(args.output / "preview.mp4"),
        "keys": len(info["events"]),
        "peak_dbfs": info["keys_peak_dbfs"],
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    arguments(cli)
    try:
        print(json.dumps(run_request(cli.parse_args()), ensure_ascii=False))
    except (
        OSError,
        KeyError,
        IndexError,
        TypeError,
        ArithmeticError,
        ValueError,
        subprocess.CalledProcessError,
    ) as exc:
        cli.exit(2, f"退回 {exc}\n")


if __name__ == "__main__":
    main()
